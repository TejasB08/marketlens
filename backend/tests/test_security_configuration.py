import asyncio
import logging
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from alembic.util import CommandError
from sqlalchemy.exc import SQLAlchemyError
from uvicorn.logging import TRACE_LOG_LEVEL

from app import config
from app.data import db
from app.main import app


CA_PATH = str(Path.cwd() / "fixture-ca.pem")
LOCAL_DB = {
    "DB_HOST": "localhost", "DB_PORT": "5432", "DB_NAME": "marketlens_test_config",
    "DB_USER": "fixture-user", "DB_PASSWORD": "synthetic-db-secret",
}
PRODUCTION = {
    **LOCAL_DB,
    "MARKETLENS_ENV": "production",
    "AUTH_PUBLIC_ORIGIN": "https://marketlens.example.test",
    "GOOGLE_CLIENT_ID": "fixture-client",
    "GOOGLE_CLIENT_SECRET": "synthetic-google-secret",
    "DB_HOST": "db.example.test",
    "DB_SSLROOTCERT": CA_PATH,
}


class ProductionConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, PRODUCTION, clear=True))
        self.enterContext(patch.object(config, "_read_local_settings", side_effect=AssertionError("Read .env")))
        self.ca_exists = self.enterContext(patch.object(Path, "is_file", return_value=True))

    def test_production_rejects_invalid_public_origins(self):
        for origin in (
            "", "http://marketlens.example.test", "https://localhost", "https://127.0.0.1",
            "https://[::1]", "https://marketlens.example.test/api", "https://user@marketlens.example.test",
            "https://marketlens.example.test:0", "https://marketlens.example.test?query=fixture",
            "https://marketlens.example.test#fragment", "https://bad%20host.example.test",
        ):
            with self.subTest(origin=origin), patch.dict(os.environ, AUTH_PUBLIC_ORIGIN=origin):
                with self.assertRaises(config.AuthConfigError):
                    config.load_auth_settings()

    def test_production_canonicalizes_origin_and_sets_trusted_prefix(self):
        with patch.dict(os.environ, AUTH_PUBLIC_ORIGIN="https://MARKETLENS.example.test:443/", APP_ROOT_PATH="/edge/v1"):
            settings = config.load_auth_settings()
        self.assertEqual(settings.origin, PRODUCTION["AUTH_PUBLIC_ORIGIN"])
        self.assertTrue(settings.secure_cookies)
        self.assertEqual(settings.root_path, "/edge/v1")
        self.assertNotIn(PRODUCTION["GOOGLE_CLIENT_SECRET"], repr(settings))

    def test_rejects_invalid_mode_and_mount_prefix(self):
        for values in (
            {"MARKETLENS_ENV": "prod"}, {"APP_ROOT_PATH": "//edge"}, {"APP_ROOT_PATH": "/edge/"},
            {"APP_ROOT_PATH": "/../edge"}, {"APP_ROOT_PATH": "/edge?x"}, {"APP_ROOT_PATH": "/%2Fedge"},
        ):
            with self.subTest(values=values), patch.dict(os.environ, values):
                with self.assertRaises(config.AuthConfigError):
                    config.load_auth_settings()

    def test_production_startup_requires_valid_auth_and_db_without_connecting(self):
        async def startup():
            async with app.router.lifespan_context(app):
                pass

        with patch.object(db, "create_engine") as engine:
            asyncio.run(startup())
            engine.assert_not_called()
        with patch.dict(os.environ, GOOGLE_CLIENT_SECRET=" "):
            with self.assertRaises(config.AuthConfigError):
                asyncio.run(startup())
        with patch.dict(os.environ, DB_SSLROOTCERT=""):
            with self.assertRaises(config.DatabaseConfigError):
                asyncio.run(startup())
        del os.environ["GOOGLE_CLIENT_ID"]
        with self.assertRaises(config.AuthConfigError):
            asyncio.run(startup())

    def test_production_and_remote_db_reject_weaker_tls_modes(self):
        for mode, host in (("production", "localhost"), ("development", "db.example.test")):
            for sslmode in ("disable", "prefer", "require", "verify-ca"):
                with self.subTest(mode=mode, host=host, sslmode=sslmode), patch.dict(
                    os.environ, MARKETLENS_ENV=mode, DB_HOST=host, DB_SSLMODE=sslmode,
                ):
                    with self.assertRaisesRegex(config.DatabaseConfigError, "verify-full"):
                        config.load_database_settings()

    def test_rejects_socket_multi_host_and_invalid_ca_paths(self):
        for host in ("/var/run/postgresql", "db.example.test,other.example.test", "db.example.test:5432"):
            with self.subTest(host=host), patch.dict(os.environ, DB_HOST=host):
                with self.assertRaisesRegex(config.DatabaseConfigError, "single TCP"):
                    config.load_database_settings()
        for cert in ("", "relative-ca.pem"):
            with self.subTest(cert=cert), patch.dict(os.environ, DB_SSLROOTCERT=cert):
                with self.assertRaisesRegex(config.DatabaseConfigError, "absolute path"):
                    config.load_database_settings()
        self.ca_exists.return_value = False
        with self.assertRaisesRegex(config.DatabaseConfigError, "existing CA file"):
            config.load_database_settings()

    def test_application_and_online_alembic_share_the_same_verified_tls_arguments(self):
        alembic = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        alembic.set_main_option("script_location", str(Path(alembic.config_file_name).parent / "alembic"))
        with patch.object(db, "create_engine") as engine:
            settings = config.load_database_settings()
            db.create_database_engine(settings)
            application_args = engine.call_args
            engine.return_value.connect.side_effect = SQLAlchemyError("synthetic-database-outage-detail")
            with self.assertRaises(CommandError) as failure:
                command.current(alembic)
            self.assertNotIn("synthetic-database-outage-detail", str(failure.exception))
            self.assertNotIn(PRODUCTION["DB_PASSWORD"], str(failure.exception))
            self.assertEqual(engine.call_args, application_args)
            engine.return_value.dispose.assert_called_once()
        self.assertEqual(application_args.kwargs["connect_args"], {
            "connect_timeout": 5, "sslmode": "verify-full", "sslrootcert": CA_PATH, "gssencmode": "disable",
        })
        self.assertTrue(application_args.kwargs["hide_parameters"])


