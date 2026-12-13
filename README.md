# ArchItera

**Architecture + Iteration** · Evidence-based software modernization planning with AI.

[![CI](https://github.com/ElenaIbr/architera/actions/workflows/ci.yml/badge.svg)](https://github.com/ElenaIbr/architera/actions/workflows/ci.yml)

ArchItera turns a repository scan into an architecture assessment, a prioritized modernization roadmap, and engineering tickets for **one eligible initiative per run**.

A list of outdated libraries rarely tells a team which change to make first. ArchItera connects proposed work to repository evidence, identifies prerequisites, and gives reviewers concrete ways to verify the change.

[Architecture](https://github.com/ElenaIbr/architera/blob/main/docs/architecture.md) · [Development roadmap](https://github.com/ElenaIbr/architera/blob/main/docs/roadmap.md) · [Changelog](https://github.com/ElenaIbr/architera/blob/main/CHANGELOG.md)

## Quick Start

> **PyPI publication is pending.** For now, [install from source](#install-from-source). The package commands below are for use after publication.

With Python 3.12 or newer, choose one installation method. Neither requires an ArchItera source checkout.

```sh
# Install as an isolated CLI tool with uv
uv tool install architera

# Alternatively, install with pip in an activated virtual environment
pip install architera
```

From the repository you want to analyze, run `architera scan .` for a deterministic snapshot without an API key. After [configuring your provider](#configure-a-model-for-run), use `architera run .` for the full workflow.

You can also use `uvx` without a separate installation step.

```sh
uvx architera scan .
uvx architera run .  # Requires your provider API key
```

## Key features

- **Repository snapshots** — Scan a local directory or remote Git repository without an API key. Inspect file fingerprints, language metrics, Git metadata, and detected technologies.
- **Android analysis** — Explore Gradle modules, dependencies, UI technologies, architecture patterns, test infrastructure, and build settings.
- **Modernization roadmap** — Review findings across 20 required architecture areas, including the rationale for pursuing, deferring, investigating, or declining work.
- **Engineering tickets** — Get implementation steps, acceptance criteria, testing requirements, and supporting evidence alongside the quality evaluation.

## Architecture

```mermaid
flowchart TD
    Repo[Local directory or Git URL] --> Scan[Deterministic scan]
    Scan --> Snapshot[JSON snapshot]
    Snapshot -->|run| Analysis[Architecture assessment]
    Analysis --> Plan[Validated roadmap]
    Plan --> Select{Eligible initiative?}
    Select -->|Yes| Tickets[Draft tickets for one initiative]
    Tickets --> Check[Evaluate tickets]
    Check -->|Blocking errors and revisions left| Revise[Revise tickets]
    Revise --> Check
    Check -->|Pass or revision limit reached| Reports[JSON and Markdown reports]
    Select -->|No| Reports
```

## AI engineering design

| Decision | How it works |
|---|---|
| Ground analysis in repository evidence | Deterministic scanners run before inference. The model receives selected metrics and evidence paths and can flag areas that need investigation. |
| Validate model outputs | Pydantic schemas define each response. Python checks assessment coverage, cross-references, and dependency cycles. |
| Select work by dependency | Only incomplete initiatives linked to included work or investigation qualify. All dependencies must be complete. Priority, effort, then ID determine the order. |
| Bound retries and revisions | LangGraph routes around ticket generation when nothing qualifies. Analysis and roadmap generation each allow two corrections. Failed ticket evaluations trigger up to two revisions by default. |
| Combine deterministic and semantic evaluation | Python checks required content and existing file paths. A model reviews ticket quality. A favorable model review cannot override a blocking validation error. |
| Keep providers interchangeable | A shared LangChain chat model interface lets each stage request structured output independently of the configured provider. |
| Keep humans in control | A passing batch is marked `ready_for_review`. Engineers decide whether to accept the plan and implement the changes. |

The v0.1.0 stabilization suite passed **242 automated tests** with mocked LLM responses, including tests that exercise the compiled LangGraph workflow.

**Stack** — Python 3.12+, Typer, Pydantic and Pydantic Settings, LangChain, LangGraph, PyYAML, Pygments, and Git. Development uses uv, pytest, and Ruff.

## Install from source

For contributors and anyone trying ArchItera before publication, install Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), and Git. Clone the repository, install the locked dependencies, and try a local scan.

```sh
git clone https://github.com/ElenaIbr/architera.git
cd architera
uv sync --locked
uv run architera --help
uv run architera scan .
```

The last command scans the current directory and writes `.architera/<repository-name>-snapshot.json`. Git is required for remote clones and Git-aware discovery. Local directories also support filesystem scanning.

## Configure a model for `run`

**Bring your own key (BYOK).** The CLI runs locally and uses your API credentials to contact the selected LLM provider directly. ArchItera operates no hosted backend and does not manage your credentials.

Set environment variables or use a private `.env` file in the working directory. This example shows the defaults with a placeholder key. Supply a real key locally and keep it out of version control.

```dotenv
LLM_PROVIDER=google_genai
LLM_MODEL=gemini-3.1-flash-lite
GOOGLE_API_KEY=replace_with_your_private_key
LLM_TEMPERATURE=0.0
LLM_TIMEOUT=60
LLM_MAX_RETRIES=2
```

| Provider | `LLM_PROVIDER` | Credential variable | Verification |
|---|---|---|---|
| Google Gemini | `google_genai` | `GOOGLE_API_KEY` | Verified with a real Android repository |
| OpenAI | `openai` | `OPENAI_API_KEY` | Offline tests with mocked provider initialization |
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | Offline tests with mocked provider initialization |

**Installed package verification.** The v0.1.0 wheel was installed in an isolated Python 3.12 environment outside the source checkout. The CLI loaded its bundled prompts and rules, scanned a remote Android repository, and completed a live Gemini run. It generated all 10 reports covering 20 assessed areas, 7 initiatives, and 2 tickets. Evaluation returned zero blocking errors and zero warnings.

When switching providers, also set `LLM_MODEL` to a compatible model that supports structured output. Only the selected provider needs a key. The timeout is in seconds. Provider retries are separate from workflow corrections. Model calls may incur charges.

## Use the CLI

These examples use the source checkout. With the installed package, replace `uv run architera` with `architera`. Replace the example paths and repository names with repositories you have permission to analyze.

```sh
# Local snapshot or complete modernization plan
uv run architera scan ../my-app -o ./reports
uv run architera run ../my-app --max-revisions 2

# Temporary shallow clones over HTTPS or SSH
uv run architera scan https://github.com/OWNER/REPO.git
uv run architera run ssh://git@github.com/OWNER/REPO.git --output ./reports
```

Both commands accept `-o` or `--output` and default to `.architera`. For `run`, `--max-revisions 0` keeps the initial evaluation and disables ticket revisions. The default is two revisions. Use `--debug` only when detailed tracebacks are safe to display.

### Example workflow output

This example uses the [Messenger test fixtures](https://github.com/ElenaIbr/architera/tree/main/tests/fixtures) and shows a batch that passed on its first evaluation.

```text
--- Modernization Summary ---
Repository: Messenger
Status: ready_for_review
Revisions: 0
Architecture areas assessed: 20
Findings: 2
Roadmap phases: 3
Initiatives: 7
Roadmap coverage areas: 20
Selected initiative: Gradle and JVM Modernization
Generated tickets: 2
Evaluation passed: True
Blocking errors: 0
Warnings: 0
```

### Generated reports

Start with `roadmap.md` to see the planned phases and dependencies, then review `tickets.md` alongside `evaluation.md`. The JSON files preserve structured data for further processing.

Each `run` creates `<output>/<repository-name>/<UTC-timestamp>-<8-hex-characters>/`.

| Files | Contents |
|---|---|
| `snapshot.json` | Local inventory and scanner results, saved before model initialization |
| `analysis.json`, `analysis.md` | Assessments, findings, risks, and limitations |
| `roadmap.json`, `roadmap.md` | Phases, initiatives, dependencies, and area decisions. Markdown adds ticket generation progress |
| `tickets.json`, `tickets.md` | Latest ticket batch for the selected initiative |
| `evaluation.json`, `evaluation.md` | Combined checks, issues, and recommendations |
| `run.json` | Final status, selected initiative, revision count, and artifact list |

In the example, two tickets cover one of seven initiatives. The roadmap shows **14.3% ticket generation progress** for this run. Implementation progress is tracked separately by your team.

If no initiative is eligible, the workflow omits ticket and evaluation files. If blocking issues remain at the revision limit, it exports the reports and exits with code 2. See [workflow outcomes](https://github.com/ElenaIbr/architera/blob/main/docs/architecture.md#workflow-outcomes).

## Security and privacy

- `scan` uses no LLM. `run` sends repository name, schema version, file count, language aggregates, technology evidence paths, warnings, and available Git metadata to the provider. Android context can include module and source paths, dependencies, configuration, and UI, architecture, and test indicators. Later calls include generated artifacts and feedback.
- The model context omits raw source files and inventory hashes. Filename exclusions cover common credential and signing files, but sensitive information can still appear in paths, extracted metadata, and reports. Review your provider's data policy before analyzing private code. Protect reports and debug output.
- Use Git credential helpers or SSH keys. Embedded HTTPS credentials, SSH passwords, URL queries, and fragments are rejected.

## Current limitations

- Android scanning uses heuristic static analysis. It can miss custom Gradle logic and misclassify code. ArchItera does not build the target, run its tests, measure coverage, or perform a security audit. Review all generated recommendations.
- Large projects may exceed model context limits. Each CLI run builds a fresh plan. There is no persistent progress, documentation retrieval, or automatic code modification.

## Development checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

The suite runs offline without API credentials. The test count does not measure code coverage or the accuracy of generated recommendations.

## License

ArchItera is released under the [MIT License](https://github.com/ElenaIbr/architera/blob/main/LICENSE).
