"""Retired legacy scheduler entry point.

V1.1 deliberately does not run an automated daemon. The former implementation
submitted broker orders through a legacy path that is now disabled. Future
scheduling will be added only after data, replay, dry-run, and reconciliation
checks are complete.
"""

from __future__ import annotations


def main() -> None:
    raise RuntimeError(
        "The legacy daemon is disabled during the V1.1 safety migration. "
        "Use `quant backtest` or `quant dry-run`; no automatic broker execution is available."
    )


if __name__ == "__main__":
    main()
