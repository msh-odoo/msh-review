---
name: persona-builder
description: Build or refresh Odoo reviewer personas and the shared review rules from the fetched comment dataset, using comment-distiller and persona-writer subagents. Use this whenever the user wants to create, update, rebuild or inspect reviewer personas, the rules registry, the second-pass gaps file, or asks why a persona says something, even if they just say "update the reviewers" after a fetch.
---

# Persona builder

Turns fetched review comments into three things the review uses:
- `personas/rules.jsonl` + rendered `personas/rules/<category>.md` and `INDEX.md`: shared rules
  with "enforced by" counts per reviewer
- `personas/<login>.md`: one compact persona per reviewer (focus, rules they always check, tone)
- `personas/second-pass-gaps.md`: what later reviewers caught after the first reviewer approved

Paths: `SCRIPTS="${CLAUDE_PLUGIN_ROOT}/scripts"` (fallback: `${CLAUDE_SKILL_DIR}/../../scripts`) and
`DATA="${ODOO_REVIEW_DATA:-$HOME/odoo-review-data}"`. Read `"$DATA/config.json"` for the
reviewer list.

## Why it works this way
Raw comments are far too many to load into a review. Building is the expensive step, done
occasionally; a review then loads only a few small rule files and one persona. Refreshes are
**incremental**: only comments added since the last build are distilled, then merged into the
existing rules and persona. Do a full rebuild (`--full`) every few months, or when the user asks,
because many small updates slowly over-weight recent comments.

## Procedure for one target
A target is a reviewer login, or `_second_pass` (built with `--second-pass`).

1. Prepare batches:
   `python "$SCRIPTS/prepare_batches.py" --target <login> [--full]`
   (`--second-pass` instead of `--target` for the gaps file). It prints a manifest with
   `work_dir`, `summaries_dir` and `batches`. If `comments` is 0, the target is up to date: skip it.
2. Distill: launch one **comment-distiller** subagent per batch, all in parallel, each with
   `batch_file: <work_dir>/<batch>.jsonl` and `output_file: <summaries_dir>/<batch>.json`.
   Create `summaries_dir` first. Wait for all; if one fails, re-launch it once.
3. Write: launch ONE **persona-writer** subagent with `target`, `scripts` ($SCRIPTS absolute path),
   `data` ($DATA absolute path), the list of this run's summary files, and `persona_file`
   (`$DATA/personas/<login>.md`, or `$DATA/personas/second-pass-gaps.md` for `_second_pass`).

Targets share one registry, so run step 3 for one target at a time. Step 2 of the next target can
run while the previous writer is working.

## Building everything
For "build/refresh all personas": process each reviewer in config, then `_second_pass` last (its
rules map best onto rules the reviewers' builds already created). Report at the end: per target,
comments distilled, rules created/updated, and anything that failed.

## Cost notes to share when relevant
- A batch is ~60 KB of trimmed comments (`batch_chars` in config). Distillers run on Haiku;
  the writer on Sonnet. Change `model:` in the plugin's `agents/*.md` to trade cost for quality.
- First full build of a reviewer with ~600 comments is roughly 5-8 distiller calls plus one writer.
  Incremental refreshes after a weekly fetch are usually one batch.

## Inspecting
- `python "$SCRIPTS/rules_registry.py" index` lists all rules.
- `python "$SCRIPTS/rules_registry.py" stats --target <login>` shows a reviewer's focus and top rules.
- `python "$SCRIPTS/rules_registry.py" render` re-renders rule files and examples (also runs after
  every commit).
- To explain a persona line, look up the rule's example keys in `rules.jsonl` and grep
  `"$DATA/examples/index.jsonl"` for those keys to show the real comments behind it.

The user can edit persona files by hand (e.g. correct a misread habit). Incremental refreshes
keep what the stats still support, so hand edits survive unless the data contradicts them.
