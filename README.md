# ArchItera

**Architecture + Iteration** · Evidence-based software modernization planning with AI.

[![CI](https://github.com/ElenaIbr/architera/actions/workflows/ci.yml/badge.svg)](https://github.com/ElenaIbr/architera/actions/workflows/ci.yml)

ArchItera uses a repository scan to produce either an architecture assessment and global roadmap or a **scoped modernization plan**. Choose a focus and goal, then authorize read-only investigation to get evidence-backed engineering tickets for human review.

A list of outdated libraries rarely tells a team which change to make first. ArchItera connects proposed work to repository evidence, identifies prerequisites, and gives reviewers concrete ways to verify the change.

[Architecture](https://github.com/ElenaIbr/architera/blob/main/docs/architecture.md) · [Development roadmap](https://github.com/ElenaIbr/architera/blob/main/docs/roadmap.md) · [Changelog](https://github.com/ElenaIbr/architera/blob/main/CHANGELOG.md)

## Quick Start

This README describes **v0.2.1**. [Install from source](#install-from-source) to use the scoped workflow. Published releases may have different options.

```sh
# From the ArchItera checkout, scan a project without an API key
uv run architera scan ../my-app

# After configuring a provider, generate a scoped plan and draft tickets
uv run architera run ../my-app --focus "Checkout" --goal "Improve unit testability"
```

The second command sends metadata to your provider. When drafts are available, it saves them and exits with code 2 (`source_access_required`). Add `--allow-source-access` only if you may send selected source snippets to that provider.

Android scans use Tree-sitter locally to collect Kotlin and Java declarations, imports, and possible dependency relationships. Detailed symbols stay in the local snapshot. To share bounded repository-wide indicators and example locations with the architecture model, opt in separately with `--allow-structural-summary`. This flag grants no access to source snippets.

```sh
# Share structural counts and sample paths, without authorizing source investigation
uv run architera roadmap ../my-app --allow-structural-summary
```

For a published release, use `uv tool install architera` or `pip install architera`. You can also use `uvx architera scan .` or `uvx architera run .` without a checkout. Check `architera run --help` for the options in your installed version.

## Key features

- **Repository snapshots** — Scan local directories and remote Git repositories without an API key.
- **Structural source analysis** — Extract Kotlin and Java declarations, imports, architectural components, and potential dependency relationships using Tree-sitter.
- **Architecture assessment** — Evaluate 20 architecture areas using deterministic repository evidence and structured LLM output.
- **Scoped modernization planning** — Generate incremental modernization roadmaps tailored to user-defined goals and constraints.
- **Agentic source investigation** — Investigate relevant source code within explicitly authorized boundaries.
- **Evidence-grounded engineering tickets** — Generate implementation steps, acceptance criteria, testing requirements, and supporting evidence.
- **Evaluation-driven refinement** — Combine deterministic validation, semantic evaluation, and bounded revision cycles.
- **Persistent workflow recovery** — Save workflow checkpoints locally and resume interrupted runs without restarting completed stages.
- **LLM resilience** — Classify provider failures, retry transient errors, and provide actionable recovery instructions.
- **Multi-provider support** — Configure Google Gemini, OpenAI, or Anthropic using your own API credentials.
- **Human-in-the-loop review** — Produce actionable JSON and Markdown reports without modifying the analyzed repository.

## Architecture

```mermaid
flowchart TD
    Repo[Local directory or Git URL] --> Scan[Deterministic scan]
    Scan --> Snapshot[JSON snapshot]
    Snapshot -->|roadmap| Analysis[Architecture assessment]
    Analysis --> Roadmap[Advisory roadmap]
    Roadmap --> Reports
    Snapshot -->|run| Scope[Resolve scope and plan changes]
    Scope -->|Actionable changes| Draft[Draft tickets]
    Scope -->|Unresolved or no work| Reports[Available reports]
    Draft -->|No source permission| Reports
    Draft -->|Source access enabled| Ticket[Investigate and refine each ticket]
    Ticket --> Review[Individual and batch evaluation]
    Review -->|Targeted revision within budget| Ticket
    Review -->|Final or partial results| Reports
```

## AI engineering design

| Decision | How it works |
|---|---|
| Ground analysis in repository evidence | Deterministic scanners run before inference. The model receives selected metrics and evidence paths and can flag areas that need investigation. |
| Validate model outputs | Pydantic schemas define each response. Python checks assessment coverage, cross-references, and dependency cycles. |
| Respect the requested scope | Scoped planning runs independently of the global roadmap. Scoped dependencies determine ticket order. Supporting files can provide read-only context. |
| Bound retries and revisions | LangGraph routes targeted feedback to refinement or reinvestigation. Tickets share a default budget of two revisions. Independent work can continue after a ticket needs review. |
| Combine deterministic and semantic evaluation | Python checks required content and existing file paths. A model reviews ticket quality. A favorable model review cannot override a blocking validation error. |
| Keep providers interchangeable | A shared LangChain chat model interface lets each stage request structured output independently of the configured provider. |
| Keep humans in control | A passing batch is marked `ready_for_review`. Engineers decide whether to accept the plan and implement the changes. |
| Persist workflow state | SQLite-backed LangGraph checkpoints allow interrupted runs to resume from saved graph boundaries. |
| Handle provider failures | Transient LLM errors trigger bounded retries with backoff. Exhausted retries produce actionable recovery instructions. |

**Stack** — Python 3.12+, Typer, Rich, Pydantic,
Pydantic Settings, LangChain, LangGraph, SQLite,
PyYAML, Pygments, Tree-sitter, and Git.

Development uses uv, pytest, and Ruff.

## Install from source

For contributors and anyone who prefers to run ArchItera from source, install Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), and Git. Clone the repository, install the locked dependencies, and try a local scan.

```sh
git clone https://github.com/ElenaIbr/architera.git
cd architera
uv sync --locked
uv run architera --help
uv run architera scan .
```

The last command scans the current directory and writes `.architera/<repository-name>-snapshot.json`. Git is required for remote clones and Git-aware discovery. Local directories also support filesystem scanning.

## Configure a model for `run` and `roadmap`

**Bring your own key (BYOK).** The CLI runs locally and uses your API credentials to contact the selected LLM provider directly. ArchItera operates no hosted backend and does not manage your credentials.

Both `run` and `resume` require an explicit provider, model and matching API key. Help and `scan` need none. The CLI checks configuration before cloning or scanning. Keys never select a provider. Environment variables override the working directory’s private [`.env`](.env.example). Use a trusted directory and keep credentials out of Git.

For example, set these in your shell with the matching key supplied by your secret manager. Change `LLM_MODEL` to select another model without editing code.

```sh
export LLM_PROVIDER=openai
export LLM_MODEL=gpt-4.1-mini
```

Alternatively, use a local `.env`. Model names here and in the table are examples. Only the numeric settings have defaults.

```dotenv
LLM_PROVIDER=google_genai
LLM_MODEL=gemini-3.1-flash-lite
GOOGLE_API_KEY=replace_with_your_private_key
LLM_TEMPERATURE=0.0
LLM_TIMEOUT=60
LLM_MAX_RETRIES=2
```

| Provider | `LLM_PROVIDER` | Credential variable | Example model | Verification |
|---|---|---|---|---|
| Google Gemini | `google_genai` | `GOOGLE_API_KEY` | `gemini-3.1-flash-lite` | Verified with a real Android repository |
| OpenAI | `openai` | `OPENAI_API_KEY` | `gpt-4.1-mini` | Offline tests with mocked provider initialization |
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | `claude-sonnet-4-5` | Offline tests with mocked provider initialization |

Live Gemini verification refers to the v0.1.0 package. Scoped investigation also requires a model that supports tool calling.

When switching providers, also set `LLM_MODEL` to a compatible model that supports structured output. Only the selected provider needs a key. The timeout is in seconds. Provider retries are separate from workflow corrections. Model calls may incur charges.

### Context budgets

The full snapshot stays local for candidate discovery, validation, investigation, reports and recovery. Architecture analysis receives module relationships, indicator counts and representative paths. The roadmap uses findings, risks and essential build metadata. Scoped stages keep exact candidate and scope paths, focus planning indicators on relevant modules and use the plan for decomposition. A missing example does not establish absence or grant permission to investigate a file.

Set these optional limits in the environment or local `.env`. Environment variables take precedence.

| Variable | Default | Applies to |
|---|---:|---|
| `CONTEXT_REPOSITORY_BYTES` | 65536 | Repository JSON per request |
| `CONTEXT_EXAMPLES` | 3 | Maximum examples per category. Zero disables samples |
| `CONTEXT_INPUT_BYTES` | 262144 | Complete locally assembled input for each model call |
| `CONTEXT_PLANNING_BYTES` | 98304 | Additional ceiling for scope resolution, planning and decomposition |

Byte limits must be positive. ArchItera measures UTF-8 messages including prompts, feedback, tool history and available schemas or tool definitions. Provider formatting and tokenization vary, so these limits cannot guarantee a model's context window.

To fit a request, ArchItera drops optional strategic advice, examples and optional structural detail as needed. It preserves user constraints, dependencies and verified evidence. If required input still exceeds a limit, the stage stops before sending that request. Use `--debug` to see stage sizes, limits, compaction levels and omission counts. Adjust limits and resume with the original permissions. Unfinished stages rebuild context using current settings. Completed stages keep their saved results.

## Optional Android knowledge retrieval

From this checkout, install the `knowledge` extra and build the local index. The first sync fetches the configured Git sources and may download the embedding model. Rebuild from cached documents with `--from-cache` to skip fetching the Git sources.

```sh
uv sync --locked --extra knowledge
uv run --extra knowledge architera knowledge sync
uv run --extra knowledge architera knowledge sync --from-cache
```

Opt in per run after configuring your LLM provider.

```sh
uv run --extra knowledge architera roadmap ../my-app --with-knowledge
uv run --extra knowledge architera run ../my-app --focus "Checkout" --goal "Migrate to Jetpack Compose" --with-knowledge
```

The [source catalog](src/architera/rules/knowledge_sources.yaml) selects Markdown from [Android Agent Skills](https://github.com/android/skills) (official), [Agent Skills for Android](https://github.com/GuillemRoca/agent-skills-android) and [Android Ninja](https://github.com/Drjacky/claude-android-ninja) (community). Documents and the NumPy index live in `~/.cache/architera/knowledge` by default. Override this with `KNOWLEDGE_CACHE_DIR`. Sentence Transformers runs `sentence-transformers/multi-qa-MiniLM-L6-cos-v1` locally on CPU using its own model cache. Modernization commands require an existing index and cached model when retrieval is enabled for Android. They never sync or rebuild automatically.

- `roadmap` uses general architecture guidance for analysis and roadmap generation. `run` matches the focus and goal to up to two technical topics for planning and ticket refinement. Unmatched requests use architecture guidance. Source investigation still requires `--allow-source-access`.
- Retrieval runs once for detected Android projects. Keyword selection, path filters and section deduplication can miss relevant guidance. The cache reflects the last sync. Similarity does not establish applicability.
- Selected excerpts and attribution may reach the configured LLM. They are untrusted advice and cannot establish repository facts or grant access. Defaults are four chunks (`KNOWLEDGE_TOP_K`) and 12,000 UTF-8 bytes (`KNOWLEDGE_MAX_CONTEXT_BYTES`). Each request drops whole chunks as needed to preserve repository evidence and correction feedback.
- The private SQLite checkpoint stores the selected text with source revisions, paths, sections and licenses. `resume` reuses that selection without consulting the index. Available space can vary by stage and retry.

## Use the CLI

These examples use the source checkout. With the installed package, replace `uv run architera` with `architera`. Replace the example paths and repository names with repositories you have permission to analyze.

```sh
# Local snapshot or complete modernization plan
uv run architera scan ../my-app -o ./reports
uv run architera run ../my-app --focus "Checkout" --max-revisions 2 --allow-source-access

# Temporary shallow clones over HTTPS or SSH
uv run architera scan https://github.com/OWNER/REPO.git
uv run architera run ssh://git@github.com/OWNER/REPO.git --output ./reports
```

Both commands accept `-o` or `--output` and default to `.architera`. For `run`, `--max-revisions 0` keeps the initial evaluation and disables ticket revisions. The default is two revisions across up to five tickets. Use `--max-tickets` to change the ticket limit and `--no-supporting-changes` to restrict proposed changes to the primary scope. Use `--debug` for sanitized diagnostics.

### Example workflow output

Illustrative excerpt from a run with source access enabled.

```text
Planned changes: 2
Draft tickets: 2
Investigated tickets: 2
Refined tickets: 2
Individual evaluations passed: 2/2
Batch evaluation passed: True
Blocking errors: 0
Warnings: 0
```

### Resume an interrupted run

`run` creates a private directory with `run.json`, `snapshot.json` and a LangGraph `checkpoint.sqlite`. On failure, use the printed command if a checkpoint is available. After a process crash, pass the run directory directly. Repeat exactly the permissions granted on the original command.

```sh
architera resume .architera/Messenger/20261215T102030Z-a1b2c3d4
architera resume /private/reports/Messenger/20261215T102030Z-e5f60718 --allow-source-access --allow-structural-summary
```

Keep the original provider, model and temperature. API keys may rotate. ArchItera checks the local revision and scanned file hashes or fetches the original remote commit. Completed and manual-review outcomes are final. Use a new run to change the request or permissions.

Transient failures get up to two additional attempts by default. Set `LLM_MAX_RETRIES=0` to disable them. Recovery continues at a graph boundary. A request interrupted before its stage was saved can run again and incur another charge.

## Generated reports

Each `roadmap` or `run` creates `<output>/<repository-name>/<UTC-timestamp>-<8-hex-characters>/`. Start with `run.json` for the outcome and list of available files. Completed stages produce JSON and Markdown pairs except for the snapshot and run metadata.

| Report | Contents |
|---|---|
| `snapshot.json` | Local inventory and scanner results, including Kotlin and Java symbol metadata |
| `analysis`, `roadmap` | Strategic workflow only. Architecture findings, coverage decisions and long-term recommendations |
| `scope`, `plan` | Proposed change boundaries, read-only investigation files and scoped dependencies |
| `draft_tickets` | Ticket objectives, investigation questions and prerequisites |
| `investigations` | Findings and evidence references with raw evidence content omitted |
| `tickets`, `evaluation` | Specifications, review status, unresolved dependencies, individual and batch checks |
| `usage.json`, `usage.md` | Provider and model, token coverage, call and retry counts, timing and optional estimated cost |
| `run.json` | Status, request, ticket counts, revision history and exported filenames |

Ticket counts describe generation during this run. Implementation progress remains with your team. See [workflow outcomes](docs/architecture.md#workflow-outcomes) for partial results and exit codes.

### LLM usage and timing

`roadmap` and `run` print a usage summary and save `usage.json` and `usage.md` in the run directory. The reports group activity by workflow stage and, for investigation, refinement and individual evaluation, by ticket ID. Those groups overlap. Use `overall` for the run total. Batch evaluation belongs to its stage only.

- A **logical call** is one model invocation. Investigation turns, structured summaries, corrections and revisions each count when they invoke the model. Local tool execution and local embeddings consume no tracked LLM calls.
- A **provider attempt** is one execution at the provider wrapper, including each transport retry. Receiving a model response counts as a successful attempt even when parsing or validation subsequently fails. Internal provider processing is outside this measurement.
- `workflow_seconds` measures active graph execution across sessions, including retry waits and local work. It excludes scanning, setup, time between sessions and report export. `llm_seconds` sums invocation durations, excluding retry waits.

ArchItera records reported input, output, total, cached input, cache creation and reasoning tokens where available. Cache and reasoning details are breakdowns. Do not add them to the total. If the total is absent but both input and output are available, ArchItera sums them. Missing counts appear as `null` or **unknown**. Partial totals include only observed counts. Check `reported_attempts` for each field's coverage, especially after failures. No token counts are inferred from text length.

**Optional cost estimate.** Set both `LLM_INPUT_USD_PER_MILLION` and `LLM_OUTPUT_USD_PER_MILLION` in the environment or local `.env` to the applicable USD prices for your configured model. The estimate multiplies each token count by its rate, adds the results and divides by one million. It uses flat rates without separate cache discounts, tiers or fees. Missing rates or incomplete input/output coverage leave cost unknown. This estimate is independent of provider billing.

ArchItera saves aggregate counters and the original rates in the private SQLite checkpoint after each attempt. Resume adds only new attempts. Export retries reuse the saved totals. Runs started before tracking mark prior usage as unknown. Failed or interrupted runs publish available counters when possible. A sudden process exit may lose an in-flight attempt or the latest timing update. Usage tracking stores operational metadata only and sends no telemetry.

## Security and privacy

- `scan` uses no LLM. `roadmap` and `run` send repository name, schema version, file count, language aggregates, technology evidence paths, warnings, and available Git metadata to the provider. Android context can include module and source paths, dependencies, configuration, and UI, architecture, and test indicators. Later calls include generated artifacts and feedback.
- The initial context omits raw source files and inventory hashes. Structural summaries can reveal framework use, paths and line numbers across the repository during architecture assessment. The independent scoped workflow records the permission for resume checks but does not send this summary. Neither permission implies the other. With `--allow-source-access`, selected snippets can be sent during investigation, refinement and review. Filename exclusions cover common credential and signing files, but sensitive information can still appear in paths, extracted metadata, and reports. Review your provider's data policy before analyzing private code. Protect reports and debug output.
- Use Git credential helpers or SSH keys. Embedded HTTPS credentials, SSH passwords, URL queries, and fragments are rejected.
- Treat the entire run directory as confidential. SQLite and its sidecars are **unencrypted** and may hold source excerpts, tool evidence and model output. Metadata includes the local path or remote URL and your request. Resume only trusted runs. Keep custom output outside the analyzed tree, exclude it from Git and shared storage, and remove the whole directory when no longer needed. This repository ignores `.architera/`.

## Current limitations

- Android scanning uses heuristic static analysis. It can miss custom Gradle logic and misclassify code. ArchItera does not build the target, run its tests, measure coverage, or perform a security audit. Review all generated recommendations.
- Large projects may exceed model context limits. Checkpoints recover a single run. They do not track implementation progress or modify code.
- Persistent CLI runs require a local filesystem with POSIX locking and private permissions. Use direct paths without symlinks.

## Development checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

The suite runs offline without API credentials. Tests exercise the compiled scoped workflow with mocked models. They cannot establish the accuracy of live recommendations.

## License

ArchItera is released under the [MIT License](https://github.com/ElenaIbr/architera/blob/main/LICENSE).
