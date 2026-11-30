import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from app.data import fetch
from app.main import app
from app.services import screener_service
from app.utils.cache import SimpleCache


class PriceChangeTests(unittest.TestCase):
    def setUp(self):
        self.info = {}
        self.history = pd.DataFrame({"Close": range(100, 170)})
        self.enterContext(patch.object(fetch, "stock_cache", SimpleCache()))
        self.enterContext(patch.object(fetch.yf, "Ticker", side_effect=self.stock))

    def stock(self, ticker):
        return SimpleNamespace(info=self.info[ticker], history=lambda period: self.history)

    def request(self, path):
        async def request_json():
            messages = []
            path_with_prefix = "/api/v1" + path

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                messages.append(message)

            await app({
                "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
                "scheme": "http", "path": path_with_prefix, "raw_path": path_with_prefix.encode(),
                "query_string": b"", "headers": [], "client": ("127.0.0.1", 54321),
                "server": ("localhost", 8000),
            }, receive, send)
            self.assertEqual(messages[0]["status"], 200)
            body = b"".join(message.get("body", b"") for message in messages[1:])

            def invalid_number(token):
                self.fail(f"Invalid JSON numeric constant: {token}")

            return json.loads(body, parse_constant=invalid_number)

        return asyncio.run(request_json())

    def test_quote_serializes_positive_negative_and_flat_changes(self):
        for symbol, current, previous, expected in (
            ("UP.NS", 115, 100, 15), ("DOWN.NS", 95.0, 100.0, -5),
            ("FLATINT.NS", 100, 100, 0), ("FLATFLOAT.NS", 100.0, 100.0, 0),
        ):
            with self.subTest(symbol=symbol):
                self.info[symbol] = {"currentPrice": current, "previousClose": previous, "volume": 0}
                quote = self.request("/quote/" + symbol)
                self.assertEqual(quote["change_percent"], expected)
                self.assertEqual(quote["volume"], 0)

    def test_zero_current_price_wins_over_fallback_for_int_and_float(self):
        for symbol, price in (("ZEROINT.NS", 0), ("ZEROFLOAT.NS", 0.0)):
            with self.subTest(symbol=symbol):
                self.info[symbol] = {"currentPrice": price, "regularMarketPrice": 99, "previousClose": 100}
                raw = fetch.get_stock_data(symbol)
                self.assertIs(type(raw["current_price"]), type(price))
                quote = self.request("/quote/" + symbol)
                self.assertEqual(quote["current_price"], 0)
                self.assertEqual(quote["change_percent"], -100)

    def test_missing_invalid_and_zero_denominator_changes_serialize_as_null(self):
        for index, invalid in enumerate((None, 0, 0.0, float("nan"), float("inf"), -float("inf"))):
            symbol = f"INVALID{index}.NS"
            with self.subTest(previous=invalid):
                self.info[symbol] = {"currentPrice": 100, "previousClose": invalid, "volume": float("nan")}
                quote = self.request("/quote/" + symbol)
                self.assertEqual(quote["current_price"], 100)
                self.assertEqual(quote["previous_close"], invalid if invalid == 0 else None)
                self.assertIsNone(quote["change_percent"])
                self.assertIsNone(quote["volume"])

    def test_nonfinite_quote_fields_are_null_in_untyped_overview_and_finite_fallback_works(self):
        for symbol in ("^NSEI", "^NSEBANK", "^BSESN"):
            self.info[symbol] = {"currentPrice": float("nan"), "regularMarketPrice": float("inf"),
                                 "previousClose": 100, "volume": -float("inf")}
        self.info["^NSEI"]["regularMarketPrice"] = 100.0
        overview = self.request("/market/overview")
        self.assertEqual(overview["NIFTY_50"]["change_percent"], 0)
        self.assertIsNone(overview["BANK_NIFTY"]["current_price"])
        self.assertIsNone(overview["BANK_NIFTY"]["change_percent"])
        self.assertIsNone(overview["SENSEX"]["volume"])

    def test_overflowed_change_is_null_even_when_source_prices_are_finite(self):
        self.info["OVERFLOW.NS"] = {"currentPrice": 1e308, "previousClose": 0.01}
        quote = self.request("/quote/OVERFLOW.NS")
        self.assertIsNone(quote["change_percent"])

    def test_flat_stock_counts_in_screener_movers_and_sector_average(self):
        self.info["INFY.NS"] = {"currentPrice": 100, "previousClose": 100}
        self.info["TCS.NS"] = {"currentPrice": 120, "previousClose": 100}
        with patch.object(screener_service, "NIFTY_50", ["INFY.NS", "TCS.NS"]):
            scan = self.request("/screener/scan")
            self.assertEqual([stock["change_percent"] for stock in scan["results"]], [0, 20])
            self.assertEqual(self.request("/market/movers")["losers"][0]["change_percent"], 0)
            sector = self.request("/market/sector-breakdown")[0]
            self.assertEqual((sector["stock_count"], sector["avg_change_percent"]), (2, 10))
