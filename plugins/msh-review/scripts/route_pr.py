#!/usr/bin/env python3
"""
Classify a fetched PR's risk and split it into review groups, one per review area
(config/areas.json). Each group gets only its files' patches, the area's skill (your guidance)
and the learned rules that apply to those paths and the PR's branch, plus a few past examples.

    python route_pr.py <work-folder>

Works before any data exists (skills only) and picks up learned rules once personas are built.
Writes <work>/groups/<area>.{patch,rules.md,examples.jsonl} and <work>/routing.json.
"""
import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

from common import branch_matches, data_dir, read_json, read_jsonl, write_json, write_jsonl, write_text

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
MAX_GROUP_CHARS = 100_000
MAX_EXAMPLES = 8

HIGH_PATTERNS = [
    (r"auth\s*=\s*['\"](public|none)['\"]", "route with auth='public' or 'none'"),
    (r"\.sudo\(", "sudo() added"),
    (r"\bcr\.execute\(|\bSQL\(", "raw SQL"),
    (r"t-raw\b|Markup\(|\|\s*safe\b|innerHTML|markup\(", "unescaped HTML output"),
    (r"csrf\s*=\s*False", "CSRF disabled on a route"),
    (r"\bgroups\s*=|ir\.model\.access|ir\.rule|check_access", "access rights change"),
    (r"\b(safe_)?eval\(", "eval / safe_eval"),
]
FIELD_DEF = re.compile(r"^\s*\w+\s*=\s*fields\.\w+\(")


# ---------------------------------------------------------------- risk

def is_stable(base):
    return base != "master" and not (base or "").startswith("master")


def added_lines(patch):
    return [l[1:] for l in (patch or "").splitlines() if l.startswith("+") and not l.startswith("+++")]


def classify_risk(files, base):
    rank = {"low": 0, "medium": 1, "high": 2}
    level, reasons = "low", []

    def bump(lv, reason):
        nonlocal level
        if rank[lv] > rank[level]:
            level = lv
        if reason not in reasons:
            reasons.append(reason)

    total = 0
    for f in files:
        path, added = f["path"], added_lines(f.get("patch"))
        total += f.get("additions", 0) + f.get("deletions", 0)
        for line in added:
            for pat, reason in HIGH_PATTERNS:
                if re.search(pat, line):
                    bump("high", f"{reason} ({path})")
        if "/security/" in path:
            bump("high", f"security file changed ({path})")
        if "/migrations/" in path:
            bump("high", f"migration script ({path})")
        if is_stable(base) and path.endswith(".py") and "/models/" in path \
                and any(FIELD_DEF.match(l) for l in added):
            bump("high", f"field definition changed on stable branch {base} ({path})")
        if f.get("patch_missing"):
            bump("medium", f"patch not available, file too large ({path})")
        if path.endswith(".py") and ("/controllers/" in path or "/models/" in path):
            bump("medium", "Python model or controller code")
        elif path.endswith((".js", ".ts")):
            bump("medium", "JavaScript code")
        elif f["status"] == "removed" and path.endswith((".py", ".js", ".xml")):
            bump("medium", f"file removed ({path})")
    if total > 300:
        bump("medium", f"large diff ({total} changed lines)")
    return {"level": level, "reasons": reasons[:12], "changed_lines": total}


# ---------------------------------------------------------------- areas & rules

def load_areas():
    return read_json(PLUGIN_ROOT / "config" / "areas.json")["areas"]


def path_in(path, globs):
    return any(fnmatch.fnmatch(path, g) for g in globs)


def rule_applies(rule, paths, base):
    if not branch_matches(rule.get("branches"), base):
        return False
    globs = rule.get("applies_to") or []
    return not globs or any(path_in(p, globs) for p in paths)


def rule_cards(text, ids):
    """Split a rendered category file into rule cards and keep those whose id is in ids."""
    cards = re.split(r"(?m)^(?=## )", text)[1:]
    return [c for c in cards if (m := re.match(r"## ([A-Z0-9]+-\d+):", c)) and m.group(1) in ids]


def pick_examples(examples, files, rule_ids):
    dirs = {str(Path(f).parent) for f in files}
    scored = []
    for ex in examples:
        score = 2 if ex.get("rule") in rule_ids else 0
        if ex.get("path") and str(Path(ex["path"]).parent) in dirs:
            score += 3
        elif ex.get("path") and any(ex["path"].split("/")[:2] == f.split("/")[:2] for f in files):
            score += 1
        if score:
            scored.append((score, ex["key"], ex))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [ex for _, _, ex in scored[:MAX_EXAMPLES]]


