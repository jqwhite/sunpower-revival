"""Run or verify isolated demo and live Solar stacks with Docker Compose."""
import argparse
import base64
import ipaddress
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import urllib.error

ROOT = Path(__file__).resolve().parent
GRAFANA = "http://127.0.0.1:3000"
UID = "sunpower-revival"
JOB = '{job="sunpower"}'


def target_for(mode, ip):
    if mode == "demo":
        if ip:
            raise ValueError("Demo cannot target live equipment")
        return "demo:9101"
    address = ipaddress.IPv4Address(ip)
    if address.is_unspecified or address.is_loopback or address.is_multicast:
        raise ValueError("Use the collector's LAN IPv4 address")
    if not any(address in ipaddress.ip_network(cidr) for cidr in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("Use a private LAN IPv4 address")
    return f"{address}:9101"


def prepare(mode, ip, create):
    folder = ROOT / ".local" / mode
    password_path = folder / "admin-password"
    targets = folder / "targets.json"
    if not create:
        if not targets.is_file() or not password_path.is_file():
            raise ValueError("Run up first in this checkout")
    else:
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        if mode == "demo" or ip or not targets.exists():
            if mode == "live" and not ip:
                raise ValueError("First live up needs the collector's LAN IPv4 address")
            target = target_for(mode, ip)
            targets.write_text(json.dumps([{"targets": [target]}]) + "\n")
            # Only the single non-secret target file is mounted into Prometheus.
            targets.chmod(0o644)
        if not password_path.exists():
            fd = os.open(password_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(20) + "\n")
    return password_path, targets


def api(path, password, base=GRAFANA):
    token = base64.b64encode(("admin:" + password).encode()).decode()
    req = urllib.request.Request(base + path, headers={"Authorization": "Basic " + token})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=8) as response:
        return json.load(response)


def query(source, expr, password, base=GRAFANA):
    path = "/api/datasources/proxy/uid/solar-" + source + "/api/v1/query?"
    result = api(path + urllib.parse.urlencode({"query": expr}), password, base)
    if result["status"] != "success":
        raise ValueError("Query failed: " + expr)
    return result["data"]["result"]


def verify(mode, password, base=GRAFANA):
    dash = api("/api/dashboards/uid/" + UID, password, base)["dashboard"]
    if dash["uid"] != UID or not dash.get("panels"):
        raise ValueError("Dashboard was not provisioned")
    for source in ("scrape", "history"):
        for metric in ("up", "sunpower_pvs_up", "sunpower_pvs_demo"):
            rows = query(source, metric + JOB, password, base)
            expected = int(mode == "demo") if metric == "sunpower_pvs_demo" else 1
            if len(rows) != 1 or float(rows[0]["value"][1]) != expected:
                raise ValueError(f"Waiting for {source} {metric} = {expected}")
            if abs(time.time() - float(rows[0]["value"][0])) > 120:
                raise ValueError("Check host clocks")
        age = query(source, "time() - sunpower_pvs_last_poll_timestamp_seconds" + JOB,
                    password, base)
        if len(age) != 1 or not -5 <= float(age[0]["value"][1]) <= 120:
            raise ValueError("Waiting for a recent PVS poll in " + source)
    values = {}
    checks = 0
    for panel in dash["panels"]:
        for target in panel.get("targets", []):
            source = panel["datasource"]["uid"].split("-")[-1]
            rows = query(source, target["expr"], password, base)
            checks += 1
            if mode == "demo" and not rows:
                raise ValueError("No demo data for " + panel["title"])
            if len(rows) == 1:
                values[(panel["id"], target["refId"])] = float(rows[0]["value"][1])
    count = values.get((4, "A"), 0)
    if count < 1:
        raise ValueError("No configured SolarBridge inverters. Check inventory")
    if mode == "demo":
        expected = {4: 6, 5: 3, 6: 425}
        for panel_id, value in expected.items():
            if abs(values.get((panel_id, "A"), -1) - value) > 0.001:
                raise ValueError(f"Unexpected demo result on panel {panel_id}, expected {value}")
    print(f"{mode}: {int(count)} configured, {checks} dashboard queries passed.")
    print(f"Open {base}/d/{UID} as admin.")


def check(mode, password, timeout=150):
    end = time.monotonic() + timeout
    while True:
        try:
            verify(mode, password)
            return
        except (OSError, ValueError, KeyError) as exc:
            if time.monotonic() >= end:
                raise ValueError(f"Check failed ({exc}). Inspect stack logs and the Pi service") from exc
            time.sleep(5)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["demo", "live"])
    parser.add_argument("action", choices=["up", "check", "logs", "down", "config"])
    parser.add_argument("collector_ip", nargs="?", help="Pi LAN IPv4 on first live up")
    args = parser.parse_args()
    if args.collector_ip and (args.mode != "live" or args.action not in ("up", "config")):
        parser.error("Collector address only applies to live up or live config")
    path, targets = prepare(args.mode, args.collector_ip, args.action in ("up", "config"))
    password = path.read_text().strip()
    if not password:
        raise ValueError("Empty Grafana password file")
    if args.action != "check":
        command = ["docker", "compose", "-p", "sunpower-" + args.mode, "-f", "compose.yaml"]
        if args.mode == "demo":
            command += ["--profile", "demo"]
        command += {"up": ["up", "-d"], "logs": ["logs", "--tail", "80"],
                    "config": ["config", "--quiet"], "down": ["down"]}[args.action]
        env = dict(os.environ, SOLAR_ADMIN_PASSWORD=password, TARGET_FILE=str(targets),
                   COMPOSE_PROFILES="")
        subprocess.run(command, cwd=ROOT, env=env, check=True)
    if args.action in ("up", "check"):
        print("Password file:", path.relative_to(ROOT), flush=True)
        print("Checking Grafana, Prometheus, and VictoriaMetrics. Allow up to 150 seconds.", flush=True)
        check(args.mode, password)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
