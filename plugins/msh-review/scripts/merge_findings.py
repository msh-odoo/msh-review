#!/usr/bin/env python3
"""
Merge the area subagents' findings and write the review report.

    python merge_findings.py merge <work> [--min-confidence 70]
        reads <work>/findings/*.json, dedupes, adds "likely flagged by", writes merged.json
    python merge_findings.py report <work>
        applies <work>/findings/validation.json (if any) and writes review.md

Finding format (what each subagent writes):
{"group": "security", "findings": [{"file": "...", "line": 42, "rule_id": "SEC-002" | null,
  "severity": "blocking|suggestion|nit", "confidence": 0-100, "title": "...",
  "explanation": "...", "suggested_comment": "..."}]}
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from common import data_dir, read_json, read_jsonl, write_json, write_text

SEV_ORDER = {"blocking": 0, "suggestion": 1, "nit": 2}


def enforced_by():
    p = data_dir() / "personas"
    key_rules = {}
    for f in sorted((p / "key_rules").glob("*.jsonl")) if (p / "key_rules").exists() else []:
        key_rules.update({row["key"]: row["rule"] for row in read_jsonl(f)})
    reviewer = {r["key"]: r["reviewer"] for r in read_jsonl(data_dir() / "dataset" / "raw" / "comments.jsonl")}
    out = defaultdict(Counter)
    for k, rid in key_rules.items():
        if k in reviewer:
            out[rid][reviewer[k]] += 1
    return out


def same_issue(a, b):
    if a.get("file") != b.get("file"):
        return False
    la, lb = a.get("line"), b.get("line")
    if la is not None and lb is not None and abs(la - lb) > 3:
        return False
    if a.get("rule_id") and a.get("rule_id") == b.get("rule_id"):
        return True
    return (a.get("title") or "").strip().lower() == (b.get("title") or "").strip().lower()


def cmd_merge(work, min_conf):
    found, bad = [], []
    for f in sorted((work / "findings").glob("*.json")):
        if f.name in ("validation.json",):
            continue
        try:
            data = json.loads(f.read_text())
        except json.JSONDecodeError as e:
            bad.append(f"{f.name}: {e}")
            continue
        for x in data.get("findings", []):
            x["sources"] = [data.get("group", f.stem)]
            found.append(x)
    if bad:
        print("WARNING: unreadable findings files:\n  " + "\n  ".join(bad), file=sys.stderr)

    merged = []
    for x in sorted(found, key=lambda x: -(x.get("confidence") or 0)):
        dup = next((m for m in merged if same_issue(m, x)), None)
        if dup:
            dup["sources"] = sorted(set(dup["sources"]) | set(x["sources"]))
            if SEV_ORDER.get(x.get("severity"), 1) < SEV_ORDER.get(dup.get("severity"), 1):
                dup["severity"] = x["severity"]
        else:
            merged.append(dict(x))

    eb = enforced_by()
    kept, low = [], 0
    for x in merged:
        if (x.get("confidence") or 0) < min_conf:
            low += 1
            continue
        who = eb.get(x.get("rule_id") or "", Counter())
        x["likely_flagged_by"] = [f"{r} ({n}×)" for r, n in who.most_common(3)]
        kept.append(x)
    kept.sort(key=lambda x: (SEV_ORDER.get(x.get("severity"), 1), x.get("file") or "", x.get("line") or 0))
    for i, x in enumerate(kept, 1):
        x["id"] = f"F{i}"

    write_json(work / "merged.json", {"min_confidence": min_conf, "below_threshold": low, "findings": kept})
    counts = Counter(x.get("severity") for x in kept)
    print(f"{len(found)} raw findings -> {len(merged)} after dedupe -> {len(kept)} kept "
          f"({low} below confidence {min_conf}). blocking={counts['blocking']} "
          f"suggestion={counts['suggestion']} nit={counts['nit']}")


def cmd_report(work):
    meta = read_json(work / "pr.json")
    merged = read_json(work / "merged.json")
    if not merged:
        sys.exit("merged.json missing; run merge first")
    verdicts = {v["id"]: v for v in (read_json(work / "findings" / "validation.json", {}) or {}).get("results", [])}
    findings = [x for x in merged["findings"] if verdicts.get(x["id"], {}).get("verdict") != "rejected"]
    rejected = len(merged["findings"]) - len(findings)

    title = f"[{meta['title']}]({meta['url']})" if meta.get("url") else meta["title"]
    counts = Counter(x.get("severity") for x in findings)
    out = [f"# Review: {title}", "",
           f"Base branch: {meta['base_branch']} · Findings: {len(findings)} "
           f"(blocking {counts['blocking']}, suggestion {counts['suggestion']}, nit {counts['nit']})"
           + (f" · {rejected} dropped by validation" if rejected else "")
           + (f" · {merged['below_threshold']} low-confidence not shown" if merged["below_threshold"] else ""),
           ""]
    if not findings:
        out.append("No issues found that match the reviewers' rules.")
    by_file = defaultdict(list)
    for x in findings:
        by_file[x.get("file") or "(PR level)"].append(x)
    for path, items in by_file.items():
        out.append(f"## {path}")
        for x in items:
            loc = f"L{x['line']}" if x.get("line") else "general"
            rule = f" · {x['rule_id']}" if x.get("rule_id") else ""
            out.append(f"### {x['id']} [{x.get('severity', 'suggestion')}] {loc}{rule}: {x.get('title', '')}")
            if x.get("explanation"):
                out.append(x["explanation"])
            if x.get("suggested_comment"):
                out.append("\nSuggested comment:\n> " + x["suggested_comment"].strip().replace("\n", "\n> "))
            meta_line = []
            if x.get("likely_flagged_by"):
                meta_line.append("likely flagged by " + ", ".join(x["likely_flagged_by"]))
            if "second-pass" in x.get("sources", []):
                meta_line.append("second-pass gap")
            v = verdicts.get(x["id"])
            if v and v.get("verdict") == "confirmed":
                meta_line.append("validated")
            meta_line.append(f"confidence {x.get('confidence')}")
            out.append("\n_" + " · ".join(meta_line) + "_\n")
    write_text(work / "review.md", "\n".join(out) + "\n")
    print(f"Wrote {work / 'review.md'} with {len(findings)} findings")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("merge")
    m.add_argument("work")
    m.add_argument("--min-confidence", type=int, default=70)
    r = sub.add_parser("report")
    r.add_argument("work")
    args = ap.parse_args()
    work = Path(args.work)
    cmd_merge(work, args.min_confidence) if args.cmd == "merge" else cmd_report(work)


if __name__ == "__main__":
    main()
