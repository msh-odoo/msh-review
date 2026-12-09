# MSH review workflow

How `/msh-review` and `/msh-re-review` review an Odoo branch or pull request and give a verdict.
The review is read-only: it writes a local report and never posts to GitHub.
`<plugin>` is the plugin folder the command gives (`${CLAUDE_PLUGIN_ROOT}`); `<data>` is
`${ODOO_REVIEW_DATA:-~/odoo-review-data}`. Give subagents absolute paths.

## Sources

| What | Where it comes from |
|---|---|
| Task specification | MCP tool `odoo_get_task` (msh-review server) |
| PR, commits, patches | MCP tool `github_get_pr`, or local `git` when the branch is checked out |
| Existing review comments | MCP tool `github_get_pr_reviews` (re-review only) |
| PR number of a local branch | MCP tool `github_find_pr` |
| Odoo house rules | skill `odoo-review` (dispatches to `odoo-guidelines`, `odoo-web-guidelines`, `odoo-security`) |
| Commit message rules | skill `odoo-git` |
| MSH review style | `review-style.md` in this folder |

## Secrets

The Odoo API key and the GitHub token live only in the msh-review MCP server, which the user
runs outside Claude Code. Never read `~/.config/msh-review/`, any token file, the keychain, or
environment variables holding tokens, and never ask the user for a token. If an MCP tool is
missing or fails to connect, tell the user to start the server:

```
python3 <plugin>/mcp-server/server.py
```

Then go on with what is available (local git, PR description) and say in the report which
sources were missing.

## Inputs

`$ARGUMENTS` may hold, in any order:

- a PR number or URL;
- `--base <branch>` (e.g. `18.0`, `master`);
- `--task <id or URL>`, which overrides the task ids found in commits;
- `--persona <login>` (also written `/persona <login>` or `as <login>`): also review the way that
  reviewer does, from `<data>/personas/<login>.md`. If the file
  does not exist, say so, suggest `/msh-persona <login>`, and review without it.

- `--single` or `--multi`: how many agents review (see step 5).
- `--model <pass>=<model>` and `--effort <pass>=<level>`, repeatable: override an agent's
  frontmatter for this run only (see "Model and effort overrides").

With no PR, review the branch checked out in the working directory.

### Single or multi agent

