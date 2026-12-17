"""Local semantic embeddings for knowledge retrieval."""

from collections.abc import Sequence

import numpy as np

from architera.knowledge.config import KnowledgeSettings


class LocalEmbeddingProvider:
    """Convert text into semantic vectors using a local model."""

    def __init__(
        self,
        settings: KnowledgeSettings | None = None,
        *,
        local_files_only: bool = False,
    ) -> None:
        self.settings = settings if settings is not None else KnowledgeSettings()

        self.model_name = self.settings.knowledge_embedding_model
        self.batch_size = self.settings.knowledge_embedding_batch_size

        # Load the optional dependency only when embeddings are needed.
        from sentence_transformers import SentenceTransformer

        # Run inference locally without executing custom remote model code.
        self.model = SentenceTransformer(
            self.model_name,
            device="cpu",
            trust_remote_code=False,
            local_files_only=local_files_only,
        )

    def embed(
        self,
        texts: Sequence[str],
    ) -> np.ndarray:
        """Convert multiple texts into normalized embedding vectors."""

        if not texts:
            raise ValueError("At least one text is required.")

        if any(not text.strip() for text in texts):
            raise ValueError("Embedding texts must not be empty.")

        # Validate input lengths to prevent silent model truncation.
        tokenized = self.model.tokenizer(
            list(texts),
            truncation=False,
            add_special_tokens=True,
        )

        if any(len(token_ids) > self.model.max_seq_length for token_ids in tokenized["input_ids"]):
            raise ValueError("Text exceeds the embedding model's maximum sequence length.")

        # Encode texts in batches and normalize vectors for similarity search.
        return self.model.encode(
            list(texts),
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )

    def embed_query(self, query: str) -> np.ndarray:
        """Convert a single search query into an embedding vector."""

        return self.embed([query])[0]

    @property
    def max_tokens(self) -> int:
        """Return the maximum supported input length in tokens."""
        return self.model.max_seq_length

    def count_tokens(self, text: str) -> int:
        """Count tokens using the embedding model's tokenizer."""
        tokens = self.model.tokenizer(
            text,
            truncation=False,
            add_special_tokens=True,
            verbose=False,
        )

        return len(tokens["input_ids"])
