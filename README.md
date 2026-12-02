# MarketLens — Indian Stock Market Research Platform

MarketLens is a full-stack stock market research platform built to help retail traders explore Indian equities through market data, technical analysis, stock screening, and financial news.

The project combines a **React frontend**, a **FastAPI backend**, and Python-based data analysis to provide a modular foundation for stock market research and future machine learning integrations.

## Features

- **Market Overview:** Explore key Indian market indices and market movements.
- **Stock Analysis:** Retrieve stock quotes and analyze historical price movements.
- **Technical Indicators:** Calculate RSI, EMA 20, EMA 50, and MACD.
- **Interactive Charts:** Visualize historical stock price data.
- **Stock Screener:** Filter stocks using technical indicators and configurable screening conditions.
- **Market News:** Retrieve and display financial news headlines.
- **Watchlist:** Track selected stocks through the application.
- **ML Experiments:** Explore machine learning approaches to next-day stock price direction prediction.

## Tech Stack

| Category           | Technologies                             |
| ------------------ | ---------------------------------------- |
| Frontend           | React, Vite, JavaScript, Axios, Recharts |
| Backend            | Python, FastAPI, Pydantic                |
| Data Analysis      | Pandas, NumPy                            |
| Technical Analysis | `ta`                                     |
| Machine Learning   | scikit-learn                             |
| Market Data        | `yfinance`                               |
| Development Tools  | Git, GitHub, VS Code                     |

## Architecture

MarketLens separates its frontend, API layer, business logic, data retrieval, and analytics to keep the application maintainable and extensible.

```text
React Frontend
      |
      | HTTP / REST API
      v
FastAPI Backend
      |
      v
API Routes
      |
      v
Service Layer
      |
      +-------------------+
      |                   |
      v                   v
Data Access          Analytics
      |                   |
      v                   v
Market Data          Technical Indicators
Provider             and Screening Logic
      |
      v
Normalized Data
      |
      v
API Response
      |
      v
React Frontend
```

Market data retrieval is isolated within dedicated modules, keeping provider-specific logic separate from the core application and simplifying potential future integrations.

## Project Structure

```text
marketlens/
├── backend/
│   └── app/
│       ├── analytics/       # Technical indicators
│       ├── api/
│       │   └── routes/      # Quote, screener, news, watchlist APIs
│       ├── data/            # Data retrieval and storage modules
│       ├── schemas/         # API request and response schemas
│       ├── services/        # Application and business logic
│       ├── utils/           # Caching and logging
│       └── main.py          # FastAPI entry point
│
├── frontend/
│   └── src/
│       ├── assets/
│       ├── components/      # Dashboard and feature components
│       ├── pages/           # Page-level components
│       ├── services/
│       │   └── api.js       # Backend API integration
│       ├── App.jsx
│       ├── App.css
│       ├── index.css
│       └── main.jsx
│
└── README.md
```

## API Overview

The FastAPI backend exposes REST endpoints for the application's main features.

| Module        | Responsibility                                      |
| ------------- | --------------------------------------------------- |
| Quote API     | Stock quotes and related market data                |
| Screener API  | Stock screening and predefined screening conditions |
| News API      | Market news retrieval                               |
| Watchlist API | Watchlist operations                                |

Interactive API documentation is available at `/docs` when the backend is running locally.

## Getting Started

### Prerequisites

- Python 3.13 (recommended for the backend dependencies)
- Node.js and npm
- Git

### 1. Clone the repository

```bash
git clone https://github.com/TejasB08/marketlens.git
cd marketlens
```

### 2. Start the backend

From the project root, create a Python virtual environment:

```bash
python -m venv venv
```

Activate it on Windows PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
```

Install the project dependencies from the root `requirements.txt`:

```bash
pip install -r requirements.txt
```

Navigate to the backend directory:

```bash
cd backend
```

Start the FastAPI server:

```bash
uvicorn app.main:app --reload
```

The backend will typically be available at:

- API server: `http://localhost:8000`
- Interactive API documentation: `http://localhost:8000/docs`

#### Optional PostgreSQL connection check

From `backend`, copy `.env.example` to `.env` if `.env` does not already exist.
Edit `.env` locally with your PostgreSQL settings. For the MarketLens local instance,
use `localhost`, `5432`, `marketlens`, and `marketlens_user` for `DB_HOST`, `DB_PORT`,
`DB_NAME`, and `DB_USER`. Set `DB_PASSWORD` to the database user's password.

