import json
import logging
import os
import re
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from random import random
from urllib.parse import parse_qs

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

REQUESTS = Counter("http_requests_total", "Completed application requests", ["method", "route", "status_code"])
DURATION = Histogram("http_request_duration_seconds", "Application request duration in seconds",
                     ["method", "route"], buckets=(.005, .01, .05, .1, .25, .5, .75, 1, 2, 5))
ACTIVE = Gauge("http_active_requests", "Application requests currently being processed")
PAGE = Path(__file__).with_name("index.html").read_bytes()
logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
LOGGER = logging.getLogger("web")


def log(level, event, **fields):
    payload = {"timestamp": datetime.now(timezone.utc).isoformat(), "level": level, "event": event, **fields}
    LOGGER.log({"INFO": logging.INFO, "WARN": logging.WARNING, "ERROR": logging.ERROR}[level], json.dumps(payload))


def route_for(path):
    if path in ("/", "/api/fast", "/api/slow", "/api/error"):
        return path
    if re.fullmatch(r"/api/items/[0-9]+", path):
        return "/api/items/:id"
    return "unmatched"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Each request is logged once as structured JSON.

    def send_payload(self, status, body, media_type, request_id):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Request-ID", request_id)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def receive_alerts(self):
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 262144:
            raise ValueError("Invalid payload length")
        payload = json.loads(self.rfile.read(size))
        if not isinstance(payload, dict) or not isinstance(payload.get("alerts"), list):
            raise ValueError("Expected an Alertmanager notification")
        for alert in payload["alerts"]:
            if not isinstance(alert, dict) or not isinstance(alert.get("labels"), dict):
                raise ValueError("Invalid alert")
            log("INFO", "alert_notification", alert=alert["labels"].get("alertname"),
                state=alert.get("status"), job=alert["labels"].get("job"))

    def handle_request(self):
        path, _, query = self.path.partition("?")
        method = self.command
        request_id = str(uuid.uuid4())
        start = time.monotonic()
        internal = path in ("/metrics", "/internal/alerts")
        route = path if internal else route_for(path)
        if not internal:
            ACTIVE.inc()
        error = {}
        status = 200
        media_type = "application/json"
        try:
            if method == "GET" and path == "/metrics":
                body = generate_latest()
                media_type = CONTENT_TYPE_LATEST
            elif method == "POST" and path == "/internal/alerts":
                try:
                    self.receive_alerts()
                    body = b'{"received":true}'
                except (ValueError, TypeError, UnicodeError):
                    status, body = 400, b'{"error":"Invalid notification"}'
            elif method != "GET":
                status, body = 405, b'{"error":"Method not allowed"}'
            elif route == "/":
                media_type, body = "text/html; charset=utf-8", PAGE
            elif route == "/api/slow":
                time.sleep(.8)
                body = b'{"result":"slow"}'
            elif route == "/api/error":
                if parse_qs(query).get("fail") == ["1"] or random() < .5:
                    raise RuntimeError("Synthetic dependency failure")
                body = b'{"result":"success"}'
            elif route in ("/api/fast", "/api/items/:id"):
                body = b'{"result":"ok"}'
            else:
                status, body = 404, b'{"error":"Not found"}'
        except Exception:
            status, body = 500, b'{"error":"Internal server error"}'
            error["stack_trace"] = traceback.format_exc()
        try:
            self.send_payload(status, body, media_type, request_id)
        finally:
            elapsed = time.monotonic() - start
            if not internal:
                ACTIVE.dec()
                REQUESTS.labels(method, route, str(status)).inc()
                DURATION.labels(method, route).observe(elapsed)
            level = "ERROR" if status >= 500 else "WARN" if status >= 400 else "INFO"
            log(level, "http_request", method=method, path=path, route=route, status_code=status,
                correlationId=request_id, duration_ms=round(elapsed * 1000, 2), **error)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = handle_request


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler)
    log("INFO", "server_started", port=server.server_address[1])
    server.serve_forever()
