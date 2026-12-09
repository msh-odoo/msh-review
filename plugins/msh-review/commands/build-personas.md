---
description: Build or incrementally refresh reviewer personas, shared rules and second-pass gaps
argument-hint: "[login ...] [--full]"
allowed-tools: Bash(python:*), Bash(python3:*), Bash(mkdir:*), Bash(grep:*), Read, Write, Agent
---

Plugin scripts folder: ${CLAUDE_PLUGIN_ROOT}/scripts

Build personas following the persona-builder skill. Arguments: $ARGUMENTS
(no logins = every reviewer in config plus the second-pass gaps; `--full` = full rebuild).

@${CLAUDE_PLUGIN_ROOT}/skills/persona-builder/SKILL.md
