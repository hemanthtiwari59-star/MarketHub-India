"""No containers, cloud credentials, browsers or database required."""

import json
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from prometheus_client.parser import text_string_to_metric_families

from backend import monitoring as mon
from backend.config import Settings
from backend.db import now


class MonitoringTest(unittest.TestCase):
    def test_snapshot_and_redaction(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in ("metrics.on", "logs.on"):
                (folder / name).touch()
            worker = SimpleNamespace(thread=Mock(), heartbeat=now())
            worker.thread.is_alive.return_value = True
            state = SimpleNamespace(
                cfg=Settings(folder, namespace="fixture"),
                worker=worker,
                cache=SimpleNamespace(status="ok"),
            )
            app = SimpleNamespace(state=state)
            db = Mock()
            db.one.return_value = {"attempts": 13}
            db.count.return_value = 2
            with (
                patch("backend.db.connect", return_value=nullcontext(db)),
                patch.object(mon, "root", return_value=folder),
            ):
                with mon.monitor(app):
                    self.assertTrue(mon._logging.wait(2))
                    mon.record(
                        {
                            "at": now(),
                            "event": "request",
                            "path": "/products/{pid}",
                            "email": "hidden@example.test",
                            "key": "private",
                            "body": "secret text",
                        }
                    )
                    for _ in range(60):
                        if (folder / "metrics/market.prom").is_file():
                            break
                        time.sleep(0.05)
                logs = (folder / "logs/events.json").read_text("utf8")
                self.assertEqual(set(json.loads(logs)), {"at", "event", "route"})
                text = (folder / "metrics/market.prom").read_text("utf8")
                data = {
                    s.name: s.value for f in text_string_to_metric_families(text) for s in f.samples
                }
                self.assertEqual(data["markethub_attempts_remaining"], 77)
                self.assertEqual(data["markethub_job_count"], 2)
                self.assertNotIn("secret text", logs + text)
                self.assertFalse(mon._logging.is_set())
                db.one.side_effect = RuntimeError("fixture")
                self.assertIn(
                    'markethub_healthy{component="mongo"} 0.0', mon.snapshot(app).decode()
                )

    def test_dashboards_and_datasource(self):
        doc = json.loads(
            (
                Path(__file__).resolve().parents[1] / "monitoring/grafana/dashboards/market.json"
            ).read_text()
        )
        self.assertEqual(len(doc["panels"]), 16)
        for panel in doc["panels"]:
            self.assertEqual(panel["datasource"]["uid"], "market-prom")
            self.assertTrue(all(t["expr"] for t in panel["targets"]))


if __name__ == "__main__":
    unittest.main()
