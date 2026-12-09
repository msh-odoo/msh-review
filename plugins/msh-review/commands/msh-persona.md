---
description: Build or refresh a reviewer persona from the website PRs that GitHub user reviewed after you did
argument-hint: "<github-login> [--full]"
allowed-tools: Bash(python:*), Bash(python3:*), Bash(mkdir:*), Bash(grep:*), Read, Write, Edit, Agent
---

Plugin folder: ${CLAUDE_PLUGIN_ROOT}. Scripts: `SCRIPTS="${CLAUDE_PLUGIN_ROOT}/scripts"`.
Arguments: $ARGUMENTS (a GitHub login, e.g. `sobo-odoo`; `--full` refetches and rebuilds from scratch).

Goal: a persona file `$DATA/personas/<login>.md` that `/msh-review --persona <login>` uses. It is
built only from that user's comments on website PRs (`website*`, `html_editor`, `html_builder`,
`web_editor` modules, in the PR title or files) made **after you reviewed the same PR**.

The GitHub token stays in the msh-review MCP server. Never read token files or the keychain, never
run `fetch_reviews.py` yourself, never ask for a token. If the `github_fetch_reviews` tool is
missing, tell the user to start the server (`python3 ${CLAUDE_PLUGIN_ROOT}/mcp-server/server.py`)
and stop.

## 1. Data folder and config

`DATA="${ODOO_REVIEW_DATA:-$HOME/odoo-review-data}"`. It must be the server's `github.data_dir`;
every status answer of the server names its data folder: if it differs, use the server's.

- No `$DATA/config.json`: run `ODOO_REVIEW_DATA="$DATA" python3 "$SCRIPTS/init_data.py"`.
- `first_reviewer` empty or still `your-login`: ask the user for their own GitHub login and set it.
  Without it no comment counts as "after your review".
- Check `module_prefixes` includes `website`, `html_editor`, `html_builder`, `web_editor`.

## 2. Fetch (in the server)

1. Call `github_fetch_reviews` with `login` (and `full: true` for `--full`). If it answers that a
   fetch is already running for this login, go on to polling; for another login, tell the user and stop.
2. Poll `github_fetch_reviews_status` with `wait_seconds: 55`. Show the last log line every few
   polls. Stop polling after about 10 minutes: the first fetch of a reviewer can take hours. Then
   tell the user the fetch goes on in the server, and that running `/msh-persona <login>` again
   later picks it up. Stop.
3. `failed`: show the last log lines and stop. A 401 means the server's token is wrong: the user
   replaces the token file and restarts the server.

## 3. Build the persona

Follow the persona-builder skill below for this one target, with one change: prepare batches with

```
ODOO_REVIEW_DATA="$DATA" python3 "$SCRIPTS/prepare_batches.py" --target <login> --after-first-reviewer [--full]
```

Prefix every script with `ODOO_REVIEW_DATA="$DATA"`. If it says there are no comments, the user
never reviewed a website PR before this reviewer did, in the fetched period: say so and stop. Do
not build `_second_pass` unless asked.

@${CLAUDE_PLUGIN_ROOT}/skills/persona-builder/SKILL.md

## 4. Report

Comments fetched for the login, comments kept (after your review), rules created and updated,
the persona path, and how to use it: `/msh-review --persona <login>`.
