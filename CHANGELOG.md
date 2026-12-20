# Changelog

Notable changes to ArchItera are recorded here. Entries follow the categories in [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased] — 2.0.0

### Added

- Independent `architera roadmap` workflow for repository-wide architecture assessment and global modernization planning.
- Optional Android knowledge retrieval using `architera knowledge sync`, local embeddings and an attributed index. Both workflows support `--with-knowledge` and preserve selected guidance for resume.
- Stage-specific context budgets with deterministic counts and samples, complete request checks and diagnostics for oversized inputs.
- Local usage reports with per-stage and per-ticket token counts, logical calls, provider attempts, retries, durations and optional cost estimates.

### Changed

- `architera run` starts with scope resolution. It no longer generates a global roadmap before planning and decomposing tickets. Scoped technical dependencies remain mandatory where required.
- Structural summaries can be sent only during authorized strategic analysis. Scoped runs record the permission for recovery checks.
- Scoped checkpoint compatibility changed from `scoped-1/sqlite-json-1` to `scoped-2/sqlite-json-1`. Finish interrupted 0.2.1 runs with that release. Strategic runs use `strategic-1/sqlite-json-1`.

### Fixed

- Blocked refinement fallbacks retain verified investigation findings, evidence references and sanitized validation reasons for review.

## [0.2.1] - 2026-12-15

### Fixed

- Made CLI help tests insensitive to ANSI formatting in GitHub Actions while retaining the checks for `--focus` and `--goal`.
- Synchronized the ArchItera version in `uv.lock` with `pyproject.toml` for locked CI installs.

### Changed

- Updated the checkout action in the CI quality job to v5.
- Prepared the wheel and source distribution as 0.2.1 because PyPI rejected the previously used 0.2.0 filenames.

## [0.2.0] - Not published on PyPI

### Changed

- The scoped workflow is the only modernization workflow. Use `architera run` with optional `--focus` and `--goal`. Source investigation requires `--allow-source-access`.

### Removed

- The hidden `run-legacy` command and the single-initiative workflow, including its Python entry points, ticket and evaluation schemas, prompts, and report formats.

## [0.1.0] - 2026-12-13

Initial MVP prepared for public release.

### Added

- `architera scan` and `architera run` for local directories and temporary shallow HTTPS or SSH Git clones.
- File fingerprints, Git metadata, language statistics, rule-based technology detection, and heuristic Android analysis of Gradle modules, dependencies, UI, architecture, testing, and configuration.
- LangChain provider configuration for Google Gemini, OpenAI, and Anthropic, with Pydantic structured outputs and LangGraph orchestration.
- Architecture assessments covering 20 required areas, validated roadmap coverage, dependency cycle checks, and deterministic initiative prioritization.
- Ticket generation for one eligible initiative per run, including acceptance criteria, implementation steps, testing requirements, and evidence.
- Deterministic file and content checks, semantic evaluation, bounded corrections and revisions, and explicit human-review outcomes.
- JSON snapshots and run metadata, JSON and Markdown reports, and current-run ticket generation progress in the Markdown roadmap.
- Offline regression tests for provider settings, initialization, privacy, scanning, correction limits, and workflow routing. The stabilization suite passed 242 automated tests.

### Fixed

- Separated roadmap invocation failures from coverage correction to prevent access to missing or stale responses.
- Excluded work linked only to deferred or rejected areas. An included or investigation link permits selection when dependencies are satisfied.
- Added bounded recovery for recognized architecture output parser failures using the existing correction budget.
- Improved CLI diagnostics for missing credentials and invalid model settings.
- Handled unexpected Android version catalog structures with warnings, filtered commented and unrelated Gradle calls, and excluded recognized test sources from production UI metrics.

### Security

- Removed direct source URL logging and rejected embedded HTTPS credentials, SSH passwords, URL queries, and fragments before cloning. SSH usernames and ports remain supported.
- Applied common sensitive-filename exclusions to both Git and filesystem inventories before hashing.
- Sanitized known provider configuration errors and added synthetic credential and model-context privacy tests.
