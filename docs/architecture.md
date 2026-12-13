# ArchItera architecture

[README](../README.md) · [Development roadmap](roadmap.md)

ArchItera v0.1.0 is a synchronous Python CLI. It separates evidence collection, model reasoning, and acceptance checks. A user can inspect the repository snapshot without configuring a model. A full run produces a plan and, when eligible work exists, one evaluated ticket batch for human review.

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
| [roadmap/](../src/architera/roadmap/) | Generate and validate plans, select eligible work |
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

[resolve_repository](../src/architera/repository/resolver.py) expands and resolves a local directory or shallow-clones an HTTPS or SSH URL with Git into a temporary directory. The clone has depth one and a 300-second timeout. The context manager removes it after scanning, including on failure. Subsequent graph nodes work from the snapshot.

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
| Architecture | Directory names and source patterns suggest layers, repositories, use cases, ViewModels, networking, databases, and dependency injection. |
| Testing | [Source-set and framework rules](../src/architera/rules/android/testing.yaml) classify unit and instrumentation tests and identify frameworks. File counts do not measure executed coverage. |
| Configuration | Static Gradle settings, wrapper and plugin versions, SDK levels, JVM targets, build features, types, and flavors. Malformed TOML and unsupported catalog structures can produce warnings while scanning continues. |

These are heuristics. The scanner does not invoke Gradle, resolve the full dependency graph, compile application code, or execute tests. Convention plugins, custom configurations, and unusual source sets can change the meaning of the observed evidence. Other platforms receive generic scanning only.

### Snapshot and disclosure boundary

[RepositorySnapshot](../src/architera/models/snapshot.py) uses schema version `1.0`. It stores repository identity, UTC scan time, optional Git metadata, inventory, language totals, technology evidence, optional Android results, and warnings.

[build_repository_context](../src/architera/context/builder.py) selects a smaller representation. `build_context_json` serializes it as compact JSON. This distinction determines what leaves the local machine during model inference.

| Information | Local snapshot | Model context |
|---|---|---|
| Repository name, schema version, warnings | Yes | Yes |
| Scan timestamp | Yes | Omitted |
| Branch, commit SHA, dirty status | When available | When available |
| Per-file inventory, sizes, line counts, hashes | Yes | Inventory omitted. File count and language aggregates retained |
| Technology names, categories, evidence paths | Yes | Yes |
| Android modules, plugins, dependencies, build configuration | When detected | Yes, including relevant paths and extracted values |
| Android UI, architecture, and test metrics | When detected | Selected fields including matched file lists. Redundant evidence arrays are removed |
| Raw source-file bodies | No | No |

Later requests also carry earlier generated analysis, roadmap, selected initiative, completed IDs, tickets, and validation feedback as needed. Corrections can include previous model output. A smaller context reduces duplication but provides no hard token budget. The model may lack a path that the local validator can verify.

## Model integration and contracts

[LLMSettings](../src/architera/llm/config.py) reads environment variables and an optional working-directory `.env`. [create_llm](../src/architera/llm/factory.py) resolves the selected provider's `SecretStr` credential and calls LangChain's `init_chat_model`. A caller may inject a `BaseChatModel` instead. The workflow shares one client across stages, each binding a distinct Pydantic schema with `with_structured_output`.

