---
description: Create the odoo-review data folder and config, and check the GitHub token
allowed-tools: Bash(python:*), Bash(python3:*), Read, Edit
---

Plugin scripts folder: ${CLAUDE_PLUGIN_ROOT}/scripts

Follow the "First-time setup" section of the review-dataset skill:

@${CLAUDE_PLUGIN_ROOT}/skills/review-dataset/SKILL.md

Then check the token with `python "${CLAUDE_PLUGIN_ROOT}/scripts/check_token.py"` (it never
prints the token). If none is stored, explain how the user stores it in their own terminal.
Never ask for the token in chat.
