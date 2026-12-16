"""Local launcher for the optional monitoring services. No access to application credentials."""

import argparse
import json
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from .monitoring import root

BASE = Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "-f", "compose.monitoring.yaml"]
SERVICES = {
    "metrics": ["exporter", "prometheus", "grafana"],
    "logs": ["elasticsearch", "logstash", "kibana"],
}


def docker(args, **kwargs):
    subprocess.run(COMPOSE + args, cwd=BASE, check=True, **kwargs)


def provision_logs():
    # Limit index retention without exposing Elasticsearch to the host.
    for path, body in (
        (
            "_ilm/policy/market-week",
            {"policy": {"phases": {"delete": {"min_age": "7d", "actions": {"delete": {}}}}}},
        ),
        (
            "_index_template/markethub",
            {
                "index_patterns": ["markethub-*"],
                "template": {
                    "settings": {
                        "index.number_of_shards": 1,
                        "index.number_of_replicas": 0,
                        "index.lifecycle.name": "market-week",
                    }
                },
            },
        ),
    ):
        docker(
            [
                "--profile",
                "logs",
                "exec",
                "-T",
                "elasticsearch",
                "curl",
                "-fsS",
                "-X",
                "PUT",
                "http://localhost:9200/" + path,
                "-H",
                "Content-Type: application/json",
                "--data-binary",
                "@-",
            ],
            input=json.dumps(body).encode(),
            stdout=subprocess.DEVNULL,
        )
    view = {
        "data_view": {
            "id": "market-logs",
            "title": "markethub-*",
            "timeFieldName": "@timestamp",
            "allowNoIndex": True,
        },
        "override": True,
    }
    req = urllib.request.Request(
        "http://127.0.0.1:5601/api/data_views/data_view",
        json.dumps(view).encode(),
        {"Content-Type": "application/json", "kbn-xsrf": "market"},
    )
    local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(40):
        try:
            with local.open(req, timeout=3) as res:
                if res.status == 200:
                    print("Kibana Discover: http://127.0.0.1:5601/app/discover")
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(2)
    print(
        "Kibana is still starting or setup failed. Create the markethub-* data view with @timestamp in Stack Management."
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("metrics", "logs", "all", "stop"))
    action = parser.parse_args().action
    os.environ["COMPOSE_DISABLE_ENV_FILE"] = "1"
    folder = root()
    os.environ["MARKET_OBS_DIR"] = folder.as_posix()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if action == "stop":
        for feature in SERVICES:
            (folder / (feature + ".on")).unlink(missing_ok=True)
        docker(["--profile", "metrics", "--profile", "logs", "down"])
        print("Stopped monitoring. Volumes and the website are unchanged.")
        return
    subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, check=True)
    for feature, services in SERVICES.items():
        if action not in (feature, "all"):
            continue
        (folder / feature).mkdir(exist_ok=True)
        if feature == "metrics":
            secret = folder / "grafana-password"
            if not secret.exists():
                with secret.open("x", encoding="ascii") as f:
                    f.write(secrets.token_urlsafe(24))
        docker(["--profile", feature, "up", "-d", "--wait", "--wait-timeout", "210", *services])
        (folder / (feature + ".on")).touch()
        if feature == "metrics":
            print("Grafana: http://127.0.0.1:3000/d/market-ops/  User: admin")
            print("Open the initial password file locally:", secret)
            print("Prometheus: http://127.0.0.1:9090/alerts")
        else:
            provision_logs()
    print("Start or restart MarketHub to export data. Allow 30 seconds for the first samples.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as exc:
        print(
            "Monitoring setup failed. Check Docker Desktop, ports and available memory.",
            type(exc).__name__,
        )
        raise SystemExit(1)
