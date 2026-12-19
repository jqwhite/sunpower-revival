# 4. Read, verify, and maintain the system

[Home](../README.md) · Previous — [Deployment](monitoring.md) · [Field notes](field-notes.md)

## What the dashboard measures

Each poll reads the PVS6 cache. The exporter interprets `DATATIME` as UTC in `YYYY,MM,DD,HH,MM,SS` format, consistent with the reference site. Confirm this against your own clock. The scrape timestamp is when Prometheus collected the sample. It can be minutes later than the underlying report.

A reading contributes to observed power only when all three conditions hold at scrape time.

1. The state is `Working`, ignoring case.
2. The report age is between 0 and `FRESH_SECONDS` inclusive. The default is 300 seconds.
3. The power value is a finite number. A numeric zero counts.

| Observed record | Module status | Effect on the total |
| --- | --- | --- |
| Working, recent, numeric | Included | Adds the value, even 0 W |
| Working, stale, future, or missing time with numeric power | Check time | Excluded |
| Error or another nonworking state with numeric power | Check state | Excluded even when recent |
| Blank, absent, or invalid power | Missing | Excluded regardless of state |
| Discovered only | Outside configured inventory | No panel reading |
| Poll fails or is too old | PVS6 failed | Per-device readings disappear until recovery |

**Observed power is a partial sum.** A 34/36 reading cannot establish full-array generation. When coverage is 0/36, the sum has no sample. Displaying 0 W would assert something the equipment did not measure. Even 36/36 is a sum of asynchronously updated reports. Use a validated aggregate production meter for simultaneous site power.

The top values and current module panels use **Solar scrape** (Prometheus). Plots use **Solar history** (VictoriaMetrics). A brief lag at the right edge of the plots is normal. Keep the time picker ending at “now” when checking current readings.

## Map physical modules

For a simple inventory, the serial is enough. For a roof map, copy [the synthetic layout](../examples/layout.example.json) into a private directory on the Pi. Replace every demo entry. Keys are the full **current** inverter serials as strings. Give each physical position a unique `module_id` so its name survives replacement. Other optional string fields are `layout_order`, `bank`, `bank_order`, `bank_slug`, `bank_position`, and `breakers`.

```sh
umask 077
mkdir -p .local
cp -n examples/layout.example.json .local/layout.json
nano .local/layout.json
LAYOUT_FILE="$PWD/.local/layout.json" python3 -c \
  'import os,pvs; print(len(pvs.load_layout(os.environ["LAYOUT_FILE"])), "mapped positions")'
```

Use the installer drawing and verified labels. Keep serial history, inferred positions, and confidence in a private notebook. Synchrony between stale timestamps can suggest a shared circuit, but a common communications outage can do the same. If circuit identification needs electrical isolation, have a qualified electrician perform it. Correlate the recorded interval with last-report times and recovery in daylight. Never infer the roof order from serial sort order.

For a host with untrusted local users, keep the mapping root-readable and pass it to the dynamic service account via systemd credentials. The following uses systemd 247 or newer. The collector also exposes these labels to anyone who can reach its HTTP endpoint.

```sh
sudo install -m 600 .local/layout.json /etc/sunpower-revival/layout.json
sudo install -d /etc/systemd/system/sunpower-revival.service.d
printf '%s\n' '[Service]' \
  'LoadCredential=layout.json:/etc/sunpower-revival/layout.json' \
  'Environment=LAYOUT_FILE=%d/layout.json' \
  | sudo tee /etc/systemd/system/sunpower-revival.service.d/layout.conf >/dev/null
sudo systemctl daemon-reload
sudo systemctl restart sunpower-revival
```

Leave `LAYOUT_FILE` commented in `exporter.env` when using this drop-in. On an older systemd release, an alternative on a trusted, single-user Pi is to install the file with mode 0644 and set `LAYOUT_FILE=/etc/sunpower-revival/layout.json` in `exporter.env`. Restart after each layout change. Unmapped serials still appear in the dashboard under **Unmapped**. The public dashboard groups output by bank. It does not assume your roof geometry.

## Metric reference

Power and energy fields use their reported units. A missing numeric value produces no sample. State, freshness, and usability are 0/1 gauges. Raw power may be stale. The stable labels use `serial` and the optional physical mapping, with `module_id` falling back to the serial. State changes do not rename series. A mapping change does create new label sets.

