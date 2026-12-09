#!/usr/bin/env python3
"""
Shared rules registry built from distilled review comments.

    python rules_registry.py index                       # compact list of existing rules
    python rules_registry.py commit --target <login> --plan plan.json
    python rules_registry.py stats --target <login>      # focus areas + top rules for a persona
    python rules_registry.py render                      # rebuild rules/*.md, INDEX.md, examples

Files under <data>/personas/:
    rules.jsonl              one rule per line (the registry)
    key_rules/<target>.jsonl comment key -> rule id, per distillation target
    rules/INDEX.md, rules/<category>.md   rendered, loaded by the review agents
    state.json               last_distilled per target
and <data>/examples/index.jsonl (grep-able past cases).
"""
import argparse
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

from common import (CATEGORIES, data_dir, read_json, read_jsonl, trim_hunk, truncate,
                    write_json, write_jsonl, write_text)

SEVERITIES = ("blocking", "suggestion", "nit")
RULE_FIELDS = ("category", "title", "statement", "why", "severity", "applies_to", "branches", "detect")


def paths():
    p = data_dir() / "personas"
    return {
        "root": p,
        "rules": p / "rules.jsonl",
        "key_rules": p / "key_rules",
        "rendered": p / "rules",
        "state": p / "state.json",
        "summaries": p / "summaries",
        "work": p / "work",
        "raw": data_dir() / "dataset" / "raw" / "comments.jsonl",
        "examples": data_dir() / "examples" / "index.jsonl",
    }


def load_rules(p):
    return {r["id"]: r for r in read_jsonl(p["rules"])}


def load_key_rules(p):
    mapping = {}
    if p["key_rules"].exists():
        for f in sorted(p["key_rules"].glob("*.jsonl")):
            for row in read_jsonl(f):
                mapping[row["key"]] = row["rule"]
    return mapping


# ---------------------------------------------------------------- index

def cmd_index(args):
    p = paths()
    rules = load_rules(p)
    if not rules:
        print("(no rules yet)")
        return
    for r in sorted(rules.values(), key=lambda r: r["id"]):
        print(f"{r['id']} | {r['category']} | {r['title']} | {', '.join(r.get('applies_to') or [])} "
              f"| {r.get('branches') or 'all'}")


# ---------------------------------------------------------------- commit

def next_id(rules, category):
    prefix = CATEGORIES[category]
    nums = [int(m.group(1)) for i in rules if (m := re.match(rf"^{prefix}-(\d+)$", i))]
    return f"{prefix}-{max(nums, default=0) + 1:03d}"


