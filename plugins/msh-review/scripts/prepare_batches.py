#!/usr/bin/env python3
"""
Prepare token-lean batches of review comments for the comment-distiller subagents.

    python prepare_batches.py --target <login>        # comments since last distillation
    python prepare_batches.py --target <login> --full # all comments (full rebuild)
    python prepare_batches.py --second-pass           # comments made after the first reviewer's approval
    python prepare_batches.py --target <login> --after-first-reviewer
                                    # only <login>'s comments made after the first reviewer reviewed

Writes <data>/personas/work/<target>/<batch>.jsonl plus manifest.json and prints the manifest.
"""
import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timezone

from common import data_dir, load_config, read_json, read_jsonl, trim_hunk, truncate, write_json, write_jsonl

NOISE = re.compile(r"^(\+1|lgtm|thanks?( you)?|thx|done|ok(ay)?|nice|good catch|fixed)[\s.!:)]*$", re.I)
SECOND_PASS = "_second_pass"


def is_noise(rec, min_chars):
    text = (rec.get("comment") or "").strip()
    return len(text) < min_chars or bool(NOISE.match(text))


def compact(rec):
    out = {
        "key": rec["key"],
        "reviewer": rec["reviewer"],
        "pr": rec["pr_number"],
        "title": truncate(rec.get("pr_title"), 120),
        "branch": rec.get("base_branch"),
        "type": rec["comment_type"],
        "comment": truncate(rec["comment"], 1500),
    }
    if rec.get("review_state"):
        out["state"] = rec["review_state"]
    if rec.get("file_path"):
        out["path"] = rec["file_path"]
    if rec.get("diff_hunk"):
        out["hunk"] = trim_hunk(rec["diff_hunk"], 12)
    replies = [{"author": t["author"], "body": truncate(t["body"], 300)}
               for t in (rec.get("thread") or [])[:2]]
    if replies:
        out["replies"] = replies
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--target", help="reviewer login")
    g.add_argument("--second-pass", action="store_true")
    ap.add_argument("--full", action="store_true", help="ignore last distillation, use all comments")
    ap.add_argument("--after-first-reviewer", action="store_true",
                    help="keep only comments made after config's first_reviewer reviewed the PR")
    args = ap.parse_args()

    cfg = load_config()
    root = data_dir()
    target = SECOND_PASS if args.second_pass else args.target
    if not args.second_pass and target not in cfg["reviewers"]:
        sys.exit(f"{target} is not in config reviewers")

    if args.second_pass:
        records = [r for r in read_jsonl(root / "dataset" / "raw" / "comments.jsonl")
                   if r.get("after_first_reviewer_approval")]
    else:
        records = read_jsonl(root / "dataset" / "reviewers" / target / "comments.jsonl")
        if args.after_first_reviewer:
            if not cfg.get("first_reviewer"):
                sys.exit("--after-first-reviewer needs 'first_reviewer' in config.json")
            records = [r for r in records if r.get("after_first_reviewer_review")]
    if not records:
        sys.exit(f"No comments for {target}. Run fetch_reviews.py first.")

    state = read_json(root / "personas" / "state.json", {})
    last = None if args.full else state.get("last_distilled", {}).get(target)
    selected = [r for r in records if (last is None or r["created_at"] > last)
                and not is_noise(r, cfg["min_comment_chars"])]

    work = root / "personas" / "work" / target
    shutil.rmtree(work, ignore_errors=True)
    run_id = "r" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    manifest = {"target": target, "run_id": run_id, "full": bool(args.full or last is None),
                "since": last, "comments": len(selected),
                "max_created": max((r["created_at"] for r in records), default=None),
                "batches": []}

    batch, size = [], 0
    def flush():
        nonlocal batch, size
        if batch:
            name = f"{run_id}_{len(manifest['batches']) + 1:03d}"
            write_jsonl(work / f"{name}.jsonl", batch)
            manifest["batches"].append(name)
            batch, size = [], 0

    for rec in selected:
        c = compact(rec)
        n = len(json.dumps(c, ensure_ascii=False))
        if batch and size + n > cfg["batch_chars"]:
            flush()
        batch.append(c)
        size += n
    flush()

    write_json(work / "manifest.json", manifest)
    manifest["work_dir"] = str(work)
    manifest["summaries_dir"] = str(root / "personas" / "summaries" / target)
    print(json.dumps(manifest, indent=2))
    if not selected:
        print("Nothing new to distill.", file=sys.stderr)


if __name__ == "__main__":
    main()
