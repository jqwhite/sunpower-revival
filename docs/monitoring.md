# 3. From inventory to Grafana

[Home](../README.md) · Previous — [Commissioning](commissioning.md) · Next — [Operations](operations.md)

The collector runs directly on the Pi so it can bind to the dedicated service interface. Prometheus, VictoriaMetrics, and Grafana run together on one monitoring host. They need no route to the PVS6. Use the Pi’s **ordinary LAN address** as the Prometheus target.

| Component | Initiates a connection to | What crosses it |
| --- | --- | --- |
| Pi collector | PVS6 service address on TCP 80 | One detailed inventory GET every 30 seconds |
| Prometheus | Pi LAN address on TCP 9101 | `/metrics`, with a 15-second scrape timeout |
| Prometheus | VictoriaMetrics on TCP 8428 | Remote write to `/api/v1/write` |
| Grafana | VictoriaMetrics on 8428 and Prometheus on 9090 | Prometheus-compatible queries and live health |
| Your browser | Loopback on TCP 3000 | Grafana login and dashboard |

## Install on the Pi

Run from the repository root on a Pi with systemd. Verify `python3 pvs.py table` first using the correct `PVS_IFACE` and `PVS_IP`. Stop any old test pollers to avoid duplicate requests. Do not start a second exporter on the same port.

```sh
ip -br address
sudo install -d -m 755 /opt/sunpower-revival /etc/sunpower-revival
sudo install -m 644 pvs.py /opt/sunpower-revival/pvs.py
sudo install -m 644 deploy/systemd/sunpower-revival.service /etc/systemd/system/
if ! sudo test -f /etc/sunpower-revival/exporter.env; then
  sudo install -m 600 deploy/exporter.env.example /etc/sunpower-revival/exporter.env
fi
sudoedit /etc/sunpower-revival/exporter.env
```

Edit the file on the Pi. Replace the example `LISTEN` address with the IPv4 address reserved for the Pi on **your LAN**. The unedited template listens on loopback for safety. For an installer AP, change the first two lines to match stage 1. Shell exports in your terminal do not configure a systemd service.

```ini
PVS_IP=172.27.153.1
PVS_IFACE=eth0
LISTEN=192.168.1.42
FRESH_SECONDS=300
```

The exporter is unauthenticated and exposes serials and any location labels you set. Use a trusted network and limit inbound TCP 9101 to the monitoring host with your existing firewall or VLAN policy. Keep the service network isolated. Never forward this port through the router.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now sunpower-revival.service
systemctl status --no-pager sunpower-revival.service
sudo journalctl -u sunpower-revival.service -n 30 --no-pager
```

After the first poll, test from the **monitoring host**. Substitute your actual address. Use this same shell for the live startup below.

```sh
PI_LAN_IP=192.168.1.42
curl --noproxy '*' -fsS --max-time 5 "http://$PI_LAN_IP:9101/metrics" \
  | grep '^sunpower_pvs_'
