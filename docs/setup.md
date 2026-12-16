# MarketHub setup and operation

Follow the [first-time setup](../README.md#quick-start-on-windows) before using the launcher. For a local database, keep `MARKET_HOME` outside the repository and cloud-synced folders.

## Windows launcher

| Key | Action | When to use it |
|---|---|---|
| 1 | Start the live website | Every normal start |
| 2 | Start the Redis container | Optional, with Docker Desktop running |
| 3 | Configure the email sender | Once per Windows user or when credentials change |
| 4 | Run the separate demo | Sample products without Search1API |
| 5 | Start Prometheus and Grafana | Optional metrics and dashboards |
| 6 | Start Elasticsearch, Logstash and Kibana | Optional log analysis |
| 7 | Start both monitoring stacks and the live site | Docker Desktop required for monitoring |
| 8 | Stop monitoring | Keep Redis and stored data |
| Q | Close the launcher | Before starting the server |

For [monitoring and troubleshooting](monitoring.md), see options 5–8. For Redis and email setup, choose **2**, then **3**, then **1**. The setup options return to this menu. You can start with **1** alone. MongoDB handles searches if Redis is unavailable, and without a sender the worker writes local mail previews. The live and demo servers share port 8000, so run one at a time.

## Redis and email alerts

For the architecture diagrams and walkthrough, see [How the app connects](architecture.md). The imports server uses Redis when available. MongoDB keeps the catalogue, sessions, watches, search budget, jobs and a backup of recent search outcomes.

1. Complete the [first-time setup](../README.md#quick-start-on-windows). On an existing installation, install requirements.txt again with the interpreter used by the launcher. Start Docker Desktop and select **2** in the launcher. Expect PONG. Skip this step if REDIS_URL already points to a running Redis instance. Set an empty REDIS_URL to turn it off.
2. Select **3** in the launcher. Enter the sender and its SMTP credentials locally. Gmail is the default example. Use an [app password](https://support.google.com/accounts/answer/185833) if your account supports one. Never paste it into chat. The login check sends no mail. The settings are encrypted for this Windows user in the private imports folder. This wizard accepts port 465 for implicit TLS and 587 for STARTTLS. On other systems set the SMTP environment variables directly.
3. Start live mode with **1** under the same Windows account. Check [service status](http://127.0.0.1:8000/api/health). Look for redis set to ok and email set to smtp. Missing credentials leave email in preview mode. The search key remains separate.
4. In Settings, use Resend verification if needed. Open the emailed link and confirm it, then select **Email me price alerts** and save. Track an item and set a rule. A qualifying new observation creates a notification. A scheduled check can miss temporary changes. Links with the default loopback origin must be opened on the server computer.
5. To remove a saved sender, stop the app and remove only the private imports/sender.dpapi file. Clear SMTP overrides and restart. Never share your private MARKET_HOME folder. To stop the optional Redis service, run `docker compose stop redis`.

A new query can use paid API attempts. Repeating an eligible query before expiry should increase redis_hits for cached stores. If Redis becomes unavailable, the app uses MongoDB and waits at least 15 seconds before another cache operation. Health reports the most recent Redis operation and the configured mail mode. It does not confirm inbox delivery.

### Demonstrate a price-drop email

With a configured sender in live mode, sign in as a verified admin. Open [Administration](http://127.0.0.1:8000/#/admin), choose **Test Email Notification**, check your address and choose **Send test email**. Cancel leaves the queue untouched. The sample uses ₹18,990 and ₹14,999 and goes only to your own verified email. A buyer alert subscription is unnecessary for this explicit test.

Watch **Jobs** for the result. Sent means the SMTP server accepted the email. Check your inbox and spam folder. Wait one minute after completion before repeating. Request a new sample through the same button if one fails. This records a job and audit entry without changing the catalogue, buyer inbox or search budget. A real buyer alert still requires a matching new observation and, for email, a verified opt-in.

## Developer setup

For the commands below, use the project environment in each new PowerShell terminal. Install the additional development dependencies once.

```powershell
$env:Path = "$PWD\.venv\Scripts;$env:Path"
python -m pip install -r requirements-dev.txt
```

If port 8000 is already in use, stop the previous instance or set `MARKET_ORIGIN` to `http://127.0.0.1:8080` and run `python -m backend --port 8080`. Use that same origin in the browser.

## Demo mode

Defaults require no secrets. All displayed product data is synthetic, with 30 days of illustrative observations anchored at initial seeding. Data persists and does not advance automatically. An older demo may need a wider date filter. For a new local demo, choose a fresh private home and stop the previous database first. There are no default accounts.

1. Register. Open the Auralis Studio Pro product, save it and track ₹15,000. Local email previews appear in the demo/outbox folder below MARKET_HOME. Complete verification via the link in the preview if desired.
2. Register a second operator account in demo mode. In another terminal run the following command, replacing the sample email with that registered address. If you use system Python, replace the virtual environment executable with python. The promotion revokes existing sessions.

```powershell
.\.venv\Scripts\python.exe -m backend --promote operator@example.test
```

3. Sign in as the operator. Open Administration, then Intake. Select Amazon.in and submit fixtures/demo-drop.csv once. The buyer inbox should show a single combined notice. Check wishlist, history, and the new gap. Repeating the unchanged price should not trigger another notice. Restore with fixtures/demo-return.json. Test role changes from Users. The user must sign in again.
4. To exercise scheduling, publish the JSON snapshot under the configured mode's inbox folder as amazon.json or flipkart.json. Use atomic replacement. A scheduled reader checks replaced files. It never invents subsequent updates. Demo fixtures must stay in demo mode.

## Development

Run the API with python -m backend --api-only in the first terminal. In a second terminal run npm.cmd run dev and open http://127.0.0.1:5173. API calls use a same-host proxy. Use the same hostname throughout. The password links use MARKET_ORIGIN. For Vite-only development set this to http://127.0.0.1:5173 before starting the API. The built frontend is served only if dist exists at server startup.

## Authorized imports and live data

For third-party product lookups follow the [Search1API instructions](search1api.md). Buyer search and scheduled tracking share a request budget. Admins can still schedule selected listings independently of buyer activity. Defaults are daily per listing and 90 attempts total per imports database. Requests run only while the flagged server is running. File-only mode remains available.

If .env is absent, copy .env.example to .env. Change MARKET_MODE to imports and restart. This selects the separate market_imports database. Bootstrap a new admin and use the import screen or a permitted publisher that writes complete JSON snapshots. Treat each intake as a fresh observation at receipt time. No marketplace API client is enabled. Credentials alone do not enable direct access. Review [provider feasibility and exact schema](providers.md). Never load real data without the rights required for every enabled feature.

## Configuration

| Variable | Meaning and default |
|---|---|
| MARKET_MODE | demo or imports |
| MARKET_HOME | Private local root for inbox, outbox, mail settings and the local MongoDB server. |
| MARKET_MONGO_URI | Optional URI for a dedicated MongoDB replica set. Required for production. |
| MARKET_ENV | development or production |
| MARKET_ORIGIN | Bare origin without trailing slash. Default http://127.0.0.1:8000. Used for recovery links, host checks and cookie security. |
| POLL_SECONDS | Job interval, default 5, minimum 1 |
| FEED_SECONDS | Per-provider scan interval, default 60, minimum 5 |
| REDIS_URL | Defaults to redis://127.0.0.1:6379/0 in imports mode. Use rediss:// for a TLS endpoint. |
| SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM, SMTP_SECURITY | Use ssl with 465 or starttls with 587. Explicit SMTP settings take priority over the Windows sender. |

## Production preparation

Validate integrations on the target host and verify licensing before exposing the service. Use a maintained single host with persistent local disk and a continuously running process. No free hosting assumptions. Build with npm ci and npm run build using the included lock. Install requirements.txt in an isolated Python environment. Run a single process behind a trusted, same-machine TLS reverse proxy. Preserve the public Host, overwrite forwarding headers, limit request sizes to 1.1 MB, reject slow requests and forward only to 127.0.0.1:8000. Block direct internet access to the backend and data paths.

A sample Linux unit is in deploy/markethub.service. Create a dedicated unprivileged markethub account first. Place the reviewed project and its virtual environment under /opt/markethub. Put settings in a root-owned 0600 /etc/markethub.env with MARKET_MODE=imports, MARKET_ENV=production, MARKET_MONGO_URI for a dedicated server database, MARKET_HOME=/var/lib/markethub, HTTPS MARKET_ORIGIN and working SMTP. Provision the private data folder, then install the service.

```sh
sudo install -d -o markethub -g markethub -m 700 /var/lib/markethub
sudo install -m 644 deploy/markethub.service /etc/systemd/system/markethub.service
sudo systemctl daemon-reload
sudo systemctl enable --now markethub
sudo systemctl status markethub
```

Verify health via the public HTTPS origin, worker heartbeat, preview isolation, restore procedure and email delivery. Promote an operator using the same environment and service user. Rotate credentials outside source control. Use mongodump and verify a restore into a separate database. Review [security and retention limits](architecture.md). This deployment template has not been exercised.
