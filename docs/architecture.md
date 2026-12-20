# ArchItera architecture

[README](../README.md) · [Development roadmap](roadmap.md)

ArchItera 2.0.0 is in preparation. The Android MVP exposes two independent planning workflows. `roadmap` assesses the repository and proposes a global strategy. `run` starts with a modernization request and produces scoped work for human review. Neither workflow modifies the application.

`scan` creates a local snapshot without an LLM. `knowledge sync` prepares an optional Android guidance index. `resume` continues a compatible interrupted workflow.

## Repository map

[pyproject.toml](../pyproject.toml) defines the `architera` entry point, Python requirements, dependencies, and test and lint settings. `uv.lock` records dependency resolution. The package lives under [src/architera](../src/architera/).

| Path inside the package | Responsibility |
|---|---|
| [cli.py](../src/architera/cli.py) | Typer commands, output directories, summary, and exit codes |
| [repository/](../src/architera/repository/) | Validate sources and manage temporary clones |
| [scanners/common/](../src/architera/scanners/common/) | Git metadata, file inventory, language statistics, technology rules |
| [scanners/android/](../src/architera/scanners/android/) | Specialized static analysis coordinated by `scan_android` |
| [models/](../src/architera/models/) | Pydantic contracts for snapshots, generated artifacts, and validation |
| [rules/](../src/architera/rules/) and [prompts/](../src/architera/prompts/) | Bundled YAML detection rules and catalog, Markdown system prompts |
| [context/](../src/architera/context/) | Select and serialize repository information for model calls |
| [llm/](../src/architera/llm/) | Provider settings, chat model construction, transport retries and usage accounting |
| [knowledge/](../src/architera/knowledge/) | Source synchronization, token-aware chunking, local indexing and retrieval |
| [analysis/](../src/architera/analysis/) | Load assessment catalog and validate analysis coverage |
| [roadmap/](../src/architera/roadmap/) | Generate the strategic roadmap and prioritize supplied initiatives |
| [planning/](../src/architera/planning/) | Resolve scope and validate the scoped plan |
| [codebase/](../src/architera/codebase/) and [investigation/](../src/architera/investigation/) | Enforce read-only access and collect bounded evidence |
| [ticket/](../src/architera/ticket/) and [evaluation/](../src/architera/evaluation/) | Generate, check, and revise ticket batches |
| [workflow/](../src/architera/workflow/) | LangGraph construction, state, nodes, routing |
| [export/](../src/architera/export/) | JSON serialization, Markdown rendering, and run metadata |

[tests/](../tests/) mirrors the main components. [tests/fixtures/](../tests/fixtures/) holds a related set of exported Android artifacts for offline regression tests.

## From repository to model context

