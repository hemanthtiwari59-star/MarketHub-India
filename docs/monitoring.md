# MarketHub local monitoring

## Daily use

1. Start Docker Desktop with Linux containers. Stop the existing MarketHub server before starting another one.
2. Open Start-MarketHub.cmd and select **7** to start metrics, logs and the live site. Option **1** still starts the regular site. Redis remains an independent option **2**.
3. To monitor a demo without using marketplace credits, choose **5**, then **6**, then **4**. Use option **8** to stop monitoring and preserve the volumes. On first use Docker needs to download images. The ELK containers use extra memory. Use **5** alone if Docker has limited resources.
4. A fresh copy needs the Python dependencies in requirements.txt. Run `python -m pip install -r requirements.txt` in the active project environment. The monitoring commands use the launcher's interpreter.

| Open locally | How to check it |
|---|---|
| [Grafana](http://127.0.0.1:3000/d/market-ops/) | Sign in as admin. Open the initial password file printed by the launcher. Check snapshot age, CPU and the MongoDB and worker panels. |
| [Prometheus targets](http://127.0.0.1:9090/targets) | The exporter target should be UP. Query `time() - markethub_snapshot_timestamp_seconds`. A healthy, running app normally shows less than 30 seconds. |
| [Prometheus alerts](http://127.0.0.1:9090/alerts) | Five rules cover stale data, MongoDB or worker outages, HTTP failures, slow requests and the local search cap. They do not send mail. |
| [Kibana Discover](http://127.0.0.1:5601/app/discover) | Choose markethub-*. Select the last 15 minutes. Try `action : "request" and status >= 400`. The launcher attempts to create the data view using @timestamp. If needed, create it under Stack Management → Data Views. |
| [MarketHub health](http://127.0.0.1:8000/api/health) | Reload this page to produce request samples. Check database, worker, cache and mail mode. |

A fresh dashboard needs a few scrapes before rates appear. Missing traffic can leave some panels blank. The Redis indicator reflects the last cache operation and reads zero if disabled. Local attempts remaining is the configured request cap minus reservations. It does not represent the provider's account balance. A successful SMTP job indicates acceptance by the relay.

## How the data moves

```mermaid
flowchart TD
    A[FastAPI] --> C[Metrics and event queue]
    B[Worker] --> C
    C --> D[Private metrics file]
    C --> E[Rotating JSON logs]
    F[Node exporter] -->|Reads| D
    G[Prometheus] -->|Scrapes| F
    H[Grafana] -->|Queries| G
    E --> I[Logstash]
    I --> J[Elasticsearch]
    K[Kibana] -->|Queries| J
```

Python writes an atomic snapshot every five seconds. Node Exporter reads the file inside Docker and exposes its private /metrics endpoint. Prometheus scrapes every 15 seconds. This avoids opening the FastAPI listener to the network. The metrics include response-header latency, aggregate HTTP status, upstream attempts and duration, cache reads, jobs and host usage. The database timer measures a small budget read. It does not time every query.

The exporter runs in a separate thread. A bounded queue and an allowlist limit log data. A full queue increments markethub_log_drops_total. Logs include event names, route templates, timing, error classes and technical IDs. Search text, email addresses, tokens, raw URLs and request bodies are excluded. Match the X-Request-ID response header with the request field in Kibana. Metrics and logs cover the currently running mode. Switching modes retains older samples.

## Local access and retention

The launcher uses a private folder named .markethub-monitor under the Windows user profile. Keep its Grafana password file private. Override the location with MARKET_OBS_DIR in the launching shell before both setup and server startup. Never put it inside the public website folder.

This configuration targets a trusted single-user development machine. Host ports bind to loopback. Elasticsearch has no published port and its security is disabled on an isolated Compose network. Local Kibana and Prometheus are accessible without a password. Do not publish or tunnel them. A shared deployment needs authenticated access, TLS and a reviewed retention policy.

Prometheus retains up to seven days or 512 MB. The launcher sets a seven-day index policy for new markethub-* indices. The local JSON file rotates at 4 MB with three backups. Docker volumes persist through option 8. If startup fails, check Docker permissions, memory, image downloads and ports 3000, 5601 and 9090. From the project folder, use `docker compose -f compose.monitoring.yaml --profile metrics --profile logs ps` to inspect service state.

## Price history and product search

A search can establish a baseline. To keep collecting prices, sign in, open a discovered product and select **Track product**. Leave the live server running with buyer search and the store enabled. Scheduled checks require an available request budget and normally run once per day per tracked listing. A later successful check can add another point. The chart refreshes every minute when visible.

The x-axis covers the requested India dates. The chart uses each store’s final reading in a day, week or month. A solitary dot shows a real observation. Two priced adjacent periods are needed for a line. Missing and out-of-stock periods do not get interpolated prices. A 365-day view can contain a single dot. Use demo mode for an illustrative 30-day series, or an authorized feed to collect real observations over time.

Keyword searches check the two stores separately. Within results choose **Check Amazon page 2** for one more Amazon India page. This can use one additional shared attempt, with its own cached outcome. Only confirmed exact variants are paired. If Amazon returns irrelevant results, try a specific model and storage size or paste a full Amazon.in product URL. A missing price or unsupported currency cannot be converted into an offer.
