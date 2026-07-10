from __future__ import annotations

import hashlib
import json
from datetime import date

import pandas as pd
import pytest

import quant_trading.data.catalog as catalog_module
from quant_trading.data.catalog import LocalDataCatalog
from quant_trading.errors import DataValidationError


def _artifact_path(tmp_path, *, dataset: str = "bars", data_version: str = "fixture-v1"):
    return tmp_path / dataset / data_version / "bars.parquet"


def test_catalog_writes_reproducible_parquet_and_manifest(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    first = catalog.write_bars(
        bars,
        dataset="bars",
        data_version="fixture-v1",
        expected_symbols=("MSFT", "AAPL"),
    )
    second = catalog.write_bars(
        bars.sample(frac=1, random_state=7),
        dataset="bars",
        data_version="fixture-v1",
        expected_symbols=("AAPL", "MSFT"),
    )

    assert first.sha256 == second.sha256
    assert first.schema_version == 1
    assert first.manifest_version == 1
    assert first.canonicalization_version == 1
    assert first.artifact_path == "bars.parquet"
    assert first.canonical_sha256 == first.sha256
    assert len(first.parquet_sha256) == 64
    assert not first.path.is_absolute()
    assert first.expected_symbols == ("AAPL", "MSFT")
    assert first.universe_policy == "frozen_static_ticker_universe"
    assert first.row_count == len(bars)
    assert first.first_session == date(2026, 1, 2)
    assert first.last_session == date(2026, 1, 6)
    assert _artifact_path(tmp_path).exists()
    assert len(catalog.read_bars(dataset="bars", data_version="fixture-v1")) == len(bars)


def test_catalog_verifies_parquet_byte_digest_on_bar_and_manifest_reads(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    catalog.write_bars(
        bars,
        dataset="bars",
        data_version="fixture-v1",
        expected_symbols=("AAPL", "MSFT"),
    )
    artifact_path = _artifact_path(tmp_path)
    artifact_path.write_bytes(artifact_path.read_bytes() + b"tamper")

    with pytest.raises(DataValidationError, match="Parquet byte SHA-256"):
        catalog.read_bars(dataset="bars", data_version="fixture-v1")
    with pytest.raises(DataValidationError, match="Parquet byte SHA-256"):
        catalog.read_manifest(dataset="bars", data_version="fixture-v1")


def test_catalog_verifies_logical_digest_after_exact_byte_digest(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    catalog.write_bars(
        bars,
        dataset="bars",
        data_version="fixture-v1",
        expected_symbols=("AAPL", "MSFT"),
    )
    artifact_path = _artifact_path(tmp_path)
    tampered = pd.read_parquet(artifact_path)
    tampered.loc[0, "close"] = 999.0
    tampered.to_parquet(artifact_path, index=False)
    manifest_path = tmp_path / "bars" / "fixture-v1" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["parquet_sha256"] = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(DataValidationError, match="canonical bar SHA-256"):
        catalog.read_bars(dataset="bars", data_version="fixture-v1")
    with pytest.raises(DataValidationError, match="canonical bar SHA-256"):
        catalog.read_manifest(dataset="bars", data_version="fixture-v1")


def test_catalog_rejects_payload_that_matches_manifest_hash_but_is_not_parquet(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    catalog.write_bars(
        bars, dataset="bars", data_version="fixture-v1", expected_symbols=("AAPL", "MSFT")
    )
    artifact_path = _artifact_path(tmp_path)
    artifact_path.write_bytes(b"not a parquet payload")
    manifest_path = tmp_path / "bars" / "fixture-v1" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["parquet_sha256"] = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(DataValidationError, match="cannot be read"):
        catalog.read_bars(dataset="bars", data_version="fixture-v1")


def test_catalog_read_verified_version_returns_the_verified_payload(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    entry = catalog.write_bars(
        bars, dataset="bars", data_version="fixture-v1", expected_symbols=("AAPL", "MSFT")
    )

    loaded_entry, loaded_bars, payload = catalog.read_verified_version(dataset="bars", data_version="fixture-v1")

    assert loaded_entry == entry
    assert len(loaded_bars) == len(bars)
    assert hashlib.sha256(payload).hexdigest() == entry.parquet_sha256


def test_catalog_rejects_forged_manifest_artifact_path(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    catalog.write_bars(
        bars, dataset="bars", data_version="fixture-v1", expected_symbols=("AAPL", "MSFT")
    )
    manifest_path = tmp_path / "bars" / "fixture-v1" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["artifact_path"] = "../../outside.parquet"
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(DataValidationError, match="manifest is invalid"):
        catalog.read_bars(dataset="bars", data_version="fixture-v1")


def test_catalog_rejects_manifest_identity_and_row_count_tampering(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    catalog.write_bars(
        bars, dataset="bars", data_version="fixture-v1", expected_symbols=("AAPL", "MSFT")
    )
    manifest_path = tmp_path / "bars" / "fixture-v1" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["dataset"] = "forged"
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(DataValidationError, match="identity"):
        catalog.read_bars(dataset="bars", data_version="fixture-v1")

    manifest["dataset"] = "bars"
    manifest["row_count"] += 1
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(DataValidationError, match="row_count"):
        catalog.read_bars(dataset="bars", data_version="fixture-v1")


def test_catalog_rejects_mutated_existing_data_version(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    catalog.write_bars(
        bars, dataset="bars", data_version="fixture-v1", expected_symbols=("AAPL", "MSFT")
    )
    changed = bars.copy()
    changed.loc[0, "close"] = 999.0

    with pytest.raises(ValueError, match="different content"):
        catalog.write_bars(
            changed, dataset="bars", data_version="fixture-v1", expected_symbols=("AAPL", "MSFT")
        )


def test_catalog_rejects_missing_expected_universe(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    missing_symbol = bars[bars["symbol"] != "MSFT"]

    with pytest.raises(DataValidationError, match="missing expected symbols.*MSFT"):
        catalog.write_bars(
            missing_symbol,
            dataset="bars",
            data_version="fixture-v1",
            expected_symbols=("AAPL", "MSFT"),
        )


def test_catalog_publishes_no_partial_version_when_atomic_rename_fails(tmp_path, bars, monkeypatch) -> None:
    catalog = LocalDataCatalog(tmp_path)

    def fail_rename(_source, _destination) -> None:
        raise OSError("simulated publication failure")

    monkeypatch.setattr(catalog_module.os, "rename", fail_rename)
    with pytest.raises(OSError, match="publication failure"):
        catalog.write_bars(
            bars, dataset="bars", data_version="fixture-v1", expected_symbols=("AAPL", "MSFT")
        )

    dataset_directory = tmp_path / "bars"
    assert not (dataset_directory / "fixture-v1").exists()
    assert list(dataset_directory.iterdir()) == []


def test_catalog_rejects_path_traversal_components(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)

    with pytest.raises(ValueError, match="safe path"):
        catalog.write_bars(
            bars, dataset="../bars", data_version="fixture-v1", expected_symbols=("AAPL", "MSFT")
        )
    with pytest.raises(ValueError, match="safe path"):
        catalog.write_bars(
            bars, dataset="bars", data_version="../fixture-v1", expected_symbols=("AAPL", "MSFT")
        )
    with pytest.raises(ValueError, match="safe path"):
        catalog.read_bars(dataset="bars", data_version="..\\fixture-v1")
