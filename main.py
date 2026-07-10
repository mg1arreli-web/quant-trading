"""Retired legacy backtest entry point.

The previous script produced time-leaking performance output. V1.1 requires the
new `quant backtest` implementation, whose signal and fill clocks are explicit.
"""

from __future__ import annotations


def main() -> None:
    raise RuntimeError(
        "The legacy backtest is disabled during the V1.1 safety migration. "
        "Use `quant backtest --bars <csv> --strategy equal-weight|momentum`."
    )


if __name__ == "__main__":
    main()