**single** (`--single`): start one **msh-single-reviewer** agent (Opus 5.5, medium effort),
which does steps 1 to 8 alone. Give it `workflow` (this file's absolute path), `plugin`, `data`,
`mode`, `arguments`, `source_root`. Show its reply to the user as it is. One agent start-up
instead of six; cheapest for a bug fix or a small change.

**multi** (`--multi`): you only orchestrate. Agents do the work, keep their detail in files in
`<work>`, and reply in a few lines, so this conversation stays small:

1. **msh-context-gatherer** (Sonnet): steps 1 to 3, and items 1 and 2 of step 4 on re-review.
   Give it `workflow` (this file's absolute path), `mode`, `arguments`, `source_root`, `data`.
2. In one message, in parallel: the reviewers of step 5, and on re-review
   **msh-comment-verifier** (step 4, item 3).
3. **msh-review-judge** (Opus): steps 6 to 8. Give it `workflow`, `work`, `source_root`,
   `base_ref`, and `persona_file` with `--persona`.
4. Show the judge's reply to the user as it is.

In both modes, do not read `brief.md`, the patches, the findings or the report yourself, and
do not call the msh-review MCP tools: the agents do. If an agent fails, run it once more; if it
fails again, do its steps yourself and say so.

Launch plugin agents with the prefix: `subagent_type: msh-review:<agent>`. Agents run with the
session's permissions: allow the msh-review MCP tools once (`/permissions`) so the gatherer is
not blocked on a prompt.

### Model and effort overrides

Each agent's default model and effort are in its frontmatter. The user can override them per run:

- `<pass>`: `gatherer`, `guidelines`, `logic`, `tests`, `persona`, `verifier`, `judge`, `single`,
  or `all`. Agents: `msh-context-gatherer`, `msh-guidelines-reviewer`, `msh-logic-reviewer`
  (spec, functional and logic checks), `msh-test-reviewer`, `msh-persona-reviewer`,
  `msh-comment-verifier`, `msh-review-judge`, `msh-single-reviewer`.
- `<model>`: `opus` (Opus 5.5), `sonnet`, `haiku` or `fable`. `<level>`: `low`, `medium`, `high`,
  `xhigh` or `max`.
- Pass them as the Agent tool's `model` and `effort` parameters when you start that agent; they
  take precedence over the frontmatter. A pass-specific value wins over `all`.
- Reject unknown passes or values: tell the user the valid ones and stop before starting agents.
- An override for a pass that does not run in this mode (e.g. `tests` with `--single`) does not
  apply: say so. In single mode, override with `single=`.
- List the overrides used in your final message.

Example: `/msh-review 123456 --multi --model tests=opus --effort tests=high`.

**Neither flag**: start the gatherer, then ask the user single or multi, with its
`recommended mode` and the size it reported. For single, start msh-single-reviewer with `work`
set to the gatherer's work folder, so it does not redo steps 1 to 3.

Multi costs more tokens in total (each agent loads its own system prompt, skills and the code it
reads) but puts most of them on cheaper models and keeps this conversation small, which matters
on a big change and when the conversation goes on after the review.

## Steps

### 1. Locate the change

1. `git rev-parse --abbrev-ref HEAD` and `git rev-parse HEAD` in the working directory. The
   working directory should be an Odoo repository (community or enterprise). If it is not, and a
   PR was given, review from the PR patches only and say so.
2. PR number: from the arguments, else `github_find_pr` with the branch name. None found is
   fine for `/msh-review`; `/msh-re-review` needs one, so stop and ask for it.
3. Base branch: `--base`, else the PR's `base_branch`, else the branch-name prefix
   (`18.0-website-fix-foo-msh` → `18.0`). Diff against `origin/<base>` if it exists, else `<base>`.
4. If there is a PR, call `github_get_pr`. Pass `include_patches: false` when the local `HEAD`
   equals the PR's `head_sha`; otherwise review the PR patches and say the local checkout differs.
5. Work folder: `<data>/reviews/<PR number or local-<branch>>/`.

### 2. Read the specification

1. Task ids, first match wins: `--task`; the PR's `task_ids`; `task-<id>` / `Task: <id>` / Odoo
   task URLs in `git log --format=%B origin/<base>..HEAD`.
2. Call `odoo_get_task` for each id (at most 3). Read the description, subtasks, and messages:
   later messages often change the spec.
3. No task: the PR description, then the commit messages, are the spec. Say so in the report.

### 3. Write the review brief

Write `<work>/brief.md`. It is the prompt every reviewer below gets, so it must stand alone:

- spec summary: what must change and why, acceptance criteria, decisions taken in task messages;
- change type (bug fix or feature) and base branch; stable or `master`;
- commits in order: sha, header, one line on what each does;
- changed files grouped by module, with `+/-` counts;
- what to look at closely: snippets, URLs, JS strings, RTL-sensitive SCSS, mobile templates,
  data model changes, routes, `sudo()`;
- how to get the diff: `git diff origin/<base>...HEAD` in `<source_root>`, or the patches file.

When reviewing from PR patches, also write them to `<work>/patches.diff`.

### 4. Re-review only: check the earlier comments

Skip this step in `/msh-review`.

1. Call `github_get_pr_reviews` and save its answer to `<work>/previous-comments.json`.
2. Add to the brief the commits pushed after the latest review (`commit` of the last review),
   so the reviewers look hardest at new code.
3. The procedure is in `<plugin>/agents/msh-comment-verifier.md`: every earlier comment gets one
   status (`fixed`, `justified`, `justification-rejected`, `unaddressed`, `resolved-without-fix`,
   `obsolete`), written to `<work>/previous-comments.md`.
   - **single** mode (msh-single-reviewer): follow that file yourself.
   - **multi** mode: launch the **msh-comment-verifier** agent with `comments_file`, `brief`,
     `source_root`, `base_ref` and `output_file`, in parallel with step 5.

### 5. Review

The scope of each pass is in its agent file in `<plugin>/agents/`. The passes split
`review-style.md` between them, so every check id is covered once:

| pass | agent | model, effort | scope |
|---|---|---|---|
| guidelines | `msh-guidelines-reviewer` | Sonnet, low | `odoo-review` house rules, MSH-CODE-03/05/08, MSH-I18N, MSH-GIT |
| logic | `msh-logic-reviewer` | Opus 5.5, high | MSH-SPEC, MSH-FUNC, MSH-CODE-01/02/04/06/07, MSH-COMPAT |
| tests | `msh-test-reviewer` | Sonnet, medium | MSH-TEST |
| persona (with `--persona`) | `msh-persona-reviewer` | Sonnet, medium | the persona's checks and tone |

Model and effort are set in each agent's frontmatter (`model:`, `effort:`); edit them there.

- **single** mode (msh-single-reviewer): do every pass yourself, in the order of the table,
  following each agent file's Scope. Write one findings file per pass in `<work>/findings/`.
- **multi** mode (item 2 of "Single or multi agent"): launch every pass's agent in one message. Give each
  `brief: <work>/brief.md`, `source_root`, `base_ref`,
  `style_file: <plugin>/skills/msh-review/review-style.md`, and
  `output_file: <work>/findings/<pass>.md`. The persona agent also gets
  `persona_file: <data>/personas/<login>.md` and `rules_dir: <data>/personas/rules`.

### 6. Merge and check

1. Merge the findings files (and, on re-review, `previous-comments.md`). Remove duplicates; keep the clearer wording and every rule id.
   Mark findings that only the persona pass raised as `persona: <login>`.
2. Check every `blocker` and `major` yourself: open the code and confirm it. Drop findings you
   cannot confirm, or lower them to a question.
3. With `--persona <login>`, rewrite each `comment` in that reviewer's tone (persona sections
   'Tone and phrasing' and 'Example comments'). Change wording only, never substance or severity.

### 7. Verdict

| verdict | when |
|---|---|
| **Request changes** | any confirmed `blocker`; or, on re-review, any blocker-level comment that is `unaddressed`, `resolved-without-fix` or `justification-rejected` |
| **Needs discussion** | the spec itself is questionable (MSH-SPEC-04), or the task and the code disagree on intent |
| **Approve with comments** | only `major`/`minor`/`nit` findings that do not change behaviour |
| **Approve** | nothing above `nit` |

State the verdict with the two or three findings that decide it.

### 8. Report

Write `<work>/msh-review.md`:

1. Verdict and why.
2. Sources used: task id(s) and title, PR, base, commits reviewed; sources that were missing.
3. Spec check: bug or feature, reproduction steps (bug), spec coverage (feature).
4. Re-review only: the previous-comments table.
5. Findings by severity, each with rule id, `path:line`, problem, why, steps to reproduce,
   suggestion and the ready-to-post comment.
6. Commit review: one line per commit.
7. Manual checks left to do: mobile, RTL, translation mode, upgrade on an existing database.

In the chat: the verdict, counts by severity, each blocker as `path:line — title`, and the path
to `msh-review.md`.
