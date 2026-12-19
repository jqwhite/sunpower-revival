# 1. From a listing to a readable PVS6

[Home](../README.md) · Next — [Commissioning](commissioning.md)

## Before buying

This route is for a legacy SunPower AC-module array with SolarBridge microinverters. A PVS6 is the supervisor that collects their reports over the AC conductors. A working Ethernet connection to the supervisor proves nothing about that second communication path.

1. Find the original installation drawing, inverter labels, and any replacement records. Count physical modules. Save original and current serials separately. The field installation used SPR-X22-360-D-AC modules and MI-C-320-US208/240-10 microinverters. Confirm your own models.
2. For an eBay or surplus unit, request private photographs of the model plate, hardware revision, ports, housing, mounting hardware, terminals, and evidence of operation. Ask for the current software build, whether it was previously commissioned, and whether the seller can provide the authorized installer-network details. Keep identifiers out of listings and public issues.
3. Prefer a return window long enough for an electrician to install and test it. Confirm lawful transfer and resolve any prior account or site association with the seller. Ask for proof of local inventory access if possible. An untested unit or different firmware is a compatibility risk.
4. Check for damage, water ingress, missing covers, missing leads, or blocked service ports. Verify which connectors are actually present. A listing marked “PVS6” alone does not identify the port arrangement.

| Item | Purpose |
| --- | --- |
| Compatible PVS6, mounting hardware, and appropriate protection | Have a qualified installer confirm suitability for the site and the existing PV circuits. |
| Accessible LAN1 service lead and Ethernet patch cable | Dedicated, point-to-point connection to the collector. |
| Compatible USB Ethernet adapter if LAN1 is USB | SunPower note 650368 lists the Cable Matters 202023 and Plugable USB2-E1000 for the affected PVS6 models. Check the port markings and guide for your revision. |
| Raspberry Pi, reliable PSU, storage, and two network interfaces | One for LAN1, one for the normal LAN. A Zero W requires its own USB Ethernet hardware or equivalent. The adapter at the PVS6 is a separate device. |
| Always-on host with persistent disk for the monitoring services | A 64-bit Linux host on the LAN is a straightforward choice. Docker Desktop also works as a deployment option. Use SSD storage for sustained database writes. |
| Optional current transformers (CTs) and independent production reference | Additional checks on aggregate readings. Panel-level monitoring can start without CT values. |