def cmd_commit(args):
    p = paths()
    work = p["work"] / args.target
    manifest = read_json(work / "manifest.json")
    if not manifest:
        sys.exit(f"No pending batches for {args.target}; run prepare_batches.py first")
    plan = json.loads(open(args.plan).read())

    # load summaries of this run: pattern ref -> keys
    pattern_keys, errors = {}, []
    for name in manifest["batches"]:
        summ = read_json(p["summaries"] / args.target / f"{name}.json")
        if summ is None:
            errors.append(f"missing summary for batch {name}")
            continue
        for pat in summ.get("patterns", []):
            pattern_keys[f"{name}#{pat['id']}"] = pat.get("keys", [])

    rules = load_rules(p)
    for i, r in enumerate(plan.get("rules", [])):
        if r.get("id") and r["id"] not in rules:
            errors.append(f"rule {i}: unknown id {r['id']}")
        if not r.get("id") and not r.get("temp_id"):
            errors.append(f"rule {i}: needs 'id' (existing) or 'temp_id' (new)")
        if not r.get("id") and r.get("category") not in CATEGORIES:
            errors.append(f"rule {i}: category must be one of {sorted(CATEGORIES)}")
        if r.get("severity") and r["severity"] not in SEVERITIES:
            errors.append(f"rule {i}: severity must be one of {SEVERITIES}")
        for ref in r.get("patterns", []):
            if ref not in pattern_keys:
                errors.append(f"rule {i}: unknown pattern ref {ref}")
    if errors:
        sys.exit("Plan rejected:\n  " + "\n  ".join(errors))

    mapping, key_rows, now = {}, [], datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for r in plan["rules"]:
        rid = r.get("id")
        if not rid:
            rid = next_id(rules, r["category"])
            mapping[r["temp_id"]] = rid
            rules[rid] = {"id": rid, "created": now, "example_keys": []}
        rule = rules[rid]
        for f in RULE_FIELDS:
            if r.get(f):
                rule[f] = r[f]
        keys_here = [k for ref in r.get("patterns", []) for k in pattern_keys[ref]]
        examples = [k for k in r.get("example_keys", []) if k in keys_here or k in rule["example_keys"]]
        rule["example_keys"] = list(dict.fromkeys(examples + rule["example_keys"]))[:4]
        rule["updated"] = now
        key_rows += [{"key": k, "rule": rid} for k in keys_here]

    kr_path = p["key_rules"] / f"{args.target}.jsonl"
    existing = [] if manifest["full"] else read_jsonl(kr_path)
    merged = {row["key"]: row for row in existing}
    merged.update({row["key"]: row for row in key_rows})
    write_jsonl(kr_path, list(merged.values()))
    write_jsonl(p["rules"], sorted(rules.values(), key=lambda r: r["id"]))

    state = read_json(p["state"], {})
    state.setdefault("last_distilled", {})[args.target] = manifest["max_created"]
    write_json(p["state"], state)
    shutil.rmtree(work, ignore_errors=True)

    render(p)
    print(json.dumps({"new_rule_ids": mapping, "mapped_comments": len(key_rows),
                      "unmapped_patterns": [ref for ref in pattern_keys
                                            if not any(ref in r.get("patterns", []) for r in plan["rules"])]},
                     indent=2))


# ---------------------------------------------------------------- stats

def reviewer_stats(p, login, rules, key_rules, raw_by_key):
    counts = Counter(rid for k, rid in key_rules.items()
                     if k in raw_by_key and raw_by_key[k]["reviewer"] == login and rid in rules)
    cats = Counter()
    for rid, n in counts.items():
        cats[rules[rid]["category"]] += n
    total = sum(cats.values())
    return {
        "reviewer": login,
        "mapped_comments": total,
        "categories": {c: round(n / total, 3) for c, n in cats.most_common()} if total else {},
        "top_rules": [{"id": rid, "title": rules[rid]["title"], "count": n}
                      for rid, n in counts.most_common(20)],
    }


def cmd_stats(args):
    p = paths()
    rules, key_rules = load_rules(p), load_key_rules(p)
    raw_by_key = {r["key"]: r for r in read_jsonl(p["raw"])}
    if args.target == "_second_pass":
        sp = {k for k in read_jsonl_keys(p["key_rules"] / "_second_pass.jsonl")}
        counts = Counter(key_rules[k] for k in sp if key_rules.get(k) in rules)
        print(json.dumps({"top_rules": [{"id": r, "title": rules[r]["title"], "count": n}
                                        for r, n in counts.most_common(30)]}, indent=2))
        return
    print(json.dumps(reviewer_stats(p, args.target, rules, key_rules, raw_by_key), indent=2))


def read_jsonl_keys(path):
    return [row["key"] for row in read_jsonl(path)]


# ---------------------------------------------------------------- render

