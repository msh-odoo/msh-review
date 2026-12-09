# odoo-review

Reviews Odoo pull requests the way your own reviewers do. It learns from their real review
comments on odoo/odoo website modules, distills them into shared rules and one persona per
reviewer, and reviews a PR with parallel subagents.

Everything is read-only on GitHub: the review is written to a local report, never posted.

## Install

From the marketplace folder (the one containing `.claude-plugin/marketplace.json`):

```
/plugin marketplace add /path/to/odoo-review-marketplace
/plugin install odoo-review@odoo-review-tools
```

For trying changes to the plugin itself: `claude --plugin-dir /path/to/plugins/odoo-review`.

Requirements: Python 3.9+ (standard library only), git, and a GitHub token.

## Adding your skills

Review knowledge comes from two places, and either is enough to start:

1. **Your area skills** in `skills/odoo-*/SKILL.md`, hand-written, never overwritten.
2. **Learned rules and personas**, built later from fetched comments, kept in the data folder.

`config/areas.json` defines the review areas. For each one it gives the skill folder name, the
file paths the area covers, and which learned-rule categories belong to it:

| area | skill folder | covers |
|---|---|---|
| general | `odoo-general` | every PR: title, description, commit message, and files no other area covers |
| python | `odoo-python` | all `*.py` (imports, exceptions, logging, Python style) |
| orm | `odoo-orm` | models, wizards, reports, manifests, data XML |
| security | `odoo-security` | controllers, security files, models, views |
| website | `odoo-website` | everything under `addons/website*` (routes, QWeb templates) |
| frontend | `odoo-frontend` | `static/src` JS/TS, SCSS, Owl templates |
| xml | `odoo-xml` | views, data and report XML |
| tests | `odoo-tests` | `tests/` (Python tests, tours) |
| stable-policy | `odoo-stable-policy` | runs only when the PR targets a stable branch |
| i18n | `odoo-i18n` | `.po`/`.pot` and translatable strings in code |

To add one: copy `templates/area-skill/` to `skills/<skill folder>/`, set `name:` to the folder
name, and replace the sections with your guidance. Give each check an id like `ORM-H01` so
findings can cite it. An area with neither a skill nor learned rules is skipped, and the review
report tells you which touched areas were skipped. Edit `config/areas.json` to rename, merge or
add areas; keep each skill under ~200 lines, since it is loaded into every review of that area.

While you write skills, run Claude Code with the plugin loaded straight from your folder, so edits
apply after a restart without reinstalling:

```
claude --plugin-dir /path/to/odoo-review-marketplace/plugins/odoo-review
```

## Risk levels

Before reviewing, `route_pr.py` classifies the PR without using the model:

- **high**: `auth='public'`/`'none'` routes, `sudo()`, raw SQL, unescaped HTML output (`t-raw`, `Markup`),
  CSRF disabled, access-rights changes, `eval`, migrations, or field definitions on a stable branch
- **medium**: Python model or controller code, JavaScript, removed files, diffs over 300 lines
- **low**: everything else (docs, styles, translations)

Low-risk PRs skip the second-pass check; high-risk PRs also validate every security finding and
let subagents read surrounding source code when you run the review inside an Odoo checkout.

## /msh-review and /msh-re-review

| Command | What it does |
|---|---|
| `/msh-review [PR] [--base 18.0] [--task <id>]` | reads the Odoo task, reviews the current branch (or the PR) with the `odoo-review` skill and the MSH review style, gives a verdict |
| `/msh-re-review [PR]` | also reads the PR's existing GitHub review threads and checks each one was fixed, or answered with a justification that holds |
| `/msh-persona <login> [--full]` | builds or refreshes the persona of a GitHub reviewer from the website PRs they reviewed after you |

