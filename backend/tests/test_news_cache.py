import asyncio
import json
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from app.data import news
from app.main import app
from app.utils.cache import SimpleCache


class NewsCacheTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.failed_sources = set()
        self.enterContext(patch.object(news, "news_cache", SimpleCache(
            ttl_seconds=600, max_entries=1, clock=lambda: self.now,
        )))
        self.enterContext(patch.object(news, "_news_inflight", None))
        self.provider = self.enterContext(patch.object(news.yf, "Search", side_effect=self.search))

    def search(self, source, news_count):
        self.assertEqual(news_count, 20)
        if source in self.failed_sources:
            raise RuntimeError("provider unavailable")
        source_index = news.company_name.index(source)
        return SimpleNamespace(news=[
            {"title": "Common headline" if index == 0 else f"Headline {source_index}-{index}",
             "providerPublishTime": 1_700_000_000 + source_index * 100 + index}
            for index in range(25)
        ])

    def request(self, query=""):
        async def fetch():
            messages = []
            path = "/api/v1/news"

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                messages.append(message)

            await app({
                "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
                "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": query.encode(),
                "headers": [], "client": ("127.0.0.1", 54321), "server": ("localhost", 8000),
            }, receive, send)
            body = b"".join(message.get("body", b"") for message in messages[1:])
            return messages[0]["status"], json.loads(body)

        return asyncio.run(fetch())

    def test_different_limits_share_one_bounded_deduplicated_feed(self):
        status, small = self.request("limit=5")
        self.assertEqual(status, 200)
        self.assertEqual(self.provider.call_count, 4)
        medium_status, medium = self.request("limit=12")
        default_status, default = self.request()
        large_status, large = self.request("limit=50")
        self.assertEqual((medium_status, default_status, large_status), (200, 200, 200))
        self.assertEqual([small["count"], medium["count"], default["count"], large["count"]], [5, 12, 15, 50])
        self.assertEqual(small["results"], large["results"][:5])
        self.assertEqual(medium["results"], large["results"][:12])
        titles = [item["title"] for item in large["results"]]
        self.assertEqual(len(titles), len(set(titles)))
        self.assertEqual(titles[0], "Headline 3-19")
        self.assertEqual(len(news.news_cache.get("combined")), 50)
        self.assertEqual(self.provider.call_count, 4)

    def test_duplicate_headlines_are_removed_before_slicing(self):
        with patch.object(news.yf, "Search", return_value=SimpleNamespace(news=[
            {"title": "Same headline", "providerPublishTime": 1_700_000_000},
            {"title": "Another headline", "providerPublishTime": 1_699_999_999},
        ])) as provider:
            status, result = self.request("limit=50")
        self.assertEqual(status, 200)
        self.assertEqual([item["title"] for item in result["results"]], ["Same headline", "Another headline"])
        self.assertEqual(provider.call_count, 4)

    def test_mixed_timestamps_sort_in_utc_deduplicate_and_serialize(self):
        feeds = [
            [
                {"title": "Missing first"},
                {"title": "Integer epoch", "providerPublishTime": 1_704_153_600},
                {"title": "Duplicate", "providerPublishTime": 0, "pubDate": "2024-01-02T06:00:00Z"},
                {"title": "Malformed second", "providerPublishTime": "not a date"},
            ],
            [
                {"content": {"title": "Fractional epoch", "providerPublishTime": 1_704_153_600.75}},
                {"content": {"title": "UTC text", "pubDate": "2024-01-02T00:00:00Z"}},
                {"content": {"title": "Offset text", "pubDate": "2024-01-02T05:30:00.5+05:30"}},
                {"title": "Duplicate", "providerPublishTime": 1_704_153_700},
            ],
            [
                {"title": "Crosses UTC date", "pubDate": "2024-01-02T01:00:00+02:00"},
                {"title": "Naive UTC", "pubDate": "2024-01-01T23:59:00"},
                {"title": "Valid fallback", "providerPublishTime": "broken", "pubDate": "2024-01-01T22:00:00Z"},
                {"title": "Unsupported third", "pubDate": {"timestamp": 1}},
            ],
            [{"title": "Before epoch", "providerPublishTime": -1}],
        ]

        def search(source, news_count):
            return SimpleNamespace(news=feeds[news.company_name.index(source)])

        self.provider.side_effect = search
        status, body = self.request("limit=50")
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 12)
        self.assertEqual([(item["title"], item["published"]) for item in body["results"]], [
            ("Fractional epoch", "Jan 02, 2024"),
            ("Offset text", "Jan 02, 2024"),
            ("Integer epoch", "Jan 02, 2024"),
            ("UTC text", "Jan 02, 2024"),
            ("Naive UTC", "Jan 01, 2024"),
            ("Crosses UTC date", "Jan 01, 2024"),
            ("Valid fallback", "Jan 01, 2024"),
            ("Duplicate", "Jan 01, 1970"),
            ("Before epoch", "Dec 31, 1969"),
            ("Missing first", None),
            ("Malformed second", None),
            ("Unsupported third", None),
        ])
        self.assertEqual(news.news_cache.get("combined")[0]["published"], datetime(
            2024, 1, 2, 0, 0, 0, 750000, tzinfo=timezone.utc,
        ))
        self.assertEqual(self.request("limit=2")[1]["results"], body["results"][:2])
        self.assertEqual(self.provider.call_count, 4)

    def test_unsupported_or_unrepresentable_timestamps_stay_missing(self):
        for value in (None, "", "1704153600", "2024-02-30T12:00:00Z",
                      "0001-01-01T00:00:00+01:00", float("nan"), float("inf"),
                      -float("inf"), 10**100, True, False, ["2024-01-01"]):
            with self.subTest(value=value):
                self.assertIsNone(news._normalize_published(value))
        self.assertEqual(news._normalize_published("2024-01-02"), datetime(2024, 1, 2, tzinfo=timezone.utc))

    def test_invalid_or_excessive_limits_are_rejected_before_provider_access(self):
        for query in ("limit=0", "limit=-1", "limit=51", "limit=10000", "limit=bogus"):
            with self.subTest(query=query):
                self.assertEqual(self.request(query)[0], 422)
        self.provider.assert_not_called()

    def test_concurrent_cold_requests_wait_for_one_feed(self):
        provider_entered, waiter_joined, proceed = Event(), Event(), Event()

        def search(source, news_count):
            if source == news.company_name[0]:
                provider_entered.set()
                if not proceed.wait(8):
                    raise AssertionError("Timed out waiting to release provider")
            return self.search(source, news_count)

        class SignalingFuture(Future):
            def result(self, timeout=None):
                waiter_joined.set()
                return super().result(timeout)

        self.provider.side_effect = search
        with patch.object(news, "Future", SignalingFuture):
            with ThreadPoolExecutor(max_workers=2) as workers:
                first = workers.submit(self.request, "limit=3")
                try:
                    self.assertTrue(provider_entered.wait(8))
                    second = workers.submit(self.request, "limit=12")
                    self.assertTrue(waiter_joined.wait(8))
                    self.assertEqual(self.provider.call_count, 1)
                finally:
                    proceed.set()
                first_status, first_body = first.result(10)
                second_status, second_body = second.result(10)
        self.assertEqual((first_status, second_status), (200, 200))
        self.assertEqual((first_body["count"], second_body["count"]), (3, 12))
        self.assertEqual(first_body["results"], second_body["results"][:3])
        self.assertEqual(self.provider.call_count, 4)

    def test_full_provider_failure_can_recover_on_the_next_request(self):
        self.failed_sources.update(news.company_name)
        with self.assertLogs(news.logger, level="WARNING"):
            self.assertEqual(self.request("limit=12")[0], 503)
        self.assertIsNone(news.news_cache.get("combined"))
        self.assertEqual(self.provider.call_count, 4)
        self.failed_sources.clear()
        self.assertEqual(self.request("limit=12")[0], 200)
        self.assertEqual(self.provider.call_count, 8)

    def test_partial_feed_is_usable_and_refreshed_after_original_ttl(self):
        self.failed_sources.add(news.company_name[0])
        with self.assertLogs(news.logger, level="WARNING"):
            self.assertEqual(self.request("limit=50")[0], 200)
        self.failed_sources.clear()
        self.now += 599
        self.assertEqual(self.request("limit=12")[0], 200)
        self.assertEqual(self.provider.call_count, 4)
        self.now += 1
        self.assertEqual(self.request("limit=12")[0], 200)
        self.assertEqual(self.provider.call_count, 8)
