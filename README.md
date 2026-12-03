# Week 08 · Monitoring, logging and alerting

José Antonio Horta Herrera · AD371 Application Architecture

A local Python service exposes fast, slow and intermittently failing requests. Follow a single failed call through its JSON log, then use Prometheus to see whether enough failures have accumulated to notify an operator.

## Architecture

```mermaid
flowchart TD
    Client["Browser or incident script"] --> App["Python web service"]
    App --> Logs["JSON on stdout"]
    Logs --> Collector["Docker log driver"]
    Collector --> Operator["Operator terminal"]
    App --> Metrics["Metrics endpoint"]
    Prom["Prometheus"] -->|scrape every 5s| Metrics
    Prom -->|HighErrorRate| AM["Alertmanager"]
    AM -->|webhook| App
```

Docker collects stdout locally. Prometheus evaluates the rules every five seconds and provides the RED graphs. Alertmanager groups notifications and posts firing and resolved messages to the application's local webhook. Metrics scrapes and webhook calls are excluded from user traffic counts. In this lab the receiver shares the app process. A production receiver would need to survive an application outage.

## Start on a Mac

Open Docker Desktop. From this directory run the commands below. The demo scripts use Python 3.8+ on the host and only the standard library. The first build downloads the container images and Python dependency.

```bash
docker compose up -d --build
docker compose ps
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
docker compose exec -T alertmanager amtool check-config /etc/alertmanager/alertmanager.yml
open http://localhost:8000
open http://localhost:9090/targets
open http://localhost:9090/alerts
```

Wait for the **web** target to show **UP**. The app, Prometheus and Alertmanager use host ports 8000, 9090 and 9093. No API keys or sign-in are required. On Linux, open the same URLs in a browser.

| Service | Local address | Evidence |
| --- | --- | --- |
| Request console | http://localhost:8000 | Three buttons for fast, slow and failed requests |
| Metrics exporter | http://localhost:8000/metrics | HELP, TYPE, counter series, histogram buckets and gauge |
| Prometheus | http://localhost:9090/graph | RED queries below |
| Scrape health | http://localhost:9090/targets | web target UP, last scrape and scrape duration |
| Alert rules | http://localhost:9090/alerts | HighErrorRate state |
| Alertmanager | http://localhost:9093 | Grouped active alert |

## Inspect a single request

In one terminal, stream the application logs. Leave this running while using the request console. For the recording, open the browser's Network panel, click **Trigger HTTP 500**, open the request and match its X-Request-ID header to correlationId in the ERROR log.

```bash
docker compose logs -f --no-log-prefix app
```

In a second terminal run the following. /api/error normally fails about half the time. The fail=1 switch guarantees a failed call for a repeatable demonstration. It also lets the browser show a 500 response without exposing the exception stack to the caller.

```bash
curl -si http://localhost:8000/api/fast
curl -si http://localhost:8000/api/slow
curl -si 'http://localhost:8000/api/error?fail=1'
curl -s http://localhost:8000/metrics | grep -E '^(# (TYPE|HELP) http_|http_request_duration_seconds_bucket)' | head -n 18
python3 scripts/check_app.py
docker compose logs --no-log-prefix app | python3 scripts/check_logs.py
```

## Trigger a real incident

Open the Prometheus Alerts page before starting. Expand **HighErrorRate**. Keep the page visible and refresh every few seconds if needed. In another terminal run:

```bash
python3 scripts/incident.py
```

The script confirms target health, sends successful requests, and waits for INACTIVE. It then sends about five forced failures per second to the local app. It polls the Prometheus rules API for PENDING and FIRING, checks Alertmanager for delivery, then stops the error traffic and waits for recovery. Every printed state comes from the running services. Let the script finish before a second take.

| Rule setting | Demo value | Reason |
| --- | --- | --- |
| Failed-request share | Greater than 5% over a rolling minute | Tracks an outcome visible to the user |
| Minimum traffic | At least 20 estimated requests in the same window | Keeps one failed smoke test from paging someone |
| Hold time | 30 continuous seconds | Makes sustained impact visible, with time to show PENDING |
| First notification | 2-second group wait | Allows delivery during the recording |

If the rule stays inactive, check the target, then graph the denominator and numerator below. Sparse traffic or a failed scrape can leave too few observations. If Prometheus shows FIRING but Alertmanager is empty, inspect `docker compose logs prometheus alertmanager`. To show webhook delivery from the same incident run:

```bash
docker compose logs --no-log-prefix app | grep '"event": "alert_notification"' | tail -n 4
```

## RED graphs

Paste each query into Prometheus, select **Graph**, and use a five-minute range after the incident. Rates are per second. The percentile query estimates latency in seconds from classic histogram buckets. Change 0.95 to 0.50 or 0.99 to inspect p50 or p99.