The default pair is `google_genai` and `gemini-3.1-flash-lite`. The provider and model must be configured together. Temperature defaults to 0.0 in the allowed range 0–1, timeout to 60 seconds, and provider retries to 2. See [configuration and live verification status](../README.md#configure-a-model-for-run).

Bundled system prompts describe each task. Human messages carry labeled data sections. The prompts direct the model to treat repository data as untrusted and express uncertainty when evidence is insufficient. Pydantic enforces response structure. Cross-artifact checks enforce relationships that a single schema cannot validate.

### Architecture assessment

[ArchitectureAnalyzer](../src/architera/analysis/analyzer.py) submits the repository context and [assessment catalog](../src/architera/rules/architecture_areas.yaml). The 20 required areas cover:

- Build infrastructure, programming languages, dependency management, application architecture, and modularization.
- Dependency injection, UI architecture, navigation and state management, networking, and persistence.
- Concurrency, error handling, testing, security and privacy, and performance.
- CI/CD, code quality, observability, documentation, and platform compatibility.

`ArchitectureAnalysis` includes assessments, findings, strengths, risks, modernization opportunities, and limitations. Assessment statuses are `healthy`, `needs_improvement`, `requires_investigation`, and `not_applicable`.

The analyzer checks nonblank, unique area IDs, required catalog coverage, and exact names for known IDs. Additional technology-specific areas are allowed. Completeness is mechanically verifiable. The accuracy of a finding still depends on evidence and review.

### Roadmap and selection

[RoadmapGenerator](../src/architera/roadmap/generator.py) combines context and analysis. [ModernizationRoadmap](../src/architera/models/roadmap/roadmap.py) contains objectives, phases, initiatives, coverage decisions, assumptions, risks, and success criteria.

- Phase IDs and initiative IDs must each be unique. Dependency references must exist and cannot point to the same initiative. Python's `TopologicalSorter` rejects cycles.
- Coverage IDs must match the assessed area IDs exactly, including additional areas. Each entry needs a rationale. Every referenced initiative must exist, every included area must reference work, and every initiative must appear in coverage.
- [InitiativePrioritizer](../src/architera/roadmap/prioritizer.py) takes the union of IDs referenced by `included` and `requires_investigation` entries. Work linked only to `deferred` or `not_recommended` entries is ineligible. A single actionable link suffices for mixed decisions.
- Completed initiatives are removed. All explicit dependencies must be in `completed_ids`. Eligible work sorts by priority (critical to low), effort (small to large), then ascending ID. Phase order and free-text prerequisites do not independently gate selection.

The workflow selects the first eligible initiative. The Python API accepts completed IDs, while the CLI starts with an empty set and generates a new roadmap each time. IDs are not reconciled across runs.

### Ticket generation and evaluation

[TicketGenerator](../src/architera/ticket/generator.py) verifies roadmap membership, completion, and dependencies. A [TicketBatch](../src/architera/models/ticket/batch.py) must be nonempty and belong to the selected initiative. Its tickets must have unique IDs, consistent ownership, and valid, acyclic internal dependencies.

1. [DeterministicValidator](../src/architera/evaluation/validator.py) checks nonblank IDs, titles, descriptions, scope, implementation steps, deliverables, acceptance criteria, testing requirements, and evidence. Existing affected paths must match inventory paths. Proposed new files belong in deliverables or steps.
2. [TicketEvaluator](../src/architera/evaluation/evaluator.py) submits the batch, deterministic results, and planning context for semantic review. It rejects mismatched initiative IDs and unknown ticket references.
3. The evaluator preserves deterministic issues and appends semantic issues. Any error blocks acceptance. Warnings and informational issues alone do not trigger revision.
4. A revision supplies both the previous batch and its evaluation to the generator with additional revision instructions. The replacement batch goes through both checks again.

The semantic reviewer uses the same model client as the generator. It can share the generator's blind spots. Human review remains essential.

## LangGraph execution

The CLI resolves and scans the repository before [ModernizationWorkflow](../src/architera/workflow/graph.py) starts. The compiled graph has seven nodes. [WorkflowNodes](../src/architera/workflow/nodes.py) returns partial state updates and [routing functions](../src/architera/workflow/routing.py) decide which node runs next.

```mermaid
flowchart TD
    Start([START]) --> A[analyze]
    A --> R[generate_roadmap]
    R --> S[select_initiative]
    S -->|Selected| G[generate_tickets]
    S -->|None eligible| F[finalize]
    G --> E[evaluate_tickets]
    E -->|Errors and budget available| V[revise_tickets]
    V --> E
    E -->|Passed or budget exhausted| F
    F --> Finish([END])
```

[WorkflowState](../src/architera/workflow/state.py) is an in-memory `TypedDict`. Initial fields are `snapshot`, `completed_ids`, `max_revisions`, `revision_count` (zero), and `status` (running). Nodes add `analysis`, `roadmap`, `selected_initiative`, `ticket_batch`, and `evaluation` as applicable. A revision replaces the batch and increments the counter. The next evaluation replaces the previous result. The graph recursion limit is `10 + 2 * max_revisions`.

### Correction and retry boundaries

| Layer | Default | Recovery behavior |
|---|---|---|
| Provider client | 2 retries | Passed to the integration. Which transport failures qualify depends on the provider |
| Architecture | 2 corrections | Recognized LangChain parser failures and coverage errors share one budget |
| Roadmap | 2 corrections | Parser errors use parser feedback. Coverage errors use the current validated response. Unrelated invocation failures propagate |
| Tickets | 2 revisions | Only a completed evaluation with blocking errors can trigger revision. Each revision is evaluated again |

The two correction loops run inside their respective nodes. The CLI option `--max-revisions` affects only the ticket loop. At default limits, a first-pass success with tickets uses four structured model invocations. Exhausting both correction budgets before success and both ticket revisions can take twelve, excluding provider retries.

Authentication, configuration, and arbitrary transport errors do not trigger application-level content corrections. Invalid ticket or evaluation responses can terminate the graph before revision. Known configuration errors show safe hints. Unexpected failures normally show an exception type, with detailed tracebacks available via `--debug`.

### Workflow outcomes

| Final status | CLI exit | Result |
|---|---:|---|
| `ready_for_review` | 0 | Evaluation has no blocking errors. Review the latest batch |
| `no_actionable_initiatives` | 0 | Analysis and roadmap are available. Ticketing was skipped |
| `revision_limit_reached` | 2 | Reports include the last batch and unresolved issues |
| Execution exception | 1 | No successful terminal state is required. Inspect the error and any saved snapshot |

CLI argument validation can also return 2. Check the summary or `run.json` before interpreting that code as exhausted revisions.

## Report lifecycle

`scan` writes `<output>/<repository-name>-snapshot.json`, replacing a previous snapshot with that name. `run` creates a separate directory under `<output>/<repository-name>/` using UTC time formatted as `YYYYMMDDTHHMMSSZ`, a hyphen, and eight UUID hex characters. Both default to `.architera` in the working directory.

The CLI writes `snapshot.json` before model initialization. After the graph returns, [ReportExporter](../src/architera/export/exporter.py) writes the snapshot and available analysis, roadmap, tickets, and evaluation artifacts. Each generated stage has JSON and Markdown representations. Evaluation JSON includes derived pass and issue counts. The final `run.json` records repository and commit information, export time, status, selected and completed IDs, revision counts, evaluation outcome, ticket count, and filenames.

[MarkdownExporter](../src/architera/export/markdown_exporter.py) calculates ticket generation progress as initiatives with a batch divided by total initiatives, or zero for an empty roadmap. The numerator is zero or one, regardless of ticket count or evaluation outcome. This metric describes the current run only. It cannot establish implementation progress.

If a graph node fails, the prewritten snapshot can survive, but the normal export of intermediate artifacts has not occurred. There is no checkpoint or automatic resume.

## Security and privacy boundaries

- Repository URLs reject embedded HTTPS credentials, SSH passwords, queries, and fragments. Standard SSH usernames and explicit ports are allowed. Use a credential helper or SSH key.
- Both inventory paths filter common sensitive filenames, including `.env` variants, local signing properties, and common key formats. This is a filename heuristic. It cannot find all secrets or sanitize arbitrary repository values.
- Use a trusted working directory for runtime configuration. Review authorization before transmitting repository metadata. Protect snapshots, reports, and tracebacks as potentially confidential.
- Repository text and generated Markdown are untrusted. Prompt instructions and structured schemas cannot guarantee factual accuracy or prevent every misleading output. The security assessment area is a planning category. ArchItera does not perform vulnerability scanning or apply generated changes.

## Testing strategy and trade-offs

The v0.1.0 stabilization run passed 242 automated tests. [Graph tests](../tests/workflow/test_graph.py) run the compiled workflow with schema-specific mocked responses. [Provider tests](../tests/test_llm.py) isolate settings and mock initialization. [Privacy tests](../tests/test_privacy.py) exercise synthetic credentials, Git and filesystem discovery, and the context boundary. Scanner, model, CLI, and exporter tests cover the remaining contracts.

These tests check reproducible behavior without provider credentials. They do not measure code coverage, validate all live provider schemas, or establish that a recommendation is technically sound.

The design favors inspectable artifacts and a small execution surface. Static scanning avoids running target builds but loses compiler and runtime information. Explicit contracts catch inconsistent plans but cannot establish intent. One batch keeps review focused and limits generation work, while a fresh in-memory graph leaves cross-run coordination to the user.