def split_parts(files):
    parts, cur, size = [], [], 0
    for f in files:
        n = len(f.get("patch") or "")
        if cur and size + n > MAX_GROUP_CHARS:
            parts.append(cur)
            cur, size = [], 0
        cur.append(f)
        size += n
    parts.append(cur)
    return parts


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    args = ap.parse_args()

    work = Path(args.work)
    meta = read_json(work / "pr.json")
    if not meta:
        sys.exit(f"{work}/pr.json missing; run fetch_pr.py first")
    base = meta["base_branch"]
    files = [f for f in read_jsonl(work / "files.jsonl") if f["status"] != "removed"]
    all_files = read_jsonl(work / "files.jsonl")

    personas = data_dir() / "personas"
    rendered = personas / "rules"
    rules = read_jsonl(personas / "rules.jsonl")
    examples = read_jsonl(data_dir() / "examples" / "index.jsonl")
    risk = classify_risk(all_files, base)

    plans, covered, inactive = [], set(), []
    for a in load_areas():
        if a.get("when") == "stable_branch" and not is_stable(base):
            continue
        skill = PLUGIN_ROOT / "skills" / a["skill"] / "SKILL.md"
        afiles = [f for f in files if path_in(f["path"], a.get("paths") or [])]
        if not afiles and not a.get("always"):
            continue
        plans.append({"area": a, "skill": skill if skill.exists() else None, "files": afiles})

    # decide which areas are active, so uncovered files can go to the general area
    def area_rules(a, paths):
        return [r for r in rules if r["category"] in a.get("categories", []) and rule_applies(r, paths, base)]

    active = []
    for p in plans:
        paths = [f["path"] for f in p["files"]]
        p["rules"] = area_rules(p["area"], paths) if paths or p["area"].get("always") else []
        if p["skill"] or p["rules"]:
            active.append(p)
            if not p["area"].get("always"):
                covered |= set(paths)
        else:
            inactive.append(p["area"]["area"])

    uncovered = [f for f in files if f["path"] not in covered]
    general = next((p for p in active if p["area"].get("always")), None)
    if general:
        general["files"] = uncovered
        general["rules"] = area_rules(general["area"], [f["path"] for f in uncovered])

    gdir = work / "groups"
    if gdir.exists():
        for old in gdir.glob("*"):
            old.unlink()
    groups = []
    for p in active:
        a, rule_ids = p["area"], {r["id"] for r in p["rules"]}
        cards = []
        for cat in a.get("categories", []):
            if (rendered / f"{cat}.md").exists():
                cards += rule_cards((rendered / f"{cat}.md").read_text(), rule_ids)
        rules_file = None
        if cards:
            rules_file = gdir / f"{a['area']}.rules.md"
            write_text(rules_file, f"# Learned rules: {a['area']} (base {base})\n\n" + "".join(cards))
        parts = split_parts(p["files"])
        for i, part in enumerate(parts, 1):
            name = a["area"] if len(parts) == 1 else f"{a['area']}-part{i}"
            patch = "\n".join(f"### {f['path']} ({f['status']})\n" +
                              (f["patch"] or "[patch not available: file too large or binary]")
                              for f in part)
            ex = pick_examples(examples, [f["path"] for f in part], rule_ids)
            write_text(gdir / f"{name}.patch",
                       patch or "(no file changes in this group: review the PR title and description)")
            write_jsonl(gdir / f"{name}.examples.jsonl", ex)
            groups.append({"group": name, "area": a["area"],
                           "skill_file": str(p["skill"]) if p["skill"] else None,
                           "rules_file": str(rules_file) if rules_file else None,
                           "rule_ids": sorted(rule_ids), "files": [f["path"] for f in part],
                           "diff_file": str(gdir / f"{name}.patch"),
                           "examples_file": str(gdir / f"{name}.examples.jsonl"),
                           "diff_chars": len(patch)})

    routing = {
        "work": str(work), "pr_title": meta["title"], "base_branch": base, "risk": risk,
        "groups": groups,
        "uncovered_files": [] if general else [f["path"] for f in uncovered],
        "areas_without_skill_or_rules": inactive,
        "personas_available": sorted(x.stem for x in personas.glob("*.md") if x.stem != "second-pass-gaps"),
        "second_pass_file": str(personas / "second-pass-gaps.md")
        if (personas / "second-pass-gaps.md").exists() else None,
        "learned_rules_available": bool(rules),
    }
    write_json(work / "routing.json", routing)
    (work / "findings").mkdir(exist_ok=True)

    print(f"Risk: {risk['level']}" + (f" — {'; '.join(risk['reasons'][:5])}" if risk["reasons"] else ""))
    for g in groups:
        src = " + ".join(x for x in ("skill" if g["skill_file"] else "",
                                     f"{len(g['rule_ids'])} learned rules" if g["rule_ids"] else "") if x)
        print(f"  {g['group']}: {len(g['files'])} files, {src}, {g['diff_chars']} chars")
    if routing["uncovered_files"]:
        print(f"  not covered by any area: {', '.join(routing['uncovered_files'])}")
    if inactive:
        print(f"  areas skipped (no skill or learned rules yet): {', '.join(inactive)}")
    if not groups:
        print("No active areas. Add skills under skills/ or build personas first.", file=sys.stderr)


if __name__ == "__main__":
    main()