`--single` runs the whole review in one `msh-single-reviewer` agent (Opus 5.5, medium effort; small
fixes), which replies with the verdict only. `--multi` makes the main
conversation an orchestrator only: `msh-context-gatherer` (Sonnet, medium) reads the task and the
PR and writes the brief; `msh-guidelines-reviewer` (Sonnet, low), `msh-logic-reviewer` (Opus 5.5,
high), `msh-test-reviewer` (Sonnet, medium), `msh-persona-reviewer` and, on re-review,
`msh-comment-verifier` (Opus 5.5, medium) review in parallel; `msh-review-judge` (Opus 5.5,
medium) verifies the findings and writes the verdict. Each agent keeps its detail in files and
replies in a few lines, so raw patches, task chatter and threads never enter the main context. Without
either flag the command recommends one from the size of the change and asks. Change a pass's
default model or effort in the `model:` / `effort:` lines of its file in `agents/`, or for one
run with `--model <pass>=<model>` and `--effort <pass>=<level>` (passes: `gatherer`,
`guidelines`, `logic`, `tests`, `persona`, `verifier`, `judge`, `single`, `all`; models: `opus`,
`sonnet`, `haiku`, `fable`), e.g. `/msh-review 123456 --multi --model tests=opus --effort tests=high`.

Add `--persona <login>` to `/msh-review` or `/msh-re-review` to add a third review pass done the
way that reviewer reviews (their usual checks, what they rarely raise, their tone).

Both write `reviews/<PR>/msh-review.md` in the data folder and never post to GitHub. Run them
from your Odoo checkout with the branch to review checked out. The workflow is in
`skills/msh-review/review-workflow.md`; the review checklist in `skills/msh-review/review-style.md`
(the structured form of the notes in `skills/msh-review/SKILL.md`).

### Personas

`/msh-persona sobo-odoo` asks the MCP server to fetch every comment `sobo-odoo` left on `odoo/odoo`
PRs since `since` (config) whose title or files touch `website*`, `html_editor`, `html_builder` or
`web_editor` (`module_prefixes`). The fetch runs inside the server, so the token never reaches
Claude Code. Only comments made after you (`first_reviewer`) reviewed the same PR are distilled
into the persona `personas/sobo-odoo.md` and the shared rules in `personas/rules/`, both in the
data folder. The first fetch of a reviewer can take hours; run the command again later to pick it
up. Later runs are incremental. Data fetched before this version lacks the "after your review"
mark: refetch it with `/msh-persona <login> --full`.