Both workflows call the same scanner. The full snapshot stays local. The CLI can also select Android guidance once before graph execution. Each model stage assembles its own view of the inputs. See the [strategic and scoped execution paths](#workflow-and-state).

### Source resolution and inventory

[resolve_repository](../src/architera/repository/resolver.py) expands and resolves a local directory or shallow-clones an HTTPS or SSH URL with Git into a temporary directory. The clone has depth one and a 300-second timeout. For `run`, the checkout remains available through investigation and export. The context manager cleans up the clone on exit, including on failure.

[scan_repository](../src/architera/scanners/repository.py) collects branch, commit SHA, and dirty status when the source is a Git root. A detached checkout can lack a branch and an initial repository can lack a commit.

1. At a Git root, `git ls-files --cached --others --exclude-standard -z` supplies tracked and non-ignored untracked paths. Elsewhere, filesystem traversal prunes selected build, cache, dependency, and tool directories. The fallback does not interpret Git ignore rules.
2. [File discovery](../src/architera/scanners/common/files.py) filters sensitive filenames, skips symlinks and paths resolving through symlinks, deduplicates, and sorts. Unreadable inventory files produce warnings.
3. The scanner streams files in 64 KiB chunks for SHA-256 and size. Pygments infers language from filenames. For recognized files, the scanner counts lines and suppresses language and line counts when it encounters null bytes.
4. Language totals aggregate file counts, lines, and bytes. [Technology rules](../src/architera/rules/technologies.yaml) match filenames or path patterns and retain supporting paths. A matching file is evidence of a technology, with no guarantee of active use.

The inventory reflects the working tree. A commit SHA alone cannot reproduce uncommitted changes or untracked files.

### Android specialization

Detection of `AndroidManifest.xml` enables [scan_android](../src/architera/scanners/android/scanner.py). It discovers modules first and reuses the inventory across six passes.

| Scanner | Evidence and assumptions |
|---|---|
| Modules | Conventional Gradle build files define candidate modules. The nearest enclosing module owns each file. Explicit plugins, manifests, Kotlin and Java counts describe each module. |
| Dependencies | Regex matching extracts project references, external coordinates, and catalog aliases. Comment filtering and recognized configuration names reduce unrelated matches. |
| UI | XML layouts, Compose, Activities, Fragments, custom views, and binding indicators. Recognized test source sets are excluded. |
| Architecture | Kotlin and Java syntax facts, conventional naming hints, possible dependency matches and component-level indicators. |
| Testing | [Source-set and framework rules](../src/architera/rules/android/testing.yaml) classify unit and instrumentation tests and identify frameworks. File counts do not measure executed coverage. |
| Configuration | Static Gradle settings, wrapper and plugin versions, SDK levels, JVM targets, build features, types, and flavors. Malformed TOML and unsupported catalog structures can produce warnings while scanning continues. |

These are heuristics. The scanner does not invoke Gradle, resolve the full dependency graph, compile application code, or execute tests. Convention plugins, custom configurations, and unusual source sets can change the meaning of the observed evidence. Other platforms receive generic scanning only.

### Structural source analysis

The Android scanner assigns each production `.kt` and `.java` file to its nearest Gradle module. For an Android tree without Gradle modules, `<unassigned>` groups local evidence. UI and architecture share one bounded production read in the combined scan. Test source sets use the existing testing rules.

1. [Local access](../src/architera/codebase/access.py) checks repository-relative paths, sensitive names, regular file status, hard links and byte limits. Descriptor-relative opens reject symlinks at every level. Unsupported platforms skip these reads. No Android SDK, compilation or build execution is involved.
2. [Tree-sitter extraction](../src/architera/scanners/source/structure.py) records identifier paths, declared types, annotations, receivers, selected calls and one-based line ranges. The [fact schema](../src/architera/models/source.py) excludes expression bodies, initializer values and comments. Kotlin supertype entries share the `base` label because syntax alone cannot always distinguish an interface from a superclass.
3. [Android analysis](../src/architera/scanners/android/architecture.py) retains conventional file lists as hints. Package facts preserve original names. Normalized layer hints group `ui` with `presentation`. A `domain` directory establishes no isolation guarantee.
4. [Coupling analysis](../src/architera/scanners/android/coupling.py) indexes top-level names and considers explicit imports, aliases, same-package declarations and wildcard candidates. A unique local match is a candidate. Imported, qualified, ambiguous and unresolved references remain distinct. Import counts are separate from component indicators because imports may be unused.

For example, a `ChatManager` extending a lifecycle ViewModel and using Room and Firebase can show presentation, persistence and networking signals together. A Java `new` expression records explicit construction. An uppercase Kotlin call could be a factory. Constructor parameters and nested calls can suggest manual wiring. None of these observations proves an architectural violation. The existing investigation agent can check relevant hypotheses when source access is authorized.

| Limit | Behavior |
|---|---|
| 128 KiB per production file | Oversized, binary, invalid UTF-8 or inaccessible files are skipped. This also limits UI source detection |
| 0.5 seconds per file, 40,000 visited nodes, 256 facts | Cooperative parsing and extraction limits. A limited tree can retain partial evidence |
| 5,000 parse attempts or 100,000 facts per scan | Additional eligible files count as skipped. Inventory order can bias coverage |
| 12 modules, two sample paths per module, four indicator lines per sample, 12,000 serialized bytes | Applies to the optional structural summary only. Other existing context sections have separate sizes |

Inspect `android.architecture.modules` in `snapshot.json`. Coverage counts distinguish `parsed`, `partial` (syntax recovery), `limited`, `failed` and `skipped`. Warnings omit parser exception text. The trees cannot resolve runtime dispatch, Gradle variants, all generic types, generated code or transitive dependencies. Missing evidence is inconclusive.

### Snapshot and disclosure boundary

[RepositorySnapshot](../src/architera/models/snapshot.py) uses schema version `1.0`. It stores repository identity, UTC scan time, optional Git metadata, inventory, language totals, technology evidence, optional Android results, and warnings.

[build_repository_context](../src/architera/context/builder.py) selects a smaller representation. `build_context_json` serializes it as compact JSON. The table describes the initial metadata context.

| Information | Local snapshot | Model context |
|---|---|---|
| Repository name, schema version, warnings | Yes | Identity, warning counts and optional samples |
| Scan timestamp | Yes | Omitted |
| Branch, commit SHA, dirty status | When available | When available |
| Per-file inventory, sizes, line counts, hashes | Yes | Inventory omitted. File count and language aggregates retained |
| Technology names, categories, evidence paths | Yes | Technologies, evidence counts and optional sample paths |
| Android modules, plugins, dependencies, build configuration | When detected | Yes, including relevant paths and extracted values |
| Android UI, architecture, and test metrics | When detected | Stage-specific module indicators, exact category counts and bounded examples |
| Detailed syntax facts, owners and dependency candidates | Yes | Omitted |
| Repository-wide structural statistics and sample locations | Derived locally | Only with `--allow-structural-summary` |
| Raw source-file bodies | No | No |

`--allow-structural-summary` permits an aggregate summary for the strategic architecture assessment only. It includes coverage, declaration and framework counts, layer hints, possible coupling, reference match counts and example paths with line numbers. It excludes symbol names, import lists and source excerpts. Derived findings can inform the global roadmap. Scoped runs record this flag for recovery checks and never send the structural summary. `--allow-source-access` separately authorizes investigation inside the resolved scope. Both default to false and `run.json` records both settings. Protect snapshots because local symbol names and paths can be confidential.

Corrections can include previous model output. With `--allow-source-access`, tool results and selected source snippets can reach the provider during investigation, refinement and individual review.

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

### Optional Android retrieval

[Knowledge synchronization](../src/architera/knowledge/sync.py) fetches selected Markdown at specific Git revisions. The chunker checks headings and content against the embedding tokenizer's sequence limit. Local CPU embeddings and chunk metadata form a persistent NumPy index. See [setup, sources and cache settings](../README.md#optional-android-knowledge-retrieval).

For a new Android run with `--with-knowledge`, the CLI opens the cached model and index after scanning. A missing or incompatible cache stops setup. The [query builder](../src/architera/knowledge/query.py) selects general architecture guidance for `roadmap`. For `run`, it ranks keyword matches from the focus and goal, selects up to two topics and defaults to architecture. The retriever filters paths and ranks normalized vectors by similarity. The [context builder](../src/architera/knowledge/context.py) interleaves topics, deduplicates by source, path and section, and bounds the serialized selection by chunk count and UTF-8 bytes.

Analysis and global roadmap generation share the strategic selection. Scoped planning and ticket refinement share the scoped selection. Resolution, decomposition, investigation, evaluation and deterministic validators receive no retrieved sections. Each request first fits its repository inputs and corrections, then adds the external guidance prompt and as many complete entries as fit. It can omit all guidance. The [system instructions](../src/architera/prompts/external_knowledge.md) treat documentation as untrusted advice. Documents cannot establish repository facts, authorize tools or expand scope.

## Model integration and contracts

[LLMSettings](../src/architera/llm/config.py) reads environment variables and an optional working-directory `.env`. [create_llm](../src/architera/llm/factory.py) resolves the selected provider's `SecretStr` credential and calls LangChain's `init_chat_model`. A caller may inject a `BaseChatModel` instead. The workflow shares one client across stages, using `with_structured_output` for Pydantic responses and `bind_tools` for investigation.

Set both provider and model explicitly. Shell variables override the working-directory `.env`. Temperature defaults to 0.0 in the allowed range 0–1, timeout to 60 seconds, and provider retries to 2. See [configuration and live verification status](../README.md#configure-a-model-for-run-and-roadmap).

Bundled system prompts describe each task. Human messages carry labeled data sections. The prompts direct the model to treat repository data as untrusted and express uncertainty when evidence is insufficient. Pydantic enforces response structure. Cross-artifact checks enforce relationships that a single schema cannot validate.

### Architecture assessment

[ArchitectureAnalyzer](../src/architera/analysis/analyzer.py) submits the repository context and [assessment catalog](../src/architera/rules/architecture_areas.yaml). The 20 required areas cover:

- Build infrastructure, programming languages, dependency management, application architecture, and modularization.
- Dependency injection, UI architecture, navigation and state management, networking, and persistence.
- Concurrency, error handling, testing, security and privacy, and performance.
- CI/CD, code quality, observability, documentation, and platform compatibility.

`ArchitectureAnalysis` includes assessments, findings, strengths, risks, modernization opportunities, and limitations. Assessment statuses are `healthy`, `needs_improvement`, `requires_investigation`, and `not_applicable`.

The analyzer checks nonblank, unique area IDs, required catalog coverage, and exact names for known IDs. Additional technology-specific areas are allowed. Completeness is mechanically verifiable. The accuracy of a finding still depends on evidence and review.

### Advisory roadmap

[RoadmapGenerator](../src/architera/roadmap/generator.py) combines context and analysis. [ModernizationRoadmap](../src/architera/models/roadmap/roadmap.py) contains objectives, phases, initiatives, coverage decisions, assumptions, risks, and success criteria.

- Phase IDs and initiative IDs must each be unique. Dependency references must exist and cannot point to the same initiative. Python's `TopologicalSorter` rejects cycles.
- Coverage IDs must match the assessed area IDs exactly, including additional areas. Each entry needs a rationale. Every referenced initiative must exist, every included area must reference work, and every initiative must appear in coverage.

[ScopeResolver](../src/architera/planning/resolver.py) starts candidate discovery from the requested focus, then the goal. The independent CLI workflow supplies no roadmap. A programmatic caller supplying a roadmap can use [InitiativePrioritizer](../src/architera/roadmap/prioritizer.py) as a fallback when both fields are absent. This suggestion does not require the plan to implement that initiative.

### Scope, planning and ticket dependencies

[ResolvedScope](../src/architera/models/planning/scope.py) separates permitted modification paths from investigation access. Primary components can be targeted. Supporting changes are enabled by default and can be disabled with `--no-supporting-changes`. Up to 30 additional existing files can be listed in `investigation_files` for inspection only.

[ScopedPlanner](../src/architera/planning/planner.py) can adapt global recommendations or propose changes without a roadmap link. Supplied initiative IDs must exist. [TicketDecomposer](../src/architera/ticket/decomposer.py) covers the scoped changes within `--max-tickets` (default 5). Related changes can share a ticket. Scoped change and ticket dependencies must be valid and acyclic.

## Workflow and state

The [graph definitions](../src/architera/workflow/graph.py) use distinct [state schemas](../src/architera/workflow/state.py). The CLI handles scanning, optional retrieval, checkpoint setup and report publication around each graph. [Nodes](../src/architera/workflow/nodes.py) build stage inputs and [conditional routes](../src/architera/workflow/routing.py) decide what runs next. Dotted arrows show optional inputs or recovery.

### Strategic workflow

```mermaid
flowchart TD
    Scan[Scan repository] --> Context[Assemble analysis context]
    Scan -. Optional Android retrieval .-> Docs[Architecture guidance]
    Docs -.-> Context
    Context --> A[Analyze architecture]
    A --> Check{Catalog coverage valid?}
    Check -->|Correct within limit| A
    Check -->|Yes| R[Assemble findings and risks]
    Docs -.-> R
    R --> Plan[Generate global roadmap]
    Plan --> Validate{Coverage and dependencies valid?}
    Validate -->|Correct within limit| Plan
    Validate -->|Yes| Export[Export strategy for human review]
    Check -->|Exhausted| Stop[Record failure]
    Validate -->|Exhausted| Stop
    Stop -. Valid checkpoint .-> Resume[Resume unfinished stage]
```

The strategic graph has two nodes, `analyze` and `generate_roadmap`. Corrections occur within a node. Each defaults to two additional attempts for supported errors. Invalid output that cannot be corrected stops the stage. There is no ticket investigation or source-access flag in this workflow.

### Scoped workflow

```mermaid
flowchart TD
    Scan[Scan repository] --> S[Resolve request and candidate paths]
    Scan -. Optional Android retrieval .-> Docs[Focus and goal guidance]
    S -->|Unresolved| F[Finalize]
    S -->|Usable scope| P[Assemble context and validate plan]
    Docs -.-> P
    P -->|No actionable work| F
    P -->|Changes| D[Decompose and validate drafts]
    D --> Auth{Source access authorized?}
    Auth -->|No| F
    Auth -->|Yes| Q{Select ticket}
    Q -->|New or reinvestigate| I[Investigate permitted files]
    Q -->|Reuse evidence| R[Refine and validate]
    Docs -.-> R
    I --> R
    R --> E[Evaluate ticket]
    E -->|Pass| Q
    E -->|Issues| V[Schedule revision or record limitation]
    Q -->|Queue empty| B[Evaluate batch]
    B -->|Batch errors| V
    B -->|No batch errors| F
    V -->|Continue within budget| Q
    V -->|Stop or budget exhausted| F
    Resume[Resume from SQLite] -. Graph already complete .-> Reports
    F --> Reports[Export available work for review]
```

A terminal state also routes directly to finalization from selection or evaluation. Scheduling can set aside a ticket and continue independent work. On interruption, recovery enters at the pending graph node. If the graph has finished, only export remains.

### Investigation and review

- [InvestigationAgent](../src/architera/investigation/agent.py) uses read-only tools restricted by [AccessPolicy](../src/architera/codebase/policy.py) and the scanned inventory. [InvestigationConfig](../src/architera/investigation/config.py) bounds tool use and output. Missing answers remain unknown.
- [TicketRefiner](../src/architera/ticket/refiner.py) preserves draft identity and dependencies. Implementation steps need observed evidence references. Partial work can retain supported steps under `needs_investigation`. Blocked specifications explain the blocker and omit implementation steps.
- [Individual evaluation](../src/architera/evaluation/individual.py) checks scope, evidence, constraints and readiness before semantic review. [Batch evaluation](../src/architera/evaluation/batch_evaluator.py) checks plan coverage and cross-ticket consistency. A passing quality assessment alone cannot make an incomplete specification ready.

#### Ticket status and review

The draft's `task_type` describes the assignment. The specification's `status` describes readiness. An implementation ticket can be `needs_investigation` and retain evidence-backed steps with open questions. An investigation task can itself be ready to carry out. Investigation tasks and blocked specifications cannot prescribe implementation steps.

A failed refinement can leave a `blocked` fallback with verified findings, evidence IDs and sanitized reasons. If a revision reuses existing evidence, an earlier specification can instead retain its grounded steps with unresolved questions. Evaluation is a separate judgment. A partial ticket can pass evaluation. The [scoped exporter](../src/architera/export/scoped_exporter.py) also marks a ticket's `review_status` as `blocked` when `blocked_by` lists unresolved prerequisites, without changing its specification.

### Correction and revision limits

Structured-output corrections occur within stages. The separate `--max-revisions` budget defaults to two attempts across all tickets. Set it to zero to disable evaluation-driven retries. A revision can reuse evidence or request a new investigation. The state records revision history, outstanding issues and limitations. Individual review decisions allow independent work to continue.

[RetryingModel](../src/architera/llm/resilience.py) wraps synchronous calls, including bound tools and structured responses. The configured SDK gets one attempt per invocation (Google counts attempts, OpenAI and Anthropic count additional retries). Network failures, timeouts, recoverable 429 responses and selected server failures including 503 use exponential backoff with jitter and provider hints, capped at 30 seconds per wait. Recognized credential, billing, model, invalid request and configuration errors stop immediately. Parser errors stay with the existing correction loops. Unknown errors propagate without transport retries. The CLI reports sanitized categories and progress even in debug mode.

One logical investigation call can make multiple transport attempts. The eight-call tool loop and separate summary attempts retain their original accounting. Transport retries consume neither extra revision slots nor extra logical calls. A process failure inside a node can repeat that node’s work.

### Workflow outcomes

| Status | CLI exit | Meaning |
|---|---:|---|
| `ready_for_review` | 0 | All tickets are ready, evaluations passed and no tickets or revisions remain pending. Human approval is required |
| `no_actionable_changes` | 0 | The scoped plan contains no actionable work |
| `unresolved_scope` | 2 | Scope could not be established |
| `source_access_required` | 2 | Drafts are available. Investigation requires explicit permission |
| `human_review_required` | 2 | Partial results or unresolved decisions need review |
| `revision_limit_reached` | 2 | The global revision budget was exhausted |

These are scoped outcomes. A completed strategic roadmap exits with 0. Invalid CLI arguments can also return 2. Runtime failures generally return 1 and a caught workflow interruption returns 130.

## Reports

The CLI validates provider configuration and initializes the client before repository resolution. It saves `snapshot.json` before starting the graph. After the graph returns, [StrategicReportExporter](../src/architera/export/strategic_exporter.py) or its [scoped subclass](../src/architera/export/scoped_exporter.py) writes [available reports](../README.md#generated-reports) and `run.json`. Ticket reports include `review_status` and `blocked_by`. Investigation exports omit raw evidence content. Generated descriptions can still disclose repository details.

### LLM usage and timing

`roadmap` and `run` print a usage summary and save `usage.json` and `usage.md` in the run directory. The reports group activity by workflow stage and, for investigation, refinement and individual evaluation, by ticket ID. Those groups overlap. Use `overall` for the run total. Batch evaluation belongs to its stage only.

- A **logical call** is one model invocation. Investigation turns, structured summaries, corrections and revisions each count when they invoke the model. Local tool execution and local embeddings consume no tracked LLM calls.
- A **provider attempt** is one execution at the provider wrapper, including each transport retry. Receiving a model response counts as a successful attempt even when parsing or validation subsequently fails. Internal provider processing is outside this measurement.
- `workflow_seconds` measures active graph execution across sessions, including retry waits and local work. It excludes scanning, setup, time between sessions and report export. `llm_seconds` sums invocation durations, excluding retry waits.

ArchItera records reported input, output, total, cached input, cache creation and reasoning tokens where available. Cache and reasoning details are breakdowns. Do not add them to the total. If the total is absent but both input and output are available, ArchItera sums them. Missing counts appear as `null` or **unknown**. Partial totals include only observed counts. Check `reported_attempts` for each field's coverage, especially after failures. No token counts are inferred from text length.

**Optional cost estimate.** Set both `LLM_INPUT_USD_PER_MILLION` and `LLM_OUTPUT_USD_PER_MILLION` in the environment or local `.env` to the applicable USD prices for your configured model. The estimate multiplies each token count by its rate, adds the results and divides by one million. It uses flat rates without separate cache discounts, tiers or fees. Missing rates or incomplete input/output coverage leave cost unknown. This estimate is independent of provider billing.

ArchItera saves aggregate counters and the original rates in the private SQLite checkpoint after each attempt. Resume adds only new attempts. Export retries reuse the saved totals. Runs started before tracking mark prior usage as unknown. Failed or interrupted runs publish available counters when possible. A sudden process exit may lose an in-flight attempt or the latest timing update. Usage tracking stores operational metadata only and sends no telemetry.

### Recovery boundaries

[Recovery](../src/architera/workflow/recovery.py) assigns each CLI run a unique directory and thread ID. [SQLite storage](../src/architera/workflow/checkpoint.py) uses LangGraph’s synchronous saver, a private directory lock and a JSON codec restricted to known types. It excludes exception writes, rebinds the repository root at runtime and references the original snapshot. A compatibility identifier and checksums bind state to immutable inputs. These detect mismatches but cannot authenticate a maliciously rewritten directory.

`run.json` records `execution_status` separately from the final graph `status`. A caught interruption or failure records the last stage and category. After abrupt termination metadata can still say `running`. An active lock blocks a second process. Resume validates permissions, model configuration, revision and inventory, then checks the state, scope and authorized evidence against the repository. Remote recovery fetches the exact commit into a fresh temporary directory. Missing revisions or incompatible state stop recovery.

The CLI accepts `strategic-1/sqlite-json-1` and `scoped-2/sqlite-json-1`. The `scoped-1/sqlite-json-1` checkpoints from 0.2.1 require the original compatible release. Repeat the original source and structural permissions with the same provider, model and temperature. A draft-only run has already finished. Start a new run to grant source access. Credentials may rotate. Timeout and retry settings can change.

Knowledge-enabled runs save the exact selected text and attribution in graph state and bind the selection digest to the run. Resume requires no index, embedding model or retrieval flag. Usage totals are stored separately from replayable state. Restoring a completed stage never adds its calls again.

A pending graph continues with `invoke(None)`. A finished graph with interrupted exports only regenerates reports. Files are replaced individually, with final metadata published last. Check `execution_status` before consuming reports. Both `completed` and `requires_review` are terminal. Keep the unencrypted SQLite database and sidecars private. See [resume instructions](../README.md#resume-an-interrupted-run).

## Security and privacy boundaries

- Repository URLs reject embedded HTTPS credentials, SSH passwords, queries, and fragments. Standard SSH usernames and explicit ports are allowed. Use a credential helper or SSH key.
- Both inventory paths filter common sensitive filenames, including `.env` variants, local signing properties, and common key formats. This is a filename heuristic. It cannot find all secrets or sanitize arbitrary repository values.
- Use a trusted working directory for runtime configuration. Review authorization before transmitting repository metadata. Protect snapshots, checkpoints and reports as potentially confidential.
- Repository text and generated Markdown are untrusted. Prompt instructions and structured schemas cannot guarantee factual accuracy or prevent every misleading output. The security assessment area is a planning category. ArchItera does not perform vulnerability scanning or apply generated changes.

## Testing strategy and trade-offs

[Strategic](../tests/test_strategic_workflow.py) and [scoped](../tests/test_scoped_workflow_integration.py) tests exercise both graphs offline. [Recovery tests](../tests/test_recovery.py) cover SQLite resume and [usage tests](../tests/test_usage.py) check provider accounting. [Access tests](../tests/test_codebase_tools.py) cover read-only tools and repository boundaries. [Provider tests](../tests/test_llm.py) isolate settings and mock initialization. [Privacy tests](../tests/test_privacy.py) exercise synthetic credentials, Git and filesystem discovery, and the context boundary. Scanner, model, CLI, and exporter tests cover the remaining contracts.

These tests check reproducible behavior without provider credentials. They do not measure code coverage, validate all live provider schemas, or establish that a recommendation is technically sound.

The design favors inspectable artifacts and a small execution surface. Static scanning avoids running target builds but loses compiler and runtime information. Explicit contracts catch inconsistent plans but cannot establish intent. A scoped ticket budget limits generation work. Each run starts with fresh state.
