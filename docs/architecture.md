# Design and operating limits

```mermaid
flowchart TD
    Browser[React and JavaScript] --> API[Same origin FastAPI]
    API --> Auth[Sessions and role checks]
    Auth --> Reads[Search and analytics]
    Auth --> Intake[Snapshot validation]
    Auth --> Submission[Explicit buyer search]
    Submission --> Fast{Redis outcome per store?}
    Fast -->|Hit| Recheck[Check current provider switches]
    Recheck --> Reads
    Fast -->|Miss or offline| Cache{Recent MongoDB outcome or offer?}
    Cache -->|Yes| Reads
    Cache -->|No| LookupBudget[Reserve shared attempts]
    LookupBudget --> Search[Search1API store searches]
    Search --> Match[Check listing and variant]
    Match --> Intake
    Timer[Worker thread] --> Intake
    Timer --> Budget[Check local cap and listing schedule]
    Budget --> Lookup[Search1API product lookup]
    Lookup --> Intake
    Reads --> DB[(MongoDB)]
    Intake --> Rules[Observation and alert transaction]
    Rules --> DB
    DB -->|Committed discovery outcomes only| Refresh[Fill Redis with remaining lifetime]
    DB --> Timer
    Timer --> Consent{Active, verified and opted in for alerts?}
    Consent -->|Yes| Mail[Local preview or encrypted SMTP]
    Consent -->|No| Cancel[Cancel alert email]
```

## From a search to an email

React talks to FastAPI over HTTP. FastAPI checks the session and permissions in MongoDB. The browser reads approved product images directly. Discovery and the polling worker use Search1API, via different operations. The browser never receives the provider key or mail password.

A database-specific namespace and the normalised search hash identify each store outcome. Redis MGET reads results together. A miss checks MongoDB before charging attempts. Only committed outcomes are published to Redis, with their remaining lifetime. Prices and login sessions stay in MongoDB.

