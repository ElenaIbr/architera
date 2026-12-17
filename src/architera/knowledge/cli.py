"""Command-line interface for managing external engineering knowledge."""

import json

import typer

from architera.knowledge.chunker import KnowledgeChunker
from architera.knowledge.config import KnowledgeSettings
from architera.knowledge.models import KnowledgeDocument
from architera.knowledge.sync import (
    DOCUMENTS_FILE,
    KnowledgeSyncError,
    KnowledgeSynchronizer,
)

app = typer.Typer(
    help="Manage the local engineering knowledge base.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


@app.command()
def sync(
    from_cache: bool = typer.Option(
        False,
        "--from-cache",
        help="Rebuild the index using previously downloaded documents.",
    ),
) -> None:
    """Synchronize knowledge sources and build a local vector index."""

    # Embedding dependencies are optional.
    # Import them only when the knowledge command is executed.
    try:
        from architera.knowledge.embeddings import LocalEmbeddingProvider
        from architera.knowledge.index import (
            INDEX_FILENAME,
            KnowledgeIndex,
        )

    except ImportError:
        typer.echo(
            "Cannot load local embedding dependencies. Install ArchItera with the knowledge extra.",
            err=True,
        )

        raise typer.Exit(code=1) from None

    try:
        settings = KnowledgeSettings()

        typer.echo("ArchItera | Knowledge synchronization")

        if from_cache:
            typer.echo("Loading cached knowledge documents...")

            documents = _load_cached_documents(settings)

        else:
            typer.echo("Synchronizing external knowledge sources...")

            documents = KnowledgeSynchronizer(settings).sync()

        typer.echo(f"Documents: {len(documents)}")

        # Initialize the local embedding model before chunking
        # so the chunker can use its tokenizer and sequence limit.
        typer.echo("Loading local embedding model...")

        provider = LocalEmbeddingProvider(settings)

        chunker = KnowledgeChunker(
            settings,
            token_counter=provider.count_tokens,
            max_tokens=provider.max_tokens,
        )

        typer.echo("Splitting knowledge documents...")

        chunks = chunker.chunk(documents)

        typer.echo(f"Chunks: {len(chunks)}")

        # Generate semantic vectors locally.
        # This operation does not use a paid language model API.
        typer.echo("Building vector index...")

        index = KnowledgeIndex.build(
            chunks=chunks,
            provider=provider,
        )

        index_path = settings.knowledge_cache_dir.expanduser() / INDEX_FILENAME

        index.save(index_path)

    except KnowledgeSyncError as error:
        typer.echo(
            f"Knowledge synchronization failed: {error}",
            err=True,
        )

        raise typer.Exit(code=1) from None

    except Exception:
        # Do not expose downloaded content, credentials or raw
        # provider errors through the command-line interface.
        typer.echo(
            "Knowledge index generation failed. Check the local configuration, model and cache.",
            err=True,
        )

        raise typer.Exit(code=1) from None

    typer.echo("")
    typer.echo("Knowledge synchronization completed successfully.")
    typer.echo(f"Indexed chunks: {index.size}")
    typer.echo(f"Vector dimensions: {index.dimensions}")
    typer.echo(f"Index saved: {index_path.resolve()}")


def _load_cached_documents(
    settings: KnowledgeSettings,
) -> list[KnowledgeDocument]:
    """Restore validated knowledge documents from the local cache."""

    path = settings.knowledge_cache_dir.expanduser() / DOCUMENTS_FILE

    if not path.is_file():
        raise KnowledgeSyncError(
            "Knowledge document cache is missing. Run knowledge sync without --from-cache first."
        )

    data = json.loads(path.read_text(encoding="utf-8"))

    if data["schema_version"] != 1:
        raise KnowledgeSyncError("Unsupported knowledge document cache version.")

    documents = [KnowledgeDocument.model_validate(document) for document in data["documents"]]

    if not documents:
        raise KnowledgeSyncError("Knowledge document cache is empty.")

    return documents
