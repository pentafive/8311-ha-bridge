# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.5.0] - 2026-12-31

### Added (integration)
- **Reconfigure:** change the address, port, username or password without removing the integration. Your sensors and their history are kept. Leave the password empty to keep the current one.

### Changed (integration)
- The setup dialogs show dots instead of the password you type.
- After an error, the dialogs keep what you typed, except the password.

### Fixed (integration)
- Reauthenticate accepts an empty password, for an ONU that has none.
- The setup dialog said "Unable to connect" for a timeout. It now says that the connection timed out.
- The setup dialog could leave an SSH session open on the ONU when its check failed.

## [2.4.0] - 2026-12-23

The integration no longer blanks its sensors when a single poll fails, and the Docker/MQTT bridge now reports everything the integration does. Both read the ONU through the same code, so they stay in step.

### Changed (integration)
- A single failed poll no longer makes the sensors unavailable. The last values stay, and the sensors become unavailable when a second poll in a row fails. Consecutive Errors, Error Rate and Availability still count the failed poll. A refused login is still reported at once.

### Fixed (integration)
- Polls that failed because the ONU could not be reached, or refused the login, were missing from Consecutive Errors, Error Rate and Availability.
- Optical Warning could stay on after the readings were normal again, if polls kept failing now and then. A single failed poll no longer restarts its count of three.
- RX Power (mW) showed as 0 mW. It now shows four decimals, and TX Power (mW) shows two. This also applies to the Docker bridge.

### Added (Docker/MQTT bridge)
- **Sensors:** PON Alarms, Optical Warning, PON Link Drops, PON Previous State, Firmware Version, Standby Firmware Version, OLT Vendor, GEM Downstream, GEM Upstream, GEM Key Errors, and CPU Load (1m, 5m, 15m).
- **Restart button:** reboots the ONU. It is off unless you set `RESTART_BUTTON_ENABLED=True`, because anyone who can publish to your MQTT broker can then reboot the ONU. A press the broker kept from earlier is ignored, and further presses are refused for 2 minutes, as are presses in the first 2 minutes after the bridge starts. MQTT cannot report a failed press to Home Assistant, so look for it in the container log.

### Changed (Docker/MQTT bridge)
- `TEST_MODE=True` prints every reading, with the serial numbers hidden, and can be used while the bridge is running.
- When the ONU stops answering, its sensors become unavailable after the second failed poll. Before, the last values stayed as if they were current. Sensors about the bridge itself, such as Availability and Consecutive Errors, stay available.
- The bridge keeps one SSH session open instead of starting a new one for each poll, and waits for the ONU at startup instead of exiting.
- One failed reading no longer spoils the whole poll, and a poll may take 30 seconds. `SSH_TIMEOUT_SECONDS` now limits only connecting.
- Sensors without a reading show as unknown instead of the text "Unknown". ISP still says "Unknown" for a serial number prefix it does not know.
- Last Reboot Detected shows when the ONU started, as in the integration.
- Without Docker, the bridge needs Python 3.11 or newer and the `asyncssh` package: run `pip install -r requirements.txt` again after updating. Run it from the full project folder, not as a single copied file.

### Fixed (Docker/MQTT bridge)
- `WAS_110_PORT` and `WAS_110_PASS` were ignored.
- Reboots were missed after a long outage, SSH Reconnections was too low, and Optic Temperature was wrong below 0 °C.

### Removed (Docker/MQTT bridge)
- `PING_ENABLED` and `RECONNECT_DELAY_1` to `RECONNECT_DELAY_4`, which are no longer needed. You can leave them in `.env`.
- The `last_update`, `source`, `window_size` and `average_update_duration_ms` attributes. Home Assistant already records when a value was last updated.

Existing entities keep their IDs and history. To update, run `git pull` and then `docker compose up -d --build`.

