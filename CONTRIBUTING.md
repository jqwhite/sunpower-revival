# Contributing and verifying a checkout

[Project guide](README.md) · [Field observations](docs/field-notes.md)

## Run the tests

Run from the repository root. The unit tests use synthetic records, mocked commissioning requests, temporary directories, and a loopback HTTP server. They never contact a PVS6.

```sh
python3 -m unittest discover -s tests -v
python3 pvs.py table --demo
```

For Docker Compose, validate the configuration, launch isolated services, and allow the startup check to finish. The first command prepares a private password file. The live configuration check in CI uses a placeholder target and never starts the live stack.

```sh
python3 stack.py demo config
python3 stack.py demo up
python3 stack.py demo check
python3 stack.py demo down
```

The [GitHub Actions workflow](.github/workflows/test.yml) also checks the Prometheus configuration and metric exposition using `promtool`. Publishing the repository enables the workflow if Actions is allowed for the account.

## Native end-to-end test

For an independent check without a Docker daemon, unpack release binaries for your OS and processor into separate directories outside this repository. Use official sources and verify the published checksums. The reference run used Python 3.9.6, [Prometheus 3.17.0](https://github.com/prometheus/prometheus/releases/tag/v3.17.0), [VictoriaMetrics 1.158.0](https://github.com/VictoriaMetrics/VictoriaMetrics/releases/tag/v1.158.0), and [Grafana 13.4.0](https://grafana.com/grafana/download/13.4.0) on macOS ARM64.

```sh
python3 tests/native_smoke.py \
  --prometheus-dir /path/to/prometheus-release \
  --victoriametrics /path/to/victoria-metrics-prod \
  --grafana-home /path/to/grafana-release
```

Give the first and third flags the directories containing `promtool` and `bin/grafana`, respectively. The test substitutes loopback addresses and temporary paths in the supplied provisioning files, validates them, starts four temporary processes, and queries both sources through Grafana. Allow about two minutes. The dashboard must show six configured inverters, three usable readings, 425 W, and a distinct zero-watt module. Temporary services and data are removed on exit. This test does not execute container entrypoints or a Pi systemd unit.

## Protect private installations

- Start with a new clone for contributions. Store raw responses, maps, operator notes, photos, and credentials outside the public tree or inside `.local/`. Never submit a real site file, gateway serial, installer SSID, MAC address, household hostname, password, or firmware archive.
- For bug reports include hardware revision, build, expected behavior, observed behavior, and a minimal **invented** JSON record that reproduces the issue. Use one consistent fake identifier per device. Never upload an unedited screenshot or device inventory.
- Keep commissioning separate from the collector. Include a no-write test for changes to commissioning and explain what should happen after a lost response. Do not automate destructive recovery.
- Keep the demo and public dashboard in sync. If panel IDs or expected values change, review `stack.py` and both test suites. Document changed metric names, units, and missing-data behavior.
- Review `git status --short`, `git diff --cached --check`, and `git diff --cached` before committing. Inspect the actual archive before sharing. Ignore patterns cannot protect a secret that has already been committed.

Contributions to the code and documentation use the [MIT license](LICENSE). Preserve attribution to prior work and identify which results came from hardware, a simulation, or an inference.