Use UTF-8 and one `KEY=value` per line. Put comments on separate lines. Single
or double quotes can preserve leading or trailing spaces. Values are literal,
including `#` and `$`, with no interpolation or escape processing. Git ignores
`.env`. In development, process environment variables take precedence over
file values. With `MARKETLENS_ENV=production`, all settings come from the
process environment.

With the backend virtual environment active, run from `backend`:

```powershell
python -m app.data.db
```

`PostgreSQL connection verified.` and exit code `0` mean the check authenticated
and ran `SELECT 1`. Missing settings and failed connections return exit code `1`
with a message that omits credentials. The check does not create tables. To test a
failed connection, temporarily override `DB_PORT` in the shell with an unused
local port.

The application engine explicitly uses PostgreSQL `READ COMMITTED` even when
the database or role has a different default. After a watchlist write waits for
the owner's row lock, its capacity query can see the membership changes the
previous transaction committed.

To check the effective isolation through the application session factory, run
from `backend` with the same settings as the running backend. Expect
`read committed`.

```powershell
@'
from sqlalchemy import text
from app.data.db import get_session_factory

with get_session_factory()() as session:
    print(session.scalar(text("SHOW transaction_isolation")))
'@ | python -
```

#### Apply database migrations

After installing the backend requirements and verifying the PostgreSQL connection,
run from `backend` with the virtual environment active.

```powershell
python -m alembic upgrade head
python -m alembic current
```

Alembic uses the same database settings as the connection check. To review the
initial SQL without connecting to a database, run `python -m alembic upgrade head --sql`.

For database integration tests, create a separate PostgreSQL database with an empty
public schema and a name beginning with `marketlens_test_`. Use a test role that
owns the disposable database and can create tables in `public`. The concurrency
suite temporarily changes and restores that database's isolation default.
Set `MARKETLENS_TEST_DB_HOST`,
`MARKETLENS_TEST_DB_PORT`, `MARKETLENS_TEST_DB_NAME`, `MARKETLENS_TEST_DB_USER`, and
`MARKETLENS_TEST_DB_PASSWORD` in the test shell. Enter the password through a masked
prompt or inject it from a secret store. The suite requires explicit test settings,
checks the connected database name, and rolls back its migration and test data.

```powershell
python -m unittest discover -s tests -v
```

### 3. Start the frontend

Open a second terminal from the project root:

```bash
cd frontend
npm install
npm run dev
```

Open the local URL provided by Vite, typically `http://localhost:5173`.

Open the app through Vite. The browser sends relative `/api` requests to Vite,
which forwards them to FastAPI. This workflow uses a single browser origin and the
API does not grant cross-origin access.

### Google sign-in and private watchlists

In Google Cloud Console, configure Google Auth Platform branding, audience, and
the sign-in scopes `openid`, `email`, and `profile`. If the app is external and in
Testing, add the Google accounts you plan to use as test users. Create an OAuth
client with application type **Web application** and register this exact authorized
redirect URI for the Vite development server.

```text
http://localhost:5173/api/v1/auth/google/callback
```

Set these values in the backend process environment or edit `backend/.env` locally.

```dotenv
AUTH_PUBLIC_ORIGIN=http://localhost:5173
GOOGLE_CLIENT_ID=your_google_client_id
GOOGLE_CLIENT_SECRET=your_google_client_secret
```

Apply the database migration and start FastAPI and Vite. Use `localhost` throughout
the browser flow so the callback receives the same host-only cookie.

1. Open `http://localhost:5173` as a guest. Confirm the market overview and search
   are available and the sidebar prompts you to sign in to save stocks.
2. Select **Sign in with Google** and complete Google's sign-in. The account name
   and your private watchlist should appear in the sidebar. A rejected login
   displays a sign-in error and lets you try again.
3. Search for `RELIANCE.NS`, open it, and select **Add to Watchlist**. Reload the
   page or restart FastAPI and confirm the ticker remains. Open another browser
   profile and sign in with a second account to verify the lists are independent.
   Remove the ticker using the sidebar and confirm the detail button can save it again.
4. Select **Sign out**. The account and saved rows should clear immediately after
   logout succeeds. The homepage, search, and screener should remain usable.
   A guest request to `/api/v1/watchlist` returns `401`.

