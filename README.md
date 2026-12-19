# SunPower Revival

**Restore local, panel-level monitoring on a legacy SunPower array with a used PVS6, a Raspberry Pi, and Grafana.**

A PVS6 can return yesterday’s power beside an inverter marked `Error`. A dashboard that simply adds the power fields can show production that nobody measured today. This project pairs each reading with its state and report time, and shows how many panels contribute to every total.

The field installation started with a failed PVS5x and 36 SolarBridge microinverters. A replacement PVS6 initially reported 34. Later, all 36 appeared in the configured inventory. The number reporting usable power varies. [Read the recovery record](docs/field-notes.md) for the hardware, failed attempts, and corrections.

## Try it without a PVS6

From the root of this checkout, run Python 3.9 or newer. The first command uses only the standard library.

```sh
python3 pvs.py table --demo
```

To open the full dashboard, start a current [Docker Engine or Docker Desktop with Compose](https://docs.docker.com/compose/install/). Allow time for the first image download and two scrape cycles.

```sh
python3 stack.py demo up
cat .local/demo/admin-password
```

Open [SunPower · Panel monitoring](http://127.0.0.1:3000/d/sunpower-revival) on that computer. Sign in as `admin` with the password printed by `cat`. If Grafana opens its home page, follow the link again or open **Dashboards → Solar**. The startup check tests both data sources and every panel query. Allow a few minutes for lines to develop.

| Demo reading | Expected result |
| --- | --- |
| Source, exporter, and PVS6 | DEMO, UP, and OK |
| Configured / included | 6 / 3. A seventh inverter is only discovered. |
| Observed power | 245 W + 180 W + 0 W = **425 W** |
| Excluded | 295 W stale, 121 W in error, and one missing reading |
| Independent production meter | 570 W, shown separately |

The demo uses synthetic values and refreshes their timestamps. It never contacts an inverter or a PVS6. Stop it before starting live monitoring. This releases port 3000 and preserves the demo volumes.

```sh
python3 stack.py demo down
```

## Start from a used PVS6

| Stage | What to do | Move on when |
| --- | --- | --- |
| 1 | [Check the listing, hardware, and network](docs/hardware.md) | The Pi can read the device list while its normal LAN connection still works. |
| 2 | [Check firmware and commission if necessary](docs/commissioning.md) | Your serials are configured. You have saved an inventory and closed commissioning. |
| 3 | [Install the exporter and connect Grafana](docs/monitoring.md) | The dashboard says LIVE and agrees with the Pi’s inventory. |
| 4 | [Map modules, verify production, and maintain the system](docs/operations.md) | You can distinguish a silent panel, an unavailable collector, and measured zero. |

Already commissioned? Start with the [network check](docs/hardware.md#check-the-local-api) and skip directly to stage 3 if the inventory is correct. **Normal monitoring is read-only.** No firmware, cloud login, or commissioning script is needed to run the demo or read a compatible, commissioned unit.

## How the readings get to Grafana

```mermaid
flowchart TD
  A["SolarBridge microinverters"] -->|Power-line communication| B["PVS6"]
  M["Optional current transformers"] --> B
  B -->|Isolated service link| C["Pi collector · port 9101"]
  C -->|Scraped every 30 seconds| P["Prometheus"]
  P -->|Remote write| V["VictoriaMetrics"]
  P -->|Collector health| G["Grafana · port 3000"]
  V -->|Panel and meter history| G
```

The Pi needs one interface for the PVS6 and another for your LAN. One always-on Linux or macOS host can run the three monitoring services together. The original installation split those roles across multiple Pis. [Deployment notes](docs/monitoring.md#using-existing-services) cover that arrangement.

**Compatibility.** The field reference is a SunPower PVS6 hardware revision 6.02 running 2024.6 build 61707, with the local `dl_cgi` API and SolarBridge inverters. The public collector supports the observed Type C and Type D records. Other firmware, authentication schemes, and inverter families need separate validation. Local monitoring cannot restore manufacturer support, change cloud ownership, or repair faulty electrical equipment.

**Safety.** This is a software guide. A qualified solar electrician must handle mains wiring, roof work, current transformers, isolation, and work inside the enclosure. Arrange an accessible service lead. Never bridge the installer network to your household LAN or expose these services to the public internet.

## What is included

- [Read-only collector and diagnostic table](pvs.py), [optional commissioning tool](commission.py), and [deployment helper](stack.py).
- [Provisioned dashboard](deploy/grafana/dashboards/sunpower.json), [Compose file](compose.yaml), [Pi service](deploy/systemd/sunpower-revival.service), and [example layout](examples/layout.example.json).
- [Data definitions and troubleshooting](docs/operations.md), [field notes and references](docs/field-notes.md), and [test and contribution guide](CONTRIBUTING.md).

## Contributions and license

Jamie White requested and guided the work, carried out the physical recovery, and checked the field results. ChatGPT (Astra) helped implement and critique the original workflow. OpenAI Codex (GPT-6) reconstructed the public software, wrote the guide and tests, and checked the synthetic pipeline. The exact Astra build used in the earlier sessions was not recorded. [Provenance and limitations](docs/field-notes.md#provenance) distinguish observations from new code.

[MIT license](LICENSE) · Independent project. SunPower, SolarBridge, and other product names belong to their respective owners. No vendor firmware, installer software, private layouts, or live telemetry is distributed.
