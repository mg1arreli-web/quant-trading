#!/usr/bin/env python3
"""Fetch the expanded V3 universe (Nasdaq tech core + hedges + VIX) via yfinance.

Outputs a repo-style canonical bars parquet: session,symbol,open,close,volume,available_at
plus a manifest.json with SHA-256 fingerprints. Sessions follow the XNYS calendar.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from quant_trading.calendar import sessions_in_range  # noqa: E402

START = "2019-07-01"
END = date.today().isoformat()

TECH = [
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "AMD", "QCOM",
    "INTC", "MU", "MRVL", "TSM", "ASML", "KLAC", "LRCX", "AMAT", "TXN", "CRM",
    "ORCL", "ADBE", "NFLX", "PANW", "CRWD", "SMCI",
]
VOL_HEDGES = ["VIXY", "UVXY", "VXX"]
DEFENSIVE = ["GLD", "TLT", "IEF", "UUP", "XLP", "XLU", "XLV"]
BENCHMARKS = ["QQQ", "SPY", "IWM"]
VIX_TICKER = "^VIX"
VIX_SYMBOL = "VIX"

SYMBOL_MAP = {VIX_TICKER: VIX_SYMBOL}
SYMBOL_PATTERN = re.compile(r"^[A-Z][A-Z0-9.-]{0,9}$")


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def load_equity_universe(path: Path | None) -> tuple[list[str], dict[str, object]]:
    """Load catalog candidates from a text/CSV file so coverage updates need no code edit."""

    if path is None:
        return list(TECH), {"mode": "legacy_default", "path": None, "sha256": None}
    payload = path.read_bytes()
    if path.suffix.lower() == ".csv":
        frame = pd.read_csv(path)
        if "symbol" not in frame:
            raise SystemExit("equity universe CSV requires a symbol column")
        raw = frame["symbol"].astype(str).tolist()
    else:
        raw = [line.strip() for line in payload.decode().splitlines() if line.strip() and not line.startswith("#")]
    symbols = sorted({symbol.strip().upper() for symbol in raw})
    invalid = [symbol for symbol in symbols if not SYMBOL_PATTERN.fullmatch(symbol)]
    reserved = sorted(set(symbols).intersection((*VOL_HEDGES, *DEFENSIVE, *BENCHMARKS, VIX_SYMBOL)))
    if invalid:
        raise SystemExit(f"invalid equity symbols: {invalid}")
    if reserved:
        raise SystemExit(f"equity universe contains reserved hedge/benchmark symbols: {reserved}")
    if not symbols:
        raise SystemExit("equity universe is empty")
    return symbols, {"mode": "file", "path": str(path), "sha256": sha256_bytes(payload)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--equity-universe",
        type=Path,
        default=None,
        help="text file (one symbol per line) or CSV with symbol column",
    )
    args = parser.parse_args()
    tech, universe_source = load_equity_universe(args.equity_universe)
    all_yf = tech + VOL_HEDGES + DEFENSIVE + BENCHMARKS + [VIX_TICKER]
    print(f"downloading {len(all_yf)} tickers {START} -> {END} ...", flush=True)
    raw = yf.download(
        all_yf,
        start=START,
        end=(date.today() + timedelta(days=1)).isoformat(),
        auto_adjust=True,
        progress=False,
        threads=True,
    )
    if isinstance(raw.columns, pd.MultiIndex):
        close = raw["Close"]
        opn = raw["Open"]
        vol = raw["Volume"]
    else:  # single ticker fallback
        close = raw[["Close"]].rename(columns={"Close": all_yf[0]})
        opn = raw[["Open"]].rename(columns={"Open": all_yf[0]})
        vol = raw[["Volume"]].rename(columns={"Volume": all_yf[0]})

    rename = {c: SYMBOL_MAP.get(c, c) for c in close.columns}
    close = close.rename(columns=rename)
    opn = opn.rename(columns=rename)
    vol = vol.rename(columns=rename)

    symbols = sorted(close.columns.tolist())
    nyse = [pd.Timestamp(d, tz="UTC") for d in sessions_in_range(date(2019, 7, 1), date.today())]
    idx = pd.DatetimeIndex(
        [
            pd.Timestamp(timestamp).tz_localize("UTC")
            if timestamp.tzinfo is None
            else pd.Timestamp(timestamp).tz_convert("UTC")
            for timestamp in close.index
        ]
    )
    close.index = idx
    opn.index = idx
    vol.index = idx
    common = idx.intersection(pd.DatetimeIndex(nyse))
    close, opn, vol = close.loc[common], opn.loc[common], vol.loc[common]

    # Preserve listing gaps for equity candidates. The V3 research engine explicitly opts
    # into sparse equity coverage; benchmarks and hedges remain complete-session anchors.
    keep = []
    partial_equities = []
    dropped = {}
    for symbol in symbols:
        valid = close[symbol].notna() & opn[symbol].notna()
        missing = int((~valid).sum())
        if not valid.any():
            dropped[symbol] = "no finite open/close rows"
            continue
        finite = np.isfinite(close.loc[valid, symbol].to_numpy(dtype=float)).all()
        finite = finite and np.isfinite(opn.loc[valid, symbol].to_numpy(dtype=float)).all()
        if not finite:
            dropped[symbol] = "non-finite observed price"
            continue
        if missing and symbol not in tech:
            dropped[symbol] = f"{missing} missing required-session bars"
            continue
        if missing:
            partial_equities.append(symbol)
        keep.append(symbol)
    print(
        f"kept {len(keep)} symbols ({len(partial_equities)} sparse equities); dropped: {dropped}",
        flush=True,
    )
    keep = sorted(keep)
    close, opn, vol = close[keep], opn[keep], vol[keep]

    # VIX has no volume; give zeros. Round prices to 6 dp like a clean canonical feed.
    vol = vol.fillna(0.0)
    rows = []
    for symbol in keep:
        observed = close[symbol].notna() & opn[symbol].notna()
        frame = pd.DataFrame({
            "session": close.index[observed],
            "symbol": symbol,
            "open": opn.loc[observed, symbol].round(6).to_numpy(),
            "close": close.loc[observed, symbol].round(6).to_numpy(),
            "volume": vol.loc[observed, symbol].to_numpy(),
            "available_at": close.index[observed] + pd.Timedelta(hours=23, minutes=59),
        })
        rows.append(frame)
    bars = pd.concat(rows, ignore_index=True)
    bars["session"] = bars["session"].astype("datetime64[ms, UTC]")
    bars["available_at"] = bars["available_at"].astype("datetime64[us, UTC]")
    bars = bars.sort_values(["session", "symbol"]).reset_index(drop=True)

    first = bars["session"].min().date().isoformat()
    last = bars["session"].max().date().isoformat()
    # canonical logical-bar hash (stable CSV representation)
    canonical = bars.copy()
    canonical["session"] = canonical["session"].dt.strftime("%Y-%m-%d")
    canonical["available_at"] = canonical["available_at"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    canonical_csv = canonical.to_csv(index=False, lineterminator="\n").encode()
    canonical_sha = sha256_bytes(canonical_csv)
    version = f"yf-v3-{len(keep)}-{first}-to-{last}-{canonical_sha[:12]}"
    out_dir = REPO / "data" / "yfinance_daily_v3" / version
    if out_dir.exists():
        raise SystemExit(f"catalog version already exists; refusing to overwrite: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=False)
    parquet_path = out_dir / "bars.parquet"
    bars.to_parquet(parquet_path, index=False)
    payload = parquet_path.read_bytes()

    manifest = {
        "schema_version": 1,
        "canonicalization_version": 1,
        "dataset": "yfinance_daily_v3",
        "data_version": version,
        "artifact_path": "bars.parquet",
        "canonical_sha256": canonical_sha,
        "parquet_sha256": sha256_bytes(payload),
        "row_count": int(len(bars)),
        "first_session": first,
        "last_session": last,
        "expected_symbols": keep,
        "partial_equity_symbols": sorted(partial_equities),
        "universe_policy": "catalog_file_candidates_dynamic_selector",
        "universe_source": universe_source,
        "provenance": {
            "source": "yfinance_auto_adjusted_daily",
            "yf_version": yf.__version__,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "availability_evidence": "assumed_eod_research_not_provider_vintage",
            "vix_note": "^VIX stored as symbol VIX; volume zero; index used for regime + synthetic option pricing",
            "sessions": "XNYS calendar via exchange_calendars",
        },
        "sleeves": {
            "tech_core": sorted(set(tech) & set(keep)),
            "volatility_hedge": sorted(set(VOL_HEDGES) & set(keep)),
            "defensive_hedge": sorted(set(DEFENSIVE) & set(keep)),
            "benchmark": sorted(set(BENCHMARKS + [VIX_SYMBOL]) & set(keep)),
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {parquet_path} rows={len(bars)} version={version}")
    summary_keys = ("row_count", "first_session", "last_session", "expected_symbols")
    print(json.dumps({key: manifest[key] for key in summary_keys}, indent=1))


if __name__ == "__main__":
    main()
