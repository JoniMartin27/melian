# Changelog

All notable changes to this project are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- CLI agent runner on Windows: process-tree kill via Job Objects (`os.killpg` is POSIX-only)
  and resolution of npm `.cmd` shims (`claude`, `codex`, `opencode`)
- Test suite portability on Windows; CI now also runs on `windows-latest`

### Security
- `CommandMatcher` now denies by default (`default_allow=False`), matching the
  fail-closed non-negotiable. **Breaking** for callers relying on the old default.
- Command substitution (`$( )`, backticks, `<( )`, `>( )`), the background `&`,
  newlines and `<`/`>` redirections can no longer smuggle an extra program or file
  access past an allowed one (e.g. `pytest $(rm -rf x)` was allowed with only `pytest`).

## [0.1.0] - 2026-12-02

First public-ready release.

### Added
- Contract lifecycle: drafting, approval with fingerprints, amendments, expiry, postconditions
- Event-sourced bus with rotation and restore
- Governed execution: policy engine (fail-closed), budget sentinel with signed extensions,
  stuck detection (streak + sliding window)
- Human-on-the-loop signals: persistent inbox, transactional drain (WAL, quarantine, leases)
- Night sprints: worktree fan-out, optional CLI-agent delegation, morning reports
- Orchestration: dynamic subcontracts (budget reservation, depth cap, retry pool),
  inter-contract mailbox, divide-and-conquer engine
- Decision layer: typed judgments with probabilities and a validated confidence cascade
- Cost accounting: per-call events (model, provider, real tokens), editable price book
- Resilience: shadow checkpoints with rewind, syntax-aware command permissioning,
  untrusted-content fencing
- Platform server: HTTP surface for events, signals and contracts
- Adapters: any OpenAI-compatible model; CLI agents (OpenCode, Codex, Claude Code, Copilot)
- 414 tests, zero runtime dependencies (pure stdlib)
