---
description: Re-review an Odoo PR - check each earlier GitHub review comment was fixed or validly justified, review new commits, and give a verdict
argument-hint: "[PR number | URL] [--base 18.0] [--task <id>] [--persona <login>] [--single | --multi] [--model <pass>=<model>] [--effort <pass>=<level>]"
allowed-tools: Bash(git log:*), Bash(git diff:*), Bash(git show:*), Bash(git rev-parse:*), Bash(git merge-base:*), Bash(git branch:*), Bash(mkdir:*), Read, Write, Grep, Glob, Agent, Skill, AskUserQuestion
---

Plugin folder (`<plugin>`): ${CLAUDE_PLUGIN_ROOT}

Mode: **re-review**. Arguments: $ARGUMENTS

Follow the workflow below, including step 4. A PR is required: if none is given and
`github_find_pr` finds none for the current branch, ask for the PR number and stop.

@${CLAUDE_PLUGIN_ROOT}/skills/msh-review/review-workflow.md
