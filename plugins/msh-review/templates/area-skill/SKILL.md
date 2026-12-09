---
name: odoo-orm
description: Odoo ORM review guidance (recordsets, search/read patterns, prefetching, compute fields, model and field definitions). Use when reviewing or writing Odoo Python model code, and when the odoo-pr-review workflow reviews the "orm" area.
---

<!--
How to use this template
1. Copy this folder to skills/<skill-name>/ using the skill name from config/areas.json
   (odoo-general, odoo-python, odoo-orm, odoo-security, odoo-website, odoo-frontend, odoo-xml,
   odoo-tests, odoo-stable-policy, odoo-i18n). The folder name and `name:` must match.
2. Rewrite the description: say what the area covers and when to use it.
3. Replace the sections below with your team's guidance. Delete this comment.

This file is YOURS: nothing generated ever overwrites it. Rules learned from real review comments
live separately in the data folder (personas/rules/) and are given to the reviewer next to this
file, so do not copy learned rules here; write what the data cannot show (why, version
differences, team decisions, things reviewers expect but rarely write down).

Keep it under ~200 lines: it is loaded into every review that touches this area. Put long
material (API notes, big examples) in references/*.md next to this file and mention below when
to read it.
-->

# ORM review guide

## Scope
What this area covers, and what belongs to another area (e.g. access rights → odoo-security).

## Checks
Give each check an id so findings can cite it (`H-` = hand-written, learned rules use other ids).

### ORM-H01: No search()/browse() inside loops over recordsets
- Look for: `.search(` / `.browse(` / `.read(` inside `for rec in records:`
- Why: one query per record; website pages iterate thousands of products.
- Severity: blocking
- Instead: read once before the loop, use related fields, `read_group`, or `mapped()`.

### ORM-H02: ...

## Version notes
Behaviour that differs between branches the team supports (e.g. 17.0 vs 18.0 vs master).

## Do not flag
Things that look wrong but are accepted in this codebase, so the reviewer does not raise them.

## Good and bad examples
Short before/after snippets for the checks that are easy to misjudge.