The task id comes from `--task`, else from `task-<id>` or an Odoo task URL in the PR description
or commit messages. The `odoo-review`, `odoo-git` and `odoo-security` skills must be installed
(they ship in Odoo's `skills/` folder).

### MCP server (keeps the tokens away from Claude)

`mcp-server/server.py` holds the Odoo API key and the GitHub token and exposes read-only tools:
`odoo_get_task`, `github_get_pr`, `github_get_pr_reviews`, `github_find_pr`, and
`github_fetch_reviews` / `github_fetch_reviews_status`, which fill the persona dataset in
`github.data_dir` (default `~/odoo-review-data`; keep it equal to `$ODOO_REVIEW_DATA` if you set that). You run it
yourself, outside Claude Code. Claude Code only talks to its URL (declared in `.mcp.json`), so the
agent gets task and PR data, never the tokens. Python 3.9+, standard library only.

1. Config, in your own terminal:

   ```bash
   mkdir -p ~/.config/msh-review && chmod 700 ~/.config/msh-review
   cp mcp-server/config.example.json ~/.config/msh-review/mcp.json
   # edit url, db, login; keep or change the token file paths
   ```

2. Tokens, in your own terminal (never in Claude Code, never in the repo):

   ```bash
   read -rs T && printf '%s' "$T" > ~/.config/msh-review/github_token && unset T
   read -rs T && printf '%s' "$T" > ~/.config/msh-review/odoo_api_key && unset T
   chmod 600 ~/.config/msh-review/github_token ~/.config/msh-review/odoo_api_key
   ```

   GitHub: a fine-grained token with read-only access to public repositories (add
   `odoo/enterprise` only if you need it). Odoo: My Profile → Account Security → New API Key.

3. Check and start:

   ```bash
   python3 mcp-server/server.py --check   # logs in to both, prints no secret
   python3 mcp-server/server.py           # keep it running (tmux, or a systemd user service)
   ```

   It listens on `http://127.0.0.1:8765/mcp`. For another port, set `port` in the config and
   `export MSH_REVIEW_MCP_URL=http://127.0.0.1:<port>/mcp` before starting Claude Code.
   `--config <path>` or `$MSH_REVIEW_MCP_CONFIG` use another config file.

4. Stop Claude Code reading the token folder. Add to `~/.claude/settings.json`:

   ```json
   { "permissions": { "deny": ["Read(~/.config/msh-review/**)", "Edit(~/.config/msh-review/**)"] } }
   ```

   With Claude Code's sandbox on, the Read deny rule also blocks sandboxed shell commands. Without
   the sandbox, a shell command could still read the files: keep the sandbox on.

The server runs the persona fetch with the code it loaded at start. Claude Code can edit this
repository, so look at changes to `mcp-server/` and `scripts/` before you restart the server, or
run the server from a separate checkout: code you restart it with runs with your tokens.

The server answers only on the `/mcp` path, refuses browser requests from non-local origins, only
reads the repositories listed in `github.repos`, and offers no generic Odoo or GitHub call.

Note: `/odoo-review:fetch-reviews`, `review-pr` and `setup` still use the token from
`$GITHUB_TOKEN` or the keychain (section "Token"), inside Claude Code's process.

## Token (once)

Create a fine-grained token: public repositories, read-only, no permissions, short expiry.
Store it in your own terminal, never in chat or a file:

```bash
sudo apt install libsecret-tools                                       # Ubuntu, once
secret-tool store --label="GitHub MCP read-only" service github-mcp    # paste when prompted
```

macOS: `security add-generic-password -s github-mcp -a "$USER" -w`.
To retire it: `secret-tool clear service github-mcp` and delete the token on GitHub.

## Workflow

| Command | What it does | How often |
|---|---|---|
| `/odoo-review:setup` | creates `~/odoo-review-data/config.json`, checks the token | once |
| `/odoo-review:fetch-reviews` | fetches new comments (first run: since 2024-04-01) | weekly |
| `/odoo-review:build-personas` | distills new comments into rules + personas | after a fetch |
| `/odoo-review:review-pr 303653` | reviews a PR (works with skills alone, before any data) | per PR |
| `/odoo-review:review-pr --local origin/18.0` | reviews your current branch | per branch |

Add `as <login>` to a review to phrase comments like that reviewer; `quick` skips validation;
`strict` keeps only high-confidence findings. The skills also trigger from plain requests
("review PR 303653 as alice", "add bob to the reviewers and refresh").

The first fetch can take hours. You can run it in a separate terminal instead:
`python /path/to/odoo-review-marketplace/plugins/odoo-review/scripts/fetch_reviews.py`.

## How it works

```
fetch_reviews.py ──▶ dataset/  (all comments, per reviewer)
                          │
prepare_batches.py ──▶ batches ──▶ comment-distiller × N (Haiku, parallel)
                                          │ pattern summaries
                                          ▼
                     persona-writer (Sonnet) ──▶ rules_registry.py commit
                                          │
                   personas/rules/*.md · personas/<login>.md · second-pass-gaps.md
                                          │
fetch_pr.py ──▶ route_pr.py (risk + areas) ──▶ odoo-area-reviewer × areas (Sonnet, parallel)
                          your skills/odoo-*/SKILL.md + learned rules
                                          │
              merge ──▶ second-pass-checker ──▶ merge ──▶ finding-validator (Opus) ──▶ review.md
```

- **Rules, not raw comments, reach the review.** Each area subagent loads only its files'
  patches, the rules that apply to those paths and branch, and up to 8 similar past comments.
- **Incremental everywhere.** Fetches only get PRs updated since the last run; persona builds
  only distill comments added since the last build. New reviewers are backfilled automatically.
  Rebuild fully (`/odoo-review:build-personas --full`) every few months.
- **Second-pass gaps.** Comments the later reviewers left after the first reviewer's approval
  become their own checklist, checked on every review.
- Model choices are in `agents/*.md` (`model:`); change them to trade cost for quality.

## Data folder (`$ODOO_REVIEW_DATA`, default `~/odoo-review-data`)

```
config.json
dataset/raw/comments.jsonl            dataset/reviewers/<login>/{comments.jsonl,profile.json}
personas/rules.jsonl                  shared rule registry (editable)
personas/rules/INDEX.md, <cat>.md     rendered rules used by reviews
personas/<login>.md                   personas (editable)
personas/second-pass-gaps.md
personas/key_rules/, summaries/       which comment backs which rule
examples/index.jsonl                  grep-able past comments
reviews/<pr>/review.md                review reports
```

Keep this folder between runs (consider putting it in a private git repo). Deleting
`dataset/state.json` forces a full refetch; deleting `personas/state.json` forces full rebuilds.
