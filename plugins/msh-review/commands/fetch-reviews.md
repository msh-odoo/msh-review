---
description: Fetch new review comments for the configured reviewers (incremental)
argument-hint: "[--full | --max-prs N | --only-build]"
allowed-tools: Bash(python:*), Bash(python3:*), Read
---

Plugin scripts folder: ${CLAUDE_PLUGIN_ROOT}/scripts

Run the fetch as described in the review-dataset skill, passing these arguments: $ARGUMENTS

@${CLAUDE_PLUGIN_ROOT}/skills/review-dataset/SKILL.md

When it finishes, report comments per reviewer and suggest /odoo-review:build-personas if
there are new comments.