```promql
sum(rate(http_requests_total{job="web"}[1m]))
```

```promql
100 * sum(rate(http_requests_total{job="web",status_code=~"5.."}[1m])) / sum(rate(http_requests_total{job="web"}[1m]))
```

```promql
histogram_quantile(0.95, sum by (le, route) (rate(http_request_duration_seconds_bucket{job="web"}[1m])))
```

## AI disclosure and prompt appendix

Tool used: OpenAI ChatGPT (Codex). The assignment attachment supplied the exact initial prompt, reproduced below and in [audit/initial-prompt.txt](audit/initial-prompt.txt). The subsequent implementation, audit and test work took place in the same session. The preserved [first-pass instrumentation excerpt](audit/draft.py.txt) and the final [application](app.py) show the correction.

| Audit question | Observation and change | How to verify |
| --- | --- | --- |
| Do labels grow with individual requests? | The first pass correctly used a counter and histogram, but assigned handler.path to the route label. Each item ID or query string could create another series for the same operation. The final code resolves item paths to /api/items/:id, removes query strings and groups unknown paths under unmatched. | check_app.py calls two item IDs and two unknown paths, then checks the exported label values. |
| Can an operator trace one failure? | The final handler writes one JSON record with a generated UUID and returns the same ID in X-Request-ID. Errors include the full Python traceback. IDs stay in logs. | Match the response header to the terminal log, then run check_logs.py. |
| Can we see slow requests? | The first pass selected a histogram. The final bucket boundaries include 0.75 and 1 second around the 800 ms endpoint. | Inspect the bucket counts and the percentile query. |
| Does the alert describe user impact? | The final rule uses the share of 5xx requests, a minimum count and a hold time. Scrapes and alert deliveries do not dilute the error rate. | Compare one isolated failure to the sustained incident and watch the rule states. |

<details>
<summary>Exact initial prompt supplied in the assignment</summary>

```text
Act as a senior Site Reliability Engineer (SRE) and observability architect. I need to instrument a web application with structured logging, Prometheus metrics, and automated alerting.



The project must include:

1. Web Service (Node.js/Express, Python FastAPI, or Go):

   - Structured JSON Logging (using Winston, Pino, Loguru, or Zap):

     \* Logs must include timestamp, level, method, path, status, and a unique correlation/request ID.

   - Prometheus Metrics (/metrics endpoint):

     \* HTTP request counter (total requests partitioned by method, route, status code).

     \* HTTP request duration histogram (latency percentiles: p50, p95, p99).

     \* Active requests gauge.

   - Endpoints:

     \* GET /api/fast: Returns 200 OK immediately.

     \* GET /api/slow: Simulates high latency (e.g., 800ms sleep).

     \* GET /api/error: Simulates intermittent 500 Internal Server Errors to test alert triggers.

2. Monitoring & Alerting Infrastructure (Docker Compose):

   - Prometheus instance configured to scrape the web app's /metrics endpoint every 5s.

   - An alerting rule file (alerts.yml) defining an alert (e.g., 'HighErrorRate' if 5xx errors exceed 5% of traffic over 1 minute, or 'HighLatency' if p95 latency > 500ms).

   - Grafana (optional, with a simple dashboard visualizing the RED metrics) or Alertmanager.



Provide the application code, logger middleware, Prometheus scrape config, alerting rule YAML, and docker-compose.yml setup.
```
</details>

## QA results

| Check | Result before handoff | Evidence |
| --- | --- | --- |
| HTTP behavior and log correlation | Passed against the running Python service | /api/fast returned 200, /api/slow returned 200 after about 800 ms, forced error returned 500. Six distinct request IDs were verified. |
| JSON logging and stack traces | Passed | check_logs.py parsed the output and checked INFO, WARN and ERROR. [Actual request samples](docs/request-samples.jsonl) include a 500 with its stack. |
| Metrics and label cardinality | Passed with prometheus-client 0.21.1 | check_app.py verified TYPE/HELP, histogram buckets, the gauge during a slow call, and normalized routes. |
| Webhook parser | Passed with example notification payloads | The receiver accepted firing and resolved payloads and logged their states. |
| Compose and monitoring configuration | YAML parsed | Use the promtool and amtool commands above to validate the mounted configuration in the pinned images. |
| Live target, alert lifecycle and notification delivery | Requires the local Compose run | Run incident.py. Record the target and all states, then show the webhook log. |
| Browser Network panel | Requires the on-camera check | Show the actual 200 and 500 entries and one matching response header. |

The preflight environment ran the Python service directly. Docker was unavailable there. Complete the final two rows with your observations after the recording run. The speaker guide includes the submission template.

## Stop the demo

```bash
docker compose down
```
