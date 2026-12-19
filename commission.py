"""Optional, operator-driven local commissioning for the observed PVS6 API."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import pvs

WRITES = {
    "start": "/commissioning/start",
    "discover": "/discovery",
    "add": "/devices",
    "stop": "/commissioning/stop",
}


def configured(rows, ident):
    # A successful HTTP response or presence in /devices/list is insufficient.
    return any(str(row.get("SERIAL")) == ident and pvs.kind(row) == "inverter"
               and not pvs.discovered(row) and pvs.state(row) in ("working", "error")
               for row in rows)


def plan(candidates, rows, ident):
    if not re.fullmatch(r"[0-9]{15}", ident):
        raise ValueError("Use one complete 15-digit SolarBridge serial from your records")
    matches = [r for r in candidates if str(r.get("SERIAL")) == ident]
    if len(matches) != 1:
        raise ValueError("Expected exactly one matching live discovery candidate")
    row = matches[0]
    if (row.get("TYPE") != "SOLARBRIDGE" or pvs.kind(row) != "inverter"
            or row.get("MODEL") not in ("AC_Module_Type_C", "AC_Module_Type_D")):
        raise ValueError("Unsupported candidate type or model. Inspect the local specification")
    existing = [r for r in rows if str(r.get("SERIAL")) == ident]
    if any(not pvs.discovered(r) for r in existing):
        raise ValueError("Already configured or ambiguous inventory. No add attempted")
    return [{"OPERATION": "add", "MODEL": row["MODEL"], "SERIAL": ident, "TYPE": row["TYPE"]}]


def snapshot(path, name, directory):
    raw = pvs.get(path)
    (directory / (name + ".json")).write_bytes(raw)
    return json.loads(raw)


def post(path, body):
    # Never retry a write automatically, including after an HTTP timeout.
    command = pvs.endpoint(path) + ["--header", "Content-Type: application/json",
                                    "--data-binary", json.dumps(body)]
    reply = subprocess.check_output(command, timeout=23)
    print(reply.decode(errors="replace"))


def operation_result(doc):
    if isinstance(doc, list) and len(doc) == 1:
        return operation_result(doc[0])
    if not isinstance(doc, dict):
        return False
    row = {key.lower(): value for key, value in doc.items()}
    result = str(row.get("result", "")).lower()
    if result in ("failed", "fail", "error"):
        raise ValueError("PVS reports failure. Inspect operation and inventory")
    if str(row.get("percent", row.get("progr"))) == "100":
        return result in ("succeed", "succeeded", "success")
    if len(row) == 1:
        return operation_result(next(iter(row.values())))
    return False


def verify_add(ident, directory, timeout=180):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        time.sleep(3)
        status = snapshot("/devices", "operation", directory)
        print(json.dumps(status), flush=True)
        if operation_result(status):
            rows = pvs.records(snapshot(pvs.INVENTORY, "after", directory))
            if configured(rows, ident):
                print("Confirmed in inventory. Check report age and power separately.")
                return
            raise ValueError("Operation succeeded but inventory is unconfirmed. Do not retry blindly")
    raise TimeoutError("Operation status unknown. Inspect /devices and inventory before continuing")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=(*WRITES, "inventory", "status", "candidates", "operation"))
    parser.add_argument("serial", nargs="?")
    parser.add_argument("--apply", action="store_true", help="send the selected single POST")
    args = parser.parse_args()
    if (args.action == "add") != bool(args.serial):
        parser.error("Supply a serial only for add")
    if args.apply and args.action not in WRITES:
        parser.error("Read-only operation")
    directory = Path(".local/commission") / str(time.time_ns())
    directory.mkdir(parents=True)
    print("Private records:", directory, file=sys.stderr)
    if args.action in ("status", "operation", "candidates"):
        path = {"status": "/discovery", "operation": "/devices",
                "candidates": "/candidates"}[args.action]
        print(json.dumps(snapshot(path, args.action, directory), indent=2))
        return
    try:
        before = snapshot(pvs.INVENTORY, "before", directory)
        rows = pvs.records(before)
    except (ValueError, OSError, subprocess.SubprocessError):
        if args.action != "stop":
            raise
        # A broken inventory endpoint must not prevent closing an open session.
        print("Could not save inventory before stop", file=sys.stderr)
        rows = []
    if args.action == "inventory":
        print(json.dumps(rows, indent=2))
        return
    body = {}
    if args.action == "add":
        candidates = pvs.records(snapshot("/candidates", "candidates", directory), candidates=True)
        body = plan(candidates, rows, args.serial)
    path = WRITES[args.action]
    print("POST", path, json.dumps(body), flush=True)
    if not args.apply:
        print("Preview only. No POST sent.")
        return
    post(path, body)
    if args.action == "add":
        verify_add(args.serial, directory)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Stopped: {error}. Check status before any more writes.")
