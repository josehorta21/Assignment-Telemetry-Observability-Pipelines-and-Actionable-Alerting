"""Generate a local incident and verify live Prometheus and Alertmanager evidence."""
import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import urlopen

APP = "http://127.0.0.1:8010"
PROM = "http://127.0.0.1:9090"
AM = "http://127.0.0.1:9093"


def fetch_json(url):
    with urlopen(url, timeout=4) as response:
        return json.load(response)


def state():
    groups = fetch_json(PROM + "/api/v1/rules?type=alert")["data"]["groups"]
    return next(rule["state"] for group in groups for rule in group["rules"]
                if rule["name"] == "HighErrorRate")


def request(path):
    try:
        with urlopen(APP + path, timeout=4) as response:
            return response.status
    except HTTPError as error:
        return error.code


def wait_for(description, condition, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            print(description, flush=True)
            return
        time.sleep(1)
    raise RuntimeError("Timed out waiting for " + description)


def main():
    targets = fetch_json(PROM + "/api/v1/targets")["data"]["activeTargets"]
    assert any(t["labels"].get("job") == "web" and t["health"] == "up" for t in targets), "Wait for the web target to turn UP"
    print("Target UP. Sending healthy traffic for a clean baseline.", flush=True)
    for _ in range(24):
        assert request("/api/fast") == 200
        time.sleep(.5)
    wait_for("HighErrorRate INACTIVE", lambda: state() == "inactive", 90)
    stop = threading.Event()
    failures = []

    def load():
        try:
            while not stop.is_set():
                if request("/api/error?fail=1") != 500:
                    raise RuntimeError("Expected HTTP 500 from the incident endpoint")
                stop.wait(.2)
        except Exception as error:
            failures.append(error)

    worker = threading.Thread(target=load)
    worker.start()
    try:
        wait_for("HighErrorRate PENDING", lambda: state() == "pending", 90)
        wait_for("HighErrorRate FIRING", lambda: state() == "firing", 90)
        wait_for("Alertmanager received HighErrorRate",
                 lambda: any(a["labels"].get("alertname") == "HighErrorRate"
                             for a in fetch_json(AM + "/api/v2/alerts")), 30)
        print("Holding the incident for 12 seconds. Show the firing alert and webhook log.", flush=True)
        time.sleep(12)
    finally:
        stop.set()
        worker.join()
    if failures:
        raise failures[0]
    print("Error traffic stopped. Sending successful requests while the one-minute window clears.", flush=True)
    def recovered():
        assert request("/api/fast") == 200
        return state() == "inactive"
    wait_for("Recovered: HighErrorRate INACTIVE", recovered, 95)


if __name__ == "__main__":
    main()
