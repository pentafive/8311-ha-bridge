<p align="center">
  <img src="https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/logo.png" alt="8311 HA Bridge">
</p>

<p align="center">
  <a href="https://www.home-assistant.io/integrations/marketplace"><img src="https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg" alt="Home Assistant Marketplace"></a>
  <a href="https://github.com/pentafive/8311-ha-bridge/releases"><img src="https://img.shields.io/github/v/release/pentafive/8311-ha-bridge" alt="GitHub Release"></a>
  <a href="https://github.com/pentafive/8311-ha-bridge/blob/main/LICENSE"><img src="https://img.shields.io/github/license/pentafive/8311-ha-bridge" alt="License"></a>
  <a href="https://buymeacoffee.com/pentafive"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support-FFDD00?logo=buymeacoffee&logoColor=black" alt="Buy Me a Coffee"></a>
</p>

Monitor your XGS-PON fiber ONU running [8311 community firmware](https://github.com/up-n-atom/8311) directly in Home Assistant. Track optical power levels, temperatures, link status, and more.

## Features

- **Real-time Fiber Monitoring** - RX/TX optical power, voltage, laser bias current
- **Fiber Traffic Counters** - GEM port downstream/upstream bytes, key error tracking
- **Temperature Tracking** - Optic module and CPU temperatures
- **Link Status** - PON state with detailed status codes, PON alarm detection (LOS/LODS/LOF)
- **Device Information** - Vendor, part number, firmware bank, PON mode, OLT vendor
- **System Monitoring** - CPU load, memory usage, ONU uptime
- **Warnings** - Optical Warning when the module leaves its own limits, and a count of fiber link drops
- **Health Monitoring** - Rolling availability, error tracking, SSH reconnection counting, ONU reboot detection
- **Restart Button** - Reboot the ONU from Home Assistant. Disabled by default; enable it from the device page, or with `RESTART_BUTTON_ENABLED` for the Docker bridge. Your fiber internet drops for about two minutes
- **Two Deployment Options** - Native Home Assistant integration or Docker/MQTT bridge

## Supported Hardware

This integration works with any XGS-PON ONU running **8311 community firmware**, including:
- BFW Solutions WAS-110
- Potron Technology GP7001X
- Other devices supported by [8311 firmware](https://github.com/up-n-atom/8311)

## Installation

### Option 1: Home Assistant Integration (Recommended)

<!-- ha-marketplace:exclude-start -->
Install it from the Home Assistant Marketplace:

1. Open **Settings → Marketplace** (Home Assistant 2026.11 or newer; on older versions, open **HACS**)
2. Search for "8311 ONU Monitor" and install it
3. Restart Home Assistant if asked (HACS always needs a restart)

Then set it up:
<!-- ha-marketplace:exclude-end -->

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for "8311 ONU Monitor" and configure

### Option 2: Docker/MQTT Bridge (standalone alternative)

For users who prefer container deployment or need MQTT-based integration:

1. **Clone the repository:**
    ```bash
    git clone https://github.com/pentafive/8311-ha-bridge.git
    cd 8311-ha-bridge
    ```

2. **Configure:** Copy `.env.example` to `.env` and edit:
    ```bash
    cp .env.example .env
    nano .env
    ```

3. **Run with Docker Compose:**
    ```bash
    docker compose up -d --build
    ```

See [Alternative Deployments](https://github.com/pentafive/8311-ha-bridge/wiki/Alternative-Deployments) for systemd, Proxmox LXC, Synology, and Kubernetes options.

## Sensors

![Sensors List](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/sensors-list.png)
![Diagnostic Sensors](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/sensors-diagnostic.png)

| Category | Sensors |
|----------|---------|
| **Optical** | RX Power (dBm/mW), TX Power (dBm/mW), Voltage, TX Bias Current, Optical Warning |
| **Temperature** | Optic Temperature, CPU0 Temperature, CPU1 Temperature |
| **Network** | PON Link Status, SSH Connection, PON Alarms (LOS/LODS/LOF), Ethernet Speed, PON State, PON Link Drops |
| **Fiber Traffic** | GEM Downstream (bytes), GEM Upstream (bytes), GEM Key Errors |
| **Device Info** | Vendor, Part Number, Hardware Revision, PON Mode, Firmware Bank, Firmware Version, Standby Firmware Version, ISP, Module Type, OLT Vendor |
| **System** | ONU Uptime, Memory Usage, Memory Used, CPU Load (1m/5m/15m) |
| **Diagnostics** | GPON Serial, PON Vendor ID, GTC BIP Errors, GTC FEC Corrected/Uncorrected, LODS Events |
| **Health Monitoring** | Consecutive Errors, SSH Reconnections, Error Rate, Total Updates, Availability %, ONU Reboot Count, Last Reboot Detected |
| **Controls** | Restart (disabled by default) |

## Configuration

### Home Assistant Integration

Configure via the UI - no YAML required:
- **Host** - IP address of your ONU (usually `192.168.11.1`)
- **Username** - SSH username (usually `root`)
- **Password** - SSH password (if required)
- **Port** - SSH port (usually `22`)
- **Scan Interval** - Update frequency (10-300 seconds)

To change the address or login later, open the integration's menu (⋮) and select **Reconfigure**. Your sensors and their history are kept.

### Docker Bridge

All configuration via environment variables. See `.env.example` for the full list.

| Variable | Description | Default |
|----------|-------------|---------|
| `WAS_110_HOST` | ONU IP address | `192.168.11.1` |
| `WAS_110_PASS` | SSH password | `""` |
| `HA_MQTT_BROKER` | MQTT broker host | `homeassistant.local` |
| `HA_MQTT_USER` | MQTT user | `8311-ha-bridge` |
| `HA_MQTT_PASS` | MQTT password. If empty, the bridge connects without a login | `""` |
| `POLL_INTERVAL_SECONDS` | Seconds between polls | `60` |
| `RESTART_BUTTON_ENABLED` | Add a button that reboots the ONU. Anyone who can publish to your MQTT broker can then reboot it too | `False` |

The bridge has the same sensors as the integration, plus Bridge Uptime.

## Documentation

📚 **[Full Documentation Wiki](https://github.com/pentafive/8311-ha-bridge/wiki)**

- [Home](https://github.com/pentafive/8311-ha-bridge/wiki/Home) - Overview and quick start
- [KPI Reference](https://github.com/pentafive/8311-ha-bridge/wiki/KPI-Reference) - What each sensor means and what is normal
- [UCG-Fiber Setup](https://github.com/pentafive/8311-ha-bridge/wiki/UCG-Fiber-Setup) - UniFi gateway configuration
- [Dashboard Examples](https://github.com/pentafive/8311-ha-bridge/wiki/Dashboard-Examples) - Lovelace configs with screenshots
- [Troubleshooting](https://github.com/pentafive/8311-ha-bridge/wiki/Troubleshooting) - Common issues and solutions
- [Alternative Deployments](https://github.com/pentafive/8311-ha-bridge/wiki/Alternative-Deployments) - systemd, Proxmox, Synology, k8s

## Requirements

- **ONU Device** - Any XGS-PON ONU with [8311 community firmware](https://github.com/up-n-atom/8311)
- **SSH Access** - SSH enabled on the ONU (default: `root@192.168.11.1`)
- **Network Access** - Home Assistant or the Docker host has to reach the ONU's address. On a UniFi gateway this takes one [static route](https://github.com/pentafive/8311-ha-bridge/wiki/UCG-Fiber-Setup)
- **Home Assistant** - 2024.12 or newer (for the integration)

### For Docker Bridge Only
- **MQTT Broker** - Mosquitto or compatible broker
- **MQTT Integration** - Home Assistant MQTT integration with discovery enabled

## Technical Details

### Data Sources

Both versions read from multiple sources on the ONU:

1. **EEPROM51** - Real-time optical diagnostics (power, temperature, voltage)
2. **EEPROM50** - Static device information (vendor, serial, part number)
3. **sysfs** - CPU temperatures, ethernet speed
4. **8311 shell** - PON status, firmware bank, GTC counters
5. **UCI config** - PON mode, GPON serial, vendor ID
6. **pontop** - PON alarms, GEM port traffic counters
7. **OMCI** - OLT vendor identification (ME 131)
8. **/proc** - System uptime, memory usage, CPU load

## Version History

See [CHANGELOG.md](CHANGELOG.md) for full release history.

| Version | Type | Description |
|---------|------|-------------|
| 2.5.0 | Integration | Reconfigure |
| 2.4.0 | Both | One failed poll no longer makes the sensors unavailable. Docker bridge: same sensors as the integration, optional Restart button |
| 2.3.0 | Integration | Restart button, fiber link drop counter, optical warnings, firmware versions, one failed reading no longer spoils a poll |
| 2.2.1 | Integration | Configure dialog fix, last-reboot timestamp fix, 30 s command timeout, Marketplace metadata |
| 2.2.0 | Integration | SSH leak complete fix, PON alarms, GEM traffic, OLT vendor, CPU load |
| 2.1.0 | Both | Health monitoring sensors, SSH leak fix, MQTT LWT |
| 2.0.0 | Integration | Native Home Assistant integration |
| 1.0.x | Docker | MQTT bridge for container deployment |

## Support

If you find this integration useful:
- [Buy Me a Coffee](https://buymeacoffee.com/pentafive) — Support development of this and other HA integrations

## License

Apache License 2.0 - see [LICENSE](LICENSE) for details.

## Acknowledgements

- **[8311 Community](https://github.com/up-n-atom/8311)** - Firmware and documentation
- **[PON Wiki](https://pon.wiki/)** - Comprehensive XGS-PON resources
- **[Home Assistant](https://www.home-assistant.io/)** - Home automation platform
- **[@Felaros](https://github.com/Felaros)** - Docker improvements in v1.0.2

## Resources

- [8311 Community GitHub](https://github.com/up-n-atom/8311)
- [8311 Community Discord](https://discord.pon.wiki)
- [PON Wiki - WAS-110](https://pon.wiki/xgs-pon/ont/bfw-solutions/was-110/)
- [Home Assistant MQTT Integration](https://www.home-assistant.io/integrations/mqtt/)
