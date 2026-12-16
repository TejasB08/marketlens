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

    def test_concurrent_same_ticker_coalesces_into_single_fetch(self):
        workers = 6
        start = Barrier(workers, timeout=5)
        fetch_entered = Event()
        allow_finish = Event()
        ticker_calls = 0
        count_lock = Lock()

        def provider_ticker(ticker):
            class Ticker:
                @property
                def info(self):
                    nonlocal ticker_calls
                    with count_lock:
                        ticker_calls += 1
                    fetch_entered.set()
                    allow_finish.wait(timeout=5)
                    return {"currentPrice": 2500.0, "previousClose": 2450.0, "volume": 1000}

                def history(self, period):
                    return self.parent.history

            t = Ticker()
            t.parent = self
            return t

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

        self.assertEqual(ticker_calls, 1)
        self.assertTrue(all(r is not None and r["current_price"] == 2500.0 for r in results))
        self.assertIsNotNone(self.stock_cache.get("RELIANCE.NS_6mo"))

    def test_concurrent_different_tickers_serialize_stock_info_only(self):
        tickers = ["TCS.NS", "INFY.NS", "HDFCBANK.NS", "ICICIBANK.NS"]
        start = Barrier(len(tickers), timeout=5)
        active_info = 0
        max_active_info = 0
        state_lock = Lock()
        history_df = self.history

        def provider_ticker(ticker):
            class Ticker:
                @property
                def info(self):
                    nonlocal active_info, max_active_info
                    with state_lock:
                        active_info += 1
                        max_active_info = max(max_active_info, active_info)
                    time.sleep(0.03)
                    with state_lock:
                        active_info -= 1
                    return {"currentPrice": 1500.0, "previousClose": 1480.0, "volume": 200}

                def history(self, period):
                    return history_df

            return Ticker()

        def call_fetch(symbol):
            start.wait()
            return fetch.get_stock_data(symbol, "6mo")

        with patch.object(fetch.yf, "Ticker", side_effect=provider_ticker):
            with ThreadPoolExecutor(max_workers=len(tickers)) as pool:
                results = list(pool.map(call_fetch, tickers))

        self.assertEqual(max_active_info, 1)
        self.assertEqual([r["ticker"] for r in results], tickers)

    def test_partial_result_without_current_price_not_cached_for_300s(self):
        calls = 0
        history_df = self.history
        partial_info = True

        def provider_ticker(ticker):
            class Ticker:
                @property
                def info(self):
                    nonlocal calls
                    calls += 1
                    if partial_info:
                        return {}
                    return {"currentPrice": 120.0, "previousClose": 100.0, "volume": 300}

                def history(self, period):
                    return history_df

            return Ticker()

        with patch.object(fetch.yf, "Ticker", side_effect=provider_ticker):
            first = fetch.get_stock_data("SBIN.NS", "6mo")
            self.assertIsNotNone(first)
            self.assertIsNone(first["current_price"])
            self.assertIsNone(self.stock_cache.get("SBIN.NS_6mo"))
            self.assertIsNotNone(self.partial_cache.get("SBIN.NS_6mo"))

            # Within 15s, partial result is reused.
            self.now += 14
            second = fetch.get_stock_data("SBIN.NS", "6mo")
            self.assertIs(second, first)
            self.assertEqual(calls, 1)

            # At 15s (well before 300s), partial cache expires and refetches.
            self.now += 1
            partial_info = False
            third = fetch.get_stock_data("SBIN.NS", "6mo")
            self.assertEqual(calls, 2)
            self.assertEqual(third["current_price"], 120.0)
            self.assertIsNotNone(self.stock_cache.get("SBIN.NS_6mo"))
