import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from sqlalchemy import event, inspect, insert, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.data import watchlist_store
from app.data.db import create_database_engine
from app.data.models import User, WatchlistItem
from app.services.watchlist_service import WATCHLIST_LIMIT, add_to_watchlist, get_watchlist
from test_database import _load_test_settings


class WatchlistConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Both workers need to see committed seed rows in the disposable database.
        settings = _load_test_settings()
        cls.engine = create_database_engine(settings)
        cls.addClassCleanup(cls.engine.dispose)
        with cls.engine.connect() as connection:
            if (connection.scalar(text("SELECT current_database()")) != settings.database
                    or inspect(connection).get_table_names(schema="public")
                    or inspect(connection).get_view_names(schema="public")):
                raise RuntimeError("Watchlist concurrency tests require an empty disposable database.")
            connection.commit()
            cls.migration = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            cls.migration.attributes["connection"] = connection
            command.upgrade(cls.migration, "head")
        cls.addClassCleanup(cls.remove_test_schema)

    @classmethod
    def remove_test_schema(cls):
        with cls.engine.begin() as connection:
            cls.migration.attributes["connection"] = connection
            command.downgrade(cls.migration, "base")
            connection.execute(text("DROP TABLE alembic_version"))

    def setUp(self):
        self.enterContext(patch.object(watchlist_store, "get_session_factory", return_value=sessionmaker(self.engine)))
        with self.engine.begin() as connection:
            self.user_id = connection.scalar(insert(User).values(google_sub=self.id()).returning(User.id))
            connection.execute(insert(WatchlistItem), [
                {"user_id": self.user_id, "ticker": f"STOCK{index:02}.NS"} for index in range(WATCHLIST_LIMIT - 1)
            ])

    def race(self, first_ticker, second_ticker):
        barrier = Barrier(2, timeout=8)
        connections = set()

        def synchronize(connection, cursor, statement, parameters, context, executemany):
            if "FOR UPDATE" in statement:
                connections.add(id(connection.connection.driver_connection))
                barrier.wait()

        event.listen(self.engine, "before_cursor_execute", synchronize)
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                first = workers.submit(add_to_watchlist, first_ticker, self.user_id)
                second = workers.submit(add_to_watchlist, second_ticker, self.user_id)
                results = [first.result(10), second.result(10)]
        finally:
            event.remove(self.engine, "before_cursor_execute", synchronize)
        self.assertEqual(len(connections), 2)
        return results

    def test_concurrent_distinct_additions_cannot_exceed_the_final_slot(self):
        self.assertCountEqual(self.race("FINAL1.NS", "FINAL2.NS"), [True, False])
        tickers = watchlist_store.list_tickers(self.user_id)
        self.assertEqual(len(tickers), WATCHLIST_LIMIT)
        self.assertEqual(len({"FINAL1.NS", "FINAL2.NS"}.intersection(tickers)), 1)

    def test_concurrent_duplicate_additions_both_succeed_with_one_row(self):
        self.assertEqual(self.race("SAME.NS", "SAME.NS"), [True, True])
        tickers = watchlist_store.list_tickers(self.user_id)
        self.assertEqual(len(tickers), WATCHLIST_LIMIT)
        self.assertEqual(tickers.count("SAME.NS"), 1)

    def test_read_releases_postgresql_connection_before_enrichment(self):
        def fetch(tickers, *, watchlist):
            self.assertTrue(watchlist)
            self.assertEqual(len(tickers), WATCHLIST_LIMIT - 1)
            self.assertEqual(self.engine.pool.checkedout(), 0)
            return {}

        with patch("app.services.watchlist_service.batch_fetch_stocks", side_effect=fetch):
            self.assertEqual(len(get_watchlist(self.user_id)), WATCHLIST_LIMIT - 1)

    def test_insertion_failure_rolls_back_and_releases_membership_lock(self):
        def fail_insert(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith("INSERT INTO watchlist_items"):
                raise SQLAlchemyError("simulated insert failure")

        event.listen(self.engine, "after_cursor_execute", fail_insert)
        try:
            with self.assertRaises(SQLAlchemyError):
                add_to_watchlist("ROLLBACK.NS", self.user_id)
        finally:
            event.remove(self.engine, "after_cursor_execute", fail_insert)

        tickers = watchlist_store.list_tickers(self.user_id)
        self.assertEqual(len(tickers), WATCHLIST_LIMIT - 1)
        self.assertNotIn("ROLLBACK.NS", tickers)
        self.assertTrue(add_to_watchlist("REPLACEMENT.NS", self.user_id))
