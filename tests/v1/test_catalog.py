from __future__ import annotations

import pytest

from quant_trading.data.catalog import LocalDataCatalog


def test_catalog_writes_reproducible_parquet_and_manifest(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    first = catalog.write_bars(bars, dataset="bars", data_version="fixture-v1")
    second = catalog.write_bars(bars.sample(frac=1, random_state=7), dataset="bars", data_version="fixture-v1")

    assert first.sha256 == second.sha256
    assert first.path.exists()
    assert len(catalog.read_bars(dataset="bars", data_version="fixture-v1")) == len(bars)


def test_catalog_rejects_mutated_existing_data_version(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)
    catalog.write_bars(bars, dataset="bars", data_version="fixture-v1")
    changed = bars.copy()
    changed.loc[0, "close"] = 999.0

    with pytest.raises(ValueError, match="different content"):
        catalog.write_bars(changed, dataset="bars", data_version="fixture-v1")


def test_catalog_rejects_path_traversal_components(tmp_path, bars) -> None:
    catalog = LocalDataCatalog(tmp_path)

    with pytest.raises(ValueError, match="safe path"):
        catalog.write_bars(bars, dataset="../bars", data_version="fixture-v1")
    with pytest.raises(ValueError, match="safe path"):
        catalog.write_bars(bars, dataset="bars", data_version="../fixture-v1")
