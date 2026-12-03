import json
import secrets
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import func, insert, update
from sqlalchemy.orm import sessionmaker

from app.api.dependencies.auth import get_auth_settings
from app.config import AuthSettings
from app.data import auth_store, watchlist_store
from app.data.models import AuthSession, WatchlistItem
from app.main import app
from app.services import watchlist_service
from app.services.auth_service import csrf_token, opaque_hash
from test_auth import ApiTestCase


class WatchlistTests(ApiTestCase):
    origin = "https://marketlens.example.test"
    endpoint = "/api/v1/watchlist"

    def setUp(self):
        super().setUp()
        factory = sessionmaker(bind=self.connection, join_transaction_mode="create_savepoint")
        self.enterContext(patch.object(auth_store, "get_session_factory", return_value=factory))
        self.enterContext(patch.object(watchlist_store, "get_session_factory", return_value=factory))
        self.enterContext(patch.dict(app.dependency_overrides, {
            get_auth_settings: lambda: AuthSettings(self.origin, "fixture-client", "fixture-secret"),
        }))
        self.market_data = self.enterContext(patch.object(watchlist_service, "batch_fetch_stocks", return_value={}))

    def identity(self, subject):
        token = secrets.token_urlsafe(32)
        auth_store.create_session(
            subject, None, None, opaque_hash(token), datetime.now(timezone.utc) + timedelta(days=7), None,
        )
        return {"__Host-marketlens_session": token}, {"Origin": self.origin, "X-CSRF-Token": csrf_token(token)}

    def mutate(self, method, ticker, identity, **kwargs):
        cookies, headers = identity
        return self.request(method, f"{self.endpoint}/{ticker}", cookies=cookies, headers=headers, **kwargs)

    def items(self, identity, **kwargs):
        status, headers, _, body = self.request("GET", self.endpoint, cookies=identity[0], **kwargs)
        self.assertEqual(status, 200)
        self.assertEqual(headers["cache-control"], "no-store")
        result = json.loads(body)
        self.assertEqual(result["count"], len(result["tickers"]))
        user = auth_store.find_session_user(opaque_hash(identity[0]["__Host-marketlens_session"]))
        self.assertEqual(result["owner_id"], str(user.id))
        return result["tickers"]

    def test_guest_cannot_access_any_watchlist_operation(self):
        for method, path in (("GET", self.endpoint), ("POST", self.endpoint + "/TCS.NS"),
                             ("DELETE", self.endpoint + "/TCS.NS")):
            with self.subTest(method=method):
                status, headers, _, _ = self.request(method, path)
                self.assertEqual(status, 401)
                self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(self.request("GET", "/")[0], 200)

    def test_add_list_and_remove_are_normalized_and_idempotent(self):
        user = self.identity("watchlist-user")
        added = self.mutate("POST", " m&m.ns ", user)
        self.assertEqual(added[0], 200)
        owner = auth_store.find_session_user(opaque_hash(user[0]["__Host-marketlens_session"]))
        self.assertEqual(json.loads(added[3])["owner_id"], str(owner.id))
        self.assertEqual(self.mutate("POST", "M&M.NS", user)[0], 200)
        items = self.items(user)
        self.assertEqual([item["ticker"] for item in items], ["M&M.NS"])
        self.assertIsNone(items[0]["current_price"])
        self.assertIsNone(items[0]["rsi"])
        self.market_data.assert_called_once_with(["M&M.NS"], watchlist=True)
        removed = self.mutate("DELETE", "m&m.ns", user)
        self.assertEqual(removed[0], 200)
        self.assertEqual(json.loads(removed[3])["owner_id"], str(owner.id))
        self.assertEqual(self.mutate("DELETE", "M&M.NS", user)[0], 200)
        self.assertEqual(self.items(user), [])

    def test_isolation_uses_session_for_reads_and_writes(self):
        first, second = self.identity("watchlist-first"), self.identity("watchlist-second")
        self.assertEqual(self.mutate("POST", "RELIANCE.NS", second)[0], 200)
        self.assertEqual(self.mutate("POST", "TCS.NS", first)[0], 200)
        self.assertEqual(self.mutate("POST", "TCS.NS", second)[0], 200)
        second_user = auth_store.find_session_user(opaque_hash(second[0]["__Host-marketlens_session"]))
        impersonation = {"user_id": str(second_user.id)}
        self.assertEqual([row["ticker"] for row in self.items(first, query=impersonation)], ["TCS.NS"])
        self.assertEqual(self.mutate("DELETE", "RELIANCE.NS", first, query=impersonation)[0], 200)
        self.assertEqual(self.mutate("DELETE", "TCS.NS", first)[0], 200)
        self.assertEqual([row["ticker"] for row in self.items(second)], ["RELIANCE.NS", "TCS.NS"])

    def test_mutations_enforce_csrf_and_origin(self):
        user = self.identity("csrf-user")
        self.assertEqual(self.mutate("POST", "TCS.NS", user)[0], 200)
        for method in ("POST", "DELETE"):
            for headers in ({}, {"Origin": self.origin}, user[1] | {"X-CSRF-Token": "wrong"},
                            user[1] | {"Origin": "https://untrusted.example.test"}):
                with self.subTest(method=method, header_names=list(headers)):
                    self.assertEqual(self.mutate(method, "TCS.NS", (user[0], headers))[0], 403)
        self.assertEqual([row["ticker"] for row in self.items(user)], ["TCS.NS"])

    def test_expired_and_revoked_sessions_cannot_access_watchlist(self):
        expired, revoked = self.identity("expired-user"), self.identity("revoked-user")
        for identity, column in ((expired, "expires_at"), (revoked, "revoked_at")):
            token_hash = opaque_hash(identity[0]["__Host-marketlens_session"])
            self.connection.execute(update(AuthSession).where(AuthSession.token_hash == token_hash).values(
                {column: func.now() - timedelta(seconds=1)}
            ))
            self.assertEqual(self.request("GET", self.endpoint, cookies=identity[0])[0], 401)
            for method in ("POST", "DELETE"):
                self.assertEqual(self.mutate(method, "TCS.NS", identity)[0], 401)

    def test_stale_tab_requests_cannot_use_the_new_cookie_for_either_account(self):
        original = self.identity("original-account")
        for username in ("switched-account", "original-account"):
            with self.subTest(username=username):
                latest = self.identity(username)
                self.assertEqual(self.mutate("POST", "KEEP.NS", latest)[0], 200)
                stale = (latest[0], original[1])
                self.assertEqual(self.request("GET", self.endpoint, cookies=stale[0], headers=stale[1])[0], 403)
                self.assertEqual(self.mutate("POST", "STALE.NS", stale)[0], 403)
                self.assertEqual(self.mutate("DELETE", "KEEP.NS", stale)[0], 403)
                self.assertEqual([row["ticker"] for row in self.items(latest)], ["KEEP.NS"])

    def test_25th_add_succeeds_full_list_rejects_new_stock_and_duplicate_is_idempotent(self):
        user, other = self.identity("limit-user"), self.identity("other-limit-user")
        for index in range(25):
            self.assertEqual(self.mutate("POST", f"STOCK{index:02}.NS", user)[0], 200)
        status, _, _, body = self.mutate("POST", "EXTRA.NS", user)
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(body)["detail"]["code"], "watchlist_limit_reached")
        self.assertEqual(json.loads(body)["detail"]["limit"], 25)
        self.assertEqual(self.mutate("POST", "stock24.ns", user)[0], 200)
        self.assertEqual(len(self.items(user)), 25)
        self.assertEqual(self.mutate("POST", "EXTRA.NS", other)[0], 200)
        self.assertEqual([row["ticker"] for row in self.items(other)], ["EXTRA.NS"])
        self.assertEqual(self.mutate("DELETE", "STOCK00.NS", user)[0], 200)
        self.assertEqual(self.mutate("POST", "EXTRA.NS", user)[0], 200)
        self.assertEqual(len(self.items(user)), 25)

    def test_oversized_existing_membership_stays_visible_and_removable(self):
        user = self.identity("oversized-user")
        owner = auth_store.find_session_user(opaque_hash(user[0]["__Host-marketlens_session"]))
        tickers = [f"LEGACY{index:02}.NS" for index in range(30)]
        self.connection.execute(insert(WatchlistItem), [
            {"user_id": owner.id, "ticker": ticker} for ticker in tickers
        ])
        self.assertEqual([row["ticker"] for row in self.items(user)], tickers)
        self.market_data.assert_called_once_with(tickers[:25], watchlist=True)
        self.assertEqual(self.mutate("POST", "LEGACY29.NS", user)[0], 200)
        self.assertEqual(self.mutate("POST", "EXTRA.NS", user)[0], 409)
        self.assertEqual(self.mutate("DELETE", "LEGACY29.NS", user)[0], 200)
        self.assertEqual([row["ticker"] for row in self.items(user)], tickers[:-1])

    def test_rejects_malformed_tickers(self):
        user = self.identity("validation-user")
        for ticker in ("bad ticker", "BAD!NS", "x" * 65):
            with self.subTest(ticker=ticker):
                self.assertEqual(self.mutate("POST", ticker, user)[0], 422)
                self.assertEqual(self.mutate("DELETE", ticker, user)[0], 422)
        self.assertEqual(self.items(user), [])
