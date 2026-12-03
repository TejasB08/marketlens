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
from app.data.models import AuthSession, OAuthLoginAttempt, User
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

    def test_logout_without_binding_cookie_cancels_consumed_and_pending_attempts(self):
        jar = self.successful_session({}, "original")
        csrf = self.session_document(jar)["csrf_token"]
        state = self.start_login(jar)
        pending = self.start_login(jar)
        logout_cookies = {self.session_cookie: jar[self.session_cookie]}
        waiting, resume = Event(), Event()

        def verify(*args):
            waiting.set()
            if not resume.wait(8):
                raise AssertionError("Google exchange gate timed out")
            return {"sub": "cancelled-account"}

        self.google.reset_mock()
        self.google.side_effect = verify
        with ThreadPoolExecutor(max_workers=2) as workers:
            callback = workers.submit(self.callback, jar.copy(), state)
            try:
                self.assertTrue(waiting.wait(8))
                self.assertEqual(self.engine.pool.checkedout(), 0)
                # Hold a distinct connection while the logout transaction runs.
                with self.engine.connect() as connection:
                    consumed, persisted_binding = connection.execute(
                        select(OAuthLoginAttempt.consumed_at, OAuthLoginAttempt.browser_binding_hash)
                        .where(OAuthLoginAttempt.state_hash == opaque_hash(state))
                    ).one()
                    session_binding = connection.scalar(select(AuthSession.browser_binding_hash).where(
                        AuthSession.token_hash == opaque_hash(jar[self.session_cookie]),
                    ))
                    self.assertIsNotNone(consumed)
                    self.assertEqual(session_binding, persisted_binding)
                    self.assertNotEqual(persisted_binding, opaque_hash(auth_service.browser_binding(
                        None, jar[self.session_cookie],
                    )))
                    self.assertEqual(workers.submit(self.logout, logout_cookies, csrf).result(5)[0], 204)
            finally:
                resume.set()
            self.assert_failed_callback(callback.result(8))

        self.assertEqual(self.session_document(jar), {"user": None})
        for attempted_state in (state, pending):
            self.assert_failed_callback(self.callback(jar, attempted_state))
        self.google.assert_called_once()

    def test_callback_commits_first_then_logout_revokes_the_delayed_response_cookie(self):
        for has_previous_session, keep_binding_cookie in ((True, True), (True, False), (False, True)):
            with self.subTest(has_previous_session=has_previous_session, keep_binding_cookie=keep_binding_cookie):
                original = self.successful_session({}, "original") if has_previous_session else {}
                csrf = self.session_document(original).get("csrf_token")
                state = self.start_login(original)
                logout_cookies = original.copy()
                if not keep_binding_cookie:
                    del logout_cookies[self.binding_cookie]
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
                            rejected = workers.submit(self.logout, logout_cookies, "wrong").result(5)
                        logout = workers.submit(self.logout, logout_cookies, csrf).result(5)
                        self.assertEqual(logout[0], 204)
                        self.assertFalse(logout[2])
                    finally:
                        deliver.set()
                    response = callback.result(8)

                self.assertEqual(response[1]["location"], self.origin + "/")
                self.assertEqual(self.session_document(original), {"user": None})
                original[self.session_cookie] = response[2][self.session_cookie].value
                self.assertEqual(self.session_document(original), {"user": None})
                if has_previous_session:
                    self.assertEqual(rejected[0], 403)
                self.assert_failed_callback(self.callback(original, state))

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

    def test_logout_cancels_persisted_and_token_derived_bindings_when_cookie_is_missing(self):
        original = self.successful_session({}, "original")
        logout_cookies = {self.session_cookie: original[self.session_cookie]}
        csrf = self.session_document(original)["csrf_token"]
        persisted_state = self.start_login(original)
        recovered = logout_cookies.copy()
        derived_state = self.start_login(recovered)
        self.assertNotEqual(original[self.binding_cookie], recovered[self.binding_cookie])

        self.google.reset_mock()
        self.assertEqual(self.logout(logout_cookies, csrf)[0], 204)
        self.assert_failed_callback(self.callback(original, persisted_state))
        self.assert_failed_callback(self.callback(recovered, derived_state))
        self.assertEqual(self.session_document(original), {"user": None})
        self.google.assert_not_called()

    def test_logout_with_differing_binding_cancels_both_and_preserves_another_browser(self):
        original = self.successful_session({}, "same-google-user")
        unrelated = self.successful_session({}, "same-google-user")
        csrf = self.session_document(original)["csrf_token"]
        persisted_state = self.start_login(original)
        current = {self.session_cookie: original[self.session_cookie], self.binding_cookie: secrets.token_urlsafe(32)}
        current_state = self.start_login(current)
        unrelated_state = self.start_login(unrelated)

        self.google.reset_mock()
        self.assertEqual(self.logout(current, "wrong")[0], 403)
        self.assertEqual(self.logout(current, csrf)[0], 204)
        self.assert_failed_callback(self.callback(original, persisted_state))
        self.assert_failed_callback(self.callback(current, current_state))
        self.google.assert_not_called()
        self.assertEqual(self.session_document(current), {"user": None})
        self.assertIsNotNone(self.session_document(unrelated)["user"])
        self.assertEqual(self.callback(unrelated, unrelated_state)[1]["location"], self.origin + "/")

    def test_two_logouts_acquire_differing_binding_locks_in_the_same_order(self):
        first = self.successful_session({}, "first")
        second = self.successful_session({}, "second")
        first_csrf = self.session_document(first)["csrf_token"]
        second_csrf = self.session_document(second)["csrf_token"]
        first_binding, second_binding = first[self.binding_cookie], second[self.binding_cookie]
        first[self.binding_cookie], second[self.binding_cookie] = second_binding, first_binding
        barrier = Barrier(2, timeout=8)
        lock_keys_by_connection = {}

        def record_locks(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith("SELECT pg_advisory_xact_lock("):
                keys = lock_keys_by_connection.setdefault(connection.connection.driver_connection, [])
                keys.append(next(iter(parameters.values())))
                if len(keys) == 1:
                    barrier.wait()

        event.listen(self.engine, "before_cursor_execute", record_locks)
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                results = [workers.submit(self.logout, jar, csrf) for jar, csrf in (
                    (first, first_csrf), (second, second_csrf),
                )]
                self.assertEqual([result.result(10)[0] for result in results], [204, 204])
        finally:
            event.remove(self.engine, "before_cursor_execute", record_locks)

        expected_keys = sorted(int.from_bytes(opaque_hash(binding)[:8], "big", signed=True)
                               for binding in (first_binding, second_binding))
        self.assertEqual(list(lock_keys_by_connection.values()), [expected_keys, expected_keys])
        self.assertEqual(self.session_document(first), {"user": None})
        self.assertEqual(self.session_document(second), {"user": None})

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
        other_binding = jar | {self.binding_cookie: secrets.token_urlsafe(32)}
        other_state = self.start_login(other_binding)

        def fail_revocation(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith("UPDATE auth_sessions"):
                raise SQLAlchemyError("simulated revocation failure")

        event.listen(self.engine, "before_cursor_execute", fail_revocation)
        try:
            status, _, cookies, _ = self.logout(other_binding, original["csrf_token"])
        finally:
            event.remove(self.engine, "before_cursor_execute", fail_revocation)
        self.assertEqual(status, 503)
        self.assertFalse(cookies)
        self.assertEqual(self.session_document(jar), original)
        with self.engine.connect() as connection:
            self.assertCountEqual(connection.scalars(select(OAuthLoginAttempt.state_hash)),
                                  [opaque_hash(state), opaque_hash(other_state)])
        self.assertEqual(self.callback(jar, state)[1]["location"], self.origin + "/")
