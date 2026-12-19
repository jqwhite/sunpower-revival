"""Read-only SunPower PVS6 collector. Python 3.9+ and curl on the Pi."""
import argparse
import datetime as dt
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

INVENTORY = "/devices/list?detailed=true"
ROOT = Path(__file__).resolve().parent
STAMP = "%Y,%m,%d,%H,%M,%S"
POLL = 30
MAX_AGE = 75
LAYOUT_KEYS = ("module_id", "layout_order", "bank", "bank_order", "bank_slug",
               "bank_position", "breakers")
INVERTER_FIELDS = {
    "power_kw": "p_3phsum_kw",
    "lifetime_energy_kwh": "ltea_3phsum_kwh",
    "current_a": "i_3phsum_a",
    "frequency_hz": "freq_hz",
    "heatsink_temp_c": "t_htsnk_degc",
    "mppt_voltage_v": "v_mppt1_v",
    "mppt_current_a": "i_mppt1_a",
}
METER_FIELDS = {
    "power_kw": "p_3phsum_kw",
    "lifetime_net_energy_kwh": "net_ltea_3phsum_kwh",
    "lifetime_import_kwh": "pos_ltea_3phsum_kwh",
    "lifetime_export_kwh": "neg_ltea_3phsum_kwh",
}
HELP = {
    "up": "Last inventory poll succeeded and is at most 75 seconds old.",
    "demo": "Synthetic data mode is enabled.",
    "scrape_duration_seconds": "Wall time of the last PVS poll in seconds.",
    "last_poll_timestamp_seconds": "Unix time of the last completed poll, including failures.",
    "devices": "All records in the detailed response, including the supervisor.",
    "discovered_unclaimed": "Unclaimed SolarBridge records visible in the inventory.",
    "inverters": "Configured SolarBridge inverters in the current inventory.",
    "meters": "Configured power meters in the current inventory.",
    "last_report_timestamp_seconds": "Unix timestamp of the device DATATIME interpreted as UTC.",
    "report_age_seconds": "Seconds since DATATIME. Negative values indicate clock skew.",
    "reporting_fresh": "Report time is nonfuture and within the configured age limit.",
    "state_working": "The device reports Working.",
    "state_error": "The device reports Error.",
    "has_telemetry": "A finite AC power reading exists, including cached values.",
    "usable": "Power is finite, fresh, and reported in Working state.",
}


def endpoint(path):
    ip = ipaddress.IPv4Address(os.getenv("PVS_IP", "172.27.153.1"))
    iface = os.getenv("PVS_IFACE", "eth0")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", iface):
        raise ValueError("Invalid PVS_IFACE")
    return ["curl", "-q", "--noproxy", "*", "--interface", "if!" + iface,
            "--silent", "--show-error", "--fail", "--connect-timeout", "5",
            "--max-time", "20", "--max-filesize", "4194304",
            "http://" + str(ip) + "/cgi-bin/dl_cgi" + path]


def get(path=INVENTORY):
    return subprocess.check_output(endpoint(path), timeout=23)


def records(doc, candidates=False):
    keys = ("candidates", "CANDIDATES", "devices", "DEVICES", "items") if candidates else (
        "devices", "DEVICES", "items")
    if isinstance(doc, dict):
        doc = next((doc[k] for k in keys if isinstance(doc.get(k), list)), None)
    if not isinstance(doc, list) or not all(isinstance(r, dict) for r in doc):
        raise ValueError("Expected a PVS device array")
    return doc


def state(row):
    return str(row.get("STATE") or row.get("STATEDESCR") or "").strip().lower()


def discovered(row):
    return any(str(row.get(k, "")).strip().lower() in
               ("discovered", "unclaimed", "unconfigured") for k in ("STATE", "STATEDESCR"))


def kind(row):
    device = str(row.get("DEVICE_TYPE", "")).strip().lower()
    family = str(row.get("TYPE", "")).strip().upper()
    if device in ("power meter", "meter") or "-METER-" in family:
        return "meter"
    if family == "SOLARBRIDGE" or (device == "inverter" and
                                  row.get("MODEL") in ("AC_Module_Type_C", "AC_Module_Type_D")):
        return "inverter"
    return None


