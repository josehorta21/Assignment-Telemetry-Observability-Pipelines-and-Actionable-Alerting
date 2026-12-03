"""Read unprefixed application JSON logs from stdin after the HTTP checks."""
import json
import sys

records = [json.loads(line) for line in sys.stdin if line.strip()]
requests = [row for row in records if row.get("event") == "http_request"]
required = {"timestamp", "level", "method", "path", "route", "status_code", "correlationId"}
assert requests and all(required <= row.keys() for row in requests)
ids = [row["correlationId"] for row in requests]
assert len(ids) == len(set(ids))
assert any(row["status_code"] == 200 and row["level"] == "INFO" for row in requests)
assert any(row["status_code"] == 404 and row["level"] == "WARN" for row in requests)
assert any(row["status_code"] == 500 and row["level"] == "ERROR"
           and "Traceback (most recent call last)" in row["stack_trace"]
           and "RuntimeError: Synthetic dependency failure" in row["stack_trace"] for row in requests)
print(f"PASS: {len(requests)} JSON request logs, distinct correlation IDs, INFO/WARN/ERROR and error traceback")
