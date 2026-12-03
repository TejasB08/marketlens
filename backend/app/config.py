import os
import re
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit


_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
_DATABASE_KEYS = ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")
_DATABASE_TLS_KEYS = ("DB_SSLMODE", "DB_SSLROOTCERT")
_ROOT_PATH_PATTERN = re.compile(r"(?:/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)*")
_HOST_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_AUTH_KEYS = ("AUTH_PUBLIC_ORIGIN", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")


class DatabaseConfigError(ValueError):
    """Invalid or missing database configuration."""


@dataclass(frozen=True)
class DatabaseSettings:
    host: str
    port: int
    database: str
    user: str
    password: str = field(repr=False)
    sslmode: str = "prefer"
    sslrootcert: str | None = None


class AuthConfigError(ValueError):
    """Invalid or missing authentication configuration."""


@dataclass(frozen=True)
class AuthSettings:
    origin: str
    google_client_id: str
    google_client_secret: str = field(repr=False)
    root_path: str = ""

    @property
    def secure_cookies(self) -> bool:
        return self.origin.startswith("https://")


def is_production() -> bool:
    mode = os.environ.get("MARKETLENS_ENV", "development")
    if mode not in ("development", "production"):
        raise ValueError("MARKETLENS_ENV must be development or production.")
    return mode == "production"


def api_root_path() -> str:
    root_path = os.environ.get("APP_ROOT_PATH", "")
    if not _ROOT_PATH_PATTERN.fullmatch(root_path):
        raise ValueError("APP_ROOT_PATH must be empty or a URL prefix such as /edge.")
    return root_path


def _valid_host(host: str) -> bool:
    try:
        ip_address(host)
        return "%" not in host
    except ValueError:
        return len(host) <= 253 and all(_HOST_PATTERN.fullmatch(label) for label in host.split("."))


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _read_local_settings(keys: set[str]) -> dict[str, str]:
    try:
        contents = _ENV_FILE.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError):
        raise ValueError("Could not read backend/.env as UTF-8.") from None

    values = {}
    for line in contents.splitlines():
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or key not in keys:
            continue

        value = value.strip()
        if value.startswith(("'", '"')):
            if len(value) < 2 or not value.endswith(value[0]):
                raise ValueError(f"Unclosed quoted value for {key} in backend/.env.")
            value = value[1:-1]
        values[key] = value
    return values


def _read_settings(keys: tuple[str, ...]) -> dict[str, str]:
    values = {key: os.environ[key] for key in keys if key in os.environ}
    missing = set(keys).difference(values)
    if missing and not is_production():
        values.update(_read_local_settings(missing))
    return values


def load_database_settings() -> DatabaseSettings:
    try:
        production = is_production()
        values = _read_settings(_DATABASE_KEYS + _DATABASE_TLS_KEYS)
    except ValueError as exc:
        raise DatabaseConfigError(str(exc)) from None
    empty = [key for key in _DATABASE_KEYS if not values.get(key)]
    if empty:
        raise DatabaseConfigError(f"Missing database settings: {', '.join(empty)}.")

    try:
        port = int(values["DB_PORT"])
    except ValueError:
        raise DatabaseConfigError("DB_PORT must be an integer from 1 to 65535.") from None
    if not 1 <= port <= 65535:
        raise DatabaseConfigError("DB_PORT must be an integer from 1 to 65535.")

    host = values["DB_HOST"]
    if not _valid_host(host):
        raise DatabaseConfigError("DB_HOST must be a single TCP hostname or IP address.")

    verified_tls = production or not _is_loopback(host)
    sslmode = values.get("DB_SSLMODE", "verify-full" if verified_tls else "prefer")
    if sslmode not in ("disable", "prefer", "verify-full") or (verified_tls and sslmode != "verify-full"):
        raise DatabaseConfigError("Production and remote PostgreSQL require DB_SSLMODE=verify-full.")
    sslrootcert = values.get("DB_SSLROOTCERT") or None
    if sslmode == "verify-full":
        try:
            valid_ca = sslrootcert is not None and Path(sslrootcert).is_absolute() and Path(sslrootcert).is_file()
        except (OSError, ValueError):
            valid_ca = False
        if not valid_ca:
            raise DatabaseConfigError("DB_SSLROOTCERT must name an absolute path to an existing CA file.")

    return DatabaseSettings(
        host=host,
        port=port,
        database=values["DB_NAME"],
        user=values["DB_USER"],
        password=values["DB_PASSWORD"],
        sslmode=sslmode,
        sslrootcert=sslrootcert,
    )


def load_auth_settings() -> AuthSettings:
    try:
        values = _read_settings(_AUTH_KEYS)
        production = is_production()
        root_path = api_root_path()
    except ValueError as exc:
        raise AuthConfigError(str(exc)) from None
    if any(not values.get(key, "").strip() for key in _AUTH_KEYS):
        raise AuthConfigError("Set AUTH_PUBLIC_ORIGIN, GOOGLE_CLIENT_ID, and GOOGLE_CLIENT_SECRET.")

    origin = values["AUTH_PUBLIC_ORIGIN"]
    try:
        parsed = urlsplit(origin)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        raise AuthConfigError("Invalid AUTH_PUBLIC_ORIGIN.") from None
    if (
        not host or not _valid_host(host) or parsed.username is not None or parsed.path not in ("", "/")
        or parsed.query or parsed.fragment or any(char.isspace() for char in origin)
        or (port is not None and not 1 <= port <= 65535)
        or (parsed.scheme != "https" and not (
            not production and parsed.scheme == "http" and _is_loopback(host)
        )) or (production and _is_loopback(host))
    ):
        raise AuthConfigError("AUTH_PUBLIC_ORIGIN must be a valid HTTPS origin, or loopback HTTP in development.")

    authority = f"[{host}]" if ":" in host else host
    if port is not None and port != (443 if parsed.scheme == "https" else 80):
        authority += f":{port}"
    return AuthSettings(f"{parsed.scheme}://{authority}", values["GOOGLE_CLIENT_ID"],
                        values["GOOGLE_CLIENT_SECRET"], root_path)
