#!/usr/bin/env python3
"""
Fetch PR review comments of the configured reviewers into <data>/dataset/.

Incremental and safe to re-run: only PRs updated since the last sync are fetched,
newly added reviewers are backfilled from 'since', and each refetched PR replaces
its old records (so edits and deletions on GitHub are reflected).

    python fetch_reviews.py               # incremental (first run = full)
    python fetch_reviews.py --full        # refetch everything from 'since'
    python fetch_reviews.py --max-prs 5   # quick test, does not advance last_sync
    python fetch_reviews.py --only-build  # rebuild per-reviewer files, no fetching
    python fetch_reviews.py --reviewer sobo-odoo   # only this login (added to config if new)

With --reviewer, only that login's PRs are searched, from its own last sync (or 'since' the
first time). The MCP server calls main() this way in its own process, so the GitHub token
stays in the server.
"""
import argparse
import json
import re
import sys
import urllib.error
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from common import (API, GitHub, branch_ok, data_dir, get_token, load_config,
                    read_json, read_jsonl, write_json, write_jsonl)

BOT_CMD = re.compile(r"^\s*@?(robodoo|fw-bot|mergebot)\b", re.I)
R_PLUS = re.compile(r"@?robodoo\b.*\br\+", re.I)
TITLE_MODULES = re.compile(r"^\s*(?:\[[A-Z]+\]\s*)+([\w\s,*.-]+?):")


# ---------------------------------------------------------------- filters

def module_match(name, prefixes):
    name = name.strip().lower()
    return any(name == p or name.startswith(p + "_") for p in prefixes)


def title_modules(title):
    m = TITLE_MODULES.match(title or "")
    return [x.strip() for x in m.group(1).split(",")] if m else []


def is_forward_port(item, cfg):
    return (item.get("title") or "").startswith("[FW]") or item["user"]["login"] in cfg["bot_logins"]


def is_bot_command(body):
    lines = [l for l in (body or "").splitlines() if l.strip()]
    return bool(lines) and all(BOT_CMD.match(l) for l in lines)


# ---------------------------------------------------------------- search

def month_windows(start, end):
    cur = start
    while cur <= end:
        nxt = (cur.replace(day=1) + timedelta(days=32)).replace(day=1)
        yield cur, min(nxt - timedelta(days=1), end)
        cur = nxt