```

Expect `sunpower_pvs_up 1`, `sunpower_pvs_demo 0`, and `sunpower_pvs_inverters` equal to your configured count. An HTTP 200 alone is insufficient. A failed PVS poll can return a healthy exporter with `sunpower_pvs_up 0`.

## Start the monitoring host

Use a current Docker installation with Compose v2 or later, Python 3.9+, curl, and a clean copy of this repository. Check the Docker service is running with `docker info` and the plugin with `docker compose version`. Ensure the monitoring host stays awake. Allow outbound access for image pulls on first launch. Run the commands as the same trusted user each time.

First try the [demo](../README.md#try-it-without-a-pvs6) if desired. Stop it with `python3 stack.py demo down`. Free port 3000 before launching the live stack. From the repository root run the following.

```sh
python3 stack.py live config "$PI_LAN_IP"
python3 stack.py live up "$PI_LAN_IP"
cat .local/live/admin-password
```

The helper accepts private LAN IPv4 addresses and adds port 9101. Use a reserved IP because multicast `.local` names do not always resolve inside containers. It creates the target and a random password under `.local/live/`. Compose uses project names `sunpower-live` and `sunpower-demo` with separate data volumes. Only the demo profile starts a synthetic exporter. The stack pins the images by version and digest.

On success, open [the dashboard](http://127.0.0.1:3000/d/sunpower-revival) and sign in as `admin`. Look for **LIVE / UP / OK**. The data sources and dashboard appear automatically. For a headless host, use an SSH tunnel from your workstation, replacing the destination with your own.

```sh
ssh -N -L 13000:127.0.0.1:3000 your-user@monitor-host
```

Then open [Grafana through the tunnel](http://127.0.0.1:13000/d/sunpower-revival). Leave SSH connected. The internal databases have no published ports.

## What success means

1. **Source** reads LIVE. **Exporter** reports UP. **PVS6** reports OK. The dashboard checks the collector separately from the supervisor.
2. **Configured** matches the Pi’s table and the inventory you saved. Count only confirmed devices. Investigate missing modules separately.
3. **Included** is the number of configured inverters with usable reports. With no usable reports, power shows **No data**. A reported 0 W can still count as included.
4. In steady sunlight, compare the observed sum with a separately validated production meter over several minutes. Confirm that partial coverage, clouds, and timestamp offsets explain any expected differences. [Interpret the panels](operations.md).
5. Reboot the Pi when convenient, then run `python3 stack.py live check`. Check again after a monitoring-host restart. Docker must start on boot, or on login for some desktop setups.

## Manage the stack

```sh
python3 stack.py live check
python3 stack.py live logs
python3 stack.py live down
python3 stack.py live up
```

Run these separately as needed. `down` preserves named volumes. `up` reuses the saved target unless you specify a replacement address. Use `demo` in place of `live` for the test stack. Stop one mode before starting the other. If a check fails, the containers remain available for diagnosis.

Keep `.local/` private and backed up. The password file supplies the initial Grafana admin password and authenticates the verification script. If you change it in Grafana, update the corresponding local file with permissions 0600. Changing only the file cannot reset an existing Grafana database. Users with Docker administrator access can inspect container environment variables. Avoid posting command output, expanded Compose configuration, or raw logs.

## Using existing services

The field deployment used a Pi for collection, another for Prometheus plus VictoriaMetrics, and a third for Grafana. The supplied stack consolidates the last two roles. An experienced operator can retain separate hosts.

1. Install the collector from this checkout on the PVS-facing Pi, or compare your metric contract against [operations](operations.md#metric-reference). The public dashboard requires the new `usable`, `pvs_demo`, `pvs_last_poll_timestamp_seconds`, and inventory gauges. It is not a drop-in dashboard for every older exporter.
2. Merge a job like the one below into the **existing** `scrape_configs`. Replace the example IP. Keep a single target for this dashboard. Merge the remote write entry only if absent, replacing the destination with your protected VictoriaMetrics address. Do not overwrite unrelated jobs.

```yaml
scrape_configs:
  - job_name: sunpower
    scrape_interval: 30s
    scrape_timeout: 15s
    static_configs:
      - targets: ["192.168.1.42:9101"]
remote_write:
  - url: http://127.0.0.1:8428/api/v1/write
```

3. Validate with `promtool check config /path/to/prometheus.yml`, reload the service, and confirm `up{job="sunpower"}` is 1. Check the same query in VictoriaMetrics. On separate hosts, restrict database access to the required peers.
4. Adapt the URLs in [the data sources](../deploy/grafana/provisioning/datasources/solar.yml) for addresses reachable **from the Grafana server**. Preserve the UIDs `solar-scrape` and `solar-history`. Omit `isDefault: true` if you have a default. Install the file in your Grafana provisioning directory under `datasources/`.
5. Use [the dashboard provider](../deploy/grafana/provisioning/dashboards/solar.yml) with a readable local path and copy [the dashboard JSON](../deploy/grafana/dashboards/sunpower.json) there, or import the JSON using Grafana’s dashboard import page after configuring both data sources. Reload provisioning or restart Grafana. Check dashboard compatibility first if you run an older major version.

Never point a Grafana Prometheus data source at port 9101. That endpoint serves metric samples. Grafana needs the query API of the time-series database.
