# Verification record · 16 December 2026

## JavaScript and JSX frontend

All 105 automated checks passed on commit `07e5492` with Python 3.13, Node.js 24 and temporary MongoDB replica sets on Windows. The two pytest groups ran separately. Linting and the production build also passed. Vite warned that it might discard Lucide's `use client` directives.

| Checks | Result | Coverage |
| --- | --- | --- |
| JavaScript | 21 passed | Price and date formatting, query strings, product labels, chart ranges and tracking state |
| API and backend | 77 passed | Accounts, access control, imports, alerts, provider responses, caching, migration, jobs and monitoring |
| Headless Chrome | 7 passed | Buyer and admin workflows, search, price history, mobile layout, role changes, reports and CSV downloads |

A separate demo launch using `python -m backend` served the compiled assets. The first connection attempt timed out. After waiting for the server's ready message, the health endpoint reported a healthy database and worker. The catalogue contained 12 demo products. Searching for Auralis Studio returned one product with 30 daily price points per store.

The suite used simulated provider responses, a Redis protocol test double and local mail substitutes. It did not verify live Search1API results, external SMTP delivery, or running Docker services.

## Earlier monitoring, history and Amazon update

The earlier frontend built with Vite. Frontend lint and 21 JavaScript checks passed. Vite warned about ignored Lucide module directives. A network-free DOM check exercised the compiled UI for all four presets, custom and invalid dates, an empty period, a single point, the three grouping modes and the extra Amazon request. Eighteen synthetic history series checked the backend date bounds and grouping.

The updated OpenAPI schema contains 31 operations. Controlled Amazon responses exercised the India request, INR parsing, ASIN matching, incompatible offers, page selection and replacement of a cached empty result. One live diagnostic reserved a local attempt. Windows denied the outbound connection, so the provider response and actual credit balance were not verified.

Both Compose configurations validated. All 20 dashboard expressions and five alert expressions passed a PromQL parser. Two monitoring tests checked a snapshot, field filtering, database failure reporting and the dashboard configuration. A simulated Docker command test checked the launch and stop paths. The Docker engine denied access, so container startup, live scrapes and Kibana ingestion still need a runtime check via [the monitoring guide](monitoring.md).

During development, 41 backend and three Chrome tests passed before automatic review interrupted the runs because of an unexpected external telemetry connection. Those partial runs predate final edits. The previous migration checks below belong to the earlier release.

## Previous MongoDB migration

Tests used isolated accounts, temporary databases and controlled store responses. The integration run used a local mail receiver. Separately, the original PostgreSQL schemas were read through read-only transactions and compared against the migrated MongoDB documents.

| Check | Result |
|---|---|
| Python API, discovery, connector, Redis and mail tests | 69 passed across runs, including a targeted retest after fixing shared client cleanup. A further combined run was interrupted by automatic review of unexpected telemetry. |
| MongoDB-specific checks | Import restart, transaction rollback on a duplicate ID, concurrent job claims and separate demo and live data. |
| Migration comparison | All 878 current PostgreSQL records matched. All 154 catalogue, overview, filtering and history responses agreed across 32 products. |
| Chrome browser journeys | 6 passed, including cancellation and confirmation of a sample and narrow-screen layout |
| JavaScript display checks | 21 passed |
| Frontend lint and bundled UI | The browser journeys used the unchanged production frontend. The earlier production build reported ignored Lucide module directives. |
| Separate integration exercise | 31 operations matched the generated OpenAPI paths and each returned a successful response. CSV export also exercised. |
| Local Redis | Two identical two-store submissions with stub responses made two total upstream calls. The second submission used two Redis hits. Key expiry checked. |
| Local TLS mail receiver | Five messages captured for signup, resend, reset, a rule-triggered alert and the admin simulation. The simulation left observations, notifications and the shared search counter unchanged. |

## Repeat the repository tests in PowerShell

Follow the [developer setup](setup.md#developer-setup). Use installed Chrome with the compiled UI and the virtual environment active.

```powershell
npm.cmd ci
npm.cmd run lint
npm.cmd run build
$env:BROWSER_CHANNEL = "chrome"
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
$env:PYTHONUTF8 = "1"
node tests/display.mjs
python -B -m pytest -q -p no:cacheprovider
```

The separate service checks used temporary local infrastructure outside the ordinary test suite. To check a configured installation, visit /api/health, sign in as a verified administrator, send a sample from Administration and check both Jobs and your inbox. To test alert rules use a separate demo database and the fixtures in the [demo walkthrough](setup.md#demo-mode). Keep sample imports out of live data.

The run did not spend Search1API credits or confirm an external mail relay, inbox placement, current retailer coverage, a public deployment, sustained load or backup restoration. Passing tests cannot rule out every bug.