def serial(row):
    value = str(row.get("SERIAL") or "").strip()
    if not value or len(value) > 128 or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid device serial")
    return value


def inventory(raw):
    rows = records(json.loads(raw))
    if not rows or not any(kind(r) or r.get("DEVICE_TYPE") == "PVS" for r in rows):
        raise ValueError("Empty or unrecognized PVS response")
    devices = {}
    pending = 0
    for row in rows:
        category = kind(row)
        if category is None:
            continue
        if discovered(row):
            pending += int(category == "inverter")
            continue
        key = (category, serial(row))
        if key in devices:
            raise ValueError("Duplicate device in inventory")
        devices[key] = row
    return len(rows), pending, devices


def timestamp(value):
    try:
        return dt.datetime.strptime(str(value).strip(), STAMP).replace(
            tzinfo=dt.timezone.utc).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def load_layout(path):
    if not path:
        return {}
    data = json.loads(Path(path).read_text())
    if not isinstance(data, dict):
        raise ValueError("Layout must be keyed by current serial")
    for row in data.values():
        if (not isinstance(row, dict) or not set(row) <= set(LAYOUT_KEYS)
                or any(not isinstance(v, str) or len(v) > 100 or "\r" in v
                       for v in row.values())):
            raise ValueError("Use the keys and string values in examples/layout.example.json")
    return data


def demo(now):
    doc = json.loads((ROOT / "examples/demo.json").read_text())
    for row in doc["devices"]:
        if "demo_age" in row:
            t = dt.datetime.fromtimestamp(now - row.pop("demo_age"), dt.timezone.utc)
            row["DATATIME"] = t.strftime(STAMP)
    return json.dumps(doc).encode()


def escaped(label):
    return str(label).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def reading(row, now, limit):
    stamp = timestamp(row.get("DATATIME"))
    age = None if stamp is None else now - stamp
    power = number(row.get("p_3phsum_kw"))
    fresh = age is not None and 0 <= age <= limit
    usable = fresh and state(row) == "working" and power is not None
    return stamp, age, power, fresh, usable


def report(snapshot, fresh_seconds):
    """One local table. Non-numeric and stale reports must not become zeros."""
    data, captured, _ = snapshot
    if data is None:
        return "No valid inventory"
    _, pending, devices = data
    values = []
    count = 0
    lines = ["serial\tstate\tUTC report\tage_s\traw_kW\tincluded"]
    for (category, ident), row in sorted(devices.items()):
        if category != "inverter":
            continue
        count += 1
        _, age, power, _, usable = reading(row, captured, fresh_seconds)
        if usable:
            values.append(power)
        lines.append("\t".join([ident, state(row), str(row.get("DATATIME") or "-"),
                                f"{age:.0f}" if age is not None else "-",
                                str(power) if power is not None else "-", "yes" if usable else "no"]))
    total = f"{1000 * sum(values):.1f} W" if values else "unknown"
    lines.append(f"Configured {count} | Discovered only {pending} | Included {len(values)} | Observed {total}")
    return "\n".join(lines)


