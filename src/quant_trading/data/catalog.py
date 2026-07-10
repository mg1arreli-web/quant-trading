"""Local immutable Parquet catalog with explicit provenance metadata."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd
from pydantic import BaseModel, ConfigDict

from .validation import validate_bars


class CatalogEntry(BaseModel):
    """Manifest for a reproducible local bar-data artifact."""

    model_config = ConfigDict(frozen=True)

    dataset: str
    data_version: str
    path: Path
    sha256: str
    row_count: int
    created_at: datetime


class LocalDataCatalog:
    """Persist validated bars as immutable Parquet plus a JSON manifest."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def _canonical_bytes(bars: pd.DataFrame) -> bytes:
        canonical = bars.sort_values(["session", "symbol"]).reset_index(drop=True)
        return canonical.to_csv(index=False, date_format="ISO8601").encode()

    @staticmethod
    def _safe_component(value: str, name: str) -> str:
        if not value or value in {".", ".."} or Path(value).name != value:
            raise ValueError(f"{name} must be a single safe path component")
        return value

    def write_bars(self, bars: pd.DataFrame, *, dataset: str, data_version: str) -> CatalogEntry:
        dataset = self._safe_component(dataset, "dataset")
        data_version = self._safe_component(data_version, "data_version")
        checked = validate_bars(bars)
        payload = self._canonical_bytes(checked)
        digest = hashlib.sha256(payload).hexdigest()
        directory = self.root / dataset / data_version
        directory.mkdir(parents=True, exist_ok=True)
        parquet_path = directory / "bars.parquet"
        manifest_path = directory / "manifest.json"

        if parquet_path.exists() or manifest_path.exists():
            existing = self.read_manifest(dataset=dataset, data_version=data_version)
            if existing.sha256 != digest:
                raise ValueError("data version already exists with different content")
            return existing

        entry = CatalogEntry(
            dataset=dataset,
            data_version=data_version,
            path=parquet_path,
            sha256=digest,
            row_count=len(checked),
            created_at=datetime.now(timezone.utc),
        )
        parquet_fd, parquet_tmp = tempfile.mkstemp(dir=directory, suffix=".parquet.tmp")
        manifest_fd, manifest_tmp = tempfile.mkstemp(dir=directory, suffix=".manifest.tmp")
        os.close(parquet_fd)
        try:
            checked.to_parquet(parquet_tmp, index=False)
            with os.fdopen(manifest_fd, "w") as manifest_file:
                manifest_file.write(entry.model_dump_json(indent=2))
            os.replace(parquet_tmp, parquet_path)
            os.replace(manifest_tmp, manifest_path)
        except Exception:
            for temporary_path in (parquet_tmp, manifest_tmp):
                if os.path.exists(temporary_path):
                    os.unlink(temporary_path)
            raise
        return entry

    def read_manifest(self, *, dataset: str, data_version: str) -> CatalogEntry:
        dataset = self._safe_component(dataset, "dataset")
        data_version = self._safe_component(data_version, "data_version")
        manifest_path = self.root / dataset / data_version / "manifest.json"
        return CatalogEntry.model_validate(json.loads(manifest_path.read_text()))

    def read_bars(self, *, dataset: str, data_version: str) -> pd.DataFrame:
        entry = self.read_manifest(dataset=dataset, data_version=data_version)
        # DuckDB provides a stable local query path; pandas keeps the caller API simple.
        with duckdb.connect() as connection:
            return connection.execute(
                "SELECT * FROM read_parquet(?) ORDER BY session, symbol", [str(entry.path)]
            ).fetchdf()