def search_window(gh, base_q, start, end, found):
    q = f"{base_q} updated:{start.isoformat()}..{end.isoformat()}"
    data = gh.search(q, 1)
    total = data.get("total_count", 0)
    if total > 1000 and start < end:
        mid = start + timedelta(days=(end - start).days // 2)
        search_window(gh, base_q, start, mid, found)
        search_window(gh, base_q, mid + timedelta(days=1), end, found)
        return
    items, page = list(data.get("items", [])), 1
    while len(items) < min(total, 1000):
        page += 1
        more = gh.search(q, page).get("items", [])
        if not more:
            break
        items += more
    for it in items:
        found[it["number"]] = it


def collect_prs(gh, cfg, logins, start, end, found):
    for login in logins:
        for kind in ("reviewed-by", "commenter"):
            base_q = f"repo:{cfg['repo']} is:pr {kind}:{login}"
            for ws, we in month_windows(start, end):
                search_window(gh, base_q, ws, we, found)
        print(f"  searched {login}: {len(found)} candidate PRs so far")
    return found


# ---------------------------------------------------------------- per-PR

def first_reviewer_times(cfg, reviews, issue_comments):
    """(first review, first approval) by the configured first reviewer, as ISO times or None."""
    fr = cfg.get("first_reviewer")
    if not fr:
        return None, None
    mine = [r for r in reviews if r.get("user") and r["user"]["login"] == fr and r.get("submitted_at")]
    r_plus = [c["created_at"] for c in issue_comments
              if c["user"]["login"] == fr and R_PLUS.search(c.get("body") or "")]
    reviewed = [r["submitted_at"] for r in mine] + r_plus
    approved = [r["submitted_at"] for r in mine
                if r["state"] == "APPROVED" or R_PLUS.search(r.get("body") or "")] + r_plus
    return min(reviewed, default=None), min(approved, default=None)


def build_records(cfg, pr, reviews, review_comments, issue_comments):
    reviewers = set(cfg["reviewers"])
    since = cfg["since"] + "T00:00:00Z"
    state_by_review = {r["id"]: r["state"] for r in reviews}
    first_review, approval = first_reviewer_times(cfg, reviews, issue_comments)

    threads = {}
    for c in sorted(review_comments, key=lambda c: c["created_at"]):
        threads.setdefault(c.get("in_reply_to_id") or c["id"], []).append(c)

    base = {"pr_number": pr["number"], "pr_title": pr["title"], "pr_url": pr["html_url"],
            "pr_author": pr["user"]["login"], "pr_merged": bool(pr.get("merged_at")),
            "base_branch": pr["base"]["ref"]}
    records = []

    def add(kind, c, created, extra):
        login = c["user"]["login"]
        if login not in reviewers or created < since:
            return
        if is_bot_command(c.get("body")) or not (c.get("body") or "").strip():
            return
        rec = dict(base, key=f"{kind}:{c['id']}", id=c["id"], reviewer=login, comment_type=kind,
                   comment=c["body"].strip(), created_at=created, url=c.get("html_url"))
        rec.update(extra)
        not_first = login != cfg.get("first_reviewer")
        rec["after_first_reviewer_review"] = bool(first_review and not_first and created > first_review)
        rec["after_first_reviewer_approval"] = bool(approval and not_first and created > approval)
        records.append(rec)

    for c in review_comments:
        root = c.get("in_reply_to_id") or c["id"]
        thread = [{"author": t["user"]["login"], "body": t["body"], "created_at": t["created_at"]}
                  for t in threads.get(root, []) if t["id"] != c["id"]]
        add("inline", c, c["created_at"], {
            "review_state": state_by_review.get(c.get("pull_request_review_id")),
            "file_path": c.get("path"),
            "line": c.get("line") or c.get("original_line"),
            "diff_hunk": c.get("diff_hunk"),
            "original_commit_id": c.get("original_commit_id"),  # commit the reviewer saw (for evaluation)
            "commit_id": c.get("commit_id"),
            "in_reply_to_id": c.get("in_reply_to_id"),
            "thread": thread,
            "outdated": c.get("line") is None,
        })
    for r in reviews:
        if r.get("user") and r.get("submitted_at"):
            add("review_summary", r, r["submitted_at"], {"review_state": r["state"]})
    for c in issue_comments:
        add("conversation", c, c["created_at"], {})

    on_pr = {c["user"]["login"] for c in [*reviews, *review_comments, *issue_comments]
             if c.get("user") and c["user"]["login"] in reviewers}
    for r in records:
        r["other_reviewers_on_pr"] = sorted(on_pr - {r["reviewer"]})
    return records


def process_pr(gh, cfg, number):
    """Returns (records, skip_reason); skip_reason is None when the PR was processed."""
    repo = cfg["repo"]
    try:
        pr, _ = gh.request(f"{API}/repos/{repo}/pulls/{number}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return [], "not_found"
        raise
    if not branch_ok(pr["base"]["ref"], cfg["min_branch"]):
        return [], "branch"
    if not any(module_match(m, cfg["module_prefixes"]) for m in title_modules(pr["title"])):
        if not cfg["check_files"]:
            return [], "not_module"
        prefixes = tuple(f"addons/{p}" for p in cfg["module_prefixes"])
        if not any(f["filename"].startswith(prefixes)
                   for f in gh.paginate(f"/repos/{repo}/pulls/{number}/files", max_pages=3)):
            return [], "not_module"
    reviews = list(gh.paginate(f"/repos/{repo}/pulls/{number}/reviews"))
    review_comments = list(gh.paginate(f"/repos/{repo}/pulls/{number}/comments"))
    issue_comments = list(gh.paginate(f"/repos/{repo}/issues/{number}/comments"))
    return build_records(cfg, pr, reviews, review_comments, issue_comments), None


# ---------------------------------------------------------------- outputs

def build_profile(login, recs):
    pr_branch = {r["pr_number"]: r["base_branch"] for r in recs}
    dirs = Counter("/".join(r["file_path"].split("/")[:3]) + "/" for r in recs if r.get("file_path"))
    states = Counter(r["review_state"] for r in recs if r["comment_type"] == "review_summary")
    return {
        "reviewer": login,
        "comments_total": len(recs),
        "prs_reviewed": len(pr_branch),
        "date_range": [min((r["created_at"] for r in recs), default=None),
                       max((r["created_at"] for r in recs), default=None)],
        "branches": dict(Counter(pr_branch.values()).most_common()),
        "comment_types": dict(Counter(r["comment_type"] for r in recs)),
        "review_states": dict(states.most_common()),
        "after_first_reviewer_review": sum(r.get("after_first_reviewer_review", False) for r in recs),
        "after_first_reviewer_approval": sum(r["after_first_reviewer_approval"] for r in recs),
        "top_paths": [d for d, _ in dirs.most_common(10)],
    }


def build_outputs(cfg, ds, store):
    by_reviewer = {}
    for rec in sorted(store.values(), key=lambda r: (r["created_at"], r["key"])):
        by_reviewer.setdefault(rec["reviewer"], []).append(rec)
    for login in cfg["reviewers"]:
        recs = by_reviewer.get(login, [])
        write_jsonl(ds / "reviewers" / login / "comments.jsonl", recs)
        write_json(ds / "reviewers" / login / "profile.json", build_profile(login, recs))
    return by_reviewer


def add_reviewer(login):
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", login):
        sys.exit(f"Not a GitHub login: {login}")
    path = data_dir() / "config.json"
    if not path.exists():
        sys.exit(f"No config at {path}. Run init_data.py first.")
    raw = json.loads(path.read_text())
    if not raw.get("first_reviewer"):
        print("WARNING: 'first_reviewer' is not set in config.json; no comment will be marked as "
              "made after your review", file=sys.stderr)
    if login not in raw.get("reviewers", []):
        raw["reviewers"] = raw.get("reviewers", []) + [login]
        write_json(path, raw)
        print(f"Added {login} to reviewers in {path}")


def save_raw(path, store):
    write_jsonl(path, sorted(store.values(), key=lambda r: (r["created_at"], r["key"])))


def main(argv=None, gh=None):
    """argv: CLI arguments (default sys.argv). gh: a GitHub client; the MCP server passes its own."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--max-prs", type=int)
    ap.add_argument("--only-build", action="store_true")
    ap.add_argument("--reviewer", metavar="LOGIN", help="fetch only this reviewer; adds it to config")
    args = ap.parse_args(argv)

    if args.reviewer:
        add_reviewer(args.reviewer)
    cfg = load_config()
    ds = data_dir() / "dataset"
    raw_path, state_path = ds / "raw" / "comments.jsonl", ds / "state.json"
    state = read_json(state_path, {})
    store = {r["key"]: r for r in read_jsonl(raw_path)}

    if not args.only_build:
        if gh is None:
            token = get_token(cfg["keychain_service"])
            if not token:
                print("WARNING: no token found; unauthenticated limit is 60 requests/hour", file=sys.stderr)
            gh = GitHub(token)

        since = date.fromisoformat(cfg["since"])
        start = since
        if state.get("last_sync") and not args.full and state.get("config_since") == cfg["since"]:
            last = datetime.fromisoformat(state["last_sync"].replace("Z", "+00:00")).date()
            start = max(since, last - timedelta(days=cfg["overlap_days"]))
        today = datetime.now(timezone.utc).date()
        run_started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        skipped = state.get("skipped", {})

        reviewer_sync = state.get("reviewer_sync", {})
        found = {}
        if args.reviewer:
            start = since
            last = reviewer_sync.get(args.reviewer)
            if last and not args.full and state.get("config_since") == cfg["since"]:
                last = datetime.fromisoformat(last.replace("Z", "+00:00")).date()
                start = max(since, last - timedelta(days=cfg["overlap_days"]))
            print(f"Searching PRs updated {start} .. {today} for {args.reviewer}")
            collect_prs(gh, cfg, [args.reviewer], start, today, found)
            new_reviewers = old_reviewers = []
        else:
            known = set(state.get("reviewers") or {r["reviewer"] for r in store.values()}) | set(reviewer_sync)
            new_reviewers = [l for l in cfg["reviewers"] if l not in known] if start > since else []
            old_reviewers = [l for l in cfg["reviewers"] if l not in new_reviewers]
        if old_reviewers:
            print(f"Searching PRs updated {start} .. {today} for {', '.join(old_reviewers)}")
            collect_prs(gh, cfg, old_reviewers, start, today, found)
        if new_reviewers:
            print(f"New reviewers, backfilling from {since}: {', '.join(new_reviewers)}")
            collect_prs(gh, cfg, new_reviewers, since, today, found)

        todo = [n for n, it in sorted(found.items())
                if str(n) not in skipped and not is_forward_port(it, cfg)]
        if args.max_prs:
            todo = todo[:args.max_prs]
        print(f"Processing {len(todo)} PRs ({len(found) - len(todo)} skipped up front)")

        fetched = 0
        for i, number in enumerate(todo, 1):
            records, reason = process_pr(gh, cfg, number)
            if reason:
                skipped[str(number)] = reason
            else:
                for k in [k for k, r in store.items() if r["pr_number"] == number]:
                    del store[k]
                for r in records:
                    store[r["key"]] = r
                fetched += len(records)
            if i % 25 == 0:
                save_raw(raw_path, store)
                write_json(state_path, dict(state, skipped=skipped))
                print(f"  {i}/{len(todo)} PRs, {gh.calls} API calls")

        save_raw(raw_path, store)
        if args.reviewer and not args.max_prs:
            reviewer_sync[args.reviewer] = run_started
            state.update(reviewer_sync=reviewer_sync, config_since=cfg["since"])
        elif not args.max_prs:
            reviewer_sync.update({login: run_started for login in cfg["reviewers"]})
            state.update(last_sync=run_started, config_since=cfg["since"],
                         reviewers=sorted(set(cfg["reviewers"])), reviewer_sync=reviewer_sync)
        state["skipped"] = skipped
        write_json(state_path, state)
        print(f"Fetched {fetched} comments from {len(todo)} PRs using {gh.calls} API calls")

    by_reviewer = build_outputs(cfg, ds, store)
    for login in cfg["reviewers"]:
        print(f"  {login}: {len(by_reviewer.get(login, []))} comments")


if __name__ == "__main__":
    main()