**Electrical work stops here for an unqualified reader.** Give the installer the matching [manufacturer instructions](field-notes.md#references). Ask them to verify the power supply, enclosure, branch layout, PLC path, CT assignment and orientation if fitted, and access to LAN1. The service cable should be usable without opening an energized enclosure. Do not power a loose unit with improvised wiring, manipulate live CTs, or work on roof equipment for this procedure.

## Prepare the Pi

Use [Raspberry Pi Imager](https://www.raspberrypi.com/software/) to write a current Raspberry Pi OS Lite suitable for your model. Choose a hostname, a personal login, and your normal LAN Wi-Fi. Enable SSH with your own public key if needed. Use a local console when changing the interface that carries your SSH connection.

On the Pi, with normal LAN access, install the tools and check the clock.

```sh
sudo apt update
sudo apt install -y python3 curl jq git ca-certificates
python3 --version
nmcli device status
ip -br address
ip route
timedatectl status
date -u
```

Use Python 3.9 or newer. The examples below assume NetworkManager and the device names `eth0` and `wlan0`. Substitute what `nmcli` actually shows. Reserve a **normal LAN** IPv4 address for the Pi in your router. A DHCP reservation is sufficient. Do not create an internet port forward.

Use a clean copy of this repository on the Pi and on the monitoring host. After publication you can clone it from the GitHub **Code** menu. Before publication, run this from a committed checkout on your workstation, substituting a verified SSH destination. The tar stream contains tracked files only. Use a fresh destination directory.

```sh
PI='your-user@your-pi.local'
git archive --prefix=sunpower-revival/ HEAD | ssh "$PI" 'tar -xf - -C "$HOME"'
```

Start subsequent Pi commands from `cd ~/sunpower-revival`. If using the release ZIP instead, extract it and enter the directory containing `pvs.py`.

## Choose one service connection

| Connection | Pi interface for PVS6 | Service address observed | Normal LAN |
| --- | --- | --- | --- |
| **Wired LAN1**, preferred for unattended use | `eth0` | `172.27.153.1` | `wlan0` or another adapter |
| Installer Wi-Fi, useful for the first setup | `wlan0` | `172.27.152.1` | `eth0` or another adapter |

These are service addresses observed on the reference unit. Use the local service subnet confirmed for your hardware. If the household LAN uses the same subnet, resolve the overlap first. Do not plug LAN1 into a household switch. Both networks may supply DHCP. Keep routing, internet sharing, and bridging between them disabled.

### Wired LAN1

Connect the Pi’s dedicated Ethernet adapter directly to the installer **LAN1 / Local Ethernet** lead. Older units have a physical Ethernet jack. Newer units can require an adapter on the PVS6 end. The customer WAN/LAN2 connection serves a different purpose. Do not displace a battery system or another device already using the port.

With SSH or a console on the normal LAN, create a profile for a **spare** Ethernet interface. Do this once. Do not repurpose an active management interface.

```sh
export PVS_IFACE=eth0 PVS_IP=172.27.153.1
sudo nmcli connection add type ethernet ifname "$PVS_IFACE" con-name pvs-service \
  ipv4.method auto ipv4.never-default yes ipv4.ignore-auto-dns yes \
  ipv6.method disabled connection.autoconnect yes connection.autoconnect-priority 50
sudo nmcli connection up pvs-service
```

Expect a dedicated address on `172.27.153.0/24`. If DHCP fails, confirm that LAN1 is correct and the adapter is supported. Only when the subnet is verified and the link is isolated, an unused static address on that subnet is an alternative. For example, on a two-device link with `.10` unused, set `ipv4.method manual ipv4.addresses 172.27.153.10/24` on this profile. Leave the gateway unset.

### Installer Wi-Fi

The initial commissioning used this route. The installer AP sometimes disappeared later. A Wi-Fi disconnect can look like an inverter outage. The wired service link avoids this dependency.

Keep the normal LAN on Ethernet. Use the authorized SSID and credential for your unit, supplied with it or by its installer. If the AP is unavailable, use the documented service procedure for that revision or use LAN1. No AP credentials are built into these scripts.

```sh
export PVS_IFACE=wlan0 PVS_IP=172.27.152.1
nmcli device wifi list ifname "$PVS_IFACE"
read -r -p 'Installer SSID: ' PVS_SSID
sudo nmcli --ask device wifi connect "$PVS_SSID" ifname "$PVS_IFACE" name pvs-ap
sudo nmcli connection modify pvs-ap ipv4.never-default yes ipv4.ignore-auto-dns yes \
  ipv6.method disabled connection.autoconnect yes
sudo nmcli connection up pvs-ap
```

## Check the local API

In a new shell, repeat the `export` line for the chosen connection. On the Pi, confirm the service route, normal default route, and time synchronization. No special route on the household router is required.

```sh
ip -br address show "$PVS_IFACE"
ip route get "$PVS_IP"
ip route show default
timedatectl show -p NTPSynchronized
umask 077
mkdir -p .local/inspection
BASE="http://$PVS_IP/cgi-bin/dl_cgi"
curl -q --noproxy '*' --interface "if!$PVS_IFACE" -fsS --max-time 20 \
  "$BASE/devices/list?detailed=true" -o .local/inspection/received.json
jq 'if type == "array" then . else (.devices // .DEVICES // .items) end
    | group_by(.DEVICE_TYPE) | map({kind: .[0].DEVICE_TYPE, count: length})' \
    .local/inspection/received.json
python3 pvs.py table
```

The service route must use the PVS-facing interface. The default route must still use your normal LAN. Confirm the computer clock agrees with UTC. A supervisor-only inventory is plausible on an uncommissioned unit. A device count can include meters and discovered candidates. Check the actual serials privately.

**Stop on a login page, authorization error, or unreadable response.** Recheck the service port, route, and model. Follow the supported access process for that firmware. This project does not implement authenticated APIs. If the unit already reports the right inverters, go to [monitoring](monitoring.md). Otherwise continue to [commissioning](commissioning.md).
