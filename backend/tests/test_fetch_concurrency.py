import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, Lock
from unittest.mock import patch

import pandas as pd

from app.data import fetch
from app.utils.cache import SimpleCache


class FetchConcurrencyAndCacheTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.history = pd.DataFrame({"Close": [100.0, 105.0, 110.0]})
        self.stock_cache = SimpleCache(ttl_seconds=300, max_entries=512, clock=lambda: self.now)
        self.partial_cache = SimpleCache(ttl_seconds=15, max_entries=512, clock=lambda: self.now)
        self.enterContext(patch.object(fetch, "stock_cache", self.stock_cache))
        self.enterContext(patch.object(fetch, "_partial_stock_cache", self.partial_cache))
        self.enterContext(patch.object(fetch, "_inflight_tickers", {}))

    def test_normalize_ticker_adds_nse_suffix_to_bare_symbols(self):
        self.assertEqual(fetch.normalize_ticker("tcs"), "TCS.NS")
        self.assertEqual(fetch.normalize_ticker("  tcs  "), "TCS.NS")
        self.assertEqual(fetch.normalize_ticker("reliance.bo"), "RELIANCE.BO")
        self.assertEqual(fetch.normalize_ticker("^nsei"), "^NSEI")

    def test_bare_and_normalized_ticker_share_cached_data(self):
        metadata = {
            "regularMarketPrice": 2500.0,
            "previousClose": 2450.0,
            "regularMarketVolume": 1000,
        }
        provider_ticker = patch.object(fetch.yf, "Ticker", return_value=self._ticker_stub(metadata))
        with provider_ticker as ticker_factory:
            bare_result = fetch.get_stock_data("tcs", "6mo")
            suffixed_result = fetch.get_stock_data("TCS.NS", "6mo")

        ticker_factory.assert_called_once_with("TCS.NS")
        self.assertIs(suffixed_result, bare_result)
        self.assertEqual(bare_result["ticker"], "TCS.NS")

    def test_watchlist_bare_ticker_uses_normalized_cache_key(self):
        metadata = {
            "regularMarketPrice": 2500.0,
            "previousClose": 2450.0,
            "regularMarketVolume": 1000,
        }
        with (
            patch.object(fetch, "_watchlist_failures", SimpleCache(ttl_seconds=30, max_entries=512)),
            patch.object(fetch, "_watchlist_inflight", set()),
            patch.object(fetch.yf, "Ticker", return_value=self._ticker_stub(metadata)) as ticker_factory,
        ):
            result = fetch._get_watchlist_stock_data("tcs", "6mo")

        ticker_factory.assert_called_once_with("TCS.NS")
        self.assertEqual(result["ticker"], "TCS.NS")

    def _ticker_stub(self, metadata, history=None):
        history_df = self.history if history is None else history

        class Ticker:
            @property
            def info(self):
                raise AssertionError("get_stock_data must not access stock.info")

            def history(self, period):
                return history_df

            def get_history_metadata(self):
                return metadata

        return Ticker()

    def test_concurrent_same_ticker_coalesces_into_single_fetch(self):
        workers = 6
        start = Barrier(workers, timeout=5)
        fetch_entered = Event()
        allow_finish = Event()
        ticker_factory_calls = 0
        count_lock = Lock()
        metadata = {
            "regularMarketPrice": 2500.0,
            "previousClose": 2450.0,
            "regularMarketVolume": 1000,
        }

        def provider_ticker(ticker):
            nonlocal ticker_factory_calls
            with count_lock:
                ticker_factory_calls += 1
            fetch_entered.set()
            allow_finish.wait(timeout=5)
            return self._ticker_stub(metadata)

        def call_fetch():
            start.wait()
            return fetch.get_stock_data("RELIANCE.NS", "6mo")

        with patch.object(fetch.yf, "Ticker", side_effect=provider_ticker):
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(call_fetch) for _ in range(workers)]
                self.assertTrue(fetch_entered.wait(timeout=5))
                time.sleep(0.05)
                allow_finish.set()
                results = [future.result(timeout=5) for future in futures]

        self.assertEqual(ticker_factory_calls, 1)
        self.assertTrue(all(r is not None and r["current_price"] == 2500.0 for r in results))
        self.assertIsNotNone(self.stock_cache.get("RELIANCE.NS_6mo"))

    def test_previous_close_falls_back_to_history_and_ignores_chart_previous_close(self):
        metadata = {
            "regularMarketPrice": 120.0,
            "regularMarketVolume": 300,
            "chartPreviousClose": 50.0,
        }
        with patch.object(fetch.yf, "Ticker", return_value=self._ticker_stub(metadata)):
            result = fetch.get_stock_data("FALLBACK.NS", "6mo")

        self.assertIsNotNone(result)
        self.assertEqual(result["previous_close"], 105.0)
        self.assertEqual(result["change_percent"], 14.29)

    def test_previous_close_from_metadata_takes_precedence_over_history(self):
        metadata = {
            "regularMarketPrice": 120.0,
            "regularMarketVolume": 300,
            "previousClose": 100.0,
            "chartPreviousClose": 50.0,
        }
        with patch.object(fetch.yf, "Ticker", return_value=self._ticker_stub(metadata)):
            result = fetch.get_stock_data("METADATA.NS", "6mo")

        self.assertIsNotNone(result)
        self.assertEqual(result["previous_close"], 100.0)
        self.assertEqual(result["change_percent"], 20.0)

    def test_stock_info_is_never_accessed(self):
        metadata = {
            "regularMarketPrice": 1500.0,
            "previousClose": 1480.0,
            "regularMarketVolume": 200,
        }
        with patch.object(fetch.yf, "Ticker", return_value=self._ticker_stub(metadata)):
            result = fetch.get_stock_data("NOINFO.NS", "6mo")

        self.assertIsNotNone(result)
        self.assertEqual(result["current_price"], 1500.0)

    def test_partial_result_without_current_price_not_cached_for_300s(self):
        for suffix, partial_metadata in (
            ("NONE", {"regularMarketPrice": None, "regularMarketVolume": 300}),
            ("MISSING", {"regularMarketVolume": 300}),
        ):
            with self.subTest(regularMarketPrice=suffix):
                ticker = f"SBIN_{suffix}.NS"
                cache_key = f"{ticker}_6mo"
                calls = 0

                def provider_ticker(symbol):
                    nonlocal calls
                    calls += 1
                    metadata = partial_metadata if calls == 1 else {
                        "regularMarketPrice": 120.0,
                        "previousClose": 100.0,
                        "regularMarketVolume": 300,
                    }
                    return self._ticker_stub(metadata)

                with patch.object(fetch.yf, "Ticker", side_effect=provider_ticker):
                    first = fetch.get_stock_data(ticker, "6mo")
                    self.assertIsNotNone(first)
                    self.assertIsNone(first["current_price"])
                    self.assertIsNone(self.stock_cache.get(cache_key))
                    self.assertIs(self.partial_cache.get(cache_key), first)

                    # Within the 15s partial-cache TTL, reuse the partial result.
                    self.now += 14
                    second = fetch.get_stock_data(ticker, "6mo")
                    self.assertIs(second, first)
                    self.assertEqual(calls, 1)

                    # At 15s, the partial entry expires and a complete result uses stock_cache.
                    self.now += 1
                    third = fetch.get_stock_data(ticker, "6mo")
                    self.assertEqual(calls, 2)
                    self.assertEqual(third["current_price"], 120.0)
                    self.assertIs(self.stock_cache.get(cache_key), third)
                    self.assertIsNone(self.partial_cache.get(cache_key))
