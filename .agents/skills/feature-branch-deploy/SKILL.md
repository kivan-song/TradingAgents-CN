---
name: feature-branch-deploy
description: Use when starting a feature from an existing feature branch and the work must use a minute-sortable branch name, be implemented and verified, then deployed to a project's development environment.
---

# Feature Branch Deploy

## Overview

Create an ordered feature branch safely, finish the requested change with the project's established engineering process, then deploy and verify only the affected development services. Treat repository documentation as the source of truth for project-specific commands.

## Required inputs

Obtain the base branch and the feature's short slug. If either is missing, ask before creating a branch. Confirm any deployment target beyond the project's documented local/development environment.

Use this branch format, in the user's local project timezone:

```text
feature/YYYYMMDD-HHmm-short-feature-slug
```

Example: `feature/20260802-1435-batch-stock-analysis`. Keep the slug concise, lowercase, and hyphen-separated. The minute component sorts development branches chronologically.

## Workflow

1. Read applicable `AGENTS.md`, repository contribution rules, and deployment documentation before changing anything. Inspect repository status, confirm the base branch exists, and require a clean working tree. Do not overwrite or absorb unrelated work.
2. Generate the minute timestamp and proposed branch name. Check local and configured remote refs for an exact collision. If it exists, stop and ask for a new slug or permission to use a different minute. Do not generate, select, or create any alternative branch name until the user answers.
3. Create and switch to the branch from the specified base branch. Report the branch name immediately.
4. Implement the requested feature. Follow the repository's test and review conventions. **REQUIRED SUB-SKILLS:** use `superpowers:brainstorming` before behavior design, `superpowers:test-driven-development` before implementation, and `superpowers:verification-before-completion` before claiming success or committing.
5. Commit the completed change with a focused message. Do not push, merge, open a pull request, or alter the base branch unless the user explicitly asks.
6. Find the local/development deployment instructions, preferring `docs/LOCAL_DEVELOPMENT.md` when present. Derive the exact commands, environment file, compose project, and affected services from those instructions; do not hardcode paths or commands from another repository.
7. Deploy only the services affected by the change. Before executing, inspect the compose configuration and existing service state. Do not run destructive cleanup such as `docker compose down -v`, delete volumes, or rebuild unrelated services.
8. Verify the deployment with service health/status plus the documented HTTP or application check. If a build or verification fails, stop, preserve evidence, and report the failure; do not claim deployment success.

## Decision rules

| Situation | Required action |
| --- | --- |
| Dirty working tree | Stop and ask the user how to handle existing changes. |
| Base branch absent | Stop and request a valid base branch. |
| Timestamp-name collision | Stop and ask before choosing another name. |
| No development guide | Ask the user for the deployment procedure; do not infer it from CI, scripts, history, or another repository. |
| Build exceeds foreground execution limit | Continue the same build in the background and follow its log; do not start a duplicate build. |
| Deployment check fails | Report the command, relevant logs, and current service state; do not push or merge. |

## Output contract

Always finish with the branch name, base branch, commit hash, verification results, deployed services, and the development URL/check result. Clearly distinguish completed deployment from a build-only result.

## Common mistakes

- Do not use date-only branch names: they cannot reliably preserve intra-day development order.
- Do not replace a colliding timestamp yourself. User urgency does not override the collision check.
- Do not deploy based on memory: consult the repository's current documentation.
- Do not treat a running container as proof that the application is reachable.
- Do not make external repository changes after a failed local validation.
