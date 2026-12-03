import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app.utils.cache import SimpleCache


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.cache = SimpleCache(ttl_seconds=10, max_entries=3, clock=lambda: self.now)

    def test_hit_and_miss_distinguish_falsey_values_including_none(self):
        missed = object()
        self.assertIs(self.cache.get("unknown", missed), missed)
        for value in (False, 0, "", [], {}, None):
            with self.subTest(value=value):
                self.cache.set("value", value)
                self.assertIs(self.cache.get("value", missed), value)

    def test_reads_do_not_extend_ttl_and_expiration_cleans_unaccessed_keys(self):
        self.cache.set("oldest", 1)
        self.cache.set("another-old-key", 2)
        self.now += 1
        self.cache.set("fresh", 3)
        self.now += 8
        self.assertEqual(self.cache.get("oldest"), 1)
        self.now += 1
        self.assertIsNone(self.cache.get("missing"))
        self.assertEqual(list(self.cache._entries), ["fresh"])
        self.assertEqual(list(self.cache._deadlines), ["fresh"])
        self.now += 1
        self.cache.set("new", 4)
        self.assertEqual(list(self.cache._entries), ["new"])

    def test_lru_eviction_uses_reads_and_skips_misses(self):
        for key in "abc":
            self.cache.set(key, key)
        self.assertEqual(self.cache.get("a"), "a")
        self.assertIsNone(self.cache.get("missing"))
        self.cache.set("d", "d")
        self.assertIsNone(self.cache.get("b"))
        self.assertEqual(list(self.cache._entries), ["c", "a", "d"])

    def test_update_refreshes_ttl_and_recency_without_extra_entry(self):
        for key in "abc":
            self.cache.set(key, key)
        self.now += 4
        self.cache.set("a", "updated")
        self.assertEqual(list(self.cache._entries), ["b", "c", "a"])
        self.cache.set("d", "d")
        self.now += 6
        self.assertEqual(self.cache.get("a"), "updated")
        self.assertIsNone(self.cache.get("c"))
        self.assertEqual(set(self.cache._entries), {"a", "d"})

    def test_concurrent_reads_writes_and_eviction_keep_capacity_and_expiry_order_consistent(self):
        workers = 8
        cache = SimpleCache(ttl_seconds=10, max_entries=7, clock=lambda: self.now)
        start = Barrier(workers, timeout=8)
        missed = object()

        def exercise(worker):
            start.wait()
            for index in range(50):
                key = f"{worker}:{index}"
                cache.set(key, index)
                cache.set("shared", False)
                self.assertIn(cache.get(key, missed), (missed, index))
                self.assertIn(cache.get("shared", missed), (missed, False))
                with cache._lock:
                    self.assertLessEqual(len(cache._entries), 7)
                    self.assertEqual(set(cache._entries), set(cache._deadlines))

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for result in pool.map(exercise, range(workers)):
                self.assertIsNone(result)
        self.assertEqual(len(cache._entries), 7)
        self.now += 10
        self.assertIsNone(cache.get("missing"))
        self.assertFalse(cache._entries)
        self.assertFalse(cache._deadlines)
