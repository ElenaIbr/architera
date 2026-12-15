# ArchItera architecture

[README](../README.md) · [Development roadmap](roadmap.md)

ArchItera v0.2.0 is in development. The CLI exposes `scan` for a deterministic snapshot, `run` for scoped modernization and `resume` for checkpoint recovery. The scoped LangGraph workflow produces reviewable artifacts and never applies changes.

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
| [llm/](../src/architera/llm/) | Runtime settings, credential selection, chat model construction |
| [analysis/](../src/architera/analysis/) | Load assessment catalog and validate analysis coverage |
| [roadmap/](../src/architera/roadmap/) | Generate the advisory roadmap and suggest an automatic focus |
| [planning/](../src/architera/planning/) | Resolve scope and validate the scoped plan |
| [codebase/](../src/architera/codebase/) and [investigation/](../src/architera/investigation/) | Enforce read-only access and collect bounded evidence |
| [ticket/](../src/architera/ticket/) and [evaluation/](../src/architera/evaluation/) | Generate, check, and revise ticket batches |
| [workflow/](../src/architera/workflow/) | LangGraph construction, state, nodes, routing |
| [export/](../src/architera/export/) | JSON serialization, Markdown rendering, and run metadata |

[tests/](../tests/) mirrors the main components. [tests/fixtures/](../tests/fixtures/) holds a related set of exported Android artifacts for offline regression tests.

## From repository to model context

```mermaid
flowchart TD
    Source[Path or URL] --> Resolve[resolve_repository]
    Resolve --> Files[Inventory and Git metadata]
    Files --> Detect[Languages and technology rules]
    Detect -->|Android manifest| Android[Android scanners]
    Detect --> Snapshot[RepositorySnapshot]
    Android --> Snapshot
    Snapshot --> Disk[snapshot.json or scan output]
    Snapshot -->|run| Context[Compact JSON context]
    Context --> Model[Structured model calls]
    Snapshot -->|Local inventory| Validator[File reference validation]
    Model --> Validator
```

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
| Repository name, schema version, warnings | Yes | Yes |
| Scan timestamp | Yes | Omitted |
| Branch, commit SHA, dirty status | When available | When available |
| Per-file inventory, sizes, line counts, hashes | Yes | Inventory omitted. File count and language aggregates retained |
| Technology names, categories, evidence paths | Yes | Yes |
| Android modules, plugins, dependencies, build configuration | When detected | Yes, including relevant paths and extracted values |
| Android UI, architecture, and test metrics | When detected | Selected fields including matched file lists. Redundant evidence arrays are removed |
| Detailed syntax facts, owners and dependency candidates | Yes | Omitted |
| Repository-wide structural statistics and sample locations | Derived locally | Only with `--allow-structural-summary` |
| Raw source-file bodies | No | No |

`--allow-structural-summary` permits an aggregate summary for the initial architecture assessment before the scope is known. It includes coverage, declaration and framework counts, layer hints, possible coupling, reference match counts and example paths with line numbers. It excludes symbol names, import lists and source excerpts. Derived findings can inform later stages. `--allow-source-access` separately authorizes investigation inside the resolved scope. Both default to false and `run.json` records both settings. Protect snapshots because local symbol names and paths can be confidential.

Later requests may include the focus, goal, candidate paths, analysis, roadmap, scoped artifacts and feedback. Corrections can include previous model output. With `--allow-source-access`, tool results and selected source snippets can reach the provider during investigation, refinement and individual review.

## Model integration and contracts

[LLMSettings](../src/architera/llm/config.py) reads environment variables and an optional working-directory `.env`. [create_llm](../src/architera/llm/factory.py) resolves the selected provider's `SecretStr` credential and calls LangChain's `init_chat_model`. A caller may inject a `BaseChatModel` instead. The workflow shares one client across stages, using `with_structured_output` for Pydantic responses and `bind_tools` for investigation.

