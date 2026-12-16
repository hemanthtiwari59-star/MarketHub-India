# Technology decisions

An Indian shopper should be able to compare the same variant and set an alert. A seller should see pricing gaps. An analyst should see measurement variation. An administrator needs to control access and recover failed updates. These needs favor a single-host application with transactional records, no payment processing and a separate demonstration dataset.

| Technology | Purpose | Include / Exclude / Defer | Justification | Alternative |
|---|---|---|---|---|
| [React](https://react.dev/learn) | Reusable views | Include | Reuse charts, account flows and filters across roles. Accept one build step. | DOM modules |
| [TypeScript](https://www.typescriptlang.org/docs/handbook/react.html) | UI contracts | Include | Explicit nullable price and role states. Type checks add build time. | Plain JavaScript |
| JavaScript | Browser runtime | Include | Small pure formatting and chart helpers are testable independently. Compiled TSX for views. | All TypeScript |
| [Vite](https://vite.dev/guide/) and Node | Dev server and build | Include | Static production assets and split role modules. No Node service after build. | Manual bundling |
| [FastAPI](https://fastapi.tiangolo.com/features/), Pydantic, Uvicorn and Python | HTTP, validation and jobs | Include | Generated OpenAPI, built-in CSV, password hashing and SMTP. One service. | Express with separate validation, mail and spec tooling |
| [Express](https://expressjs.com/en/guide/error-handling.html) and Node backend | REST | Exclude | Good for one-language teams. Duplicates selected API. | FastAPI |
| PostgreSQL | Previous storage | Migration source only | The explicit importer reads a consistent source snapshot. Retain the original during cutover. | MongoDB |
| [MongoDB](https://www.mongodb.com/docs/manual/data-modeling/) with PyMongo | Primary database | Include | Separate collections for history and jobs, unique indexes for identity, transactions for related changes. References are enforced by application code. | PostgreSQL |
| Sessions | Identity | Include | One lookup, immediate revocation and no client token management. | JWT |
| JWT | Distributed verification | Exclude | Refresh rotation, signing and revocation costs add little on one host. | Sessions |
| Redis | Discovery cache | Optional | Reuse per-store outcomes before charging another attempt. | MongoDB fallback |
| Database queue and timer | Background tasks | Include | A timer alone loses work on restart. A persisted queue and one thread support retry and recovery. | Broker for high throughput |
| RabbitMQ | Distributed routing | Defer | Extra broker and consumer operations for one queue. | Database jobs |
| BullMQ / Node workers | Retried work | Exclude | Requires Redis and a second server runtime. | Python worker |
| Celery | Distributed jobs | Defer | Broker and process management useful when long tasks need fan-out. | One bounded worker |
| Polling | Updates | Include | Periodic unread count tolerates delay. | SSE |
| SSE / WebSockets | Server push / duplex | Defer | Long-lived connections and reconnect handling for slow-changing snapshots. | Polling |
| Elasticsearch | Search ranking | Defer | Additional indexing and maintenance. The current catalogue uses Python matching. | MongoDB search indexes |
| Logstash / Elasticsearch / Kibana | Local log pipeline | Optional | Ingest filtered JSON, index events and explore failures by request ID. | JSON stdout and audit collection |
| Prometheus / Grafana | Metrics and alerting | Optional | A private textfile exporter feeds 16 dashboard panels and five alert rules. | Health, counters and heartbeat |
| Docker / Compose | Local Redis | Optional | Launcher option 2 starts Redis via Compose. The API still runs directly in Python. | Existing Redis service or MongoDB fallback |
| Nginx | TLS and static delivery | Defer | Direct loopback for development. Use an existing trusted TLS proxy in production. | Managed edge |
| Scraping | Data collection | Exclude | Permissions unverified. | Licensed snapshots |
| [Search1API](https://s1.dev/docs/ecommerce/overview) with HTTPX | Scheduled third-party price checks | Optional | Both Indian storefronts share a documented product format. Exact IDs keep unrelated search results out of price history. A persistent local cap bounds attempts. Reuse rights and live responses require verification. | Operator-authorized snapshots |
| CSS, SVG, Lucide | Responsive UI | Include | Two series and simple distributions need no general charting or styling runtime. | Dedicated chart library for larger datasets |

No inference of sales, demand, revenue, profit or market share. Forecasting, inventory, seller-account integration and payments are outside scope.
