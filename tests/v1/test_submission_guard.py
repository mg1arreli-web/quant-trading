from __future__ import annotations

import pytest

from scripts import check_no_order_submission as guard


@pytest.mark.parametrize(
    ("source", "expected_rule"),
    [
        (
            "from alpaca.trading.client import TradingClient\nclient = TradingClient('key', 'secret')",
            "alpaca-trading-client",
        ),
        ("client.submit_order(order)", "broker-order-call"),
        ("client.cancel_order_by_id(order_id)", "broker-order-call"),
        ("client.cancel_orders()", "broker-order-call"),
        ("client.replace_order_by_id(order_id, request)", "broker-order-call"),
        ("broker.close_all_positions()", "broker-order-call"),
        ("submit = client.submit_order\nsubmit(order)", "broker-order-call"),
        ("getattr(client, 'submit_order')(order)", "broker-order-call"),
        ("import requests as http\nhttp.post('https://example.test/signal')", "requests-post"),
        ("import requests\nsession = requests.Session()\nsession.post(url)", "requests-post"),
        ("session.request(method, url)", "requests-post"),
        ("from requests import request as send\nsend(method='post', url='https://example.test')", "requests-post"),
        ("import importlib\nimportlib.import_module('alpaca.trading.client')", "alpaca-trading-client"),
        ("endpoint = f'https://paper-api.alpaca.markets/v2/orders/{order_id}'", "order-endpoint"),
        ("endpoint = '/v2/' + 'orders'", "order-endpoint"),
    ],
)
def test_guard_detects_broker_submission_constructs(source: str, expected_rule: str) -> None:
    assert expected_rule in {violation.rule for violation in guard.scan_source(source)}


def test_guard_allows_read_only_requests_and_raising_dry_run_definition() -> None:
    source = """
import requests
from alpaca.data.historical import StockHistoricalDataClient


class AlpacaDryRunAdapter:
    def submit_order(self, order: object) -> None:
        raise RuntimeError("dry-run adapter cannot submit broker orders")


requests.get("https://data.example.test/bars")
requests.request("GET", "https://data.example.test/bars")
"""

    assert guard.scan_source(source) == []


def test_guard_scans_production_scripts_but_excludes_tests(tmp_path) -> None:
    production = tmp_path / "src" / "service.py"
    production.parent.mkdir()
    production.write_text("client.submit_order(order)\n", encoding="utf-8")
    fixture = tmp_path / "tests" / "fixture.py"
    fixture.parent.mkdir()
    fixture.write_text("requests.post('https://example.test')\n", encoding="utf-8")
    helper = tmp_path / "scripts" / "helper.py"
    helper.parent.mkdir()
    helper.write_text("endpoint = '/v2/orders'\n", encoding="utf-8")

    files = guard.find_python_files([tmp_path])

    assert files == [helper.resolve(), production.resolve()]


def test_guard_cli_reports_actionable_locations(tmp_path, capsys) -> None:
    source = tmp_path / "unsafe.py"
    source.write_text("requests.post('https://example.test')\n", encoding="utf-8")

    assert guard.main([str(source)]) == 1
    error = capsys.readouterr().err
    assert f"{source}:1:1" in error
    assert "[requests-post]" in error


def test_repository_production_sources_pass_submission_guard() -> None:
    assert guard.scan_paths([guard.REPOSITORY_ROOT]) == []
