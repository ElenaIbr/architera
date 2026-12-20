# ArchItera — AI-assisted modernization planning for Android

[![CI](https://github.com/ElenaIbr/architera/actions/workflows/ci.yml/badge.svg)](https://github.com/ElenaIbr/architera/actions/workflows/ci.yml)

Android development has always been fast-changing. Approaches to building UI have shifted, Clean Architecture and best practices on Android have gradually taken shape, and UI and UX expectations have evolved.

But existing apps don’t always keep up. Before making changes, even with a coding agent, you often need to study the project in detail and work out a migration plan.

I built ArchItera to help with that preparation. It helps me understand the codebase, plan the changes and turn them into engineering tickets.

Tickets can include code references, dependencies, investigation questions, and verification steps. You can review them and pass them to a coding agent.

The current MVP focuses on Android. ArchItera leaves your application unchanged.

[Architecture](docs/architecture.md) · [Development roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md)

## Quick Start

**ArchItera 2.0.0 is in preparation.** These examples use the source checkout. The currently published [PyPI package](https://pypi.org/project/architera/) is 0.2.1 and has a different command set.

### Install from source

Install Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and Git. Clone the development branch and install the locked dependencies.

```sh
git clone --branch feature/strategic-modernization https://github.com/ElenaIbr/architera.git
cd architera
uv sync --locked
uv run architera --help
```

To use the published package separately, run `uv tool install architera` or `pip install architera`. Check `architera --help` for the installed commands. The rest of this guide uses `uv run` from the checkout.

### Configure your provider

Choose a [provider and model](#configure-a-model-for-run-and-roadmap) with structured output and tool calling. For example, put these settings in a private, untracked `.env` in the checkout, replacing the placeholder with your own key.

```dotenv
LLM_PROVIDER=google_genai
LLM_MODEL=gemini-3.5-flash-lite
GOOGLE_API_KEY=replace_with_your_private_key
```

### Scan locally

Replace `../my-app` with the path to your Android project. This step works without credentials or an LLM.

```sh
uv run architera scan ../my-app
```

Review `.architera/my-app-snapshot.json` before sending repository metadata to a provider.

### Plan a change with source investigation

Choose a focus that exists in your application. The following command sends the request, selected repository metadata and generated artifacts to your provider. Use `--allow-source-access` only if you may also send selected source excerpts from the permitted scope.

```sh
uv run architera run ../my-app --focus "Checkout" --goal "Improve unit testability" --allow-source-access
```

Open `run.json` in the printed run directory to check the outcome and available reports. Start with `plan.md`, then review `tickets.md` alongside `evaluation.md` when available. Without source permission, a run that produces drafts stops at `draft_tickets.md` with `source_access_required` and exit code 2.

For a repository-wide assessment instead, run `uv run architera roadmap ../my-app` and open `analysis.md` and `roadmap.md`. You can use either workflow independently.

## Tried on a real app: Notes

**[Notes 2.0 — screenshots and release](https://github.com/ElenaIbr/Notes/releases/tag/2.0.0?utm_source=chatgpt.com)**

I used ArchItera to plan the modernization of my [old Android notes app](https://github.com/ElenaIbr/Notes/tree/modernization/clean-architecture). The project could no longer sync in my current Android Studio and still used XML layouts, a RecyclerView adapter, and direct SQLite access.

I started with the build. Once it worked again, I asked ArchItera to plan the architecture and UI migration. Both scoped runs used Google Gemini (`gemini-3.5-flash-lite`) with local Android retrieval. Both ended with `human_review_required`.

### Experiment inputs

I ran these commands from the ArchItera checkout. I've replaced my local repository path with `../Notes`. Repeating them requires the [knowledge extra and a synchronized index](#optional-android-knowledge-retrieval).

**Planning run 1 — Build restoration**

Run `20261219T184406Z-daf03190` generated four tickets.

```sh
uv run --extra knowledge architera run ../Notes \
  --focus "Application architecture" \
  --goal "The project currently fails to sync in Android Studio because its Android Gradle Plugin is unsupported. Restore a working build and propose an incremental migration toward Clean Architecture, preserving existing functionality and keeping the structure appropriate for a small notes app." \
  --with-knowledge \
  --allow-source-access
```

**Planning run 2 — Architecture and UI migration**

Run `20261219T191810Z-6abea46e` requested up to eight tickets and generated five.

```sh
uv run --extra knowledge architera run ../Notes \
  --focus "Entire Notes application: architecture and UI" \
  --goal "The build has been restored. Plan an incremental refactoring of the entire app into presentation, domain, and data layers, and migrate existing XML screens to Jetpack Compose. Separate note and image persistence into local data sources behind repository interfaces. Move business logic out of Activities and UI components. Preserve existing notes, image attachments, navigation, and user-visible functionality. Keep the architecture appropriate for a small app; do not introduce unnecessary modules or abstractions. Produce concrete implementation tickets covering the migration, rather than only investigation or preparation tasks." \
  --max-tickets 8 \
  --with-knowledge \
  --allow-source-access
```

### What the second run produced

Only the Compose setup ticket was ready for review. The batch did not pass evaluation. The report distinguishes the specification's status from the outcome of individual evaluation and from dependencies that prevent review.

| Ticket | Specification | Individual evaluation | Review outcome |
|---|---|---|---|
| 1. Compose setup | `ready` | Passed | Ready for review |
| 2. SQLite repository | `blocked` | Failed | Refinement omitted required constraints and exclusions |
| 3. Domain boundaries | `needs_investigation` | Passed | Blocked by ticket 2 |
| 4. Notes list | `needs_investigation` | Failed | Blocked by ticket 3 |
| 5. Editor and viewer | `needs_investigation` | Failed | Blocked by tickets 3 and 4 |

`needs_investigation` is an expected outcome. Ticket 3 passed individual evaluation because investigating the domain boundaries was useful work in itself. Ticket 2 was different. Its generated specification failed validation, so ArchItera kept the evidence and reported the blockers.

<details>
<summary>Evaluation observations</summary>

The semantic reviewer flagged implementation steps alongside open questions in tickets 4 and 5. ArchItera's [validation rules](src/architera/ticket/refinement_validator.py) allow evidence-backed steps in a partial implementation ticket. The reviewer even suggested `in_progress`, which is outside the [supported statuses](src/architera/models/ticket/refined.py). These judgments needed human review.

</details>

### From planning to implementation

I passed the tickets to Codex in Android Studio one at a time and ran builds and tests between stages. In my IDE session, Codex also used Google's [XML-to-Compose migration skill](https://github.com/android/skills/tree/main/jetpack-compose/migration/migrate-xml-views-to-jetpack-compose). ArchItera had separately retrieved an excerpt from that skill's XML layout reference for the second planning run. The two tools could draw on the same guidance while doing different work.

The five implementation commits span both planning runs. The first restored the build. The other four cover work from the second run, with no separate commit for the domain investigation.

| Phase | Change | Commit |
|---|---|---|
| 1 | Restore Android build with updated Gradle and AGP | [34bbaf3](https://github.com/ElenaIbr/Notes/commit/34bbaf3) |
| 2 | Configure Jetpack Compose | [04156ab](https://github.com/ElenaIbr/Notes/commit/04156ab) |
| 3 | Encapsulate SQLite access behind a repository | [11b8805](https://github.com/ElenaIbr/Notes/commit/11b8805) |
| 4 | Migrate notes list to Jetpack Compose | [6a16ee2](https://github.com/ElenaIbr/Notes/commit/6a16ee2) |
| 5 | Migrate the editor to Compose and retain the XML image viewer | [840ee21](https://github.com/ElenaIbr/Notes/commit/840ee21) |

The list and editor now use Compose, Material 3 and ViewModels. SQLite remains behind a repository. The editor displays an image preview, but opening it still launches [the existing XML-based viewer](https://github.com/ElenaIbr/Notes/blob/840ee21/app/src/main/java/com/example/notes/ui/ImageActivity.kt#L21). Ticket 5 below preserves the original, broader proposal.

### Additional changes I requested

After those migration phases, I requested further [UI refinements](https://github.com/ElenaIbr/Notes/commit/272fb4b), [Coil thumbnails in note cards](https://github.com/ElenaIbr/Notes/commit/86869aa) and [autosave when the editor pauses](https://github.com/ElenaIbr/Notes/commit/0b68264). [Spotless formatting](https://github.com/ElenaIbr/Notes/commit/4ceb1c1) and [Android 16 compatibility work](https://github.com/ElenaIbr/Notes/commit/98b134f) also came later. These were follow-up changes outside the original generated migration tickets.

### Original ticket excerpts

Expand the five excerpts from the second run to compare the proposed work with the implementation. Status labels here refer to the specification. The full reports also include scope, evidence references, constraints, risks and findings.

<details>
<summary><strong>Ticket 1 — Configure Jetpack Compose and Build Toolchain</strong></summary>

**Status:** `ready`

**Description**

Configure Jetpack Compose and build toolchain in the module-level build file to establish the foundation for migrating existing XML layouts and UI components to Jetpack Compose.

**Acceptance criteria**

- app/build.gradle includes compose = true within the buildFeatures block.
- app/build.gradle includes Jetpack Compose BOM and UI toolkit dependencies.

</details>

<details>
<summary><strong>Ticket 2 — Encapsulate Local Database Access in Data Layer Repositories</strong></summary>

**Status:** `blocked`

**Description**

Refactor SQLite helper, manager classes, and data definitions into dedicated data sources and repository implementations.

**Acceptance criteria**

None.

**Reported blockers**

- Ticket refinement failed validation. Review the draft and source evidence.
- Specification omits required constraints.
- Specification omits required exclusions.

</details>

<details>
<summary><strong>Ticket 3 — Implement Domain Models and Use Cases</strong></summary>

**Status:** `needs_investigation`

**Description**

Investigate and define the domain model boundaries and determine whether lightweight use cases or simple validation rules should be extracted from activities for note management.

**Acceptance criteria**

- The scope of domain model refactoring and validation requirements is thoroughly researched and documented.
- Open questions regarding validation rules and lightweight use cases are answered.

</details>

<details>
<summary><strong>Ticket 4 — Migrate MainActivity to Jetpack Compose Presentation Layer</strong></summary>

**Status:** `needs_investigation`

**Description**

Migrate MainActivity from XML layouts, RecyclerView, and NoteListAdapter to a modern Jetpack Compose presentation layer driven by a ViewModel, supported by adding Compose dependencies to build.gradle.

**Acceptance criteria**

- Open questions regarding ViewModel state integration and Compose dependencies are fully addressed.
- Verify that the application builds successfully with Jetpack Compose enabled.

**Testing requirements**

- Verify that existing instrumented and unit tests build and pass successfully.

</details>

<details>
<summary><strong>Ticket 5 — Migrate NoteActivity and ImageActivity to Jetpack Compose Screens</strong></summary>

**Status:** `needs_investigation`

**Description**

Refactor NoteActivity and ImageActivity into Jetpack Compose screens supported by ViewModels, separating UI from persistence and migrating XML-based layouts and workflows into declarative Compose UI.

**Acceptance criteria**

- Full source investigation of NoteActivity, ImageActivity, IntentConstants, and AndroidManifest is completed
- All open questions regarding image attachments and intent extras are resolved

</details>

## Key features

- **Repository snapshots** — Scan local directories and remote Git repositories without an API key.
- **Structural source analysis** — Extract Kotlin and Java declarations, imports, architectural components, and potential dependency relationships using Tree-sitter.
- **Architecture assessment** — Evaluate 20 architecture areas using deterministic repository evidence and structured LLM output.
- **Scoped modernization planning** — Generate a focused plan of dependency-ordered changes from a request.
- **Read-only investigation** — Collect evidence from permitted source files with explicit authorization.
- **Evidence-grounded engineering tickets** — Generate implementation steps, acceptance criteria, testing requirements, and supporting evidence.
- **Evaluation-driven refinement** — Combine deterministic validation, semantic evaluation, and bounded revision cycles.
- **Persistent workflow recovery** — Save workflow checkpoints locally and resume interrupted runs without restarting completed stages.
- **LLM resilience** — Classify provider failures, retry transient errors, and provide actionable recovery instructions.
- **Multi-provider support** — Configure Google Gemini, OpenAI, or Anthropic using your own API credentials.
- **Human-in-the-loop review** — Produce actionable JSON and Markdown reports without modifying the analyzed repository.

## Architecture

Both commands scan first and assemble context separately for each model call. Dotted arrows show optional guidance. SQLite checkpoints let an interrupted run continue from the last saved boundary. See [workflow details](docs/architecture.md#workflow-and-state) and [recovery instructions](#resume-an-interrupted-run).

### Strategic workflow — `roadmap`

```mermaid
flowchart TD
    S[Scan repository] --> A[Assemble context and assess]
    S -. Android retrieval .-> K[General guidance]
    K -.-> A
    A --> C{Coverage valid?}
    C -->|Correct within limit| A
    C -->|Yes| R[Build and validate roadmap]
    K -.-> R
    R -->|Bounded correction| R
    R -->|Valid| E[Export strategy for review]
    C -->|Exhausted| F[Stop and retain checkpoint]
    R -->|Exhausted| F
    F -. If recoverable .-> Resume[Resume unfinished stage]
```

### Scoped workflow — `run`

```mermaid
flowchart TD
    S[Scan repository] --> Q[Resolve scope from request]
    S -. Android retrieval .-> K[Topic guidance]
    K -.-> P[Assemble context and validate plan]
    Q -->|Usable scope| P
    Q -->|Unresolved| E[Export available reports]
    P -->|No work| E
    P -->|Changes| D[Create and validate drafts]
    D --> A{Source access?}
    A -->|No| E
    A -->|Yes| I[Investigate permitted files]
    I --> R[Refine and validate ticket]
    K -.-> R
    R --> V[Evaluate tickets then batch]
    V -->|Next ticket or reinvestigate| I
    V -->|Revise within budget| R
    V -->|Ready or review needed| E
    Resume[Resume from SQLite] -. If only export remains .-> E
```

Revisions share a bounded budget. When further work needs a decision, the reports preserve partial results for human review.

## AI engineering design

| Decision | How it works |
|---|---|
| Ground analysis in repository evidence | Deterministic scanners run before inference. The model receives selected metrics and evidence paths and can flag areas that need investigation. |
| Validate model outputs | Pydantic schemas define each response. Python checks assessment coverage, cross-references, and dependency cycles. |
| Respect the requested scope | Scoped planning runs independently of the global roadmap. Scoped dependencies determine ticket order. Supporting files can provide read-only context. |
| Bound retries and revisions | LangGraph routes targeted feedback to refinement or reinvestigation. Tickets share a default budget of two revisions. Independent work can continue after a ticket needs review. |
| Combine deterministic and semantic evaluation | Python checks required content and existing file paths. A model reviews ticket quality. A favorable model review cannot override a blocking validation error. |
| Keep providers interchangeable | A shared LangChain chat model interface lets each stage request structured output independently of the configured provider. |
| Keep humans in control | A batch reaches `ready_for_review` when all tickets are ready, evaluations pass and no tickets or revisions remain pending. Engineers decide what to implement. |
| Persist workflow state | SQLite-backed LangGraph checkpoints allow interrupted runs to resume from saved graph boundaries. |
| Handle provider failures | Transient LLM errors trigger bounded retries with backoff. Exhausted retries produce actionable recovery instructions. |

## Stack

| Component | Technology |
|---|---|
| CLI | Python 3.12+, Typer, Rich |
| Structured model responses and configuration | Pydantic, Pydantic Settings |
| LLM integration | LangChain; Google Gemini, OpenAI, Anthropic |
| Workflow orchestration | LangGraph |
| Kotlin and Java source analysis | Tree-sitter |
| Optional Android retrieval | Sentence Transformers, local NumPy index |
| Checkpoints and recovery | SQLite |
| Development tools | uv, pytest, Ruff |

## Prompting

The [system prompts](src/architera/prompts/) separate architecture assessment, roadmap generation and scoped work. Structured artifacts use Pydantic schemas. Investigation uses tool calls followed by a structured summary. Corrections can include the previous response and validation feedback.

Optional Android guidance goes to architecture analysis and roadmap generation or to scoped planning and ticket refinement. It cannot grant access or establish repository facts. See [context budgets](docs/architecture.md#context-budgets) and [ticket status and review](docs/architecture.md#ticket-status-and-review).

## Configure a model for `run` and `roadmap`

**Bring your own key (BYOK).** The CLI runs locally and uses your API credentials to contact the selected LLM provider directly. ArchItera operates no hosted backend and does not manage your credentials.

`roadmap`, `run` and `resume` require an explicit provider, model and matching API key. Help, `scan` and `knowledge sync` need no LLM credentials. The CLI checks configuration before cloning or scanning. Keys never select a provider. Environment variables override the working directory’s private [`.env`](.env.example). Use a trusted directory and keep credentials out of Git.

For example, set these in your shell with the matching key supplied by your secret manager. Change `LLM_MODEL` to select another model without editing code.

```sh
export LLM_PROVIDER=openai
export LLM_MODEL=gpt-4.1-mini
```

Alternatively, use a local `.env`. Model names here and in the table are examples. The temperature, timeout and retry count shown below are defaults.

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

Gemini was verified with the v0.1.0 package. The [Notes experiment](#experiment-inputs) used a later development checkout with `gemini-3.5-flash-lite`. Scoped investigation also requires a model that supports tool calling.

When switching providers, also set `LLM_MODEL` to a compatible model that supports structured output. Only the selected provider needs a key. The timeout is in seconds. Provider retries are separate from workflow corrections. Model calls may incur charges.

## Optional Android knowledge retrieval

From this checkout, install the `knowledge` extra and build the local index. The first sync fetches the configured Git sources and may download the embedding model.

```sh
uv sync --locked --extra knowledge
uv run --extra knowledge architera knowledge sync
```

To rebuild later from cached documents without fetching the Git sources again, use the cache option.

```sh
uv run --extra knowledge architera knowledge sync --from-cache
```

Opt in per run after configuring your LLM provider.

```sh
uv run --extra knowledge architera roadmap ../my-app --with-knowledge
uv run --extra knowledge architera run ../my-app --focus "Checkout" --goal "Migrate to Jetpack Compose" --with-knowledge
```

The [source catalog](src/architera/rules/knowledge_sources.yaml) selects Markdown from three repositories.

| Source | Maintainer category |
|---|---|
| [Android Agent Skills](https://github.com/android/skills) | Official |
| [Agent Skills for Android](https://github.com/GuillemRoca/agent-skills-android) | Community |
| [Android Ninja](https://github.com/Drjacky/claude-android-ninja) | Community |

Documents and the NumPy index live in `~/.cache/architera/knowledge` by default. Override this with `KNOWLEDGE_CACHE_DIR`. Sentence Transformers runs `sentence-transformers/multi-qa-MiniLM-L6-cos-v1` locally on CPU using its own model cache. Modernization commands require an existing index and cached model when retrieval is enabled for Android. They never sync or rebuild automatically.

- `roadmap` uses general architecture guidance for analysis and roadmap generation. `run` matches the focus and goal to up to two technical topics for planning and ticket refinement. Unmatched requests use architecture guidance. Source investigation still requires `--allow-source-access`.
- Retrieval runs once for detected Android projects. Keyword selection, path filters and section deduplication can miss relevant guidance. The cache reflects the last sync. Similarity does not establish applicability.
- Selected excerpts and attribution may reach the configured LLM. They are untrusted advice and cannot establish repository facts or grant access. Defaults are four chunks (`KNOWLEDGE_TOP_K`) and 12,000 UTF-8 bytes (`KNOWLEDGE_MAX_CONTEXT_BYTES`). Each request drops whole chunks as needed to preserve repository evidence and correction feedback.
- The private SQLite checkpoint stores the selected text with source revisions, paths, sections and licenses. `resume` reuses that selection without consulting the index. Available space can vary by stage and retry.

## Use the CLI

These examples use the source checkout. Replace the example paths and repository names with repositories you have permission to analyze.

```sh
# Local snapshot, global strategy or scoped plan
uv run architera scan ../my-app -o ./reports
uv run architera roadmap ../my-app --allow-structural-summary -o ./reports
uv run architera run ../my-app --focus "Checkout" --max-revisions 2 --allow-source-access

# Temporary shallow clones over HTTPS or SSH
uv run architera scan https://github.com/OWNER/REPO.git
uv run architera run ssh://git@github.com/OWNER/REPO.git --output ./reports
```

All three commands accept `-o` or `--output` and default to `.architera`. For `run`, `--max-revisions 0` keeps the initial evaluation and disables ticket revisions. The configurable defaults are five tickets and two revisions shared by the batch. Use `--max-tickets` to change the ticket limit and `--no-supporting-changes` to restrict proposed changes to the primary scope. Use `--debug` for sanitized diagnostics.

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

Both `run` and `roadmap` create a private directory with `run.json`, `snapshot.json` and a LangGraph `checkpoint.sqlite`. On failure, use the printed command if a checkpoint is available. After a process crash, pass the run directory directly. Replace the sample paths below with the actual directory. From a source checkout, prefix the printed command with `uv run`.

```sh
# Strategic run that authorized structural summaries
uv run architera resume .architera/my-app/20261220T102030Z-a1b2c3d4 --allow-structural-summary

# Scoped run that authorized source investigation
uv run architera resume ./reports/my-app/20261220T112030Z-e5f60718 --allow-source-access
```

Repeat `--allow-source-access` and `--allow-structural-summary` only where originally granted. Omit `--with-knowledge` because the checkpoint holds the original selection. Keep the original provider, model and temperature. API keys may rotate. ArchItera checks the local revision and scanned file hashes or fetches the original remote commit. Completed and manual-review outcomes are final. Use a new run to change the request or permissions.

A draft-only `source_access_required` result is terminal. Start a new authorized run to investigate. Checkpoints created by 0.2.1 require that compatible release. See [recovery boundaries](docs/architecture.md#recovery-boundaries).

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

The CLI also prints a usage summary. See [LLM usage and timing](docs/architecture.md#llm-usage-and-timing) for partial token counts, optional pricing, retries and resume accounting.

## Security and privacy

- `scan` uses no LLM. `roadmap` and `run` send repository name, schema version, file count, language aggregates, technology evidence paths, warnings, and available Git metadata to the provider. Android context can include module and source paths, dependencies, configuration, and UI, architecture, and test indicators. Later calls include generated artifacts and feedback.
- Android scans use Tree-sitter locally. Initial context omits raw source files and inventory hashes. Only `roadmap --allow-structural-summary` may send repository-wide structural statistics and sample locations. Scoped runs record that permission for recovery checks.
- Separately, `run --allow-source-access` permits selected source snippets during investigation, refinement and individual review. Neither flag grants the other permission. Filename exclusions cover common credential and signing files, but paths, metadata and reports can still contain sensitive information. Review your provider's data policy and protect reports and debug output.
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

The suite runs offline without API credentials. Tests exercise both compiled workflows with mocked models. They cannot establish the accuracy of live recommendations.

## License

ArchItera is released under the [MIT License](https://github.com/ElenaIbr/architera/blob/main/LICENSE).
