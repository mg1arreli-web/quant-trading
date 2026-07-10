"""
Tests for broker/alpaca.py — mocked HTTP calls, TWAP, share calculations.
"""

from unittest.mock import MagicMock, patch

import pytest

from broker.alpaca import AlpacaExecutionAgent


class TestAlpacaExecutionAgent:
    def _make_agent(self):
        return AlpacaExecutionAgent(api_key="test_key", api_secret="test_secret")

    @patch("broker.alpaca.requests.get")
    def test_get_current_price_success(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"trade": {"p": 150.25}}
        mock_get.return_value = mock_response

        agent = self._make_agent()
        price = agent.get_current_price("AAPL")
        assert price == 150.25

    @patch("broker.alpaca.requests.get")
    def test_get_account_value_success(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"portfolio_value": "250000.50"}
        mock_get.return_value = mock_response

        agent = self._make_agent()
        agent._cache.clear()
        val = agent.get_account_value()
        assert val == 250000.50

    @patch("broker.alpaca.requests.get")
    def test_get_account_value_uses_cache(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"portfolio_value": "250000.50"}
        mock_get.return_value = mock_response

        agent = self._make_agent()
        agent._cache.clear()
        val1 = agent.get_account_value()
        val2 = agent.get_account_value()
        # Second call should use cache (only 1 HTTP call)
        assert val1 == val2
        assert mock_get.call_count == 1

    @patch("broker.alpaca.requests.get")
    def test_sync_holdings_success(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [
            {"symbol": "AAPL", "qty": "100"},
            {"symbol": "MSFT", "qty": "50"},
        ]
        mock_get.return_value = mock_response

        agent = self._make_agent()
        agent._cache.clear()
        holdings = agent.sync_holdings()
        assert holdings == {"AAPL": 100, "MSFT": 50}

    @patch("broker.alpaca.requests.post")
    @patch("broker.alpaca.requests.get")
    def test_execute_weights_is_disabled_during_v1_safety_migration(self, mock_get, mock_post):
        agent = self._make_agent()

        with pytest.raises(RuntimeError, match="disabled"):
            agent.execute_weights({"AAPL": 0.5}, prices_dict={"AAPL": 150.0})

        mock_get.assert_not_called()
        mock_post.assert_not_called()

    @patch("broker.alpaca.requests.get")
    def test_api_error_returns_default(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_response.text = "Unauthorized"
        mock_get.return_value = mock_response

        agent = self._make_agent()
        agent._cache.clear()
        val = agent.get_account_value()
        # Should fall back to default 100000.0
        assert val == 100000.0
