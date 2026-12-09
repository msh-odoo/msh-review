#!/usr/bin/env python3
"""
Put a PR's metadata and per-file patches into a review work folder.

    python fetch_pr.py 303653                        # odoo/odoo PR by number (or full URL)
    python fetch_pr.py --local origin/18.0           # current branch vs merge-base with origin/18.0
    python fetch_pr.py --local origin/18.0 --head my-branch

Writes <data>/reviews/<id>/pr.json and files.jsonl, and prints a short summary.
"""
import argparse
import re
import subprocess
import sys
from datetime import datetime, timezone

from common import API, GitHub, data_dir, get_token, load_config, truncate, write_json, write_jsonl


def parse_pr_ref(ref, default_repo):
    """'303653', '#303653' or a PR URL -> (repo, number), or None."""
    m = re.search(r"(?:github\.com/([^/]+/[^/]+)/pull/)?#?(\d+)/?\s*$", str(ref).strip())
    return (m.group(1) or default_repo, int(m.group(2))) if m else None


def from_github(cfg, ref):
    parsed = parse_pr_ref(ref, cfg["repo"])
    if not parsed:
        sys.exit(f"Not a PR number or URL: {ref}")
    return fetch_github_pr(GitHub(get_token(cfg["keychain_service"])), *parsed)


def fetch_github_pr(gh, repo, number, body_chars=3000):
    pr, _ = gh.request(f"{API}/repos/{repo}/pulls/{number}")
    files = [{"path": f["filename"], "status": f["status"], "additions": f["additions"],
              "deletions": f["deletions"], "patch": f.get("patch"),
              "patch_missing": f.get("patch") is None}
             for f in gh.paginate(f"/repos/{repo}/pulls/{number}/files", max_pages=30)]
    meta = {"id": str(number), "repo": repo, "number": number, "url": pr["html_url"],
            "title": pr["title"], "body": truncate(pr.get("body"), body_chars),
            "author": pr["user"]["login"], "base_branch": pr["base"]["ref"],
            "head_sha": pr["head"]["sha"], "state": pr["state"], "draft": pr.get("draft", False)}
    return meta, files


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def parse_diff(text):
    files, cur = [], None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            cur = {"path": m.group(2), "status": "modified", "additions": 0, "deletions": 0, "patch_lines": []}
            files.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("new file mode"):
            cur["status"] = "added"
        elif line.startswith("deleted file mode"):
            cur["status"] = "removed"
        elif line.startswith("rename from"):
            cur["status"] = "renamed"
        elif line.startswith("@@") or cur["patch_lines"]:
            if line.startswith(("+++", "---")) and not cur["patch_lines"]:
                continue
            cur["patch_lines"].append(line)
            if line.startswith("+") and not line.startswith("+++"):
                cur["additions"] += 1
            elif line.startswith("-") and not line.startswith("---"):
                cur["deletions"] += 1
    for f in files:
        lines = f.pop("patch_lines")
        f["patch"] = "\n".join(lines) or None
        f["patch_missing"] = not lines
    return files


def from_local(base, head):
    head = head or "HEAD"
    diff = git("diff", "--no-color", "--find-renames", f"{base}...{head}")
    branch = git("rev-parse", "--abbrev-ref", head).strip()
    meta = {"id": f"local-{re.sub(r'[^A-Za-z0-9._-]', '_', branch)}", "repo": None, "number": None,
            "url": None, "title": git("log", "-1", "--format=%s", head).strip(),
            "body": truncate(git("log", "--format=%B", f"{base}..{head}"), 3000),
            "author": git("log", "-1", "--format=%an", head).strip(),
            "base_branch": base.split("/", 1)[-1], "head_sha": git("rev-parse", head).strip(),
            "state": "local", "draft": False}
    return meta, parse_diff(diff)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pr", nargs="?", help="PR number or URL")
    ap.add_argument("--local", metavar="BASE", help="review local commits against BASE (e.g. origin/18.0)")
    ap.add_argument("--head", help="local head ref (default HEAD)")
    args = ap.parse_args()
    if not args.pr and not args.local:
        ap.error("give a PR number/URL or --local BASE")

    cfg = load_config()
    meta, files = from_local(args.local, args.head) if args.local else from_github(cfg, args.pr)
    meta["fetched_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta["files_count"] = len(files)

    work = data_dir() / "reviews" / meta["id"]
    write_json(work / "pr.json", meta)
    write_jsonl(work / "files.jsonl", files)

    print(f"Work folder: {work}")
    print(f"PR: {meta['title']}  (base {meta['base_branch']}, state {meta['state']}"
          f"{', draft' if meta['draft'] else ''})")
    print(f"{len(files)} files:")
    for f in files[:60]:
        flag = "  [no patch: too large]" if f["patch_missing"] else ""
        print(f"  {f['status']:8} +{f['additions']}/-{f['deletions']}  {f['path']}{flag}")
    if len(files) > 60:
        print(f"  ... and {len(files) - 60} more")


if __name__ == "__main__":
    main()