class DevelopmentConfigurationTests(unittest.TestCase):
    def test_startup_rejects_uvicorn_trace_before_serving_requests(self):
        async def startup():
            async with app.router.lifespan_context(app):
                self.fail("Started with sensitive ASGI tracing enabled.")

        logger = logging.getLogger("uvicorn.asgi")
        previous_level = logger.level
        try:
            logger.setLevel(TRACE_LOG_LEVEL)
            with self.assertRaisesRegex(ValueError, "Disable Uvicorn ASGI trace logging"):
                asyncio.run(startup())
        finally:
            logger.setLevel(previous_level)

    def test_loopback_development_accepts_dotenv_fallback_and_environment_override(self):
        local = {
            **LOCAL_DB, "DB_PORT": "15432",
            "AUTH_PUBLIC_ORIGIN": "http://localhost:5173",
            "GOOGLE_CLIENT_ID": "fixture-client", "GOOGLE_CLIENT_SECRET": "synthetic-google-secret",
        }
        with patch.dict(os.environ, {"DB_PORT": "5432"}, clear=True), patch.object(
            config, "_read_local_settings", side_effect=lambda keys: {key: local[key] for key in keys & local.keys()},
        ), patch.object(db, "create_engine") as engine:
            auth_settings = config.load_auth_settings()
            self.assertEqual(auth_settings.origin, local["AUTH_PUBLIC_ORIGIN"])
            self.assertFalse(auth_settings.secure_cookies)
            settings = config.load_database_settings()
            self.assertEqual(settings.port, 5432)
            self.assertIsNone(settings.sslrootcert)
            db.create_database_engine(settings)
            self.assertEqual(engine.call_args.kwargs["connect_args"], {"connect_timeout": 5, "sslmode": "prefer"})
