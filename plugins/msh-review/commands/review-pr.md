---
description: Review an Odoo PR with area subagents, second-pass check and validation
argument-hint: "<PR number | URL | --local origin/18.0> [as <login>] [quick|strict]"
allowed-tools: Bash(python:*), Bash(python3:*), Bash(git diff:*), Bash(git log:*), Bash(git rev-parse:*), Read, Edit, Agent
---

Plugin scripts folder: ${CLAUDE_PLUGIN_ROOT}/scripts

Review this PR following the odoo-pr-review skill: $ARGUMENTS

@${CLAUDE_PLUGIN_ROOT}/skills/odoo-pr-review/SKILL.md
