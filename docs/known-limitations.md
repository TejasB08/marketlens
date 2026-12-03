# Known limitations

The final application review approved commit `86c947f` for merge and deployment preparation. The items
below are accepted for post-release work.
[Issue #12 infrastructure verification](../README.md#issue-12-infrastructure-verification-checklist) is a
**mandatory public-release gate**.

## Known defects

| Finding | Current impact | Post-release direction |
| --- | --- | --- |
| **F4 · Malformed news provider entries** | An unexpected provider entry can interrupt the feed, or invalid fields can be cached before response validation. Bad cached data can keep valid headlines from displaying until the cache expires. [News data layer](../backend/app/data/news.py) · [News schema](../backend/app/schemas/news_schema.py) | Validate each entry before caching and keep well-formed headlines when other entries are unusable. |
| **F5 · Delayed logout after a newer sign-in** | In one request ordering, a previously dispatched logout can revoke a newer independent sign-in in the same browser. The result is an unexpected sign-out. [Auth storage](../backend/app/data/auth_store.py) | Distinguish overlapping callbacks from independent later logins when applying a delayed logout. |
| **F6 · Incomplete history and screener reliability** | Missing or invalid closing prices can fail the history endpoint and hide a quote that already loaded. If indicator calculation produces no fields, an incomplete screener row can fail response validation. [Quote routes](../backend/app/api/routes/quote.py) · [Stock detail](../frontend/src/components/StockDetail.jsx) · [Screener service](../backend/app/services/screener_service.py) | Handle gaps in chart data, preserve a successful quote when history fails, and represent unavailable screener indicators explicitly. |
| **F7 · Stale private display after failed session revalidation** | A tab that has already loaded an account can keep showing the last verified account and watchlist during a failed recheck. Protected requests still use server-side authorization. [Account hook](../frontend/src/hooks/useAccount.js) | Clear or expire stale private displays and give the user a way to retry. |
| **F8 · Invalid market movers limits** | Zero and negative limits can yield inconsistent result counts because the endpoint accepts them and uses list slicing. [Market routes](../backend/app/api/routes/quote.py) · [Market service](../backend/app/services/market_service.py) | Validate the supported range before running the scan. |

## Build and tooling

- The existing `react-hooks/set-state-in-effect` error in `Screener.jsx` prevents a clean repository-wide
  lint run. The production build and browser regression passed in the reviewed configuration.
  [Screener component](../frontend/src/components/Screener.jsx)
- Vite reports a large minified bundle chunk. The production build succeeds. Bundle analysis and code
  splitting are deferred.

## Architectural trade-offs

- Quotes, news and watchlist failure caches live in each backend worker. Cache warm-up, news-fetch
  coordination and watchlist lookup limits operate per worker. Scaling out can repeat upstream work and
  increase aggregate load. Entry caps bound the number of records, and history payloads can vary in size.
  [Cache](../backend/app/utils/cache.py) · [News data layer](../backend/app/data/news.py) ·
  [Market fetcher](../backend/app/data/fetch.py)
- Research features depend on Yahoo Finance availability and data quality. Watchlist memberships persist
  independently of quote availability, and enrichment may be temporarily incomplete.
  [Watchlist service](../backend/app/services/watchlist_service.py)
- The watchlist capacity guarantee covers application writes that use the owner-row lock. Database
  operations that bypass the write path need their own capacity controls.
  [Watchlist storage](../backend/app/data/watchlist_store.py)

## Optional improvements

Consider a shared cache or cross-worker fetch coordination if observed provider load warrants it.
Evaluate frontend code splitting if measured startup performance warrants it. Machine-learning research
is future work.

## Public-release gate

Complete Issue #12 on the chosen infrastructure before public release. The gate covers live HTTPS and
OAuth, ingress routing and proxy trust, cache bypass, log redaction, shared rate limits, hosted
PostgreSQL certificate and isolation checks, migrations and recovery. Track the required checks in the
[README checklist](../README.md#issue-12-infrastructure-verification-checklist) .
