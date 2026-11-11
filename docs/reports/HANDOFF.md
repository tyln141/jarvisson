# Handoff

## Goal
Decide which Claude Code version to run (stay, update, or pin) using the `dx:version-check` skill. The `dx` plugin was installed from the `ykdojo/claude-code-tips` marketplace in this session. This is unrelated to the JARVIS project code. The repo is clean on `main`, and the latest commit is Phase 6, the Developer engine.

## Current Progress
- Installed version is 2.1.322 (native install at `~/.local/bin/claude`).
- npm dist-tags: `latest` and `next` are 2.1.322, `stable` is 2.1.311.
- 2.1.322 was published 2026-11-10 01:58 UTC, so it was over a day old when checked.
- Changelog: 2.1.322 only adds Vertex fast mode. 2.1.321 added Fable 5.2 and security/permission fixes (MCP OAuth secret leakage, Bash sandbox bypass, `cp`/`mv` deny rules, Edit/NotebookEdit on network paths).
- Recommendation given: stay on 2.1.322. Don't drop to `stable`, because that would lose the 2.1.321 fixes.

## What Worked
- `claude --version`, `npm view @anthropic-ai/claude-code dist-tags` and `time` gave the version picture.
- Fetching CHANGELOG.md with curl and reading the 2.1.322 to 2.1.321 section.

## What Didn't Work
- `gh` is not installed, so the GitHub issues regression scan could not run.
- Reddit sentiment was not checked.

## Next Steps
1. Optional: install `gh` (or use WebSearch/WebFetch) and scan recent bug issues (`created:>=2026-11-09`, `label:bug`, sorted by reactions) for a regression cluster on 2.1.321/2.1.322.
2. If a regression turns up, roll back with `claude install X.Y.Z` (native install). Don't use npm.
3. Otherwise no action is needed. Continue JARVIS work from Phase 7 per the project docs.
