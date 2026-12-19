import datetime as dt
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen

import pvs

NOW = dt.datetime(2026, 1, 2, 12, tzinfo=dt.timezone.utc).timestamp()


def row(**kwargs):
    return dict({"SERIAL": "DEMO", "TYPE": "SOLARBRIDGE", "STATE": "Working",
                 "DATATIME": "2026,01,02,11,55,00", "p_3phsum_kw": "0.200"}, **kwargs)


class CollectorTests(unittest.TestCase):
    def test_timestamp_is_utc_even_in_winter(self):
        self.assertEqual(pvs.timestamp("2026,01,02,12,00,00"), NOW)
        for value in ("", None, "unknown", "2026,02,29,08,00,00"):
            self.assertIsNone(pvs.timestamp(value))

    def test_boundary_and_future(self):
        self.assertTrue(pvs.reading(row(), NOW, 300)[-1])
        self.assertFalse(pvs.reading(row(), NOW + 0.1, 300)[-1])
        self.assertFalse(pvs.reading(row(), NOW - 301, 300)[-1])
        self.assertFalse(pvs.reading(row(DATATIME=None), NOW, 300)[-1])

    def test_bad_numbers_and_missing_not_zero(self):
        for value in (None, "", "n/a", True, [], "NaN", "Inf", "-inf"):
            self.assertIsNone(pvs.number(value))
        for value in ("0", 0, 0.0):
            self.assertTrue(pvs.reading(row(p_3phsum_kw=value), NOW, 300)[-1])
        self.assertEqual(pvs.number("-0.94"), -0.94)

    def test_error_even_if_recent(self):
        data = pvs.inventory(json.dumps([row(STATE="error")]))
        text = pvs.render((data, NOW, 1), NOW, {}, 300)
        self.assertIn('sunpower_inverter_usable{serial="DEMO",bank="Unmapped",module_id="DEMO"} 0', text)
        self.assertIn("Observed unknown", pvs.report((data, NOW, 1), 300))

    def test_reject_empty_error_and_duplicate_inventory(self):
        for doc in ([], {}, {"error": "bad"}, {"devices": [1]}, [row(), row()],
                    [row(SERIAL=None)], [{"MODEL": "unrelated"}]):
            with self.assertRaises(ValueError):
                pvs.inventory(json.dumps(doc))
        for doc in ([row()], {"DEVICES": [row()]}, {"items": [row()]}):
            self.assertEqual(len(pvs.inventory(json.dumps(doc))[2]), 1)

    def test_demo_does_not_contact_hardware(self):
        with patch.object(pvs, "get", side_effect=AssertionError):
            c = pvs.Collector(True, {}, 300, None)
            c.poll()
            output = c.metrics()
            self.assertIn("sunpower_pvs_demo 1", output)
            self.assertIn("sunpower_pvs_inverters 6", output)
            self.assertIn("sunpower_pvs_discovered_unclaimed 1", output)
            self.assertNotIn("DEMO-07", output)
            self.assertIn("sunpower_pvs_meters 2", output)
            self.assertIn("Included 3 | Observed 425.0 W", pvs.report(c.snapshot, 300))

    def test_stable_series_and_no_fictitious_readings(self):
        data = pvs.inventory(json.dumps([row(STATE="error", DATATIME="", p_3phsum_kw="")]))
        output = pvs.render((data, NOW, 0), NOW, {}, 300)
        self.assertIn("sunpower_inverter_state_error", output)
        self.assertNotIn("sunpower_inverter_report_age_seconds", output)
        self.assertNotIn("sunpower_inverter_power_kw", output)
        self.assertNotIn('state="error"', output)

    def test_failed_poll_and_expired_snapshot(self):
        c = pvs.Collector(False, {}, 300, None)
        with patch.object(pvs, "get", side_effect=[pvs.demo(NOW), b"not JSON"]):
            c.poll()
            self.assertIn("sunpower_pvs_up 1", c.metrics())
            expired = pvs.render(c.snapshot, c.snapshot[1] + 76, {}, 300)
            self.assertNotIn("sunpower_inverter_power_kw", expired)
            self.assertIn("sunpower_pvs_up 0", expired)
            with patch("sys.stderr"):
                c.poll()
            self.assertIn("sunpower_pvs_up 0", c.metrics())
            self.assertNotIn("sunpower_inverter_power_kw", c.metrics())

    def test_meters_are_not_inverters(self):
        data = pvs.inventory(json.dumps([row(TYPE="PVS5-METER-C", SERIAL="M",
                                              pos_ltea_3phsum_kwh="2.1", neg_ltea_3phsum_kwh="4.5")]))
        output = pvs.render((data, NOW, 1), NOW, {}, 300)
        self.assertIn("sunpower_meter_lifetime_import_kwh", output)
        self.assertIn("sunpower_meter_lifetime_export_kwh", output)
        self.assertNotIn("sunpower_inverter_power_kw", output)

    def test_archive_preserves_bytes_and_utc_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = pvs.demo(NOW)
            pvs.archive(tmp, raw, NOW)
            self.assertEqual((Path(tmp) / "2026/202601/20260102/20260102_120000.txt").read_bytes(), raw)
            with self.assertRaises(FileExistsError):
                pvs.archive(tmp, raw, NOW)

    def test_private_layout_escaping_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layout.json"
            path.write_text(json.dumps({"DEMO": {"bank": 'East "A"\nB\\C'}}))
            layout = pvs.load_layout(path)
            text = pvs.render((pvs.inventory(json.dumps([row()])), NOW, 1), NOW, layout, 300)
            self.assertIn(r'bank="East \"A\"\nB\\C"', text)
            path.write_text('{"DEMO": {"bogus": "data"}}')
            with self.assertRaises(ValueError):
                pvs.load_layout(path)

    def test_live_http_scrapes_do_not_trigger_extra_polls(self):
        collector = pvs.Collector(False, {}, 300, None)
        with patch.object(pvs, "get", return_value=pvs.demo(NOW)) as get:
            collector.poll()
            with pvs.ThreadingHTTPServer(("127.0.0.1", 0), pvs.Handler) as server:
                server.collector = collector
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    for _ in range(2):
                        with urlopen(f"http://127.0.0.1:{server.server_port}/metrics", timeout=3) as resp:
                            self.assertIn(b"sunpower_pvs_up 1", resp.read())
                finally:
                    server.shutdown()
                    thread.join()
            self.assertEqual(get.call_count, 1)

    def test_interface_is_forced(self):
        with patch.dict(os.environ, PVS_IFACE="wlan0", PVS_IP="172.27.152.1"):
            args = pvs.endpoint(pvs.INVENTORY)
        self.assertIn("if!wlan0", args)
        self.assertTrue(args[-1].endswith("/devices/list?detailed=true"))
        self.assertIn("--noproxy", args)
        self.assertNotIn("--location", args)
