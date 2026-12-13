"""JSON export utilities for modernization reports."""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel


class JsonExporter:
    """Export structured data as JSON files."""

    def export_model(
        self,
        model: BaseModel,
        destination: Path,
    ) -> Path:
        """Serialize a Pydantic model to a JSON file."""
        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        destination.write_text(
            model.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )

        return destination

    def export_data(
        self,
        data: dict[str, Any],
        destination: Path,
    ) -> Path:
        """Serialize a JSON-compatible dictionary."""
        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        destination.write_text(
            json.dumps(
                data,
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        return destination
