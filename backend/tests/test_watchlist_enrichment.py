import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

import pandas as pd

from app.data import fetch
from app.services import watchlist_service
from app.utils.cache import SimpleCache


class WatchlistEnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.calls = Counter()
        self.unavailable = set()
        self.history = pd.DataFrame({"Close": range(100, 160)})
        self.enterContext(patch.object(fetch, "stock_cache", SimpleCache()))
        self.enterContext(patch.object(fetch, "_watchlist_failures", SimpleCache(
            ttl_seconds=30, max_entries=512, clock=lambda: self.now,
        )))
        self.enterContext(patch.object(fetch, "_watchlist_inflight", set()))
        self.enterContext(patch.object(fetch.yf, "Ticker", side_effect=self.provider_ticker))

    def provider_ticker(self, ticker):
        fixture = self

        class Ticker:
            def history(self, period):
                # The chart response supplies quote data alongside historical prices.
                fixture.calls["quote"] += 1
                fixture.calls["history"] += 1
                return fixture.history.iloc[:0] if ticker in fixture.unavailable else fixture.history

            def get_history_metadata(self):
                return {
                    "regularMarketPrice": 110,
                    "previousClose": 100,
                    "regularMarketVolume": 500,
                }

        return Ticker()

    def test_oversized_enrichment_stops_at_25_and_keeps_every_ticker_visible(self):
        tickers = [f"STOCK{index:02}.NS" for index in range(30)]
        self.unavailable.add(tickers[0])
        with patch.object(watchlist_service.watchlist_store, "list_tickers", return_value=tickers):
            rows = watchlist_service.get_watchlist(uuid4())
            self.assertEqual(self.calls, {"quote": 25, "history": 25})
            self.assertEqual([row.ticker for row in rows], tickers)
            self.assertIsNone(rows[0].current_price)
            self.assertEqual(rows[24].current_price, 110)
            self.assertTrue(all(row.current_price is None for row in rows[25:]))
            self.assertEqual(watchlist_service.get_watchlist(uuid4()), rows)
            self.assertEqual(self.calls, {"quote": 25, "history": 25})

    def test_failed_lookup_is_suppressed_until_ttl_then_recovers(self):
        ticker = "TEMP.NS"
        self.unavailable.add(ticker)
        self.assertEqual(fetch.batch_fetch_stocks([ticker], watchlist=True), {})
        self.now += 29
        self.unavailable.clear()
        self.assertEqual(fetch.batch_fetch_stocks([ticker], watchlist=True), {})
        self.assertEqual(self.calls, {"quote": 1, "history": 1})
        self.now += 1
        self.assertIn(ticker, fetch.batch_fetch_stocks([ticker], watchlist=True))
        self.assertEqual(self.calls, {"quote": 2, "history": 2})

    def test_negative_cache_capacity_evicts_lru_and_cleans_expired_entries(self):
        cache = SimpleCache(ttl_seconds=30, max_entries=2, clock=lambda: self.now)
        self.unavailable.update({"A.NS", "B.NS", "C.NS", "D.NS"})
        with patch.object(fetch, "_watchlist_failures", cache):
            fetch.batch_fetch_stocks(["A.NS", "B.NS", "A.NS", "C.NS", "A.NS", "B.NS"], watchlist=True)
            self.assertEqual(self.calls, {"quote": 4, "history": 4})
            self.assertEqual(list(cache._entries), ["A.NS_6mo", "B.NS_6mo"])
            self.now += 30
            fetch.batch_fetch_stocks(["D.NS"], watchlist=True)
            self.assertEqual(list(cache._entries), ["D.NS_6mo"])

    def test_successful_public_lookup_is_reused_even_during_watchlist_cooldown(self):
        ticker = "SHARED.NS"
        self.unavailable.add(ticker)
        self.assertEqual(fetch.batch_fetch_stocks([ticker], watchlist=True), {})
        self.unavailable.clear()
        self.assertIsNotNone(fetch.get_stock_data(ticker))
        self.assertIn(ticker, fetch.batch_fetch_stocks([ticker], watchlist=True))
        self.assertEqual(self.calls, {"quote": 2, "history": 2})

    def test_overlapping_refreshes_fetch_same_ticker_once_even_with_spare_capacity(self):
        entered, release = Event(), Event()
        ticker = "OVERLAP.NS"

        def provider(symbol):
            entered.set()
            if not release.wait(8):
                raise AssertionError("Provider gate timed out")
            return self.provider_ticker(symbol)

        with patch.object(fetch.yf, "Ticker", side_effect=provider) as mocked:
            with ThreadPoolExecutor(max_workers=1) as workers:
                pending = workers.submit(fetch.batch_fetch_stocks, [ticker], watchlist=True)
                try:
                    self.assertTrue(entered.wait(8))
                    self.assertEqual(fetch.batch_fetch_stocks([ticker], watchlist=True), {})
                    self.assertEqual(mocked.call_count, 1)
                finally:
                    release.set()
                self.assertIn(ticker, pending.result(10))
        self.assertEqual(self.calls, {"quote": 1, "history": 1})

    def test_concurrent_refreshes_share_inflight_budget(self):
        started, release = Barrier(5, timeout=8), Event()
        tickers = ["FIRST.NS", "SECOND.NS", "THIRD.NS", "FOURTH.NS"]

        def provider(ticker):
            started.wait()
            if not release.wait(8):
                raise AssertionError("Provider gate timed out")
            return self.provider_ticker(ticker)

        with patch.object(fetch.yf, "Ticker", side_effect=provider) as mocked:
            with ThreadPoolExecutor(max_workers=4) as workers:
                active = [workers.submit(fetch.batch_fetch_stocks, [ticker], watchlist=True) for ticker in tickers]
                try:
                    started.wait()
                    self.assertEqual(fetch.batch_fetch_stocks([tickers[0], "FIFTH.NS"], watchlist=True), {})
                    self.assertEqual(mocked.call_count, 4)
                finally:
                    release.set()
                for ticker, future in zip(tickers, active, strict=True):
                    self.assertIn(ticker, future.result(10))
        self.assertEqual(self.calls, {"quote": 4, "history": 4})
        self.assertIn("FIFTH.NS", fetch.batch_fetch_stocks(["FIFTH.NS"], watchlist=True))
        self.assertEqual(self.calls, {"quote": 5, "history": 5})