def render(snapshot, now, layout, fresh_seconds, simulated=False):
    """Regenerate ages at scrape time. Never replay readings after a failed poll."""
    data, captured, duration = snapshot
    groups = {}

    def gauge(name, value, labels=None):
        if value is None:
            return
        suffix = ""
        if labels:
            suffix = "{" + ",".join(f'{k}="{escaped(v)}"' for k, v in labels.items()) + "}"
        groups.setdefault("sunpower_" + name, []).append(suffix + " " + str(value))

    ok = data is not None and 0 <= now - captured <= MAX_AGE
    gauge("pvs_up", int(ok))
    gauge("pvs_demo", int(simulated))
    gauge("pvs_scrape_duration_seconds", duration)
    gauge("pvs_last_poll_timestamp_seconds", captured)
    if ok:
        size, pending, devices = data
        gauge("pvs_devices", size)
        gauge("pvs_discovered_unclaimed", pending)
        for category in ("inverter", "meter"):
            gauge("pvs_" + category + "s", sum(k == category for k, _ in devices))
        for (category, ident), row in sorted(devices.items()):
            inv = category == "inverter"
            labels = {"serial": ident}
            if inv:
                labels.update(bank="Unmapped", module_id=ident)
                labels.update(layout.get(ident, {}))
            else:
                labels["type"] = row.get("TYPE") or "unknown"

            def emit(key, value):
                gauge(category + "_" + key, value, labels)

            stamp, age, power, fresh, usable = reading(row, now, fresh_seconds)
            emit("last_report_timestamp_seconds", stamp)
            emit("report_age_seconds", None if age is None else round(age, 3))
            emit("reporting_fresh", int(fresh))
            emit("state_working", int(state(row) == "working"))
            emit("state_error", int(state(row) == "error"))
            emit("has_telemetry", int(power is not None))
            emit("usable", int(usable))
            for name, field in (INVERTER_FIELDS if inv else METER_FIELDS).items():
                emit(name, number(row.get(field)))
    lines = []
    for name, entries in groups.items():
        key = name.split("_", 2)[2]
        description = HELP.get(key, "Raw PVS " + key.replace("_", " ") + ". May be cached.")
        lines.append("# HELP " + name + " " + description)
        lines.append("# TYPE " + name + " gauge")
        lines.extend(name + e for e in entries)
    return "\n".join(lines) + "\n"


def archive(root, raw, now):
    date = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    directory = Path(root) / date.strftime("%Y/%Y%m/%Y%m%d")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / date.strftime("%Y%m%d_%H%M%S.txt")).open("xb") as output:
        output.write(raw)


class Collector:
    def __init__(self, simulated, layout, fresh, archive_dir):
        self.simulated = simulated
        self.layout = layout
        self.fresh = fresh
        self.archive_dir = archive_dir
        self.snapshot = (None, None, None)

    def poll(self):
        start = time.monotonic()
        data = None
        try:
            raw = demo(time.time()) if self.simulated else get()
            data = inventory(raw)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            print("PVS poll failed:", type(exc).__name__, file=sys.stderr, flush=True)
        now = time.time()
        self.snapshot = data, now, round(time.monotonic() - start, 3)
        if data is not None and self.archive_dir:
            try:
                archive(self.archive_dir, raw, now)
            except OSError as exc:
                print("Archive write failed:", exc.strerror, file=sys.stderr, flush=True)

    def run(self):
        while True:
            start = time.monotonic()
            self.poll()
            time.sleep(max(1, POLL - (time.monotonic() - start)))

    def metrics(self):
        return render(self.snapshot, time.time(), self.layout, self.fresh, self.simulated)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = self.server.collector.metrics().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("probe", "table", "serve"))
    parser.add_argument("--demo", action="store_true", help="only generate synthetic records")
    parser.add_argument("--listen", default=os.getenv("LISTEN", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=9101)
    args = parser.parse_args()
    fresh = int(os.getenv("FRESH_SECONDS", "300"))
    if fresh <= 0:
        parser.error("FRESH_SECONDS must be positive")
    layout_path = ROOT / "examples/layout.example.json" if args.demo else os.getenv("LAYOUT_FILE")
    collector = Collector(args.demo, load_layout(layout_path), fresh,
                          None if args.demo else os.getenv("ARCHIVE_DIR"))
    if args.command in ("probe", "table"):
        collector.poll()
        if args.command == "probe":
            sys.stdout.write(collector.metrics())
        else:
            print(report(collector.snapshot, fresh))
        return int(collector.snapshot[0] is None)
    server = ThreadingHTTPServer((str(ipaddress.IPv4Address(args.listen)), args.port), Handler)
    server.collector = collector
    threading.Thread(target=collector.run, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