Set both provider and model explicitly. Shell variables override the working-directory `.env`. Temperature defaults to 0.0 in the allowed range 0–1, timeout to 60 seconds, and provider retries to 2. See [configuration and live verification status](../README.md#configure-a-model-for-run).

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

[ScopeResolver](../src/architera/planning/resolver.py) starts candidate discovery from the requested focus, then the goal. If neither is supplied, [InitiativePrioritizer](../src/architera/roadmap/prioritizer.py) can suggest an initiative title based on coverage, dependencies, priority and effort. This fallback does not require the plan to implement that initiative.

### Scope, planning and ticket dependencies

[ResolvedScope](../src/architera/models/planning/scope.py) separates permitted modification paths from investigation access. Primary components can be targeted. Supporting changes are enabled by default and can be disabled with `--no-supporting-changes`. Up to 30 additional existing files can be listed in `investigation_files` for inspection only.

[ScopedPlanner](../src/architera/planning/planner.py) can adapt global recommendations or propose changes without a roadmap link. Supplied initiative IDs must exist. [TicketDecomposer](../src/architera/ticket/decomposer.py) covers the scoped changes within `--max-tickets` (default 5). Related changes can share a ticket. Scoped change and ticket dependencies must be valid and acyclic.

## Workflow and state

[ScopedModernizationWorkflow](../src/architera/workflow/graph.py) compiles [nodes](../src/architera/workflow/nodes.py) and [conditional routes](../src/architera/workflow/routing.py) over an in-memory [ScopedWorkflowState](../src/architera/workflow/state.py).

```mermaid
flowchart TD
    A[Analyze and generate roadmap] --> S[Resolve scope]
    S -->|Resolved or partially resolved| P[Plan changes]
    S -->|Unresolved| F[Finalize]
    P -->|No actionable changes| F
    P --> D[Decompose tickets]
    D -->|No source permission| F
    D -->|Authorized| Q[Select next ticket]
    Q -->|New or reinvestigate| I[Investigate]
    Q -->|Reuse evidence| R[Refine]
    I --> R
    R --> E[Evaluate ticket]
    E -->|Passed| Q
    E -->|Failed| V[Schedule revision or record limitation]
    V -->|Continue| Q
    Q -->|Queue empty| B[Evaluate batch]
    B -->|Batch errors| V
    B -->|No batch errors| F
    V -->|Terminal batch decision| F
```

### Investigation and review

- [InvestigationAgent](../src/architera/investigation/agent.py) uses read-only tools restricted by [AccessPolicy](../src/architera/codebase/policy.py) and the scanned inventory. [InvestigationConfig](../src/architera/investigation/config.py) bounds tool use and output. Missing answers remain unknown.
- [TicketRefiner](../src/architera/ticket/refiner.py) preserves draft identity and dependencies. Implementation steps need observed evidence references. Partial work can retain supported steps under `needs_investigation`. Blocked specifications explain the blocker and omit implementation steps.
- [Individual evaluation](../src/architera/evaluation/individual.py) checks scope, evidence, constraints and readiness before semantic review. [Batch evaluation](../src/architera/evaluation/batch_evaluator.py) checks plan coverage and cross-ticket consistency. A passing quality assessment alone cannot make an incomplete specification ready.

### Correction and revision limits

Structured-output corrections occur within stages. The separate `--max-revisions` budget defaults to two attempts across all tickets. Set it to zero to disable evaluation-driven retries. A revision can reuse evidence or request a new investigation. The state records revision history, outstanding issues and limitations. Individual review decisions allow independent work to continue.

[RetryingModel](../src/architera/llm/resilience.py) wraps synchronous calls, including bound tools and structured responses. The configured SDK gets one attempt per invocation (Google counts attempts, OpenAI and Anthropic count additional retries). Network failures, timeouts, recoverable 429 responses and selected server failures including 503 use exponential backoff with jitter and provider hints, capped at 30 seconds per wait. Recognized credential, billing, model, invalid request and configuration errors stop immediately. Parser errors stay with the existing correction loops. Unknown errors propagate without transport retries. The CLI reports sanitized categories and progress even in debug mode.

One logical investigation call can make multiple transport attempts. The eight-call tool loop and separate summary attempts retain their original accounting. Transport retries consume neither extra revision slots nor extra logical calls. A process failure inside a node can repeat that node’s work.

### Workflow outcomes

| Status | CLI exit | Meaning |
|---|---:|---|
| `ready_for_review` | 0 | All tickets are ready and evaluations passed. Human approval is required |
| `no_actionable_changes` | 0 | The scoped plan contains no actionable work |
| `unresolved_scope` | 2 | Scope could not be established |
| `source_access_required` | 2 | Drafts are available. Investigation requires explicit permission |
| `human_review_required` | 2 | Partial results or unresolved decisions need review |
| `revision_limit_reached` | 2 | The global revision budget was exhausted |

Invalid CLI arguments can also return 2. Runtime failures generally return 1.

## Reports

The CLI validates provider configuration and initializes the client before repository resolution. It saves `snapshot.json` before starting the graph. After the graph returns, [ScopedReportExporter](../src/architera/export/scoped_exporter.py) writes [available reports](../README.md#generated-reports) and `run.json`. Ticket reports include `review_status` and `blocked_by`. Investigation exports omit raw evidence content. Generated descriptions can still disclose repository details.

### Recovery boundaries

[Recovery](../src/architera/workflow/recovery.py) assigns each CLI run a unique directory and thread ID. [SQLite storage](../src/architera/workflow/checkpoint.py) uses LangGraph’s synchronous saver, a private directory lock and a JSON codec restricted to known types. It excludes exception writes, rebinds the repository root at runtime and references the original snapshot. A compatibility identifier and checksums bind state to immutable inputs. These detect mismatches but cannot authenticate a maliciously rewritten directory.

`run.json` records `execution_status` separately from the final graph `status`. A caught interruption or failure records the last stage and category. After abrupt termination metadata can still say `running`. An active lock blocks a second process. Resume validates permissions, model configuration, revision and inventory, then checks the state, scope and authorized evidence against the repository. Remote recovery fetches the exact commit into a fresh temporary directory. Missing revisions or incompatible state stop recovery.

A pending graph continues with `invoke(None)`. A finished graph with interrupted exports only regenerates reports. Files are replaced individually, with final metadata published last. Check `execution_status` before consuming reports. Both `completed` and `requires_review` are terminal. Keep the unencrypted SQLite database and sidecars private. See [resume instructions](../README.md#resume-an-interrupted-run).

## Security and privacy boundaries

- Repository URLs reject embedded HTTPS credentials, SSH passwords, queries, and fragments. Standard SSH usernames and explicit ports are allowed. Use a credential helper or SSH key.
- Both inventory paths filter common sensitive filenames, including `.env` variants, local signing properties, and common key formats. This is a filename heuristic. It cannot find all secrets or sanitize arbitrary repository values.
- Use a trusted working directory for runtime configuration. Review authorization before transmitting repository metadata. Protect snapshots, checkpoints and reports as potentially confidential.
- Repository text and generated Markdown are untrusted. Prompt instructions and structured schemas cannot guarantee factual accuracy or prevent every misleading output. The security assessment area is a planning category. ArchItera does not perform vulnerability scanning or apply generated changes.

## Testing strategy and trade-offs

[Graph tests](../tests/test_scoped_workflow_integration.py) exercise the compiled workflow with mocked components. [Access tests](../tests/test_codebase_tools.py) cover read-only tools and repository boundaries. [Provider tests](../tests/test_llm.py) isolate settings and mock initialization. [Privacy tests](../tests/test_privacy.py) exercise synthetic credentials, Git and filesystem discovery, and the context boundary. Scanner, model, CLI, and exporter tests cover the remaining contracts.

These tests check reproducible behavior without provider credentials. They do not measure code coverage, validate all live provider schemas, or establish that a recommendation is technically sound.

The design favors inspectable artifacts and a small execution surface. Static scanning avoids running target builds but loses compiler and runtime information. Explicit contracts catch inconsistent plans but cannot establish intent. A scoped ticket budget limits generation work. Each run starts with fresh state.
