![8311 HA Bridge](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/logo.png)

# 8311 HA Bridge Wiki

Welcome to the 8311 HA Bridge wiki - documentation for monitoring your XGS-PON ONU running [8311 community firmware](https://github.com/up-n-atom/8311) with Home Assistant.

## Quick Links

- [[KPI-Reference]] - Understanding each metric and what to look for
- [[UCG-Fiber-Setup]] - UniFi gateway configuration
- [[Troubleshooting]] - Common issues and solutions
- [[Alternative-Deployments]] - systemd, Proxmox, Synology, etc.
- [[Dashboard-Examples]] - Home Assistant dashboard configs

## Overview

8311 HA Bridge monitors your XGS-PON ONU in Home Assistant:

**Optical Metrics:**
- RX/TX Power (dBm and mW)
- Voltage and TX Bias Current
- Optic Temperature
- Optical Warning when a value leaves the module's own limits

**Fiber Traffic:**
- GEM Downstream/Upstream (bytes)
- GEM Key Errors

**System Health:**
- CPU Temperatures (CPU0, CPU1)
- CPU Load (1m, 5m, 15m)
- Memory Usage (% and kB)
- ONU Uptime

**Network Status:**
- PON Link Status with state codes
- PON Alarms (LOS, LODS, LOF detection)
- PON State (O5.1 Associated, etc.)
- Ethernet Speed (10Gbps)
- PON Link Drops
- SSH Connection Health

**Device Info:**
- ISP Detection (AT&T, Frontier, Bell Canada, etc.)
- OLT Vendor (ISP equipment identification)
- Vendor, Part Number, Hardware Revision
- Module Type (potron, bfw)
- PON Mode (XGS-PON)
- Active Firmware Bank, Firmware Version, Standby Firmware Version

**Diagnostics:**
- GTC BIP Errors
- GTC FEC Corrected/Uncorrected
- LODS Events
- GPON Serial, PON Vendor ID

**Monitoring Health:**
- Availability, Error Rate, Consecutive Errors, SSH Reconnections, Total Updates
- ONU Reboot Count, Last Reboot Detected

**Control:**
- Restart button for the ONU (off by default)

## Supported Hardware

Works with any ONU running **8311 community firmware**:
- BFW Solutions WAS-110
- Potron Technology GP7001X
- Other [8311-compatible devices](https://github.com/up-n-atom/8311)

## Installation Options

### Option 1: Home Assistant Integration (Recommended)

Native Home Assistant integration with UI configuration:

1. Open **Settings → Marketplace** (Home Assistant 2026.11 or newer; on older versions, open **HACS**)
2. Search for "8311 ONU Monitor" and install it
3. Restart Home Assistant if asked (HACS always needs a restart)
4. Add the integration via Settings → Devices & Services

Requires Home Assistant 2024.12 or newer.

### Option 2: Docker/MQTT Bridge

Container deployment with MQTT auto-discovery:

1. Clone repo and configure `.env`
2. Run `docker compose up -d --build`
3. Sensors auto-discover in Home Assistant

Both options have the same sensors.

See [README](https://github.com/pentafive/8311-ha-bridge#readme) for detailed instructions.

## Screenshots

### Dashboard

![Dashboard](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/dashboard-main.png)

### Sensors

| Sensors | Diagnostics |
|---------|-------------|
| ![Sensors](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/sensors-list.png) | ![Diagnostics](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/sensors-diagnostic.png) |

## Getting Started

1. Install [8311 community firmware](https://github.com/up-n-atom/8311) on your ONU
2. Make sure Home Assistant or the Docker host can reach the ONU at 192.168.11.1. On a UniFi gateway this takes one static route: see [[UCG-Fiber-Setup]]
3. Choose the Home Assistant integration or the Docker deployment
4. Sensors appear automatically in Home Assistant

## Contributing

Found a solution? Add it to the wiki! Common contributions:

- Router/gateway setup guides
- Dashboard configurations
- Troubleshooting tips
- Alternative deployment methods