For a price alert the worker checks consent again. Verification and password reset are separate account jobs. Real mail requires a sender. See [one-time configuration](setup.md#redis-and-email-alerts) for setup and operating checks.

### Administrator email demonstration

The explicit test uses a separate job kind. There is no change to provider data or watch rules.

```mermaid
flowchart TD
    A[Admin confirms own address] --> B{Verified admin and SMTP?}
    B -->|No| C[Reject request]
    B -->|Yes| D{In progress or cooling down?}
    D -->|Yes| C
    D -->|No| E[Commit test job and audit entry]
    E --> F[Worker rechecks account and SMTP]
    F -->|Eligible| G[Send labelled sample]
    F -->|Ineligible| H[Cancel test]
    G --> I[Jobs panel shows outcome]
    H --> I
```

## MongoDB data model

The diagram shows logical references between MongoDB collections. Python validates references. Unique indexes protect store identity, watch ownership and duplicate notification keys.

```mermaid
erDiagram
    USERS ||--o{ SESSIONS : owns
    USERS ||--o{ TOKENS : receives
    USERS ||--o{ WATCHES : sets
    USERS ||--o{ FOLLOWED_CATEGORIES : follows
    PRODUCTS ||--o{ WATCHES : collects
    PRODUCTS ||--o{ LISTINGS : groups
    PROVIDERS ||--o{ LISTINGS : hosts
    PROVIDERS ||--o{ IMPORTS : supplies
    LISTINGS ||--o{ OBSERVATIONS : records
    OBSERVATIONS ||--o{ NOTIFICATIONS : triggers
    USERS ||--o{ NOTIFICATIONS : reads
    NOTIFICATIONS o|--o| JOBS : queues
    USERS o|--o{ JOBS : receives
    PROVIDERS o|--o{ JOBS : schedules
    PROVIDERS ||--o{ SEARCH_TARGETS : tracks
    SEARCH_TARGETS ||--o| DISCOVERY_TARGETS : identifies
    LISTINGS ||--o| DISCOVERY_TARGETS : monitors
    USERS ||--o{ DISCOVERY_USAGE : submits
    PROVIDERS ||--o{ DISCOVERY_CACHE : caches
```

The index definitions are in backend/db.py. One product represents an exact variant. Listings reference products and observations reference listings. The catalogue loads the latest observation for each listing with an indexed $lookup. The Python matcher and balanced sort run before pagination. Reports filter observations by time and compute listing lows with a grouping pipeline. Large catalogues and long report windows require additional performance testing.

## Flows and calculations

The optional [Search1API connector](search1api.md) shares the worker. The singleton search_budget document stores attempts and cooldown across restarts. Each search_targets document identifies a listing, its verified match fields, due time, last attempt and last successful observation. Indexes are prepared on first setup. Regular files and product responses use the same validation and alert transaction.

The discovery_config flag controls buyer submissions and discovered targets. A single process coalesces requests by normalized query and store scope. The discovery_cache collection retains query hashes, outcomes and expiries. The discovery_usage collection holds account IDs and request times for rate limiting. Expired cache and rate records are pruned at the next search. Each discovery_targets row links a listing to its automatic schedule and optional variant signature. The target_status helper admits a listing to the worker only while an active account tracks its visible product.

A search can insert several offers. The application checks listing identity and uses unique indexes to prevent duplicates. An initial search result creates a timestamped baseline without a price alert. Subsequent keyword results cannot overwrite a tracked price. A single-store link requests an exact product. A tracked listing receives a detail check on the next eligible worker pass, then follows the configured interval.

1. API validates registration, hashes the password with a random 16-byte salt and [scrypt](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) at N=32768, r=8, p=3. Session cookies contain 32 random bytes encoded for URLs. Only digests persist for seven days. Logout, password reset and admin account changes revoke sessions. Verification and recovery links are single-use, 30-minute tokens generated for delivery. See [OWASP recovery](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html) and [session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).
2. Admin file or scheduled snapshot enters the corresponding adapter. Match the exact variant, validate the whole batch and atomically append observations, notices, optional email jobs and a receipt. A batch identifier is unique per provider. Replaying that ID with different content fails. Separate snapshots at identical prices are valid repeated observations. Existing dates come only from the fictional seed. Pausing intake leaves previous values visible with their timestamps. Hiding a product removes it from public queries and suppresses new alerts.
3. Target fires when a listing moves from above the threshold or no priced availability to at or below it. Percentage rules compare with the immediately preceding non-out priced state, using 100 × (old − new) / old. After a missing or out state there is no percentage comparison. Low requires a strict new minimum across both listings. Restock requires out to in. A combined notice is unique per user and observation. Setting an alert does not replay earlier prices.
4. At most one worker processes up to ten due jobs per poll, with a separate next-scan time for each provider. Files are identified by provider, modification time and size. Invalid data fails immediately. Other failures retry after 5, 10 and 20 seconds before terminal failure. Restart recovers interrupted jobs. Operators can retry failed jobs except samples, which require fresh confirmation. A replaced file supersedes earlier work, so publish no faster than scans and verify receipt. SMTP uses implicit TLS or STARTTLS before authentication, with a 10 s socket timeout. A sent status means SMTP accepted the message. A process loss after acceptance can cause a duplicate email. Message IDs are stable, external exactly-once delivery is unavailable.
5. Money is integer paise in storage and numeric INR on the wire. Timestamps use UTC Unix milliseconds. Date filters include both calendar days in Asia/Kolkata. History points use the last observation per day, Monday week or month, including gaps for out-of-stock. Lines act as visual guides between adjacent observed periods. Hover values are sampled points only. Summary metrics use all priced, non-out observations including unknown stock. High, low and mean are max, min and arithmetic mean. Change equals last minus first, percentage equals 100 × change / first. Volatility is population standard deviation in INR. Changes and volatility need two samples. No interpolation.
6. Best price is the cheapest currently priced non-out listing. Gap equals the difference for two comparable priced listings. Discount is max(0, 100 × (1 − price / MRP)). Product and tracked counts are distinct visible variants observed in the range, tracked counts are personal. Other overview figures cover the market. Average is observation-weighted. Drops count listings ending with a lower usable price than at the start of the range. Rank by percentage fall. The overview shows up to five unique variants with their largest listing drop. The listing count includes all qualifying stores. Recorded-low counts require two samples and an ending price equal to that listing's minimum up to the range end. Category ranges, gaps, availability and discount buckets use last states per listing. Daily means weight each usable observation equally. Product history stays accessible for the entire retained period even when the overview defaults to 30 days.

## Security and privacy

All mutations require JSON with a custom header and reject foreign browser origins. No cross-origin permission is granted. Role checks and ownership predicates run server-side. Validated values feed fixed filters and sort choices. React escapes displayed strings. No HTML ingestion. Public URL fields are validated against exact hosts. Never submit addresses, customer data, secrets or signed private links in snapshots. Images can reveal the browser IP to their approved hosts. Use an HTTPS edge with a body limit, slow-client timeouts, sanitized forwarding headers and IP rate limits. The built-in process limits are 12 auth and 240 other API requests per IP per fixed minute. Restart resets them. Sensitive links use fragments. No request bodies, query strings or passwords in application logs.

Verify feed licensing, publish a privacy notice, collect only necessary account information and provide a deletion process before a public launch. Restrict OS access to the data folder, previews, backup copies and SMTP environment. Never expose previews through a static server. The worker clears expired sessions and tokens, previews older than 24 h and audit entries after 90 days. Accounts, receipts, jobs, notifications and observations currently persist until operator maintenance. Do not load data requiring automatic expiry. Define a licensed retention period, purge and restore process before launch. Apply upgrades on a backup first. Use the explicit [database migration](mongodb.md) before first start on a previous installation.

PyMongo pools connections. Each short group of dependent writes runs in a client session and transaction. Atomic job claims prevent two callers taking the same pending job. Keep one server and worker for scheduling and startup recovery.

## Optional monitoring

See the [monitoring diagram and launcher guide](monitoring.md) for the private exporter, Grafana dashboard and ELK log pipeline.