| Metric or family | Meaning |
| --- | --- |
| `up{job="sunpower"}` | Prometheus could scrape the exporter. |
| `sunpower_pvs_up` | Latest PVS inventory parsed successfully and the poll completed at most 75 seconds ago. |
| `sunpower_pvs_demo` | 1 for synthetic data, 0 for the collector. |
| `sunpower_pvs_last_poll_timestamp_seconds`, `sunpower_pvs_scrape_duration_seconds` | Completion time and duration of the last device poll, including failures. |
| `sunpower_pvs_devices`, `sunpower_pvs_inverters`, `sunpower_pvs_meters` | Inventory gauges. The first includes other records. Earlier field versions used a `_total` suffix. |
| `sunpower_pvs_discovered_unclaimed` | Discovered-only inverter records in the detailed list. The separate candidates endpoint can contain more. |
| `sunpower_inverter_power_kw` | Raw `p_3phsum_kw`, multiplied by 1,000 for display in W. |
| `sunpower_inverter_state_working`, `sunpower_inverter_state_error` | Supervisor’s state flags. |
| `sunpower_inverter_last_report_timestamp_seconds`, `sunpower_inverter_report_age_seconds` | Parsed device time and its age. Missing or invalid dates omit both metrics. |
| `sunpower_inverter_has_telemetry`, `sunpower_inverter_reporting_fresh`, `sunpower_inverter_usable` | Numeric power present, timestamp fresh, and all three inclusion tests passed, respectively. |
| `sunpower_inverter_lifetime_energy_kwh` | Reported cumulative energy. A replacement may reset or change this value. |
| `sunpower_inverter_current_a`, `sunpower_inverter_frequency_hz`, `sunpower_inverter_heatsink_temp_c` | AC current, frequency, and heat-sink temperature when available. |
| `sunpower_inverter_mppt_voltage_v` and `sunpower_inverter_mppt_current_a` | Reported DC operating point. |
| `sunpower_meter_*` | Parallel state, age, validity, and power gauges. Optional lifetime net/import/export kWh from `net_ltea_3phsum_kwh`, `pos_ltea_3phsum_kwh`, and `neg_ltea_3phsum_kwh` fields. Validate polarity on site. |

### PromQL checks

In Grafana **Explore**, select **Solar scrape**. First inspect health and inventory.

```promql
up{job="sunpower"}
```

```promql
sunpower_pvs_up{job="sunpower"}
```

```promql
sum by (bank) (sunpower_inverter_usable{job="sunpower"})
```

For usable AC watts, filter the **flag** with `== 1`. The `and` operator alone tests label membership and would also accept false flags. The provisioned dashboard adds collector-health and poll-time checks.

```promql
sum(
  1000 * sunpower_inverter_power_kw{job="sunpower"}
    and on(job,instance,serial)
      (sunpower_inverter_usable{job="sunpower"} == 1)
)
```

Find the oldest known reports. A missing timestamp will have no age series. Use the status panel to catch those records.

```promql
topk(10, sunpower_inverter_report_age_seconds{job="sunpower"})
```

Repeat with **Solar history** to check remote write. Do not add production-meter power to inverter power. Never treat a signed net-import channel as gross household load without verifying CT direction, storage charge/discharge, and the meter’s position in the circuit.

## Diagnosis

| Symptom | What to check first |
| --- | --- |
| Pi loses SSH when the service cable is connected | Use a local console. Inspect `ip route` and NetworkManager’s never-default and DNS settings. Restore household access on the other interface. |
| PVS6 unreachable or responds with HTML | Confirm LAN1 vs WAN, the adapter, the current IP, compatible firmware, and the explicitly bound interface. For intermittent AP failures use wired LAN1. |
| Collector answers but `sunpower_pvs_up` is 0 | Check `sudo journalctl -u sunpower-revival -n 40`, clock, reachability, malformed inventories, and duplicate serials. Probe from the Pi with the same interface settings. |
| Grafana exporter DOWN or no data | Check for a reserved LAN IP change, localhost-only binding, firewall rules, or a target using a hostname that containers cannot resolve. Test `/metrics` from the monitoring host. |
| Current values work but history stays empty | Check remote write logs, VictoriaMetrics disk space, datasource URL, and clock agreement. Allow at least two scrapes after startup. |
| Docker reports a port conflict | Stop the other mode. Inspect existing listeners before changing an unrelated service. The supplied links and checker expect 127.0.0.1 port 3000. |
| HTTP 411 or an ambiguous add | Confirm explicit JSON bodies and the local specification. Inspect operation progress and detailed inventory before attempting another write. |
| Fewer configured than installed | Compare physical serials, replacement history, discovered-only entries, and attempted claims. Verify daylight conditions and PLC continuity with an installer. |
| Some or all modules show Error at dusk | Repeat in stable daylight. The absence of telemetry is insufficient evidence of hardware failure. |
| Many old readings in one bank | Compare report ages, historical energy increments, independent production, and load timing over multiple days. Check a comparable unaffected bank before attributing a cause. |
| All ages negative or implausibly large | Compare `date -u`, NTP, and the gateway’s `DATATIME`. Do not compensate by silently widening the cutoff. |
| Monitors disagree | Match units, coverage, sample times, CT placement, and meter type. An independent meter may cover panels missing from the inverter sum. |

## Archives and backups

Raw storage is **off by default**. For forensic work, uncomment `ARCHIVE_DIR=/var/lib/sunpower-revival/archive` in the Pi environment file and restart. A successful poll saves its original private response using UTC paths.

```text
YYYY/YYYYMM/YYYYMMDD/YYYYMMDD_HHMMSS.txt
```

At 30 seconds per poll this is up to 2,880 files a day. A 30 KiB response takes about 84 MiB per day before filesystem overhead. There is no automatic pruning of these raw files. Prefer persistent external storage, monitor free space, and arrange a verified private backup and retention policy before enabling. Archive failures appear in the service journal independently of scrape health.

The Compose configuration requests 12 months in VictoriaMetrics. Prometheus uses its own default retention. Neither is an independent backup. Keep the Git revision, Pi environment, mappings, passwords, and inventories privately. For a small installation, stop the stack with `python3 stack.py live down` and use your host’s volume backup process on `sunpower-live_history`, `sunpower-live_recent`, and `sunpower-live_grafana`. Verify recovery on an isolated copy. Restart with `python3 stack.py live up`. Avoid volume deletion or pruning when the stack is down.
