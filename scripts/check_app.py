"""Run local, read-only HTTP checks against a running application."""
import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import urlopen

BASE = "http://127.0.0.1:8010"


def get(path):
    try:
        response = urlopen(BASE + path, timeout=4)
    except HTTPError as error:
        response = error
    with response:
        return response.status, response.headers, response.read().decode()


def main():
    ids = set()
    for path, expected in [("/api/fast", 200), ("/api/error?fail=1", 500),
                           ("/api/items/123?user=alice", 200), ("/api/items/987", 200),
                           ("/missing-123", 404), ("/missing-456", 404)]:
        status, headers, body = get(path)
        assert status == expected and json.loads(body)
        ids.add(headers["X-Request-ID"])
    assert len(ids) == 6
    result = []
    start = time.monotonic()
    slow = threading.Thread(target=lambda: result.append(get("/api/slow")[0]))
    slow.start()
    observed = False
    while slow.is_alive():
        metrics = get("/metrics")[2]
        observed |= any(line.startswith("http_active_requests ") and float(line.split()[1]) >= 1
                        for line in metrics.splitlines())
        time.sleep(.03)
    slow.join()
    assert observed and result == [200] and time.monotonic() - start >= .78
    metrics = get("/metrics")[2]
    assert "# TYPE http_requests_total counter" in metrics and "# HELP http_requests_total" in metrics
    assert "# TYPE http_request_duration_seconds histogram" in metrics
    assert "http_request_duration_seconds_bucket" in metrics and "# TYPE http_active_requests gauge" in metrics
    assert 'route="/api/items/:id"' in metrics and 'route="unmatched"' in metrics
    for raw_value in ("/api/items/123", "/api/items/987", "alice", "missing-123", 'route="/metrics"', "correlationId"):
        assert raw_value not in metrics
    print("PASS: status codes, unique IDs, 800 ms endpoint, active gauge, metric types and bounded route labels")


if __name__ == "__main__":
    main()