A watchlist can save up to 25 stocks. Adding a new symbol at the limit returns
`409` with code `watchlist_limit_reached`. Adding a symbol already on the list
still succeeds. To verify the limit, save 25 distinct symbols, try one more,
remove a symbol, then retry the add. Existing larger lists remain intact and
removable.

Each read can enrich up to the first 25 symbols in ticker order. All saved
symbols stay visible, with unavailable prices when data is missing, the
enrichment limit is reached, or the worker is busy. Watchlist lookups reuse
cached quotes and history. Failed lookups cool down for 30 seconds per worker.

To verify logout's CSRF enforcement directly, sign in again and use the same
origin's browser console. First run
`await fetch('/api/v1/auth/logout', {method: 'POST'}).then(r => r.status)`.
For a signed-in user this returns `403` without the CSRF header. Then run the
request with the CSRF header.

```js
const { csrf_token: csrf } = await fetch('/api/v1/auth/session').then(response => response.json())
await fetch('/api/v1/auth/logout', {
  method: 'POST',
  headers: {'X-CSRF-Token': csrf},
}).then(r => r.status)
```

Expect `204`, then confirm `/api/v1/auth/session` returns the guest response.

To run the frontend browser regression test with a mocked same-origin API, use
Node 24 and Chromium. The test uses Edge by default on Windows. Set
`MARKETLENS_TEST_BROWSER` to another Chromium executable if needed. Run from
`frontend`.

```powershell
npm run build
node --test --test-timeout=45000 tests/account-browser.test.mjs
```

React keeps the verified profile and `csrf_token` from `GET /api/v1/auth/session`
together in memory. It sends that
value in `X-CSRF-Token` for watchlist requests and logout. The server compares
it with the session in the HttpOnly cookie. Watchlist responses include
`owner_id` so the tab can check the response owner. Session polling never writes
cookies. Logout revokes the verified session in the database, so its response
cannot remove a cookie from a newer login.

To check cross-tab behavior, open two tabs in the same browser profile and
sign out in one, then sign in again with the same or a different account.
The other tab should reload its verified account and watchlist without exposing
the previous list. Check a watchlist write and sign-out after switching accounts.

#### OAuth and logout overlap

Apply Alembic revision `0002_oauth_logout_race` before starting the updated
backend. Stop older workers before restarting with the migrated schema. The
migration adds nullable coordination fields and does not require a backfill.

To verify the behavior in a browser, sign in and open a second tab in the same
profile. Start a Google login in the second tab at
`http://localhost:5173/api/v1/auth/google/login`. Before completing it, sign
out in the first tab. Then complete the Google flow in the second tab.
`/api/v1/auth/session` should still return `{"user":null}`. Start a fresh
Google login and confirm it succeeds. The disposable PostgreSQL suite controls
both commit orderings and delayed response delivery.

The HttpOnly OAuth browser binding can outlive a ten-minute login attempt.
It identifies which attempts and sessions a logout can cancel. It cannot be
used to sign in. Logout with valid CSRF also uses the session's stored browser
binding, even if the binding cookie is missing or the callback already revoked
the presented session. When the request binding differs, logout locks both
bindings in a consistent order and cancels pending and consumed attempts in the
same transaction as session revocation. A callback cookie delivered afterward
carries a revoked session if the callback committed first.

A previously dispatched logout with valid CSRF can still revoke a newer
independent sign-in on the same browser binding if the server processes logout
later. F5 tracks that case for post-release remediation. Issue #13 uses the
existing `0002_oauth_logout_race` schema.

When rolling back the earlier Issue #7 release, stop its workers and restore
the prior backend version before downgrading to `0001_accounts_and_watchlists`.
Leave Vite proxy debug tracing disabled during OAuth testing.

### Production authentication and proxy configuration

Set the following values in the backend process and the migration job. Use a
secret store to inject the real client secret and database password. Set the
deployment mode in the process environment before starting the backend or
running Alembic.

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

Use a separate Google OAuth web client and register the exact redirect URI
`https://marketlens.example.com/api/v1/auth/google/callback`. The API checks the
configured HTTPS origin and session-bound CSRF for authenticated mutations.
HTTPS enables Secure, HttpOnly, SameSite=Lax, host-only cookies with the
`__Host-` prefix. Production checks auth and database settings at startup.
The settings check does not open a database connection.

