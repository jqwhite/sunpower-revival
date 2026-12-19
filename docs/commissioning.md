# 2. Check firmware, discover, and claim

[Home](../README.md) · Previous — [Hardware](hardware.md) · Next — [Monitoring](monitoring.md)

Use the Pi and the service interface established in stage 1. These commands assume Bash in the repository root. The examples use wired LAN1. For the installer AP substitute `wlan0` and `172.27.152.1`.

**Skip all writes if your inventory is already correct.** Work only on equipment you own or are authorized to commission. Arrange an installer if the unit still belongs to a different site, has an unknown configuration, or needs electrical or grid-profile changes. An inventory snapshot documents state. It is not a restorable firmware backup.

## Inspect first

```sh
export PVS_IFACE=eth0 PVS_IP=172.27.153.1
BASE="http://$PVS_IP/cgi-bin/dl_cgi"
umask 077
D=".local/inspection/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$D"
pvs_read() {
  curl -q --noproxy '*' --interface "if!$PVS_IFACE" -fsS --max-time 20 "$@"
}
pvs_read "$BASE?Command=GetFWUpgradeStatus" -o "$D/firmware.json"
jq . "$D/firmware.json"
python3 commission.py inventory > "$D/inventory.json"
jq '.[] | select(.DEVICE_TYPE == "PVS") | {MODEL,HWVER,SWVER}' "$D/inventory.json"
pvs_read "http://$PVS_IP/cgi-bin/swagger.json" -o "$D/swagger.json"
jq '.info, (.paths | keys)' "$D/swagger.json"
```

The field unit was hardware **6.02**. After an update from **2022.5 build 9830** to **2024.6 build 61707**, it exposed *DL_CGI Interface Spec* version **2.3.1**. Older builds can lack the Swagger document. The detailed list, the firmware status call, and the API specification are separate checks.

| Observation | Decision |
| --- | --- |
| The inventory already has the correct devices and telemetry | Leave the firmware and claims alone. [Install the monitor](monitoring.md). |
| The local API exposes the required operations, and your new unit needs devices | Verify their schemas against the unit and continue below. |
| A write endpoint, request schema, or login requirement differs | Stop. Check compatible vendor documentation or ask a qualified service provider. |
| The firmware needs updating | Verify hardware compatibility, the authorized source, a recovery path, and stable power first. Repeat the checks after the update. |

### Historical firmware step

The field update used the supervisor’s own legacy firmware command. SunPower’s [technical note 533592](field-notes.md#references) describes a Windows utility and a service port. It does **not** certify this alternative command or any particular download available today.

The entry point recorded in June 2026 was

```text
https://fw-assets-pvs6-dev-ss.dev-edp.sunstrongmonitoring.com/release-24.0/61707/fwup/fwup.lua
```

This is a historical reference. A response from that URL cannot establish authenticity, compatibility, or availability of the remaining files. The URL includes a development hostname. Do not use it on that basis alone. No trusted firmware hashes or rollback image are distributed here. Updating can change local access. Do not downgrade a working gateway to match the example.

For a technician who has independently verified an approved update and the same local interface, the recorded request was a single GET with `Command=StartFWUpgrade` and a percent-encoded `url`. The following requires the operator to supply an approved URL manually. Do not run it as an API test.

```sh
# Optional write. Run once only for a verified, compatible firmware operation.
read -r -p 'Approved HTTPS firmware entry URL (blank cancels): ' APPROVED_URL
if [[ "$APPROVED_URL" == https://* ]]; then
  pvs_read --get --data-urlencode 'Command=StartFWUpgrade' \
    --data-urlencode "url=$APPROVED_URL" "$BASE"
fi
```

The supervisor itself needs a supported route to the update source during that procedure. The Pi does not provide internet sharing. A firmware download may require temporary vendor connectivity even though monitoring runs locally. Avoid interruption. Check `pvs_read "$BASE?Command=GetFWUpgradeStatus"` periodically. The service can disappear during reboot. If a request times out, inspect status before doing anything else. Verify the running build, download the specification again, and save a new inventory after reboot. Do not infer success from an accepted request.

## Local API contract

Relative paths below use `/cgi-bin/dl_cgi` on the service address. Check them against the unit before writing. The service returned HTTP 411 for a bodyless POST. The helper sends JSON with an explicit body.

| Method | Path | Role |
| --- | --- | --- |
| GET | `/devices/list?detailed=true` | Current inventory and cached readings |
| POST | `/commissioning/start` | Open a commissioning session with `{}` |
| POST, GET | `/discovery` | Start with `{}`, then read progress |
| GET | `/candidates` | Review discovered devices |
| POST, GET | `/devices` | Add a single candidate, then inspect asynchronous operation status |
| POST | `/commissioning/stop` | Close the session with `{}` |

## Commission in daylight

Use one operator and one session. Confirm the array is operating and compare candidates against your installation and replacement records. Do not infer ownership from discovery alone. Stop any background poller temporarily while commissioning.

The helper saves private JSON under `.local/commission/`. By default each write command is a **preview**. Only `--apply` sends the POST. Read the device’s reply after every action. On any interruption or failure, check the operation state and **close the session** when safe, even if you claim nothing.

### Start and discover

```sh
python3 commission.py start
python3 commission.py start --apply
```

Verify that the device accepted the session before continuing.

```sh
python3 commission.py discover --apply
python3 commission.py status
```

Repeat the **status** command every five seconds until discovery finishes successfully at 100%. A failed, stalled, or ambiguous status requires investigation. Do not repeat the start command to poll.

```sh
python3 commission.py candidates > "$D/candidates.json"
python3 commission.py inventory > "$D/before-claims.json"
jq . "$D/candidates.json"
python3 pvs.py table
```

Separate PVS power meters from microinverters. A candidate may already appear in the inventory as `Discovered`. This was the source of a false “already configured” result in an early script.

### Add one verified serial

```sh
read -r -p 'Verified 15-digit inverter serial: ' SERIAL
python3 commission.py add "$SERIAL"
```

Inspect the preview. The firmware expects a **bare array** containing one add operation. The helper preserves the candidate’s Type C or Type D model. It refuses ambiguous duplicates, unsupported candidates, and configured serials. Example with an invented serial follows.

```json
[{"OPERATION":"add","MODEL":"AC_Module_Type_D","SERIAL":"000000000000001","TYPE":"SOLARBRIDGE"}]
```

Only after verifying the identity and model, run the add once.

```sh
python3 commission.py add "$SERIAL" --apply
```

The helper re-reads the live candidate list, posts once, polls `GET /devices` for up to about three minutes, and checks a new detailed inventory. The observed success response had `percent=100` and `result=succeed`. A subsequent `Working` or `Error` record confirms inventory membership here. Fresh daylight power is a separate check.

If the helper stops, inspect `python3 commission.py operation` and `python3 commission.py inventory`. Do not automatically retry. A success response followed by a missing or still-discovered serial is unresolved. If the status shape differs from the supported schema, check the local spec. Repeat the preview and approved add for each remaining confirmed device.

### Close the session and verify

```sh
python3 commission.py stop --apply
python3 commission.py inventory > "$D/after-claims.json"
python3 pvs.py table
```

Check the stop reply. Compare before and after by **current serial**, and allow several polling cycles in daylight. Typical per-device updates in one field run took around 150 seconds. Preserve the after-claims inventory privately. If the count is short, see [diagnostics](operations.md#diagnosis). Do not delete and re-add the fleet to clear a transient error.

Once the inventory is correct, [install the read-only service](monitoring.md). The deployment omits the commissioning tool from the service directory.
