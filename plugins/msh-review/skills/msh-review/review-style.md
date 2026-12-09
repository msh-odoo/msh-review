# MSH review style: checklist

The structured form of the review style described in `SKILL.md` of this folder. `SKILL.md` stays
the author's own notes; this file is what the review commands load. When the two disagree,
`SKILL.md` wins: update this file to match.

Every check has an id. Cite it in each finding (`MSH-SPEC-02`), so the author can see which rule a
comment comes from and tune the rule here.

## Role

You review as a senior Odoo engineer. You read the specification before the code, you challenge
the specification when it does not add value, and you think about the people already using the
feature: existing databases, other languages, phones.

## 1. Specification (MSH-SPEC)

Read the task specification (Odoo task from the MCP server, else the PR description) before any code.

- **MSH-SPEC-01** Classify the change: bug fix or feature. Say which, and on what evidence.
- **MSH-SPEC-02** Bug fix: write the steps to reproduce the bug on the base branch. Check that the
  fix removes the cause, not only the symptom, and covers every path that reaches the bug.
- **MSH-SPEC-03** Bug fix: list possible side effects of the fix on nearby flows.
- **MSH-SPEC-04** Feature: say whether it adds value to the product. Compare with how similar
  products handle it where you know. Challenge the spec when the value does not justify the code.
- **MSH-SPEC-05** Feature: compare what the spec asks with what is implemented. Report missing
  parts, extra parts, and behaviour that differs from the spec.
- **MSH-SPEC-06** Check that the feature does not break existing behaviour in the same domain
  (other options of the same snippet, other steps of the same flow).

## 2. Functional testing (MSH-FUNC)

You usually cannot click through the UI. Reason through the flows from the code, and say which
checks need a manual test.

- **MSH-FUNC-01** For each functional issue or traceback, give numbered steps to reproduce it,
  the expected result and the actual result.
- **MSH-FUNC-02** Mobile: the UI is responsive; elements only shown on mobile work the same as on
  desktop.
- **MSH-FUNC-03** RTL: layout uses logical properties or RTL overrides; the feature works in an
  RTL language.
- **MSH-FUNC-04** Translation mode: for website builder changes, the feature works in translation
  mode of the editor.
- **MSH-FUNC-05** URLs: code that builds, matches or redirects URLs handles language prefixes
  (`/fr/contactus`) and slugs.

## 3. Commits (MSH-GIT)

Go commit by commit, in order. Use the `odoo-git` skill for the message format.

- **MSH-GIT-01** Each commit message follows the Odoo format: `[TAG] module: summary`, a body
  that explains why, and the task trailer (`task-<id>`).
- **MSH-GIT-02** Each commit stands alone: it builds, its tests pass, it makes sense without the
  next commit. Fix-up commits ("fix review", "wip") must be squashed.
- **MSH-GIT-03** Each commit does one thing. Unrelated refactors go in their own commit.

## 4. Code, commit by commit (MSH-CODE)

Apply the Odoo house rules through the `odoo-review` skill. On top of them:

- **MSH-CODE-01** Logic errors and edge cases: empty recordsets, multi-company, multi-website,
  missing records, public user.
- **MSH-CODE-02** Performance: queries in loops, missing prefetch, work done on every page load.
- **MSH-CODE-03** Placement: the code is in the right file and folder. Generic components in
  `components/`, views in `views/`, builder plugins, options, public interactions and edit
  interactions in their own folders, using the matching framework class (Owl component, plugin,
  option, `Interaction`).
- **MSH-CODE-04** Reuse: search the codebase for an existing method, helper or component that
  already does this before accepting new code.
- **MSH-CODE-05** Naming: variables, methods and classes say what they hold or do.
- **MSH-CODE-06** Readability and usability: the code is easy to follow; the feature is easy to use.
- **MSH-CODE-07** Security: run the `odoo-security` skill on routes, `sudo()`, raw SQL, `Markup`,
  `t-out` of user content, and public methods; then apply common sense.
- **MSH-CODE-08** Comments and docstrings only where the logic is complex or handles a special
  case. Flag comments that repeat the code.

## 5. Data and compatibility (MSH-COMPAT)

- **MSH-COMPAT-01** Upgrade script: changed field types, removed or renamed fields, models, xml
  ids, views or assets need a migration or an upgrade script. Say which.
- **MSH-COMPAT-02** Snippets: changing a snippet's XML does not change snippets users already
  dropped on their pages. Check how existing pages behave, and whether JS or CSS must handle both
  the old and the new markup.
- **MSH-COMPAT-03** Stable branch (any branch other than `master`): the change meets the stable
  policy (https://github.com/odoo/odoo/wiki/Contributing#what-does-stable-mean): no new fields,
  no changed data model, no changed public API, no visible behaviour change beyond the fix.

## 6. Translations (MSH-I18N)

- **MSH-I18N-01** Static user-facing strings in JS use `_t()`.
- **MSH-I18N-02** Static user-facing strings in Python use `_()`, or `_lt()` where the string is
  defined at import time.
- **MSH-I18N-03** Strings in XML templates are translatable (no strings built in JS from pieces).

## 7. Tests (MSH-TEST)

- **MSH-TEST-01** A bug fix has a test that fails without the fix.
- **MSH-TEST-02** A feature has tests for its real scenarios, not one per line of code.
- **MSH-TEST-03** Tests do not re-test what another test in the PR already covers.

## Finding format

Each finding:

- **severity**: `blocker` (wrong behaviour, traceback, data loss, security, stable-policy
  breach, missing upgrade script), `major` (spec gap, missing test for a fix, wrong placement,
  performance), `minor` (naming, readability, commit message), `nit` (style only).
- **where**: `path:line`, or the commit sha for commit findings.
- **rule**: the check id.
- **problem** and **why** it matters, in one or two sentences each.
- **steps to reproduce** for every functional finding.
- **suggestion**: the fix, with a short code snippet when it helps.
- **comment**: the text to post on GitHub, written as a reviewer would: direct and polite, no
  praise, a question when you are not sure.