def rule_card(r, enforced, raw_by_key):
    total = sum(enforced.values())
    lines = [f"## {r['id']}: {r['title']}",
             f"- Applies to: {', '.join(r.get('applies_to') or ['any'])} · branches: {r.get('branches') or 'all'}",
             f"- Severity: {r.get('severity', 'suggestion')}",
             f"- Rule: {r.get('statement', '')}"]
    if r.get("why"):
        lines.append(f"- Why: {r['why']}")
    if r.get("detect"):
        lines.append(f"- Detect: {r['detect']}")
    lines.append("- Enforced by: " + ", ".join(f"{who} ({n}×)" for who, n in enforced.most_common())
                 + f" · total {total}")
    for k in r.get("example_keys", [])[:2]:
        rec = raw_by_key.get(k)
        if not rec:
            continue
        lines.append(f"\nExample — PR #{rec['pr_number']} ({rec['base_branch']}), "
                     f"{rec.get('file_path') or rec['comment_type']}:")
        if rec.get("diff_hunk"):
            lines.append("```diff\n" + trim_hunk(rec["diff_hunk"], 10) + "\n```")
        lines.append("> " + truncate(rec["comment"], 500).replace("\n", "\n> "))
    return "\n".join(lines) + "\n"


def render(p):
    rules, key_rules = load_rules(p), load_key_rules(p)
    raw = read_jsonl(p["raw"])
    raw_by_key = {r["key"]: r for r in raw}

    enforced = defaultdict(Counter)
    for k, rid in key_rules.items():
        if k in raw_by_key:
            enforced[rid][raw_by_key[k]["reviewer"]] += 1

    by_cat = defaultdict(list)
    for r in rules.values():
        if sum(enforced[r["id"]].values()) > 0:
            by_cat[r["category"]].append(r)

    out = p["rendered"]
    shutil.rmtree(out, ignore_errors=True)
    index = ["# Review rules index",
             "Load only the category files whose paths match the files changed in the PR.\n"]
    for cat in sorted(by_cat, key=lambda c: -sum(sum(enforced[r["id"]].values()) for r in by_cat[c])):
        rs = sorted(by_cat[cat], key=lambda r: -sum(enforced[r["id"]].values()))
        body = [f"# {cat}\n"] + [rule_card(r, enforced[r["id"]], raw_by_key) for r in rs]
        write_text(out / f"{cat}.md", "\n".join(body))
        globs = list(dict.fromkeys(g for r in rs for g in (r.get("applies_to") or [])))[:8]
        index.append(f"## {cat} → rules/{cat}.md ({len(rs)} rules)")
        index.append(f"Paths: {', '.join(globs) or 'any'}")
        index += [f"- {r['id']} [{r.get('severity', 'suggestion')}] {r['title']}" for r in rs]
        index.append("")
    write_text(out / "INDEX.md", "\n".join(index))

    examples = []
    for rec in raw:
        text = (rec.get("comment") or "").strip()
        if len(text) < 15:
            continue
        examples.append({"key": rec["key"], "rule": key_rules.get(rec["key"]), "reviewer": rec["reviewer"],
                         "branch": rec["base_branch"], "path": rec.get("file_path"),
                         "pr": rec["pr_number"], "url": rec.get("url"),
                         "comment": truncate(text, 400), "hunk": trim_hunk(rec.get("diff_hunk"), 8)})
    write_jsonl(p["examples"], examples)

    logins = sorted({r["reviewer"] for r in raw})
    for login in logins:
        write_json(p["root"] / f"{login}.stats.json",
                   reviewer_stats(p, login, rules, key_rules, raw_by_key))
    print(f"Rendered {sum(len(v) for v in by_cat.values())} rules in {len(by_cat)} categories, "
          f"{len(examples)} examples", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    c = sub.add_parser("commit")
    c.add_argument("--target", required=True)
    c.add_argument("--plan", required=True)
    s = sub.add_parser("stats")
    s.add_argument("--target", required=True)
    sub.add_parser("render")
    args = ap.parse_args()
    if args.cmd == "index":
        cmd_index(args)
    elif args.cmd == "commit":
        cmd_commit(args)
    elif args.cmd == "stats":
        cmd_stats(args)
    else:
        render(paths())


if __name__ == "__main__":
    main()
