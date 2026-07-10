"""Atomic local Parquet catalog with verified content and provenance."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import pandas as pd
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from ..errors import DataValidationError
from .validation import (
    BAR_COLUMNS,
    canonical_bars_bytes,
    canonical_bars_sha256,
    normalize_expected_symbols,
    validate_bars,
)

MANIFEST_SCHEMA_VERSION: Literal[1] = 1
ARTIFACT_FILENAME = "bars.parquet"
MANIFEST_FILENAME = "manifest.json"
FROZEN_UNIVERSE_POLICY: Literal["frozen_static_ticker_universe"] = "frozen_static_ticker_universe"


def _validated_symbols(symbols: tuple[str, ...]) -> tuple[str, ...]:
    try:
        return normalize_expected_symbols(symbols)
    except DataValidationError as error:
        raise ValueError(str(error)) from error


def _non_empty_text(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("provenance text fields cannot be empty")
    return stripped


class SourceRequest(BaseModel):
    """The external or local request that produced a catalog artifact."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    symbols: tuple[str, ...]
    start: datetime
    end: datetime

    @field_validator("source")
    @classmethod
    def validate_source(cls, value: str) -> str:
        return _non_empty_text(value)

    @field_validator("symbols")
    @classmethod
    def canonicalize_symbols(cls, symbols: tuple[str, ...]) -> tuple[str, ...]:
        return _validated_symbols(symbols)

    @field_validator("start", "end")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("source request timestamps must be timezone-aware")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def require_ordered_range(self) -> "SourceRequest":
        if self.start >= self.end:
            raise ValueError("source request start must be before end")
        return self


class CatalogProvenance(BaseModel):
    """Immutable retrieval and interpretation policy for a catalog artifact."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_request: SourceRequest
    feed: str
    adjustment: str
    retrieved_at: datetime
    exchange_calendar: str
    availability_policy: str

    @field_validator("feed", "adjustment", "exchange_calendar", "availability_policy")
    @classmethod
    def validate_text(cls, value: str) -> str:
        return _non_empty_text(value)

    @field_validator("retrieved_at")
    @classmethod
    def require_retrieval_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("retrieved_at must be timezone-aware")
        return value.astimezone(timezone.utc)


class CatalogEntry(BaseModel):
    """Manifest for one immutable and reproducible daily-bar artifact."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    canonicalization_version: Literal[1] = 1
    dataset: str
    data_version: str
    artifact_path: Literal["bars.parquet"] = "bars.parquet"
    canonical_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    parquet_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    row_count: int = Field(gt=0)
    first_session: date
    last_session: date
    expected_symbols: tuple[str, ...]
    universe_policy: Literal["frozen_static_ticker_universe"] = "frozen_static_ticker_universe"
    provenance: CatalogProvenance

    @field_validator("expected_symbols")
    @classmethod
    def canonicalize_symbols(cls, symbols: tuple[str, ...]) -> tuple[str, ...]:
        return _validated_symbols(symbols)

    @model_validator(mode="after")
    def validate_manifest_contract(self) -> "CatalogEntry":
        if self.first_session > self.last_session:
            raise ValueError("first_session cannot follow last_session")
        if self.provenance.source_request.symbols != self.expected_symbols:
            raise ValueError("source request symbols must match expected_symbols")
        return self

    @property
    def path(self) -> Path:
        """Backward-compatible relative path; callers must resolve it via the catalog."""
        return Path(self.artifact_path)

    @property
    def sha256(self) -> str:
        """Compatibility alias for the logical, canonical bar-content digest."""
        return self.canonical_sha256

    @property
    def manifest_version(self) -> int:
        """Explicit alias for the manifest schema version."""
        return self.schema_version

    @property
    def created_at(self) -> datetime:
        """Backward-compatible alias for the provenance retrieval timestamp."""
        return self.provenance.retrieved_at


