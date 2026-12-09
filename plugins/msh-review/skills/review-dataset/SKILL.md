---
name: review-dataset
description: Set up, fetch and refresh the dataset of Odoo reviewers' PR comments (odoo/odoo, website modules) that the reviewer personas are built from. Use this whenever the user wants to fetch or update review comments, add or remove a reviewer, change the date range or branches, fix a GitHub token or rate-limit problem, or asks where the dataset lives or what is in it.
---

# Review comments dataset

All scripts are standard-library Python in the plugin's `scripts/` folder:
`${CLAUDE_PLUGIN_ROOT}/scripts` (same as `${CLAUDE_SKILL_DIR}/../../scripts`).
Set it once per session:

```bash
SCRIPTS="${CLAUDE_PLUGIN_ROOT}/scripts"   # fallback: "${CLAUDE_SKILL_DIR}/../../scripts"
```

Data lives outside the plugin (plugin updates replace the plugin folder), in
`$ODOO_REVIEW_DATA`, default `~/odoo-review-data`:

```
config.json                     reviewers, first_reviewer, since, module_prefixes, ...
dataset/raw/comments.jsonl      every fetched comment (one JSON per line)
dataset/reviewers/<login>/      comments.jsonl + profile.json per reviewer
dataset/state.json              last_sync, covered reviewers, PRs skipped as non-website
```

## First-time setup
1. `python "$SCRIPTS/init_data.py"` creates the folder and `config.json` from the template.
2. Ask the user for the reviewer logins and their own login (`first_reviewer`), then edit
   `config.json`. Defaults: `since` 2024-04-01, `module_prefixes` ["website"] (matches website,
   website_sale, website_blog, ...).
3. Token: the user stores a fine-grained, public-repositories, read-only token once with
   `secret-tool store --label="GitHub MCP read-only" service github-mcp` (Linux; needs
   `libsecret-tools`) or `security add-generic-password -s github-mcp -a "$USER" -w` (macOS).
   Never ask the user to paste the token into the chat and never print it: the scripts read it
   from the keychain or `$GITHUB_TOKEN` themselves.

## Fetching
- Quick test: `python "$SCRIPTS/fetch_reviews.py" --max-prs 5`
- Normal run: `python "$SCRIPTS/fetch_reviews.py"` (first run fetches everything since `since`;
  later runs only PRs updated since the last sync)
- Full refetch: `--full`. Rebuild per-reviewer files only: `--only-build`.

A first run over ~2.5 years can take hours (about 5 API calls per website PR, 5,000 calls/hour),
so suggest running it in a separate terminal rather than inside the session. Progress is saved
every 25 PRs.

## Changing what is fetched
- **Add a reviewer**: add the login to `reviewers`; the next run backfills them from `since`
  automatically, and only them.
- **Remove a reviewer**: remove the login; their records stay in raw/ but stop being updated.
- **Change `since`**: the next run does a full refetch from the new date.
- `min_branch` (e.g. "saas-18.3") narrows by target branch. Recommend against it unless asked:
  Odoo fixes target the oldest supported stable branch and are forward-ported, so a high minimum
  branch drops most [FIX] reviews.

## Errors
- HTTP 401: token missing, expired or revoked → store a new token (same command; it replaces the old one).
- "Cannot autolaunch D-Bus": no desktop keyring (SSH, container, WSL) → the user can instead run
  `read -rs GITHUB_TOKEN && export GITHUB_TOKEN` in their own terminal before the script.
- Rate limits are handled by waiting; long pauses are normal.

After a fetch, the next step is usually the persona-builder skill.
