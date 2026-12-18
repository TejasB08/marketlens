# Engineering decisions

This record covers the application reviewed at `86c947f` . Commit IDs identify the changes in Git. The
linked tests describe the cases used to verify each decision.

## Accounts and authentication

### Persist watchlists in PostgreSQL

The original in-memory store lost lists at restart and used a default user. PostgreSQL now stores
memberships against the authenticated user's ID. A composite key on owner and ticker prevents duplicate
membership, and the owner comes from the verified session. This keeps separate accounts isolated and
makes watchlists available across backend workers. Private features now depend on database availability
and applied migrations. The migration, ownership, duplicate and cascade tests cover the storage boundary.
`576d075` , `6751073` . [Models](../backend/app/data/models.py) ·
[Migrations](../backend/alembic/versions/) · [Database tests](../backend/tests/test_database.py) ·
[Watchlist API tests](../backend/tests/test_watchlist.py)

### Use Google OpenID Connect and opaque server-side sessions

Google verifies identity through the authorization-code flow. Browser-bound, single-use state, nonce
validation and PKCE tie the response to the login attempt. MarketLens verifies the signed ID token and
identifies users by Google's stable subject. The browser receives an opaque HttpOnly cookie and
PostgreSQL stores the session hash with expiry and revocation. Server-side sessions allow immediate
revocation and keep Google tokens out of client state, at the cost of a database lookup for authenticated
requests and dependence on Google for new sign-ins. Tests with mocked Google responses cover session
rotation, invalid token claims, expiration and replay. `d5e387f` .
[Auth service](../backend/app/services/auth_service.py) · [Auth tests](../backend/tests/test_auth.py)

### Bind CSRF protection to the verified session

A browser sends its cookie automatically, and a tab may still display an earlier account after the cookie
changes. The backend checks the configured origin and compares `X-CSRF-Token` with the value derived for
the authenticated session. React keeps the verified account and its CSRF value together in memory. This
ties the write to the account the tab verified. A tab that becomes stale can receive `403` and must
revalidate. Tests cover invalid origin, missing or incorrect CSRF and stale-account writes. `99942a2` .
[Auth dependencies](../backend/app/api/dependencies/auth.py) ·
[Watchlist API tests](../backend/tests/test_watchlist.py) · [Auth tests](../backend/tests/test_auth.py)

### Revalidate sessions across tabs

