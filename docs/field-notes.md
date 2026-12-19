# What worked in the field

[Home](../README.md) · [Commissioning](commissioning.md) · [Troubleshooting](operations.md#diagnosis)

## Evidence and revisions

The reference installation had 36 AC modules on four branch circuits. Earlier documentation was a dated snapshot. Using its count as the final result would lose two later replacements.

| Stage | Evidence | Implication |
| --- | --- | --- |
| Replacement PVS5x | Local access worked on build 306. Discovery found no SolarBridge microinverters. | We did not establish why. Local API access and successful discovery are different tests. |
| PVS6 recovery, June 2026 | Hardware revision 6.02 arrived on 2022.5 build 9830. The recovery used 2024.6 build 61707 and local DL_CGI specification 2.3.1. | The observed combination is a reference point. The experiment did not establish a minimum firmware version. |
| June 14, evening | 34 discovered inverters were claimed individually. All 34 reported Working and nonzero power together. Their sum was 1.3266 kW. | The first successful inventory represented 34 of 36 physical modules. |
| June 15, dawn | The installer Wi-Fi path remained up overnight. The 34 reported 0.2875 kW together. | A low reading can be valid. Later AP interruptions still motivated a wired service connection. |
| Subsequent replacements | Two candidates appeared as Discovered. A script counted every listed serial as configured. An operation could also report success without a corresponding configured record. | Separate discovery, claim progress, inventory confirmation, and actual reporting. |
| Late June and July | The inventory reached 36 configured inverters. The detailed list contained 39 records, including the supervisor and two meters. The collector used a Cable Matters adapter on the service link. | Count inverters separately. Track which serial is installed in each position. |
| December read-only check | The running Prometheus and VictoriaMetrics services had a 36-inverter inventory, with 31 Type D and five Type C records in the sampled series. The scrape interval was 30 seconds with a 15-second timeout. | The public example handles both models and separates polling from scraping. A single count says nothing about simultaneous fresh production. |

## Lessons that affected the design

- **Network path.** The initial Pi used Ethernet for household access and Wi-Fi for the PVS6. Later, a dedicated wired service path used `172.27.153.1`. A generic instruction to bind all requests to `wlan0` would break that configuration.
- **Timing.** Groups of devices updated about 15 seconds apart during one run. An individual inverter could take about 150 seconds to update, and some took much longer. A 30-second poll is a view of a cache. The public five-minute default matches the observed monitoring threshold. Treat changes to this threshold as a change to the definition of coverage.
- **Power and PLC.** A cached nonzero reading beside an error was common. A cumulative energy counter sometimes advanced despite unreliable reporting. The AC system can generate while its power-line communications are impaired.
- **Cross-check.** One field comparison gave roughly 0.94 kW from the inverter sum and around 0.96 kW on an independent battery-system display. A separate CT channel near 1.23 kW was consistent with net import at a 2.19 kW load. A production channel reading zero warranted separate validation. These observations do not calibrate anyone else’s meters.
- **Mapping.** The branch sizes were 10, 10, 10, and 6. Seven logical display banks grouped roof positions differently. Some assignments were inferred. Keep bank, breaker, original serial, replacement serial, and confidence as separate concepts.
- **Interference.** Changes in report age appeared to cluster by bank. EV charging was one hypothesis. There is insufficient evidence to attribute the problem to a charger or recommend a filter. Review timing and independent meter evidence before changing equipment.
- **Persistence.** An SSH session displaying diagnostics could fail while a second session stayed alive. Running under systemd makes collection independent of the terminal.

## Provenance

Jamie White set the objective, sourced equipment, conducted the field investigation, and directed the analysis. ChatGPT (Astra) assisted with implementation, debugging, and critique during the original project. An exact model build is unavailable for those sessions. OpenAI Codex (GPT-6) prepared this public reconstruction and tests.

The original private handoff, diagnostic scripts, follow-up installation records, and read-only aggregate monitoring checks informed the software. The exporter and dashboard here were rebuilt for a clean installation. They are not exports of a household service or Grafana database. This version keeps serial and physical positions stable across state changes, uses separate state gauges, and groups only current, valid reports in the power plots.

The field recovery predates the public helper. No new firmware upgrade, live commissioning POST, electrical operation, or replacement of a working deployment was performed to test this repository. The demo validates software behavior. Its time series cannot validate wiring, radio conditions, firmware compatibility, or PLC performance.

The original work included a guarded delete-and-readd experiment. It is excluded because it could remove a working device and was unnecessary for routine recovery. The earlier PVS5x proxy, original exporter, system-specific meter and battery installations, private layouts, vendor binaries, and account-specific troubleshooting are also outside the public installation path.

## References

### Hardware and local interface

- SunPower, [PVS6 installation instructions](https://usermanual.wiki/SunPower/529027-Z.Users-Manual-5990125.pdf) and [installation safety guidance](https://device.report/m/a1b7911f435bc8fbd51646f1f27657b6623d55a7b5279b0a6579053cbd172feb.pdf). Match the revision to the actual unit.
- SunPower, [Identifying New PVS6 Ethernet Connection Ports, 650368](https://manuals.plus/m/49a1080eca5193ea166f4f2a55654d9475fbde2183e5f9d451d0e49a7fbe40a5.pdf#page=4). The technical notification follows the quick-start guide.
- SunPower, [Updating PVS6 Firmware with a Laptop, 533592](https://device.report/m/9e84fd01479f63961dd9481e782023c09f46f7a3eb29bb0e16768752f0ee06da.pdf), May 9, 2019. The hardware documents above are third-party mirrors of manufacturer publications. Some mirrors restrict automated downloads. If a link fails, use the document number to request a copy from your installer.
- The reference supervisor’s own `/cgi-bin/swagger.json` and detailed device responses were the primary evidence for the local write contract. Check your own copy before using it.
- Dolf Starreveld, [PVS access and API notes](https://starreveld.com/techblog/pages/solar/pvs/access-and-api/), and [Sungazer connection guide](https://sungazer.readthedocs.io/en/stable/overview/connecting.html). Community observations on ports, DHCP, and differences across firmware.
- Scott Gruby, [Monitoring a SunPower solar system](https://blog.gruby.com/2020/04/28/monitoring-a-sunpower-solar-system.html), and Gino Ledesma, [sunpower-pvs-exporter](https://github.com/ginoledesma/sunpower-pvs-exporter). Background for the earlier PVS5x work. Neither package is required here.

### Software

- [Raspberry Pi setup](https://www.raspberrypi.com/documentation/computers/getting-started.html), [NetworkManager connection properties](https://networkmanager.dev/docs/api/latest/nm-settings-nmcli.html), and [curl interface selection](https://curl.se/docs/manpage.html#--interface).
- [Docker Compose installation](https://docs.docker.com/compose/install/) and [port publishing](https://docs.docker.com/engine/network/port-publishing/).
- [Prometheus configuration](https://prometheus.io/docs/prometheus/latest/configuration/configuration/) and [PromQL matching operators](https://prometheus.io/docs/prometheus/latest/querying/operators/).
- [Single-node VictoriaMetrics](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/), [Grafana Docker installation](https://grafana.com/docs/grafana/latest/setup-grafana/installation/docker/), and [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/).
