import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from alembic import command
from alembic.config import Config
from sqlalchemy import event, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.api.dependencies.auth import get_auth_settings
from app.config import AuthSettings
from app.data import auth_store
from app.data.db import create_database_engine
from app.data.models import OAuthLoginAttempt, User
from app.main import app
from app.services import auth_service
from app.services.auth_service import AUTH_PATH, CALLBACK_PATH, InvalidGoogleLogin, csrf_token, opaque_hash
from test_auth import ApiTestCase
from test_database import _load_test_settings


class OAuthRaceTests(ApiTestCase):
    origin = "https://marketlens.example.test"
    session_cookie = "__Host-marketlens_session"
    binding_cookie = "__Host-marketlens_oauth"

    @classmethod
    def setUpClass(cls):
        # The normal transactional test fixture cannot share uncommitted rows across workers.
        settings = _load_test_settings()
        cls.engine = create_database_engine(settings)
        cls.addClassCleanup(cls.engine.dispose)
        with cls.engine.connect() as connection:
            if (connection.scalar(text("SELECT current_database()")) != settings.database
                    or inspect(connection).get_table_names(schema="public")
                    or inspect(connection).get_view_names(schema="public")):
                raise RuntimeError("OAuth concurrency tests require an empty disposable database.")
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
        with self.engine.begin() as connection:
            connection.execute(text("TRUNCATE TABLE oauth_login_attempts, auth_sessions, watchlist_items, users"))
        factory = sessionmaker(bind=self.engine)
        self.enterContext(patch.object(auth_store, "get_session_factory", return_value=factory))
        self.enterContext(patch.dict(app.dependency_overrides, {
            get_auth_settings: lambda: AuthSettings(self.origin, "fixture-client", "fixture-secret"),
        }))
        self.google = self.enterContext(patch.object(auth_service, "verify_google_identity"))

    def start_login(self, jar):
        status, headers, cookies, _ = self.request("GET", AUTH_PATH + "/google/login", cookies=jar)
        self.assertEqual(status, 303)
        binding = cookies[self.binding_cookie]
        self.assertTrue(binding["httponly"] and binding["secure"])
        jar[self.binding_cookie] = binding.value
        return parse_qs(urlsplit(headers["location"]).query)["state"][0]

    def callback(self, jar, state, **kwargs):
        return self.request("GET", CALLBACK_PATH, cookies=jar, query={"state": state, "code": "fixture-code"}, **kwargs)

    def successful_session(self, jar, subject):
        self.google.return_value = {"sub": subject}
        response = self.callback(jar, self.start_login(jar))
        self.assertEqual(response[1]["location"], self.origin + "/")
        jar[self.session_cookie] = response[2][self.session_cookie].value
        return jar

    def session_document(self, jar):
        status, _, cookies, body = self.request("GET", AUTH_PATH + "/session", cookies=jar)
        self.assertEqual(status, 200)
        self.assertFalse(cookies)
        return json.loads(body)

    def logout(self, jar, csrf=None):
        headers = {"Origin": self.origin}
        if csrf is not None:
            headers["X-CSRF-Token"] = csrf
        return self.request("POST", AUTH_PATH + "/logout", cookies=jar, headers=headers)

    def assert_failed_callback(self, response):
        status, headers, cookies, _ = response
        self.assertEqual((status, headers["location"]), (303, self.origin + "/?auth=failed"))
        self.assertNotIn(self.session_cookie, cookies)

    def test_logout_finishes_during_google_exchange_and_fresh_login_succeeds(self):
        jar = self.successful_session({}, "original-account")
        csrf = self.session_document(jar)["csrf_token"]
        state = self.start_login(jar)
        waiting, resume = Event(), Event()

        def verify(*args):
            waiting.set()
            if not resume.wait(8):
                raise AssertionError("Google exchange gate timed out")
            return {"sub": "cancelled-account"}

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.google.side_effect = verify
            callback = workers.submit(self.callback, jar.copy(), state)
            try:
                self.assertTrue(waiting.wait(8))
                self.assertEqual(self.engine.pool.checkedout(), 0)
                self.assertEqual(workers.submit(self.logout, jar.copy(), csrf).result(5)[0], 204)
            finally:
                resume.set()
            self.assert_failed_callback(callback.result(8))

        self.assertEqual(self.session_document(jar), {"user": None})
        self.assert_failed_callback(self.callback(jar, state))
        with self.engine.connect() as connection:
            self.assertNotIn("cancelled-account", list(connection.scalars(select(User.google_sub))))
        self.google.side_effect = None
        self.successful_session(jar, "intentional-fresh-login")
        self.assertIsNotNone(self.session_document(jar)["user"])

    def test_callback_commits_first_then_logout_revokes_the_delayed_response_cookie(self):
        for has_previous_session in (True, False):
            with self.subTest(has_previous_session=has_previous_session):
                original = self.successful_session({}, "original") if has_previous_session else {}
                csrf = self.session_document(original).get("csrf_token")
                state = self.start_login(original)
                waiting, deliver = Event(), Event()

                def hold_response():
                    waiting.set()
                    if not deliver.wait(8):
                        raise AssertionError("Callback response gate timed out")

                self.google.return_value = {"sub": "callback-winner"}
                with ThreadPoolExecutor(max_workers=2) as workers:
                    callback = workers.submit(self.callback, original.copy(), state, before_response=hold_response)
                    try:
                        self.assertTrue(waiting.wait(8))
                        self.assertEqual(self.engine.pool.checkedout(), 0)
                        if has_previous_session:
                            self.assertEqual(workers.submit(self.logout, original.copy(), "wrong").result(5)[0], 403)
                        logout = workers.submit(self.logout, original.copy(), csrf).result(5)
                        self.assertEqual(logout[0], 204)
                        self.assertFalse(logout[2])
                    finally:
                        deliver.set()
                    response = callback.result(8)

                self.assertEqual(response[1]["location"], self.origin + "/")
                original[self.session_cookie] = response[2][self.session_cookie].value
                self.assertEqual(self.session_document(original), {"user": None})

    def test_logout_cancels_pending_attempts_without_affecting_another_browser(self):
        first = self.successful_session({}, "same-google-user")
        second = self.successful_session({}, "same-google-user")
        csrf = self.session_document(first)["csrf_token"]
        state_one = self.start_login(first)
        binding = first[self.binding_cookie]
        state_two = self.start_login(first)
        self.assertEqual(first[self.binding_cookie], binding)
        unrelated_state = self.start_login(second)
        self.google.reset_mock()
        self.assertEqual(self.logout(first, csrf)[0], 204)
        for state in (state_one, state_two):
            self.assert_failed_callback(self.callback(first, state))
        self.google.assert_not_called()
        self.assertIsNotNone(self.session_document(second)["user"])
        self.assertEqual(self.callback(second, unrelated_state)[1]["location"], self.origin + "/")

    def test_legacy_session_logout_cancels_login_even_before_binding_cookie_arrives(self):
        token = secrets.token_urlsafe(32)
        auth_store.create_session(
            "legacy-account", None, None, opaque_hash(token), datetime.now(timezone.utc) + timedelta(days=7), None,
        )
        original = {self.session_cookie: token}
        with_binding = original.copy()
        state = self.start_login(with_binding)
        self.assertEqual(self.logout(original, csrf_token(token))[0], 204)
        self.assert_failed_callback(self.callback(with_binding, state))
        self.google.assert_not_called()

    def test_two_independent_connections_can_only_consume_a_state_once(self):
        jar = {}
        state = self.start_login(jar)
        barrier = Barrier(2, timeout=8)
        connections = set()

        def synchronize(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith("UPDATE oauth_login_attempts"):
                connections.add(id(connection.connection.driver_connection))
                barrier.wait()

        self.google.return_value = {"sub": "single-winner"}
        event.listen(self.engine, "before_cursor_execute", synchronize)
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                first = workers.submit(self.callback, jar.copy(), state)
                second = workers.submit(self.callback, jar.copy(), state)
                locations = [result.result(10)[1]["location"] for result in (first, second)]
        finally:
            event.remove(self.engine, "before_cursor_execute", synchronize)
        self.assertEqual(len(connections), 2)
        self.assertCountEqual(locations, [self.origin + "/", self.origin + "/?auth=failed"])
        self.assert_failed_callback(self.callback(jar, state))
        self.google.assert_called_once()

    def test_failed_google_exchange_leaves_existing_session_valid_and_state_unusable(self):
        jar = self.successful_session({}, "original")
        original = self.session_document(jar)
        state = self.start_login(jar)
        self.google.reset_mock()
        self.google.side_effect = InvalidGoogleLogin("code_exchange", "invalid_grant")
        self.assert_failed_callback(self.callback(jar, state))
        self.assert_failed_callback(self.callback(jar, state))
        self.google.assert_called_once()
        self.assertEqual(self.session_document(jar), original)

    def test_failed_session_insert_rolls_back_attempt_deletion_and_previous_revocation(self):
        jar = self.successful_session({}, "original")
        original = self.session_document(jar)
        state = self.start_login(jar)
        self.google.return_value = {"sub": "must-not-persist"}
        with patch.object(auth_service.secrets, "token_urlsafe", return_value=jar[self.session_cookie]):
            status, _, cookies, body = self.callback(jar, state)
        self.assertEqual(status, 503)
        self.assertFalse(cookies)
        self.assertNotIn(jar[self.session_cookie].encode(), body)
        self.assertEqual(self.session_document(jar), original)
        with self.engine.connect() as connection:
            self.assertIsNotNone(connection.scalar(select(OAuthLoginAttempt.consumed_at)))
            self.assertEqual(list(connection.scalars(select(User.google_sub))), ["original"])
        self.assert_failed_callback(self.callback(jar, state))

    def test_failed_logout_rolls_back_cancellation_and_revocation_together(self):
        jar = self.successful_session({}, "original")
        original = self.session_document(jar)
        state = self.start_login(jar)

        def fail_revocation(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith("UPDATE auth_sessions"):
                raise SQLAlchemyError("simulated revocation failure")

        event.listen(self.engine, "before_cursor_execute", fail_revocation)
        try:
            status, _, cookies, _ = self.logout(jar, original["csrf_token"])
        finally:
            event.remove(self.engine, "before_cursor_execute", fail_revocation)
        self.assertEqual(status, 503)
        self.assertFalse(cookies)
        self.assertEqual(self.session_document(jar), original)
        self.assertEqual(self.callback(jar, state)[1]["location"], self.origin + "/")
