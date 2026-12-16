# HTTP contract

Use /api/v1 unless the path below starts with /api/. The generated OpenAPI input contracts are at /api/openapi.json. Read the application responses below alongside that schema. Mutating calls require X-Market set to 1, Content-Type application/json and a JSON object, even when empty. Use the mh session cookie returned by login or registration. Requests should originate at the configured origin. Prices are numeric INR. Event times are Unix milliseconds. Errors normally return an error string and X-Request-ID. Expect 401 for missing sessions, 403 for role or origin, 404 for absent records, 409 for conflicts, 422 for validation, 429 for throttling and 503 for database failure.

| Method and path | Access and inputs | Success |
|---|---|---|
| GET /api/health | Public | Database, worker state, demo flag, last Redis state, redis_hits per store since startup and email mode |
| GET /session | Public | User or null, unread count, demo, SMTP, search1api and discovery flags |
| POST /auth/register | Public, name, email and password of 12–128 characters | 201 buyer profile and cookie |
| POST /auth/login | Public, email and password | Profile and cookie |
| POST /auth/logout | Empty object | Revoke current cookie |
| POST /auth/forgot | Public, email | 202 generic acknowledgement |
| POST /auth/reset | Public, token and new password | Consume link and revoke sessions |
| POST /auth/resend | Signed in, empty object | 202 verification queued if needed |
| POST /auth/verify | Public, token | Consume link |
| PUT /profile | Signed in, name and mail boolean | Returns ok after applying notification preference. Verification required for mail. |
| PUT /admin/discovery | Admin, enabled boolean. Enabling requires Search1API mode and confirmation of data-use rights in the UI | Persists the buyer search setting and controls automatic refreshes |
| POST /discovery | Signed in, q as a product query of 2 to 100 characters, Amazon ASIN starting B0 or full supported listing URL up to 2048 characters. Optional amazon_page=2 checks only the second Amazon India page for keyword queries | Normalized q and stores with found, cached, local, empty, paused, unavailable or limit for each. Fetch GET /products with q to see current results |
| GET /facets | Public | Category and brand arrays |
| GET /products | Public, q, category, brand, minimum, maximum, provider, stock, rating, sort, page and size. Auth required for collection or label. | items, total and page. Size defaults to 12, max 50. Sort defaults to balanced, with pairs first and the remaining stores interleaved before pagination. Other sorts are recent, asc, desc, rating, discount or gap. Collection is saved, tracking or alerts. |
| GET /products/{pid} | Public | Variant, offers, best, gap, floor and own watch |
| GET /products/{pid}/history | Public, optional start, end and group of day, week or month | Per-provider points, firstAt and lastAt across recorded history, samples, low, high, mean, change, pct and volatility |
| PUT /watches/{pid} | Signed in. Full replacement with saved, tracking, target, drop_pct, low, restock, label | Both saved and tracking false removes the row. |
| GET /notifications | Signed in, page starting at 1 | Up to 30 own messages with seen and delivery status |
| POST /notifications/{nid}/read | Signed in, empty object | Mark own message or 0 for all |
| GET /overview | Public, start and end | Summary, recent listings, drops and categories |
| GET /reports | Analyst, seller or admin. start, end, category, provider, tracked, export | Summary and rows or CSV when export=true |
| PUT /reports/categories | Seller, analyst or admin. category string and follow boolean | Returns the account's followed categories, also included in the reports JSON. |
| GET /admin | Admin | Users, products, providers, job and audit samples, request counters, observations, worker heartbeat, last_test for the signed-in admin |
| POST /admin/test-email | Verified admin with SMTP, only {"confirm":true}. 409 if unavailable or in progress, 429 within a minute after the last test. | 202 job id, state, attempts, error, updated. Sends a labelled simulation to the current admin only. |
| POST /admin/search1api | Admin with connector enabled. JSON with amazon ASIN or URL, flipkart URL, or both. Include authorized=true. Optional category and region. A pair requires shared_id, brand, model and variant. | Number added. Invalid pairs roll back together. |
| PUT /admin/search1api/{tid} | Admin, enabled boolean | Pause or resume one listing without clearing observations or counters |
| PUT /admin/users/{uid} | Admin, active boolean and role | Revokes affected sessions. Self-edit refused. |
| PUT /admin/products/{pid} | Admin, enabled boolean | Change visibility |
| PUT /admin/providers/{code} | Admin, enabled boolean | Pause or resume intake |
| POST /admin/imports/{code} | Admin, content as a CSV or JSON string and batch as 8–100 letters, digits, underscores or hyphens | rows, duplicate, at |
| POST /admin/jobs/{jid}/retry | Admin, empty object | Requeue a failed job except test_email. Samples require a new confirmation. |

Provider codes are amazon and flipkart. Dates are YYYY-MM-DD, up to 366 inclusive days. Default is the last 30 days through today. Public profiles never contain hashes or recovery tokens. The generated schema is the authority for field constraints.