class LocalDataCatalog:
    """Persist and verify daily bars under immutable dataset/version identities."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def _canonical_bytes(bars: pd.DataFrame) -> bytes:
        return canonical_bars_bytes(bars)

    @staticmethod
    def _safe_component(value: str, name: str) -> str:
        if (
            not value
            or value in {".", ".."}
            or Path(value).name != value
            or "/" in value
            or "\\" in value
            or "\x00" in value
        ):
            raise ValueError(f"{name} must be a single safe path component")
        return value

    @staticmethod
    def _file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as artifact_file:
            for chunk in iter(lambda: artifact_file.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _version_directory(self, *, dataset: str, data_version: str) -> Path:
        return self.root / dataset / data_version

    def _ensure_catalog_path(self, path: Path) -> None:
        try:
            path.resolve(strict=False).relative_to(self.root.resolve(strict=False))
        except ValueError as error:
            raise DataValidationError("catalog path escapes the configured root") from error

    @staticmethod
    def _default_provenance(
        *, expected_symbols: tuple[str, ...], first_session: date, last_session: date
    ) -> CatalogProvenance:
        start = datetime(first_session.year, first_session.month, first_session.day, tzinfo=timezone.utc)
        end_date = last_session + timedelta(days=1)
        end = datetime(end_date.year, end_date.month, end_date.day, tzinfo=timezone.utc)
        return CatalogProvenance(
            source_request=SourceRequest(
                source="caller_provided",
                symbols=expected_symbols,
                start=start,
                end=end,
            ),
            feed="unspecified",
            adjustment="unspecified",
            retrieved_at=datetime.now(timezone.utc),
            exchange_calendar="XNYS",
            availability_policy="available_at_column",
        )

    @staticmethod
    def _same_provenance_policy(left: CatalogProvenance, right: CatalogProvenance) -> bool:
        return (
            left.source_request == right.source_request
            and left.feed == right.feed
            and left.adjustment == right.adjustment
            and left.exchange_calendar == right.exchange_calendar
            and left.availability_policy == right.availability_policy
        )

    def _load_manifest(self, directory: Path, *, dataset: str, data_version: str) -> CatalogEntry:
        manifest_path = directory / MANIFEST_FILENAME
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise DataValidationError("catalog manifest is missing or is not a regular file")
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            entry = CatalogEntry.model_validate(payload)
        except (OSError, json.JSONDecodeError, ValidationError) as error:
            raise DataValidationError("catalog manifest is invalid") from error
        if entry.dataset != dataset or entry.data_version != data_version:
            raise DataValidationError("catalog manifest identity does not match the requested dataset version")
        return entry

    def _read_verified_directory(
        self, directory: Path, *, dataset: str, data_version: str
    ) -> tuple[CatalogEntry, pd.DataFrame, bytes]:
        self._ensure_catalog_path(directory)
        if directory.is_symlink() or not directory.is_dir():
            raise DataValidationError("catalog version directory is missing or is not a regular directory")
        entry = self._load_manifest(directory, dataset=dataset, data_version=data_version)
        artifact_path = directory / ARTIFACT_FILENAME
        if artifact_path.is_symlink() or not artifact_path.is_file():
            raise DataValidationError("catalog bar artifact is missing or is not a regular file")
        try:
            payload = artifact_path.read_bytes()
        except OSError as error:
            raise DataValidationError("catalog bar artifact cannot be read") from error
        parquet_digest = hashlib.sha256(payload).hexdigest()
        if entry.parquet_sha256 != parquet_digest:
            raise DataValidationError("catalog Parquet byte SHA-256 does not match the manifest")
        try:
            bars = pq.read_table(io.BytesIO(payload)).to_pandas()
        except Exception as error:
            raise DataValidationError("catalog bar artifact cannot be read") from error

        checked = validate_bars(bars, expected_symbols=entry.expected_symbols)
        actual_row_count = len(checked)
        actual_first_session = checked["session"].min().date()
        actual_last_session = checked["session"].max().date()
        actual_symbols = tuple(sorted(checked["symbol"].unique()))
        if entry.row_count != actual_row_count:
            raise DataValidationError("catalog manifest row_count does not match the bar artifact")
        if entry.first_session != actual_first_session or entry.last_session != actual_last_session:
            raise DataValidationError("catalog manifest session coverage does not match the bar artifact")
        if entry.expected_symbols != actual_symbols:
            raise DataValidationError("catalog manifest expected_symbols do not match the bar artifact")
        actual_digest = canonical_bars_sha256(checked)
        if entry.canonical_sha256 != actual_digest:
            raise DataValidationError("catalog canonical bar SHA-256 does not match the manifest")
        return entry, checked, payload

    def _existing_entry(
        self,
        *,
        dataset: str,
        data_version: str,
        canonical_sha256: str,
        row_count: int,
        first_session: date,
        last_session: date,
        expected_symbols: tuple[str, ...],
        provenance: CatalogProvenance,
        compare_provenance: bool,
    ) -> CatalogEntry:
        existing, _, _ = self._read_verified_directory(
            self._version_directory(dataset=dataset, data_version=data_version),
            dataset=dataset,
            data_version=data_version,
        )
        if existing.canonical_sha256 != canonical_sha256:
            raise ValueError("data version already exists with different content")
        if (
            existing.row_count != row_count
            or existing.first_session != first_session
            or existing.last_session != last_session
            or existing.expected_symbols != expected_symbols
        ):
            raise ValueError("data version already exists with different manifest metadata")
        if compare_provenance and not self._same_provenance_policy(existing.provenance, provenance):
            raise ValueError("data version already exists with different provenance")
        return existing

    def write_bars(
        self,
        bars: pd.DataFrame,
        *,
        dataset: str,
        data_version: str,
        expected_symbols: tuple[str, ...] | list[str] | set[str],
        provenance: CatalogProvenance | None = None,
    ) -> CatalogEntry:
        """Validate bars and atomically publish a complete version directory."""
        dataset = self._safe_component(dataset, "dataset")
        data_version = self._safe_component(data_version, "data_version")
        expected = normalize_expected_symbols(expected_symbols)
        checked = validate_bars(bars, expected_symbols=expected)
        digest = canonical_bars_sha256(checked)
        first_session = checked["session"].min().date()
        last_session = checked["session"].max().date()
        supplied_provenance = provenance is not None
        manifest_provenance = provenance or self._default_provenance(
            expected_symbols=expected,
            first_session=first_session,
            last_session=last_session,
        )
        self.root.mkdir(parents=True, exist_ok=True)
        dataset_directory = self.root / dataset
        self._ensure_catalog_path(dataset_directory)
        if dataset_directory.is_symlink():
            raise DataValidationError("catalog dataset directory cannot be a symbolic link")
        dataset_directory.mkdir(parents=True, exist_ok=True)
        version_directory = self._version_directory(dataset=dataset, data_version=data_version)
        if version_directory.exists() or version_directory.is_symlink():
            return self._existing_entry(
                dataset=dataset,
                data_version=data_version,
                canonical_sha256=digest,
                row_count=len(checked),
                first_session=first_session,
                last_session=last_session,
                expected_symbols=expected,
                provenance=manifest_provenance,
                compare_provenance=supplied_provenance,
            )

        staging_directory = Path(tempfile.mkdtemp(prefix=f".{data_version}.", dir=dataset_directory))
        try:
            artifact_path = staging_directory / ARTIFACT_FILENAME
            checked.loc[:, BAR_COLUMNS].to_parquet(artifact_path, index=False)
            candidate = CatalogEntry(
                schema_version=MANIFEST_SCHEMA_VERSION,
                canonicalization_version=1,
                dataset=dataset,
                data_version=data_version,
                canonical_sha256=digest,
                parquet_sha256=self._file_sha256(artifact_path),
                row_count=len(checked),
                first_session=first_session,
                last_session=last_session,
                expected_symbols=expected,
                universe_policy=FROZEN_UNIVERSE_POLICY,
                provenance=manifest_provenance,
            )
            manifest_path = staging_directory / MANIFEST_FILENAME
            with manifest_path.open("w", encoding="utf-8") as manifest_file:
                manifest_file.write(candidate.model_dump_json(indent=2))
                manifest_file.flush()
                os.fsync(manifest_file.fileno())
            with (staging_directory / ARTIFACT_FILENAME).open("rb") as artifact_file:
                os.fsync(artifact_file.fileno())
            self._read_verified_directory(staging_directory, dataset=dataset, data_version=data_version)
            try:
                os.rename(staging_directory, version_directory)
            except OSError:
                if version_directory.exists() or version_directory.is_symlink():
                    return self._existing_entry(
                        dataset=dataset,
                        data_version=data_version,
                        canonical_sha256=digest,
                        row_count=len(checked),
                        first_session=first_session,
                        last_session=last_session,
                        expected_symbols=expected,
                        provenance=manifest_provenance,
                        compare_provenance=supplied_provenance,
                    )
                raise
        finally:
            if staging_directory.exists():
                shutil.rmtree(staging_directory)
        return candidate

    def read_manifest(self, *, dataset: str, data_version: str) -> CatalogEntry:
        """Read a manifest only after verifying its artifact and all content metadata."""
        dataset = self._safe_component(dataset, "dataset")
        data_version = self._safe_component(data_version, "data_version")
        entry, _, _ = self._read_verified_directory(
            self._version_directory(dataset=dataset, data_version=data_version),
            dataset=dataset,
            data_version=data_version,
        )
        return entry

    def read_verified_version(self, *, dataset: str, data_version: str) -> tuple[CatalogEntry, pd.DataFrame, bytes]:
        """Return one manifest/data pair from a single verified directory read."""
        dataset = self._safe_component(dataset, "dataset")
        data_version = self._safe_component(data_version, "data_version")
        return self._read_verified_directory(
            self._version_directory(dataset=dataset, data_version=data_version),
            dataset=dataset,
            data_version=data_version,
        )

    def read_bars(self, *, dataset: str, data_version: str) -> pd.DataFrame:
        """Read bars only after recomputing and matching the canonical digest."""
        dataset = self._safe_component(dataset, "dataset")
        data_version = self._safe_component(data_version, "data_version")
        _, bars, _ = self._read_verified_directory(
            self._version_directory(dataset=dataset, data_version=data_version),
            dataset=dataset,
            data_version=data_version,
        )
        return bars