### Documentation
- The UniFi guide now recommends one static route, added in the UniFi settings. The IP alias from the old guide is still there as an alternative, but UniFi drops it at each DHCP lease renewal, often every 15 minutes, which cuts the connection to the ONU. The guide explains [how to move to the route](https://github.com/pentafive/8311-ha-bridge/wiki/UCG-Fiber-Setup#moving-from-the-alias-to-the-route).
- The sensor reference covers every sensor. Added were fiber traffic, CPU load, PON Alarms, OLT Vendor and the health sensors.
- The sensor reference had the normal range for TX Power too low. Below +3 dBm is now a warning and below +2 dBm critical, in line with the limits stored in the module.
- New example dashboards with every sensor. They need Mushroom and mini-graph-card. The graphs no longer use history-explorer-card, which is not maintained any more, and card-mod is not needed.
- The dashboards show missing values as missing, and the temperature colors are also right in °F. In the Docker dashboard, Firmware Bank and LODS Events no longer stay empty.
- The Kubernetes example used a container image that this project does not publish. It now says to build your own.
- New screenshots of the dashboard, the sensors, the Restart button and the UniFi route.
- The security policy and the contributing guide describe the current code.

## [2.3.0] - 2026-12-22

### Added
- **Restart button** - A `Restart` button on the ONU device reboots the ONU over the integration's existing SSH session. It is **disabled by default**, because a press takes the fiber connection down for about two minutes; enable it from the device page. It runs `/sbin/reboot` on the ONU. If the ONU cannot be reached, is busy for more than 15 seconds, or does not confirm the command, the press shows an error. Further presses are refused for 2 minutes, so a double press cannot reboot it twice. The button stays available when polls fail, since that is when a restart is most useful. The ONU Reboot Count sensor goes up once polling recovers. Contributed by [@mwolter805](https://github.com/mwolter805) in [#6](https://github.com/pentafive/8311-ha-bridge/pull/6).
- **PON Link Drops** - Counts how often the fiber link went down and came back, including drops that begin and end between two polls. ONU reboots are not counted.
- **Optical Warning** - Turns on when temperature, voltage, TX bias, TX power or RX power is outside the limits stored in the module. A reading just past a limit has to last for three polls to turn it on, and be back for three to turn it off. The `out_of_range` attribute says which.
- **Firmware Version** and **Standby Firmware Version** - The 8311 firmware in each bank. The running version also appears on the device page.

### Changed
- **Last Reboot Detected** now shows when the ONU started, and has a value from the first poll. Before, it showed when a poll noticed the reboot and stayed unknown until one happened. The time is an estimate and can move by a few seconds, so trigger automations on ONU Reboot Count instead.
- Each reading on the ONU now runs on its own. If one fails, its sensors show unknown and the rest keep working. Before, it could fail the whole poll or put a value in the wrong place. A reading that hangs still ends the poll after 30 seconds.
- PON Link shows unknown, not disconnected, when its state cannot be read.
- Commands to the ONU now run one at a time, so a button press during a poll cannot open a second SSH session.

### Fixed
- A reboot was missed if the ONU had been unreachable for longer than its previous uptime.
- SSH Reconnections counted failed attempts and missed sessions the ONU closed normally.
- Fiber traffic dropped to zero when the ONU listed no ports, which could count the same traffic twice in long-term statistics.
- Unloading or reloading the integration while it was connecting could leave an SSH session open on the ONU.
- A connection that timed out showed an error with no reason.
- Optic Temperature was wrong below 0 °C.
- If the ONU's serial number could not be read at startup, all entities moved to a second device.

### Not changed
- The Docker bridge has none of the new sensors or the button.

## [2.2.1] - 2026-12-19

### Fixed
- **Configure dialog crash** — Opening the integration's options failed with `AttributeError: property 'config_entry' of 'WAS110OptionsFlowHandler' object has no setter` on current Home Assistant, so the scan interval could not be changed. Home Assistant provides the config entry itself; the handler no longer assigns it. Thanks to [@posixx](https://github.com/posixx) for the report and fix. ([#5](https://github.com/pentafive/8311-ha-bridge/issues/5))
- **Last Reboot Detected sensor** — The coordinator stored an ISO string for a timestamp sensor. After the first detected ONU reboot, Home Assistant rejected the state on every poll (`ValueError: Invalid datetime`). It now stores an aware `datetime`. Thanks to [@payk24](https://github.com/payk24). ([#4](https://github.com/pentafive/8311-ha-bridge/pull/4))
- **Missed polls from a slow ONU** — The chained SSH command had a 10-second limit, and an overrun cost a whole poll plus an SSH reconnect. The limit is now 30 seconds.
- **Log noise on timeout** — A timed-out or failed command logged the entire chained command line. The message now shows the first 80 characters.
- **Reauthentication** — Reloads the integration exactly once after credentials are confirmed (previously twice), and no longer combines a reload helper with the entry's update listener, which Home Assistant has deprecated.

### Added
- **Marketplace metadata** — `categories` and `connectivity` in the manifest, and brand images in `custom_components/was110_8311/brand/` so the Home Assistant Marketplace can show them before install.
- **Tests in CI** — The test suite now runs on pushes and pull requests to `main`, and covers the options flow, reauthentication, reload behaviour, the timestamp sensor and the command timeout.

### Changed
- Minimum Home Assistant version is now **2024.12** (`hacs.json`). The options flow now relies on the config entry Home Assistant provides, which older versions do not have.
- README install steps describe the Home Assistant Marketplace (HACS on Home Assistant older than 2026.11).

---

## [2.2.0] - 2026-03-25

### Fixed
- **SSH Connection Leak (complete fix)** — `asyncssh.SSHClientConnection.is_closed` is a method, not a property. Without `()`, the bound method reference was always truthy, so connections were never detected as closed. Every poll created a new SSH connection without closing the old one, leaking ~1 sshd process/minute on the ONU. Thanks to [@markh0338](https://github.com/markh0338) for identifying the root cause. ([#2](https://github.com/pentafive/8311-ha-bridge/issues/2))

### Added
- **PON Alarms binary sensor** — Real-time alarm detection (LOS, LODS, LOF) via `pontop`, with alarm types as state attributes
- **GEM Downstream/Upstream sensors** — Total fiber traffic counters (bytes) across all GEM ports via `pontop`
- **GEM Key Errors sensor** — Encryption key error counter across all GEM ports
- **OLT Vendor sensor** — ISP OLT equipment identification via OMCI ME 131
- **CPU Load sensors** — 1m, 5m, 15m load averages from `/proc/loadavg`
- All new sensors are diagnostic entities

### Changed
- Minimum `asyncssh` version bumped from `>=2.14.0` to `>=2.21.0` (required for `is_closed()` method)

---

## [2.1.0] - 2026-03-11

### Fixed
- **SSH Connection Leak** — When SSH timeout or error occurred, the old connection was orphaned without being closed. Leaked connections accumulated on the ONU, eventually overwhelming its SSH daemon. This was the root cause of both GitHub issue #2 and the 14-hour flapping event on 2026-03-10/11. ([#2](https://github.com/pentafive/8311-ha-bridge/issues/2))

### Added
- **MQTT Last Will & Testament** (Docker bridge) — Entities go unavailable instantly when the bridge process dies, instead of waiting for MQTT keepalive timeout
- **Consecutive Errors sensor** — Real-time count of back-to-back poll failures (resets on success)
- **SSH Reconnections sensor** — Lifetime counter of SSH reconnect events
- **Error Rate sensor** — Percentage of total polls that failed
- **Total Updates sensor** — Lifetime counter of successful polls
- **Rolling Availability sensor** — Percentage of successful polls over the last 60 polling intervals (1-hour window at default interval)
- **ONU Reboot Count sensor** — Detects uptime rollback and counts reboots
- **Last Reboot Detected sensor** — Timestamp of most recent detected ONU reboot
- All new sensors are diagnostic entities — they appear under the device but don't clutter the default dashboard

### Fixed (Docker bridge)
- SSH reconnection counter was incrementing on *failed* reconnects instead of successful ones

### Changed
- `async_close()` now uses a shared `_close_connection()` helper for consistent cleanup
- SSH error paths properly close connections before reconnecting

---

## [2.0.1] - 2025-12-27

### Added
- **Home Assistant Brand Registration** - Official icon now appears in HA integrations list ([PR #8839](https://github.com/home-assistant/brands/pull/8839))

---

## [2.0.0] - 2025-12-26

### Added
- **HACS Integration** - Native Home Assistant custom component
- Config Flow UI - No more YAML configuration required
- Options Flow - Change scan interval without reconfiguring
- Re-authentication flow - Handle credential changes gracefully
- Diagnostics platform - Export device info for troubleshooting (with sensitive data redaction)
- Async SSH via `asyncssh` library - Non-blocking data fetching
- DataUpdateCoordinator pattern - Modern HA polling architecture
- CI/CD workflows - HACS validation, Hassfest, Ruff linting
- Unit tests framework with pytest
- **New Sensors:**
  - ISP detection from GPON serial prefix (AT&T, Frontier, Bell Canada, etc.)
  - GPON Serial (disabled by default for privacy)
  - Module Type (potron, bfw, etc.)
  - PON Vendor ID
  - ONU Uptime with human-readable formatting
  - Memory Usage (percentage and KB)
  - PON State name and time in state
  - GTC counters: BIP Errors, FEC Corrected/Uncorrected, LODS Events

### Fixed
- PON Link status showing "Disconnected" when connected (was parsing `state=` but actual output is `current=`)

### Changed
- Integration now installs via HACS or manual `custom_components/` copy
- Uses `asyncssh` instead of subprocess SSH for async compatibility
- Entity naming follows HA 2024 conventions (`has_entity_name = True`)
- Unique IDs based on device serial number (immutable)

### Migration
The Docker/MQTT bridge (`8311-ha-bridge.py`) remains available for users who prefer that deployment method. The HACS integration is a new alternative that runs natively in Home Assistant.

### Technical
- Target: Home Assistant 2024.1.0+
- Python 3.12+
- Follows HA Quality Scale Silver/Gold patterns

## [1.0.2] - 2025-12-25

### Added
- `PING_ENABLED` environment variable to control ping checks (default: disabled for container compatibility)
- `MQTT_CLIENT_ID` environment variable for custom MQTT client identification
- `HA_DISCOVERY_PREFIX` and `HA_ENTITY_BASE` as configurable environment variables
- `RECONNECT_DELAY_1-4` environment variables for custom backoff timing
- `iputils-ping` added to Docker image for optional connectivity checks

### Changed
- All configuration now loaded from environment variables (no more hardcoded defaults)
- `DEBUG_MODE` defaults to `False` for production use
- docker-compose.yaml now uses pure environment variable substitution (no inline fallbacks)
- Ping check now gated behind `PING_ENABLED` flag for container-friendly operation

### Thanks
- @Felaros for the fork improvements that inspired these changes

## [1.0.1] - 2025-12-25

### Fixed
- SSH connection status binary sensor showing "unknown" in Home Assistant
- Root cause: State was published before MQTT discovery config, causing Home Assistant to miss initial state
- Solution: Re-publish SSH status after discovery configs are sent, and periodically in monitoring loop

### Changed
- SSH status now includes `source` attribute ("post_discovery_sync" or "monitoring_loop")
- SSH status published on each successful metrics collection for real-time health indication

## [1.0.0] - 2025-12-03

### Added
- Initial public release
- SSH-based monitoring of WAS-110 XGS-PON ONU
- MQTT Auto Discovery for Home Assistant integration
- Real-time optical metrics (RX/TX power in dBm and mW)
- Temperature monitoring (optic module, CPU zones)
- Voltage and laser bias current monitoring
- PON link status with detailed state codes
- Ethernet speed detection
- Device information sensors (vendor, part number, firmware bank)
- Bridge uptime and statistics tracking
- Test mode for validation
- Debug mode for verbose logging
- Dockerfile for containerized deployment
- Docker Compose configuration
- Example Home Assistant dashboard configuration

### Technical
- Uses native SSH via subprocess (not paramiko) for Dropbear compatibility
- Combined SSH commands to avoid device rate limiting
- Binary EEPROM parsing (base64 encoded over SSH)
- Ping-before-SSH connectivity check
- Automatic MQTT reconnection handling

## [Unreleased]

### Planned
- HTTP `/cgi-bin/luci/8311/metrics` as alternative transport (firmware v2.8.2+, no SSH required)
