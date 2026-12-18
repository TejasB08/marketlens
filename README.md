# MarketLens

**Live demo:** [https://marketlens-steel-zeta.vercel.app/](https://marketlens-steel-zeta.vercel.app/)

**Deployment:** Vercel serves the React frontend, with same-origin `/api` requests proxied to the
FastAPI backend on Render. Render also hosts PostgreSQL for account and watchlist data.

MarketLens is a full-stack research dashboard for Indian equities. It brings market data, stock charts,
technical indicators, screening and financial headlines into one interface. Google sign-in lets each user
save a private watchlist.

**Release status** — The final targeted independent review approved commit `86c947f` for merge and
deployment preparation. Public release remains gated on
[Issue #12 infrastructure verification](#issue-12-infrastructure-verification-checklist) .

## Implemented features

- Market overview for NIFTY 50, Bank Nifty and SENSEX, with movers and sector summaries for the
  configured NIFTY 50 universe.
- Ticker search, stock quotes, six-month price charts, and RSI, EMA 20, EMA 50 and MACD indicators.
- Oversold and Breakout Watch screener presets, plus a full scan API.
- Recent financial headlines from Yahoo Finance, deduplicated and ordered by publication date when
  available.
- Google sign-in and PostgreSQL-backed personal watchlists. Public research works for guests.

## Stack and architecture

| Layer | Technology |
| --- | --- |
| Browser | React, Vite, JavaScript, Axios, Recharts |
| API | Python, FastAPI, Pydantic, Uvicorn |
| Market data and analytics | yfinance, pandas, NumPy, `ta` |
| Accounts and storage | Google OpenID Connect, Authlib, PostgreSQL, SQLAlchemy, Psycopg, Alembic |

React calls FastAPI using relative `/api` URLs. Vite proxies those requests locally. In production, the
ingress serves the built frontend and routes the API on the same HTTPS origin. FastAPI routes call
services, which fetch and shape market data or read and write account data in PostgreSQL. Market caches
live in each backend worker. PostgreSQL stores users, watchlist entries, session records and OAuth login
attempts.

| Location | Responsibility |
| --- | --- |
| `backend/app/main.py`, `backend/app/api/` | App entry point, routes, authentication dependencies and private response protections |
| `backend/app/services/`, `backend/app/schemas/` | Application logic and API response contracts |
| `backend/app/data/`, `backend/app/analytics/`, `backend/app/utils/cache.py` | Provider access, database models and operations, indicator calculations and caching |
| `backend/alembic/`, `backend/tests/` | Database migrations and backend tests |
| `frontend/src/App.jsx`, `frontend/src/components/` | Dashboard layout, navigation and views |
| `frontend/src/hooks/useAccount.js`, `frontend/src/services/api.js` | Session and watchlist state, and same-origin API requests |
| `frontend/tests/` | Chromium browser regression against a mocked API |

### Authentication and watchlists

Google OpenID Connect establishes an opaque server-side session with a seven-day expiry. The browser
receives an HttpOnly, SameSite=Lax cookie, with Secure and host-only protection in production. PostgreSQL
stores the session token hash and tracks revocation and expiry. Authenticated writes require the
configured origin and a session-bound CSRF header. The frontend rechecks sessions across tabs and checks
the owner of private responses before applying them.

A user can save up to 25 stocks. Adding a new ticker at capacity returns `409` with code
`watchlist_limit_reached` . Adding an existing ticker still succeeds. Older lists above the cap remain
visible and removable. Market data enrichment is best-effort, so a saved ticker stays visible when its
quote is unavailable. See the [engineering decisions](docs/engineering-decisions.md) for the design and
evidence.

## Local development

Use Python 3.13, Node.js 24, npm and Git. Use PostgreSQL for sign-in, watchlists and database integration
tests. PostgreSQL 17 was used for development and verification.

### 1. Install backend dependencies

In PowerShell, clone the repository and prepare the backend environment.

```powershell
git clone https://github.com/TejasB08/marketlens.git
cd marketlens
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cd backend
```

### 2. Configure PostgreSQL and Google sign-in

Configure this step before using authenticated features. Public research endpoints can run without
PostgreSQL or Google credentials.

Create a local PostgreSQL database and role, then use [`backend/.env.example`](backend/.env.example) as a
template for `backend/.env` . Keep the local file out of Git. An example for a loopback database and the
default Vite origin follows.

```dotenv
DB_HOST=localhost
DB_PORT=5432
DB_NAME=marketlens
DB_USER=your_local_database_role
DB_PASSWORD=your_local_database_password
AUTH_PUBLIC_ORIGIN=http://localhost:5173
GOOGLE_CLIENT_ID=your_google_web_client_id
GOOGLE_CLIENT_SECRET=your_google_web_client_secret
```

The local file uses UTF-8 and one `KEY=value` per line. Put comments on separate lines. Values are
literal, and quotes can preserve surrounding whitespace. In development, process environment variables
override file values. Set `MARKETLENS_ENV` and optional `APP_ROOT_PATH` in the process environment.
Development mode and an empty prefix are the defaults.

In Google Auth Platform, configure branding, audience and the `openid` , `email` and `profile` scopes.
Create a **Web application** OAuth client. Add test users if the app uses an external audience in Testing
mode. Register this exact authorized redirect URI.

```text
http://localhost:5173/api/v1/auth/google/callback
```

Use `localhost` consistently in the browser. If you choose a different Vite port, update both
`AUTH_PUBLIC_ORIGIN` and the registered redirect URI.

With the virtual environment active, run the following from `backend`.

```powershell
python -m app.data.db
python -m alembic upgrade head
python -m alembic current
```

The connection check runs a read-only `SELECT 1` . On success it prints `PostgreSQL connection verified.`
Alembic creates the accounts and watchlists schema and applies the OAuth concurrency migration. The
current head is `0002_oauth_logout_race` . To preview the migration SQL without connecting, run
`python -m alembic upgrade head --sql` .

### 3. Start both servers

From `backend`, start FastAPI. The Vite proxy targets port 8000.

```powershell
python -m uvicorn app.main:app --reload
```

From the project root in a second terminal, install frontend dependencies and start Vite.

```powershell
cd frontend
npm ci
npm run dev
```

Open `http://localhost:5173`. The backend API docs are available at `http://localhost:8000/docs`.

For a local smoke test, open the dashboard as a guest, search for a ticker such as `RELIANCE.NS` , then
sign in and add it to the watchlist. Reload to check persistence, remove it, and sign out. Use a separate
browser profile to check that another account has its own list. Use two tabs in one profile to check that
an account change updates both.

## API overview

The following routes use the `/api/v1` prefix. `GET /` is a liveness endpoint.

| Access | Method and path | Purpose |
| --- | --- | --- |
| Public | `GET /market/overview`, `GET /market/movers`, `GET /market/sector-breakdown` | Index quotes, ranked movers and sector summaries |
| Public | `GET /quote/{ticker}`, `GET /quote/{ticker}/history` | Stock quote and indicators, and daily price history |
| Public | `GET /screener/scan`, `GET /screener/preset/{preset_name}` | Full scan, `oversold` and `breakout_watch` |
| Public | `GET /news` | Recent headlines. `limit` defaults to 15 and accepts 1–50. |
| Sign-in flow | `GET /auth/google/login`, `GET /auth/google/callback` | Start Google sign-in and handle the response |
| Session | `GET /auth/session`, `POST /auth/logout` | Read the current account or guest state, and revoke a session |
| Signed in | `GET /watchlist`, `POST /watchlist/{ticker}`, `DELETE /watchlist/{ticker}` | Read, add or remove a saved ticker for the session owner |

Authenticated changes use `X-CSRF-Token` from the authenticated session response. The server rejects a
missing sign-in on private watchlist routes with `401` and an invalid origin or CSRF check with `403` .
See [known limitations](docs/known-limitations.md) for accepted provider and input edge cases.

## Testing

### Backend

Create a disposable PostgreSQL database with an empty `public` schema and a name starting with
`marketlens_test_` . Use a test role that owns it and can create tables in `public` . Set these variables
in the test process environment using the disposable credentials.

```text
MARKETLENS_TEST_DB_HOST
MARKETLENS_TEST_DB_PORT
MARKETLENS_TEST_DB_NAME
MARKETLENS_TEST_DB_USER
MARKETLENS_TEST_DB_PASSWORD
```

The suite checks the database identity, tests migration and transaction behavior, and temporarily changes
and restores the disposable database's isolation default. It uses mocked external providers. Supply the
password through a masked prompt or secret injection.

```powershell
# From backend with the virtual environment active
python -m unittest discover -s tests -v
```

### Frontend

The browser test runs the production bundle against a mock API. On Windows it uses Edge by default. Set
`MARKETLENS_TEST_BROWSER` to another Chromium executable if needed.

```powershell
# From frontend
npm run build
node --test --test-timeout=45000 tests/account-browser.test.mjs
```

Run `npm run lint` from `frontend` for frontend lint. The browser regression covers cross-tab account
isolation, ten indicator scenarios, both screener presets, theme persistence and responsive layouts at
390, 768, 1024, 1440 and 1920 pixels. To capture the seven review images, set
`$env:MARKETLENS_SCREENSHOT_DIR = Join-Path $env:TEMP 'marketlens-review'` before running the browser test.
The images use synthetic market data.

The header theme control follows the operating system until a theme is selected. The browser saves the
selection under `marketlens-theme`. On smaller screens, open **Watchlist & account** to access saved
stocks, sign in or sign out.

## Production deployment requirements

### Runtime and migration configuration

Use a separate production Google web client and inject settings into the backend process. Supply the
database settings and the production mode to the migration job as well. The hostnames and credentials
below are placeholders.

```dotenv
MARKETLENS_ENV=production
AUTH_PUBLIC_ORIGIN=https://marketlens.example.com
GOOGLE_CLIENT_ID=your_production_web_client_id
GOOGLE_CLIENT_SECRET=your_injected_google_client_secret
DB_HOST=db.example.com
DB_PORT=5432
DB_NAME=marketlens
DB_USER=your_database_role
DB_PASSWORD=your_injected_database_password
DB_SSLMODE=verify-full
DB_SSLROOTCERT=/run/certs/postgres-ca.pem
```

- Production reads configuration from the process environment and validates it at startup. Inject secrets
  through the hosting environment's secret store. Register the exact callback at the public origin, such
  as `https://marketlens.example.com/api/v1/auth/google/callback` .
- Keep Uvicorn on a private interface or socket. If forwarded headers are needed, set
  `--forwarded-allow-ips` to the trusted ingress addresses or socket. Have ingress discard
  client-supplied forwarding values and replace them using the trusted proxy chain. Serve the React
  bundle and `/api` on the same HTTPS origin.
  [FastAPI proxy configuration](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)
- Leave `APP_ROOT_PATH` unset for the standard deployment. If the API also uses a prefix such as `/edge`
  , set it in the backend process and include it in the registered callback path. Keep the site-root
  `/api` route for the React bundle.
- Production and non-loopback PostgreSQL require `verify-full` and an absolute path to a trusted CA file.
  Mount the CA for both runtime and online Alembic, and use a `DB_HOST` covered by the certificate. Local
  loopback development can use PostgreSQL without a CA.
  [PostgreSQL certificate verification](https://www.postgresql.org/docs/17/libpq-ssl.html)
- Keep auth and watchlist responses out of shared caches. Uvicorn access logging keeps method, path and
  status and omits query strings. Keep lifespan enabled and ASGI trace, library debug and wire-level HTTP
  logging disabled. Configure redaction separately at ingress, CDN, hosting and tracing layers.

### Verify database isolation

The shared engine pins transactions to `READ COMMITTED` so the watchlist capacity query can see writes
committed by the previous lock holder. From `backend` , use the staging runtime settings and active
virtual environment. Expect `read committed` .

```powershell
@'
from sqlalchemy import text
from app.data.db import get_session_factory

with get_session_factory()() as session:
    print(session.scalar(text("SHOW transaction_isolation")))
'@ | python -
```

### Production ingress limits

Enforce rate limits at the shared ingress, across workers and equivalent paths. Base the client key on
the trusted proxy chain. The following are suggested starting budgets. Adjust them after staging tests
for normal and shared-IP traffic.

| Requests | Starting limit per client IP | Rationale |
| --- | --- | --- |
| Google login initiation | 10 per minute, burst 5 | Limits anonymous writes and cleanup work while allowing retries. |
| Google callback | 30 per minute, burst 10 | Allows several users behind a shared address to finish sign-in. |
| Screener scans and presets, movers and sector summaries combined | 20 per minute, burst 5 | Limits repeated work across the configured equity universe. |
| Quotes, history and news combined | 90 per minute, burst 30 | Allows concurrent dashboard requests. |
| Watchlist reads and writes combined | 60 per minute, burst 15 | Allows normal writes and refreshes from multiple tabs. |

Use an overall capacity budget as well as per-client limits. Return `429` with `Retry-After` and observe
rejected requests, upstream latency and database load.

### Issue #12 infrastructure verification checklist

Complete this checklist in staging with the chosen deployment infrastructure before making MarketLens
public.

- [ ] Verify HTTPS, HTTP-to-HTTPS redirection, same-origin routing and the exact Google callback.
      Exercise login, logout, expiry, Secure HttpOnly cookies, origin and CSRF rejection, and watchlist
      isolation across two profiles.
- [ ] Verify the backend is private, ingress replaces untrusted forwarding headers, and the trusted proxy
      and any API prefix match the deployment. Include trailing-slash and prefixed variants where
      applicable.
- [ ] Confirm CDN and ingress cache bypass for auth and watchlist responses, including redirects and
      errors. Verify `Cache-Control: no-store` , `Referrer-Policy: no-referrer` , and account separation
      at the edge.
- [ ] Inspect platform, proxy, CDN and tracing logs with synthetic markers. Keep OAuth queries, redirect
      locations and auth bodies out of logs. Redact sensitive headers such as `Cookie` , `Set-Cookie` ,
      `Authorization` and `X-CSRF-Token` . Include ingress errors and rate-limited responses in the
      check.
- [ ] Use the hosted database's CA to verify both runtime and online Alembic connections. Check rejection
      with an incorrect CA and a mismatched hostname. Run the application connection and transaction
      isolation checks and confirm the migration revision.
- [ ] Apply shared ingress limits. Verify normal and shared-IP traffic, `429` with `Retry-After` , and
      enforcement across workers and route variants.
- [ ] Back up the database and rehearse restore. Drain incompatible workers before applying migrations,
      verify the revision before serving private traffic, and smoke-test sign-in and watchlist writes.
      Verify database readiness separately from liveness. Include outstanding OAuth attempts in any
      rollback plan across `0002_oauth_logout_race` .

## Project notes

- [Engineering decisions and verification](docs/engineering-decisions.md)
- [Known limitations and accepted backlog](docs/known-limitations.md)

Maintained by [Tejas Barde](https://github.com/TejasB08).
