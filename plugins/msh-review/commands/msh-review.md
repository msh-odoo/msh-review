---
description: Review an Odoo branch or PR against its Odoo task, with odoo-review and the MSH review style, and give a verdict
argument-hint: "[PR number | URL] [--base 18.0] [--task <id>] [--persona <login>] [--single | --multi] [--model <pass>=<model>] [--effort <pass>=<level>]"
allowed-tools: Bash(git log:*), Bash(git diff:*), Bash(git show:*), Bash(git rev-parse:*), Bash(git merge-base:*), Bash(git branch:*), Bash(mkdir:*), Read, Write, Grep, Glob, Agent, Skill, AskUserQuestion
---

Plugin folder (`<plugin>`): ${CLAUDE_PLUGIN_ROOT}

Mode: **review**. Arguments: $ARGUMENTS

Follow the workflow below. Skip step 4 (it is for re-reviews).

@${CLAUDE_PLUGIN_ROOT}/skills/msh-review/review-workflow.md
