import asyncio
import json
import os
import secrets
import socket
import threading
import unittest
from http.cookies import SimpleCookie
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID

import requests
import uvicorn
from sqlalchemy.exc import SQLAlchemyError

from app.analytics import indicators
from app.api.dependencies.auth import AuthenticatedSession, get_auth_settings, get_optional_session
from app.api.routes import auth, news, watchlist
from app.api.security import logger
from app.config import AuthSettings
from app.data import fetch as stock_fetch
from app.main import app
from app.schemas.auth_schema import CurrentUser
from app.services.auth_service import CALLBACK_PATH


AUTH = "/api/v1/auth"
WATCHLIST = "/api/v1/watchlist"
ORIGIN = "https://marketlens.example.test"
CSRF = "synthetic-csrf-value"
CODE = "synthetic-authorization-code"
STATE = "synthetic-state-value"
USER_ID = UUID(int=1)


class PrivateHTTPTests(unittest.TestCase):
    def setUp(self):
        self.settings = AuthSettings(ORIGIN, "fixture-client", "synthetic-client-secret")
        self.session = None
        self.enterContext(patch.dict(app.dependency_overrides, {
            get_auth_settings: lambda: self.settings, get_optional_session: lambda: self.session,
        }))

    def sign_in(self):
        self.session = AuthenticatedSession(CurrentUser(id=USER_ID, email=None, display_name=None), b"hash", CSRF)

    def request(self, method, path, *, query=None, headers=None, root_path=None):
        encoded = urlencode(query or {}).encode()

        async def request():
            messages = []
            scope = {
                "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
                "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": encoded,
                "headers": [(key.lower().encode(), value.encode()) for key, value in (headers or {}).items()],
                "client": ("127.0.0.1", 54321), "server": ("localhost", 8000),
            }
            if root_path is not None:
                scope["root_path"] = root_path

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                messages.append(message)

            await app(scope, receive, send)
            self.assertEqual(scope["query_string"], b"")
            start, *body = messages
            response_headers = {key.decode(): value.decode() for key, value in start["headers"]}
            return start["status"], response_headers, b"".join(item.get("body", b"") for item in body)

        return asyncio.run(request())

    def assert_private(self, result, status):
        received_status, headers, _ = result
        self.assertEqual(received_status, status)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["referrer-policy"], "no-referrer")

    def test_guest_session_and_watchlist_and_wrong_method_responses_are_private(self):
        session = self.request("GET", AUTH + "/session")
        self.assert_private(session, 200)
        self.assertEqual(json.loads(session[2]), {"user": None})
        self.assertNotIn("set-cookie", session[1])
        for method, suffix in (("GET", ""), ("POST", "/RELIANCE.NS"), ("DELETE", "/RELIANCE.NS")):
            self.assert_private(self.request(method, WATCHLIST + suffix), 401)
        self.assert_private(self.request("PUT", WATCHLIST), 405)

    def test_authenticated_watchlist_success_and_errors_are_private(self):
        self.sign_in()
        headers = {"Origin": ORIGIN, "X-CSRF-Token": CSRF}
        with patch.object(watchlist, "get_watchlist", return_value=[]):
            self.assert_private(self.request("GET", WATCHLIST, headers=headers), 200)
        with patch.object(watchlist, "add_to_watchlist", side_effect=[True, False]):
            for status in (200, 409):
                self.assert_private(self.request("POST", WATCHLIST + "/RELIANCE.NS", headers=headers), status)
        with patch.object(watchlist, "remove_from_watchlist"):
            self.assert_private(self.request("DELETE", WATCHLIST + "/RELIANCE.NS", headers=headers), 200)
        self.assert_private(self.request("POST", WATCHLIST + "/BAD%TICKER", headers=headers), 422)
        with patch.object(watchlist, "get_watchlist", side_effect=SQLAlchemyError("synthetic-db-secret")):
            error = self.request("GET", WATCHLIST, headers=headers)
        self.assert_private(error, 503)
        self.assertNotIn(b"synthetic-db-secret", error[2])

    def test_localhost_has_no_cross_origin_access_in_development_or_production(self):
        for mode, origin in (("development", "http://localhost:5173"), ("production", ORIGIN)):
            with self.subTest(mode=mode), patch.dict(os.environ, MARKETLENS_ENV=mode):
                self.settings = AuthSettings(origin, "fixture-client", "synthetic-client-secret")
                preflight = self.request("OPTIONS", AUTH + "/logout", headers={
                    "Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "X-CSRF-Token",
                })
                self.assert_private(preflight, 405)
                self.assertNotIn("access-control-allow-origin", preflight[1])
                self.assertNotIn("access-control-allow-credentials", preflight[1])
                cross_origin = self.request("GET", AUTH + "/session", headers={"Origin": "http://localhost:5173"})
                self.assertNotIn("access-control-allow-origin", cross_origin[1])
                self.assert_private(self.request("GET", AUTH + "/session", headers={"Host": urlsplit(origin).netloc}), 200)

    def test_only_trusted_origin_with_session_csrf_allows_mutations(self):
        self.sign_in()
        for origin, csrf in (("http://localhost:5173", CSRF), (ORIGIN + "/", CSRF), (ORIGIN, ""), (ORIGIN, "wrong")):
            headers = {"Origin": origin, "X-CSRF-Token": csrf, "X-Forwarded-Host": urlsplit(ORIGIN).netloc}
            for method, path in (("POST", AUTH + "/logout"), ("POST", WATCHLIST + "/RELIANCE.NS"),
                                 ("DELETE", WATCHLIST + "/RELIANCE.NS")):
                with self.subTest(origin=origin, csrf=bool(csrf), path=path, method=method):
                    self.assert_private(self.request(method, path, headers=headers), 403)
        response = self.request("POST", AUTH + "/logout", headers={"Origin": ORIGIN, "X-CSRF-Token": CSRF})
        self.assert_private(response, 204)
        self.assertNotIn("set-cookie", response[1])

    def test_mounted_routes_use_fixed_oauth_urls_and_protect_responses(self):
        self.settings = AuthSettings(ORIGIN, "fixture-client", "synthetic-client-secret", "/edge")
        spoofed = {
            "Host": "untrusted.example.test", "Forwarded": "host=untrusted.example.test;proto=http",
            "X-Forwarded-Host": "untrusted.example.test", "X-Forwarded-Proto": "http",
            "X-Forwarded-Prefix": "/untrusted",
        }
        for path_prefix in ("", "/edge"):
            with self.subTest(path_prefix=path_prefix), patch.object(app, "root_path", "/edge"):
                self.assert_private(self.request("GET", path_prefix + WATCHLIST), 401)
                with patch.object(auth.auth_store, "save_login_attempt"):
                    login = self.request("GET", path_prefix + AUTH + "/google/login/", headers=spoofed)
                self.assert_private(login, 303)
                destination = urlsplit(login[1]["location"])
                self.assertEqual(destination.netloc, "accounts.google.com")
                query = parse_qs(destination.query)
                self.assertEqual(query["redirect_uri"], [ORIGIN + "/edge" + CALLBACK_PATH])
                binding = self.assert_secure_cookie(login[1], "oauth")
                with patch.object(auth.auth_store, "consume_login_attempt", return_value=("nonce", "verifier")), patch.object(
                    auth, "complete_google_login", return_value="synthetic-session-token",
                ) as complete:
                    callback = self.request("GET", path_prefix + CALLBACK_PATH + "/", headers=spoofed | {
                        "Cookie": f"__Host-marketlens_oauth={binding}",
                    }, query={"state": query["state"][0], "code": CODE})
                self.assert_private(callback, 303)
                self.assertEqual(callback[1]["location"], ORIGIN + "/")
                self.assert_secure_cookie(callback[1], "session")
                self.assertEqual(complete.call_args.args[1], CODE)

    def assert_secure_cookie(self, headers, kind):
        cookie = SimpleCookie(headers["set-cookie"])[f"__Host-marketlens_{kind}"]
        for attribute in ("secure", "httponly"):
            self.assertTrue(cookie[attribute])
        self.assertEqual(cookie["samesite"], "lax")
        self.assertEqual(cookie["path"], "/")
        self.assertEqual(cookie["domain"], "")
        return cookie.value

    def test_private_unexpected_exception_omits_sensitive_request_and_provider_details(self):
        binding, state = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        token = "synthetic-session-token"
        sensitive = f"synthetic-client-secret {CODE} {state} {token} {CSRF} {binding}"
        with patch.object(auth.auth_store, "consume_login_attempt", return_value=("nonce", "verifier")), patch.object(
            auth, "complete_google_login", side_effect=RuntimeError(sensitive),
        ), self.assertLogs(logger, level="ERROR") as logs:
            error = self.request("GET", CALLBACK_PATH, query={"code": CODE, "state": state}, headers={
                "Cookie": f"__Host-marketlens_oauth={binding}; __Host-marketlens_session={token}", "X-CSRF-Token": CSRF,
            })
        self.assert_private(error, 500)
        self.assertEqual(json.loads(error[2]), {"detail": "Internal server error."})
        self.assertEqual(logs.output, [f"ERROR:{logger.name}:Private request failed route=google_callback"])

    def test_enrichment_errors_omit_sensitive_provider_details(self):
        error = RuntimeError("synthetic-provider-secret")
        with patch.object(stock_fetch.yf, "Ticker", side_effect=error), self.assertLogs(stock_fetch.logger) as logs:
            self.assertIsNone(stock_fetch.get_stock_data("SYNTHETIC.NS"))
        self.assertNotIn(str(error), str(logs.output))

        history = MagicMock()
        history.__getitem__.side_effect = error
        with self.assertLogs(indicators.logger) as logs:
            self.assertEqual(indicators.calculate_indicators(history), {})
        self.assertNotIn(str(error), str(logs.output))

    def test_public_news_stays_available_and_receives_unmodified_query(self):
        with patch.object(news, "get_market_news", return_value={"count": 1, "results": [{
            "title": "Fixture headline", "source": "Fixture source", "link": "https://news.example.test/", "date": None,
        }]}) as fetch:
            status, headers, _ = self.request("GET", "/api/v1/news", query={"limit": 1})
        self.assertEqual(status, 200)
        self.assertNotEqual(headers.get("cache-control"), "no-store")
        fetch.assert_called_once_with(limit=1)

    def test_uvicorn_access_logging_omits_oauth_callback_query_and_request_headers(self):
        started = threading.Event()

        class TestServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                started.set()

        server = TestServer(uvicorn.Config(app, root_path="/edge", http="h11", ws="none", proxy_headers=False, log_config=None))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            worker.start()
            try:
                self.assertTrue(started.wait(timeout=5))
                with self.assertLogs("uvicorn.access", level="INFO") as logs:
                    response = requests.get(f"http://127.0.0.1:{port}{CALLBACK_PATH}/", params={
                        "code": CODE, "state": STATE,
                    }, headers={"Cookie": "marketlens_session=synthetic-session-token", "X-CSRF-Token": CSRF},
                        allow_redirects=False, timeout=5)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.headers["location"], ORIGIN + "/?auth=failed")
                self.assertEqual(response.headers["cache-control"], "no-store")
                line, = logs.output
                self.assertIn(f"GET /edge{CALLBACK_PATH}/ HTTP/1.1", line)
                for value in (CODE, STATE, "synthetic-session-token", CSRF, "?", "Cookie"):
                    self.assertNotIn(value, line)
            finally:
                server.should_exit = True
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())