Serve the UI and `/api` on the same HTTPS origin. Bind Uvicorn to a private
interface or socket and accept connections only from the ingress. If Uvicorn
needs the forwarded scheme or client IP, enable `--proxy-headers` and set
`--forwarded-allow-ips` to the expected proxy address or socket. Never set it
to `*`. Disable proxy headers when they are unnecessary. Have ingress discard
client-supplied forwarding headers and set its own values from the connection
or from authenticated upstream proxies. OAuth redirects and mutation origin
checks use `AUTH_PUBLIC_ORIGIN` regardless of inbound host or forwarding headers.
See [FastAPI proxy configuration](https://fastapi.tiangolo.com/advanced/behind-a-proxy/).

Leave `APP_ROOT_PATH` unset for the normal React deployment. For an API exposed
under a prefix such as `/edge`, set `APP_ROOT_PATH=/edge` in the backend process,
route that prefix to FastAPI, and register
`https://marketlens.example.com/edge/api/v1/auth/google/callback` with Google.
The application supplies the ASGI root path. Configure it here once. The
callback returns the user to the site root. The existing React bundle requests
`/api` at the site root, so continue to serve that route if using the bundle
with a prefixed API.

Production and any non-loopback database require `verify-full` and an absolute
path to a trusted CA file. Supply the CA to both the app and Alembic and use a
`DB_HOST` covered by the server certificate. The shared engine config verifies
the certificate chain and hostname. Development PostgreSQL on `localhost`,
`127.0.0.1`, or `::1` can continue without a CA. See
[PostgreSQL certificate verification](https://www.postgresql.org/docs/17/libpq-ssl.html).

Authentication and watchlist routes send `Cache-Control: no-store` and
`Referrer-Policy: no-referrer` on responses, including redirects and errors.
Keep authentication and watchlist caching disabled at every ingress layer.
Uvicorn access logs retain the method, path and status. The application omits
query strings from those log entries since Google sends the authorization code
and state in the callback URL. Auth stage logs and private exception logs use
sanitized details. Keep Uvicorn lifespan enabled. Startup rejects Uvicorn ASGI
trace logging because its outer middleware can record the incoming query before
application redaction. Keep library and wire-level HTTP debugging disabled.
The CDN, ingress, hosting platform and request tracing services each need their
own log settings.

#### Production ingress limits

Enforce limits at the shared ingress before forwarding requests to application
workers. Use the client address established by the trusted proxy chain as the
initial key. Apply the same policy to equivalent path forms, including prefixed
and trailing-slash routes. Start with these suggested budgets and adjust them to
observed latency, traffic and shared-IP usage.

| Requests | Suggested starting limit per client IP | Rationale |
| --- | --- | --- |
| Google login initiation | 10 per minute, burst 5 | Each anonymous initiation writes to PostgreSQL and may clean up login attempts. A burst accommodates retries and several tabs. |
| Google callback | 30 per minute, burst 10 | Allows retries or several users behind a shared address. The backend validates each single-use attempt. |
| Screener scan and presets combined | 20 per minute, burst 5 | A cache miss can trigger work across the NIFTY 50 universe. |
| Quote, history and news combined | 90 per minute, burst 30 | A normal dashboard loads several results in parallel. |
| Watchlist reads and writes combined | 60 per minute, burst 15 | Account refreshes across tabs and writes against PostgreSQL can occur together. |

Return `429` with `Retry-After` when a limit is exceeded. Monitor aggregate
rates, rejected requests, upstream latency and database load. Verify legitimate
use from corporate networks and shared NATs before tightening the limits.
Use an ingress-wide capacity budget in addition to per-client limits to
bound load from distributed traffic.

#### Issue #12 infrastructure verification checklist

- [ ] Verify browser HTTPS, same-origin UI and API routing, the exact Google
  redirect URI, and Secure HttpOnly cookies. Exercise login, logout and
  watchlist writes with valid and invalid origin and CSRF inputs.
- [ ] Verify the backend cannot be reached directly, ingress overwrites
  forwarding headers, and the configured proxy trust and API prefix match
  the deployed topology.
- [ ] Confirm CDN and ingress bypass caching for auth and watchlist responses
  including redirects and errors. Check that a subsequent guest or second
  account never receives the first account's response.
- [ ] Inspect independent proxy, CDN, platform, error and tracing logs with
  synthetic values. Omit OAuth query strings and sensitive request and
  response headers and bodies, including `Cookie`, `Set-Cookie`,
  `Authorization`, `X-CSRF-Token`, and OAuth redirect `Location` values.
  Keep debug HTTP tracing disabled.
- [ ] Mount the provider CA for both the runtime and migration job. Verify the
  database connection check and `alembic current` in staging. Verify that
  a wrong CA or a mismatched hostname fails without retrying with weaker TLS.
- [ ] Run the runtime isolation check from the staging backend environment and
  confirm it prints `read committed`. Use the application session factory so
  the check measures the engine's effective isolation.
- [ ] Apply shared ingress rate limits and confirm a healthy Google flow under
  normal and shared-IP traffic, `429` with `Retry-After` above the limit,
  and protection across all workers and route variants.

## Market Data Integration

MarketLens currently uses `yfinance` for market data retrieval. Data fetching is isolated within dedicated modules to keep provider-specific logic separate from the core application and simplify potential future integrations.

### Market data caches

Each backend worker has its own in-memory caches. The capacities below limit
the number of entries. Actual memory use depends on the payload size, especially
the historical DataFrames.

| Cache | Entries per worker | TTL | Capacity rationale |
| --- | ---: | ---: | --- |
| Stock quotes and history | 512 | 5 minutes | Covers index snapshots, the NIFTY 50 scan, and commonly requested stocks and periods. |
| Watchlist lookup failures | 512 | 30 seconds | Suppresses repeated misses across users and keeps retries short. |
| Combined news feed | 1 | 10 minutes | Every requested limit uses the same feed. |

Reads and writes remove expired entries in deadline order. When a cache is full,
a write evicts the least recently used entry. Hits update recency. The TTL
starts on write and hits do not extend it. An idle worker keeps expired entries
until its next cache operation.

`GET /api/v1/news` accepts `limit` from 1 to 50, with a default of 15. It serves a
slice of up to 50 deduplicated headlines assembled from up to 20 results from
each of the four configured sources. Concurrent misses within a worker share
one fetch. A partial feed can be cached. If no headlines are available, the API
returns `503` and the next request can try again.

News dates accept Unix seconds (including fractional seconds) and ISO 8601.
Timezone offsets are converted to UTC before sorting and displaying dates.
An ISO value without an offset is interpreted as UTC. Date-only values are
interpreted as UTC midnight. Articles with no valid date follow dated articles
in source order and return `published: null`. Deduplication still keeps the first
item with a given title.

An unchanged quote returns numeric `0` for `change_percent`. Missing or non-finite
quote values and a zero previous close can make the change unavailable, which
the API represents as `null`.

To verify locally, open `/api/v1/news?limit=5` then
`/api/v1/news?limit=12` within ten minutes. The shorter response should be a
prefix of the longer one when the same worker handles both requests.
`/api/v1/news?limit=51` should return `422`.

## Machine Learning Experiments

MarketLens also serves as a foundation for experimenting with machine learning on financial time-series data.

The experimental workflow includes:

1. Preparing historical stock data.
2. Engineering features from returns, moving averages, momentum, and volatility.
3. Creating labels for next-day price direction.
4. Training and evaluating classification models, including Random Forest.
5. Using chronological train/test splits to evaluate models on later observations.

**Important:** These experiments are educational and exploratory. Historical model performance does not establish a reliable trading edge, and predictions should not be treated as investment advice.

## Engineering Considerations

- **Modular design:** Separate API routes, services, data access, and analytics.
- **Caching:** Reduce unnecessary repeated requests for market data.
- **Data validation:** Use structured schemas for API responses.
- **Extensibility:** Keep external data retrieval isolated from application logic.
- **Time-series evaluation:** Account for chronological ordering when evaluating predictive models.

## Roadmap

- [x] Implement the FastAPI backend and React frontend.
- [x] Integrate stock quotes and technical indicators.
- [x] Build market overview and historical chart components.
- [x] Implement technical stock screening.
- [x] Implement the market news feed.
- [x] Implement watchlist functionality.
- [ ] Integrate a database for persistent application data.
- [ ] Implement user authentication and account management.
- [ ] Add automated tests and improve error handling.
- [ ] Configure and deploy the frontend and backend.
- [ ] Add application screenshots and a live demo.

## Limitations

- Market data availability and quality depend on the external provider.
- Some features may require additional configuration before deployment.
- ML experiments are not validated financial forecasting systems.
- Database-backed persistence and user authentication are planned enhancements.

## Author

**Tejas Barde**

- GitHub: [@TejasB08](https://github.com/TejasB08)
- Project: [MarketLens](https://github.com/TejasB08/marketlens)

---

