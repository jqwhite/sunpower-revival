import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import stack


class StackTests(unittest.TestCase):
    def test_no_public_or_loopback_target(self):
        for address in ("127.0.0.1", "8.8.8.8", "0.0.0.0", "224.0.0.1", "host:9000", "bad"):
            with self.assertRaises(ValueError):
                stack.target_for("live", address)
        with self.assertRaises(ValueError):
            stack.target_for("demo", "192.168.1.5")

    def test_separate_targets_and_passwords(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(stack, "ROOT", Path(tmp)):
            a, demo = stack.prepare("demo", None, True)
            b, live = stack.prepare("live", "192.168.1.5", True)
            self.assertNotEqual(a.read_text(), b.read_text())
            self.assertEqual(a.stat().st_mode & 0o077, 0)
            self.assertEqual(json.loads(demo.read_text()), [{"targets": ["demo:9101"]}])
            self.assertEqual(json.loads(live.read_text()), [{"targets": ["192.168.1.5:9101"]}])
            old = b.read_text()
            self.assertEqual(stack.prepare("live", None, True)[0].read_text(), old)

    def test_dashboard_has_stable_identity(self):
        dashboard = json.loads((stack.ROOT / "deploy/grafana/dashboards/sunpower.json").read_text())
        self.assertEqual(dashboard["uid"], stack.UID)
        panels = dashboard["panels"]
        self.assertEqual(len(panels), len({p["id"] for p in panels}))
        power = next(p for p in panels if p["id"] == 6)["targets"][0]["expr"]
        self.assertIn("inverter_usable", power)
        self.assertNotIn("meter_power", power)
        self.assertNotIn("or vector(0)", power)
        self.assertEqual(sum(len(p["targets"]) for p in panels), 18)
