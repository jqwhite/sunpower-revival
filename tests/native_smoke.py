"""Exercise the provisioned dashboard against local release binaries, without Docker."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import stack  # noqa: E402


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run(args, work, cleanup):
    def config(source, dest, substitutions):
        value = (ROOT / source).read_text()
        for old, new in substitutions.items():
            if old not in value:
                raise ValueError("Source changed. Review test substitution for " + old)
            value = value.replace(old, new)
        target = work / dest
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(value)

    processes = {}

    def start(name, command, **settings):
        log = cleanup.enter_context((work / (name + ".log")).open("w"))
        process = subprocess.Popen(command, cwd=work, env=dict(os.environ, **settings),
                                   stdout=log, stderr=subprocess.STDOUT)
        cleanup.callback(stop, process)
        processes[name] = process

    export_port, prom_port, vm_port, grafana_port = (port() for _ in range(4))
    vm = "127.0.0.1:" + vm_port
    prom = "127.0.0.1:" + prom_port
    base = "http://127.0.0.1:" + grafana_port
    password = secrets.token_hex(20)
    (work / "targets.json").write_text(json.dumps([{"targets": ["127.0.0.1:" + export_port]}]))
    config("deploy/prometheus.yml", "prom.yml",
           {"victoriametrics:8428": vm, "/etc/prometheus/targets.json": str(work / "targets.json")})
    config("deploy/grafana/provisioning/datasources/solar.yml", "provisioning/datasources/solar.yml",
           {"victoriametrics:8428": vm, "prometheus:9090": prom})
    config("deploy/grafana/provisioning/dashboards/solar.yml", "provisioning/dashboards/solar.yml",
           {"/etc/grafana/solar-dashboards": str(ROOT / "deploy/grafana/dashboards")})
    for name in ("plugins", "alerting", "notifiers", "access-control"):
        (work / "provisioning" / name).mkdir()
    prom_dir = args.prometheus_dir.resolve()
    graf_dir = args.grafana_home.resolve()
    subprocess.run([prom_dir / "promtool", "check", "config", work / "prom.yml"], check=True)
    metrics = subprocess.check_output([sys.executable, ROOT / "pvs.py", "probe", "--demo"])
    subprocess.run([prom_dir / "promtool", "check", "metrics"], input=metrics, check=True)
    start("exporter", [sys.executable, ROOT / "pvs.py", "serve", "--demo", "--port", export_port])
    start("history", [args.victoriametrics.resolve(), "-storageDataPath=" + str(work / "vm"),
                      "-retentionPeriod=12M", "-httpListenAddr=" + vm, "-memory.allowedBytes=128MB"])
    start("prometheus", [prom_dir / "prometheus", "--config.file=" + str(work / "prom.yml"),
                         "--storage.tsdb.path=" + str(work / "recent"), "--web.listen-address=" + prom])
    start("grafana", [graf_dir / "bin/grafana", "server", "--homepath", graf_dir],
          GF_PATHS_DATA=str(work / "graf-data"), GF_PATHS_LOGS=str(work / "logs"),
          GF_PATHS_PLUGINS=str(work / "plugins"), GF_PATHS_PROVISIONING=str(work / "provisioning"),
          GF_SERVER_HTTP_ADDR="127.0.0.1", GF_SERVER_HTTP_PORT=grafana_port,
          GF_SECURITY_ADMIN_PASSWORD=password, GF_SECURITY_ADMIN_USER="admin",
          GF_USERS_ALLOW_SIGN_UP="false", GF_AUTH_ANONYMOUS_ENABLED="false",
          GF_ANALYTICS_REPORTING_ENABLED="false", GF_ANALYTICS_CHECK_FOR_UPDATES="false",
          GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES="false", GF_PLUGINS_PREINSTALL_DISABLED="true")
    deadline = time.monotonic() + 150
    while True:
        for name, process in processes.items():
            if process.poll() is not None:
                raise RuntimeError(name + " exited. Check the binary version and local ports.")
        try:
            stack.verify("demo", password, base)
            break
        except (ValueError, OSError, KeyError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(5)
    dash = stack.api("/api/dashboards/uid/" + stack.UID, password, base)["dashboard"]
    for source in ("scrape", "history"):
        for panel in dash["panels"]:
            for target in panel["targets"]:
                rows = stack.query(source, target["expr"], password, base)
                if not rows:
                    raise ValueError("Empty result on " + source + " for " + panel["title"])
                values = sorted(round(float(r["value"][1]), 3) for r in rows)
                expected = {6: [425], 11: [0, 1, 2, 3, 3, 3], 14: [0, 180, 245]}
                if panel["id"] in expected and values != expected[panel["id"]]:
                    raise ValueError(f"{source} {panel['title']} gave {values}")
    print("Synthetic power, coverage, status, and panel queries passed on both backends.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prometheus-dir", type=Path, required=True, help="Contains prometheus and promtool")
    parser.add_argument("--victoriametrics", type=Path, required=True, help="Path to victoria-metrics-prod")
    parser.add_argument("--grafana-home", type=Path, required=True, help="Contains bin/grafana and conf")
    with tempfile.TemporaryDirectory() as sandbox, ExitStack() as cleanup:
        run(parser.parse_args(), Path(sandbox), cleanup)