Delayed responses could apply obsolete account or watchlist state after an account switch or session
rotation. Tabs broadcast a change notification and independently recheck the session. Focus and
visible-tab polling also trigger checks. React uses a session generation to discard obsolete responses
and checks the owner on watchlist responses. Session reads leave browser cookies alone. These safeguards
avoid sharing private data through broadcasts. An unavailable revalidation request can leave a previously
verified display visible, as documented in [F7](known-limitations.md#known-defects) . The mocked Edge
regression covers account switches, rotation, watchlist ownership and delayed replies. `99942a2` .
[Account hook](../frontend/src/hooks/useAccount.js) ·
[Browser regression](../frontend/tests/account-browser.test.mjs)

### Coordinate OAuth completion with logout

Logout could overlap Google's network exchange and leave a callback free to issue a usable session
afterward. A callback first consumes its attempt and then completes the provider exchange outside the
database transaction. Issuance rechecks the attempt in a transaction. Logout atomically cancels
outstanding attempts and revokes sessions. If logout commits first, issuance fails. If issuance commits
first, logout revokes that session before a delayed cookie can be used. The stored browser binding lets
logout do this even when the binding cookie is missing. Independent-connection tests cover both
orderings, missing cookies, cancellation, replay and rollback. The separate delayed-logout case remains
in [F5](known-limitations.md#known-defects) . `0a73915` , `a47ecba` .
[Auth storage](../backend/app/data/auth_store.py) ·
[OAuth race tests](../backend/tests/test_oauth_races.py)

### Use PostgreSQL advisory locks for browser-level coordination

Login and logout can race across workers before a session row exists. Short, transaction-scoped advisory
locks serialize the database work for a browser binding. Logout acquires distinct lock keys in a
consistent order when it has multiple bindings. PostgreSQL releases the locks at commit or rollback, so
coordination works across workers without holding locks during Google requests. A collision in the
shorter lock key can add waiting. Row operations still match the full binding hash. Tests cover
concurrent lock order, browser isolation and rollback. `0a73915` , `a47ecba` .
[Auth storage](../backend/app/data/auth_store.py) ·
[OAuth race tests](../backend/tests/test_oauth_races.py)

## Watchlist capacity and market data

### Enforce the membership cap atomically

Simultaneous inserts could otherwise claim the final slot. Watchlist mutations lock the owner row before
checking membership and capacity. A unique owner-and-ticker key preserves duplicate-add idempotency,
including at capacity. The row lock serializes membership writes for one account while allowing other
owners to proceed independently. Older oversized lists still support reads, removals and re-adding
existing members. The cap applies to writes that use this locking path. Tests exercise the last slot,
duplicate adds, isolation and rollback. `54adc0b` .
[Watchlist storage](../backend/app/data/watchlist_store.py) ·
[Concurrency tests](../backend/tests/test_watchlist_concurrency.py) ·
[Watchlist API tests](../backend/tests/test_watchlist.py)

### Pin PostgreSQL transactions to READ COMMITTED

Under `REPEATABLE READ` , a watchlist writer that waited on the owner lock could keep a snapshot from
before the previous insert. The shared engine requests `READ COMMITTED` , giving the subsequent capacity
query a fresh view of committed rows. This keeps the existing lock and transaction design. Code that
needs a stable snapshot across multiple queries would need its own transaction design. Tests check the
effective isolation against PostgreSQL and verify that concurrent final-slot requests yield one success,
one `409` and 25 memberships under a `REPEATABLE READ` database default. `b2f9d2d` .
[Database engine](../backend/app/data/db.py) ·
[Concurrency tests](../backend/tests/test_watchlist_concurrency.py)

### Bound watchlist enrichment with negative caching

An enriched watchlist read can fan out to the provider. The service reads memberships and releases the
database connection before enriching up to the first 25 tickers in sorted order. Each worker reuses quote
data, allows at most four in-flight watchlist lookups, skips duplicate lookups already in progress, and
caches failed lookups for 30 seconds. This limits work and keeps every saved ticker visible. Some prices
can be temporarily unavailable while a worker is busy or a failure is cached. Tests verify these limits,
connection release and recovery. `54adc0b` , `0d8ce1e` .
[Watchlist service](../backend/app/services/watchlist_service.py) ·
[Data fetcher](../backend/app/data/fetch.py) ·
[Enrichment tests](../backend/tests/test_watchlist_enrichment.py)

### Bound caches with thread-safe LRU and TTL

The original cache could hold an unbounded number of keys, and expired entries persisted until the same
key was requested again. A locked, bounded cache uses least-recently-used eviction and a fixed TTL from
each write. Reads update recency without extending freshness. Stock quotes and history use 512 entries
for five minutes. Watchlist failures use 512 entries for 30 seconds. The cache bounds entry count because
it stores payloads of varying sizes. Expired entries are removed on the next cache operation. Tests cover
expiry, eviction, updates and concurrent access. `0d8ce1e` .
[Cache implementation](../backend/app/utils/cache.py) · [Cache tests](../backend/tests/test_cache.py)

### Cache one combined news feed

Different requested limits previously duplicated feed retrieval and caching. Each worker now fetches one
feed, deduplicates by title and caches up to 50 headlines for ten minutes. Requests take slices of the
same feed. Concurrent misses in the same worker share one fetch. A partial feed can be cached, while an
empty feed returns `503` and can retry on the next request. This reduces duplicate provider work while
allowing a partial result to persist for the TTL. Entry-shape validation remains in
[F4](known-limitations.md#known-defects) . Tests cover slices, deduplication, concurrent misses and
partial and total provider failure. `0d8ce1e` . [News data layer](../backend/app/data/news.py) ·
[News tests](../backend/tests/test_news_cache.py)

### Normalize publication timestamps before sorting

Yahoo Finance news can mix Unix seconds, ISO dates and absent or invalid timestamps. The data layer
normalizes recognized values to UTC and sorts dated articles ahead of undated articles. Missing or
invalid dates stay null and preserve source order among undated entries. Treating offset-free timestamps
as UTC makes ordering deterministic and assumes UTC for those values. Tests cover mixed types, offsets,
overflow, blank values and serialization. `016039d` . [News normalization](../backend/app/data/news.py) ·
[News tests](../backend/tests/test_news_cache.py)

### Preserve zero and represent unavailable market data separately

Truthiness checks conflated a flat quote with missing data. The backend now preserves finite zero values
and uses null when a quote or change cannot be calculated. The frontend displays zero explicitly. A
missing or zero previous close leaves change unavailable, and price-history gaps have separate
consequences in [F6](known-limitations.md#known-defects) . Tests cover zero and invalid prices, changes,
movers and sector summaries. Edge also exercises zero and unavailable displays. `016039d` .
[Quote processing](../backend/app/data/fetch.py) · [Price tests](../backend/tests/test_price_changes.py)
· [Browser regression](../frontend/tests/account-browser.test.mjs)

### Read quote data from chart history metadata

On Render, shared outbound IPs received HTTP `429` responses from yfinance's `/v1/test/getcrumb`
endpoint, followed by HTTP `401 Invalid Crumb` errors from `/v10/finance/quoteSummary`. `get_stock_data()`
now reads `regularMarketPrice` and `regularMarketVolume` from `stock.get_history_metadata()` after
`stock.history()` retrieves the chart. Because that response includes both history and metadata,
`stock.get_history_metadata()` reads the cached metadata and adds zero HTTP requests, avoiding the
separate quote-summary request.

`previousClose` is used when present. `chartPreviousClose` reflects the chart range start, not
yesterday's close, so if `previousClose` is absent the fetcher falls back to
`history["Close"].iloc[-2]` when available. Calls for the same `(ticker, period)` share an in-flight
fetch. Results without `regularMarketPrice` use a 15-second partial cache so missing quotes can retry
promptly. [Fetcher](../backend/app/data/fetch.py) ·
[Concurrency tests](../backend/tests/test_fetch_concurrency.py) ·
[Price tests](../backend/tests/test_price_changes.py) ·
[Watchlist enrichment tests](../backend/tests/test_watchlist_enrichment.py)

### Render technical signals only with finite inputs

Short histories can return null RSI and MACD fields. Numeric coercion and comparison fallbacks once
rendered them as real signals. Stock detail now requires a finite RSI for its label and finite MACD and
signal values for the MACD assessment. Unavailable assessments use neutral styling, and genuine zeros
retain the existing rules. A finite MACD value can still be shown when its signal is missing. Ten mocked
browser scenarios verify displayed values, labels and colors alongside stock detail rendering. Provider
history quality remains a separate limitation. `86c947f` .
[Stock detail](../frontend/src/components/StockDetail.jsx) ·
[Browser regression](../frontend/tests/account-browser.test.mjs)

## Production protections

### Protect private responses and sanitize logs

Private account data needs cache and referrer protections, and callback queries can carry sensitive OAuth
parameters. Matched auth and watchlist routes apply `Cache-Control: no-store` and
`Referrer-Policy: no-referrer` , including redirects and errors. Uvicorn access logs omit all request
query strings, while application auth and error messages use sanitized details. Production uses a
configured HTTPS origin and same-origin API routing. Removing query strings costs some diagnostic
context, and external logging and caching layers require separate configuration. Tests cover headers,
origin checks, mount prefixes and a real loopback Uvicorn access log with synthetic values. `cfa1782` .
[Route protection](../backend/app/api/security.py) ·
[HTTP security tests](../backend/tests/test_security_http.py) ·
[Release checklist](../README.md#issue-12-infrastructure-verification-checklist)

### Require certificate-verified PostgreSQL connections

Encryption alone leaves the database server's identity unverified. Production and remote connections use
`verify-full` and a configured CA file, and runtime and online Alembic share the engine configuration.
Loopback development remains usable without production certificates. This adds CA and hostname management
to deployment. Configuration tests check both code paths, and independent verification checked trusted
certificates and hostname matching with PostgreSQL. Hosted runtime and migration checks remain in Issue
#12. `cfa1782` . [Configuration](../backend/app/config.py) · [Database engine](../backend/app/data/db.py)
· [Alembic environment](../backend/alembic/env.py) ·
[Configuration tests](../backend/tests/test_security_configuration.py)

## Development and verification

Implementation was AI-assisted. The project owner set scope, reviewed code, performed live local checks
of Google sign-in and watchlist behavior, and controlled the commits. Independent review checked the
implementation and surfaced findings that led to the final fixes for missing OAuth bindings, transaction
isolation and unavailable indicator rendering.

The final targeted independent review at `86c947f` , as reported by the project owner, recorded 95 of 95
backend tests under each of the two PostgreSQL defaults, certificate and hostname verification, all ten
indicator scenarios in the browser, the cross-tab authentication regression and the production frontend
build. It approved merge and deployment preparation. These results cover the reviewed application and
test environments. Public release requires
[Issue #12 verification](../README.md#issue-12-infrastructure-verification-checklist) on the chosen
infrastructure.
