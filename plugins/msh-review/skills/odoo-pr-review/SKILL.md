---
name: odoo-pr-review
description: Review an Odoo pull request (by number, URL, or local branch) the way the project's own reviewers do, with parallel area subagents guided by the team's area skills and rules learned from real review comments, plus a second-pass check and validation of blocking findings. Use this whenever the user asks to review, pre-review or check an Odoo PR or branch, asks what a specific reviewer would say about a change, or wants to catch issues before the second-pass reviewers see them.
---

# Odoo PR review

Paths: `SCRIPTS="${CLAUDE_PLUGIN_ROOT}/scripts"` (fallback: `${CLAUDE_SKILL_DIR}/../../scripts`),
`SKILLS="${CLAUDE_PLUGIN_ROOT}/skills"`, `DATA="${ODOO_REVIEW_DATA:-$HOME/odoo-review-data}"`.
Give subagents absolute paths.

The review is read-only: it writes a report locally and never posts to GitHub.

## Two sources of review knowledge
- **Area skills** (`skills/odoo-*/SKILL.md`): the team's hand-written guidance, one per area in
  `${CLAUDE_PLUGIN_ROOT}/config/areas.json`.
- **Learned rules and personas** (in `$DATA/personas/`): built from fetched comments.

Either is enough to review an area. Before any data is fetched, reviews use the skills alone;
once personas are built, learned rules, examples, "likely flagged by" and the second-pass check
are added automatically. If neither exists for any area, tell the user to add skills or build
personas, and stop.

## Inputs
- A PR number or URL (odoo/odoo by default), or a local branch and base
  ("review my branch against 18.0" → `--local origin/18.0`).
- Optional "as <login>": phrase comments like that reviewer (needs their persona).
- Optional "quick" (skip second pass and validation) or "strict" (confidence ≥ 85).
- `source_root`: if the working directory is an Odoo checkout (has `odoo-bin` or an
  `addons/website` folder), pass it to subagents. Mention it if the checkout's branch differs
  from the PR's base branch.

## Steps

1. **Fetch** — `python "$SCRIPTS/fetch_pr.py" <number|url>` or `--local <base>`. It prints the
   work folder `$DATA/reviews/<id>`. For a closed or draft PR, say so and continue unless told otherwise.

2. **Route** — `python "$SCRIPTS/route_pr.py" <work>`. It classifies risk and writes
   `routing.json` with one group per active area. Risk decides how much review to spend:

   | risk | area reviewers | second pass | validation |
   |---|---|---|---|
   | low | yes | no | blocking findings only |
   | medium | yes | yes | blocking findings |
   | high | yes, and pass `source_root` if available | yes | blocking findings + every security finding |

   "quick" overrides this to area reviewers only.

3. **Area review** — launch one **odoo-area-reviewer** per group, all in parallel, with: `group`,
   `area`, `base_branch`, PR `title` and `description` (from `pr.json`), `risk_level` and
   `risk_reasons` (from `routing.json`), `diff_file`, `skill_file`, `rules_file`, `examples_file`,
   `output_file: <work>/findings/<group>.json`, `source_root` if available, and `persona_file`
   (`$DATA/personas/<login>.md`) only when reviewing as a persona.

4. **Merge** — `python "$SCRIPTS/merge_findings.py" merge <work>` (`--min-confidence 85` for
   strict). Dedupes across groups and adds "likely flagged by" when learned rules exist.

5. **Second pass** (medium/high risk, and only if `routing.json` has `second_pass_file`) —
   launch one **second-pass-checker** with the PR title/description/base, `gaps_file`,
   `files_jsonl: <work>/files.jsonl`, `merged_findings: <work>/merged.json`,
   `rules_dir: $DATA/personas/rules`, `output_file: <work>/findings/second-pass.json`, and
   `source_root` if available. Then run the merge command again.

6. **Validate** — per the table, launch one **finding-validator** with `merged_file`, the ids to
   check, `files_jsonl`, `rules_dir`, `skills_dir: $SKILLS`,
   `output_file: <work>/findings/validation.json`, and `source_root` if available.

7. **Persona phrasing** (only "as <login>") — read `$DATA/personas/<login>.md` and rewrite each
   `suggested_comment` in `merged.json` in that reviewer's tone. Change wording only, never the
   substance, severity or which findings exist.

8. **Report** — `python "$SCRIPTS/merge_findings.py" report <work>` writes `<work>/review.md`.
   In the chat: risk level and its main reasons, counts by severity, each blocking finding as
   `file:line — title`, and the path to `review.md`. If `uncovered_files` lists real code, or
   `areas_without_skill_or_rules` names areas this PR touched, say so: nobody reviewed those
   parts, and adding that area's skill would cover them next time.

## Cost and size
Each area subagent loads only its group's diff, its skill, the learned rules for those files and
≤8 examples. Groups over ~100 KB of diff are split automatically. For very large PRs (hundreds of
files), tell the user the number of groups before launching and offer to limit the review.

## When findings look wrong
Trace the finding's `rule_id`: an `-H` id is a check in the area skill (the user edits the skill);
other ids are learned rules in `$DATA/personas/rules/<category>.md` (the user edits
`rules.jsonl` and runs `rules_registry.py render`, or rebuilds the persona).
