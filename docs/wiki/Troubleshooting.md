# Troubleshooting

Common issues and solutions for 8311 HA Bridge.

## Home Assistant Integration Issues

### Integration not appearing after install

**Solutions:**
1. Restart Home Assistant (not just reload)
2. Clear browser cache
3. Check that 8311 ONU Monitor is listed as installed under Settings → Marketplace (HACS on Home Assistant older than 2026.11)

### Sensors showing "Unknown" or "Unavailable"

**Check:**
1. SSH access to ONU: `ssh root@192.168.11.1`
2. Correct password in integration config
3. Network routing to 192.168.11.1. On a UniFi gateway, see [UniFi Gateway Setup](UCG-Fiber-Setup)

**Debug:**
1. Go to Settings → Devices & Services → 8311 ONU Monitor
2. Click "1 device" → Check device info
3. Enable debug logging:

```yaml
# configuration.yaml
logger:
  default: warning
  logs:
    custom_components.was110_8311: debug
```

### PON Link showing "Disconnected" when connected

**Fixed in v2.0.0.** If still occurring:
1. Reload the integration: Settings → Devices & Services → 8311 ONU Monitor → 3 dots → Reload
2. Check diagnostics download for raw state_code value

### New sensors not appearing after update

1. Restart Home Assistant. An update of the integration only takes effect after a restart
2. Check Settings → Devices & Services → 8311 ONU Monitor → device, including its **Diagnostic** section
3. Docker: run `git pull`, then `docker compose up -d --build`. Without `--build` the old version keeps running

### Configure dialog fails to open

**Symptoms:** Clicking **Configure** on the integration shows an error. The log has `AttributeError: property 'config_entry' of 'WAS110OptionsFlowHandler' object has no setter`.

**Cause:** Versions up to 2.2.0 set a value that Home Assistant 2025.12 and newer no longer allow.

**Solution:** Update to v2.2.1 or later.

### Occasional "Failed to communicate with ONU" or "Command timed out"

**Symptoms:** Every so often all entities show unavailable for about one poll, although the ONU is reachable.

**Cause:** One poll runs a single chained command on the ONU. Up to v2.2.0 it had to finish within 10 seconds, and an ONU that was briefly busy overran that.

**Solution:** Update to v2.4.0 or later. It allows 30 seconds for a poll, and keeps the last values when a single poll fails. The sensors become unavailable when a second poll in a row fails. A refused login still makes them unavailable at once.

To see whether polls still fail, look at **Availability** and **Error Rate**. If they fail at regular times, look at the network rather than the ONU: see [UniFi Gateway Setup](UCG-Fiber-Setup) if your router is a UniFi gateway.

### Last Reboot Detected stays "unknown" after an ONU reboot

**Cause:** Fixed in v2.2.1. Earlier versions stored the time in a form Home Assistant rejects, with `ValueError: Invalid datetime` in the log on every poll.

**Solution:** Update to v2.2.1 or later. From v2.3.0 it is filled in from the first poll, because it shows when the ONU last started.

### One sensor shows "unknown" while the others work

**Cause:** That one reading failed on the ONU, or your firmware does not offer it. From v2.3.0 each reading runs on its own, so the others carry on.

**Solution:** Nothing, if the sensor recovers. If it never has a value, please open an issue with your module and firmware version.

### Restart is missing or grayed out

**Cause:** The Restart button is disabled by default, because pressing it takes the internet down for about two minutes.

**Solution (Docker):** Set `RESTART_BUTTON_ENABLED=True` in `.env` and run `docker compose up -d`. If a press does nothing, the reason is in the container log.

**Solution (integration):** Open the ONU's device page, select the disabled **Restart** entity and enable it. The integration reloads within about 30 seconds. The button then appears under **Configuration**:

![Restart button](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/restart-button.png)

### Re-authentication required

If credentials change:
1. Home Assistant shows that the integration needs attention and offers **Reauthenticate**
2. Select it and enter the new credentials
3. The integration reloads and reconnects

To change the address, port or login yourself, open the integration's menu (⋮) and select **Reconfigure**. **Configure** only changes the scan interval.

---

## Docker/MQTT Issues

### Container can't reach WAS-110

**Symptoms:** Logs show "Unable to connect to 192.168.11.1"

**Solutions:**
1. On a UniFi gateway, check the static route or the IP alias from [UniFi Gateway Setup](UCG-Fiber-Setup)
2. Check Docker host routing: `ip route get 192.168.11.1`. It should go through your gateway. If it shows a Docker network, see [Docker Host Uses the Same Network](UCG-Fiber-Setup#docker-host-uses-the-same-network)
3. Verify WAS-110 is powered and connected

### SSH connection refused

**Symptoms:** Ping works but SSH fails

**Solutions:**
1. WAS-110 may be rate-limiting SSH connections (wait 30 seconds)
2. Access web UI at https://192.168.11.1 to "wake" the device
3. Verify SSH is enabled in 8311 firmware settings
4. Check credentials (default: root with empty password)

### SSH timeouts after multiple connections

**Symptoms:** First connection works, subsequent ones timeout

**Cause:** WAS-110 has aggressive SSH rate limiting

**Solution:** Update to v2.4.0 or later, which keeps one SSH session open. If still occurring:
- Increase `POLL_INTERVAL_SECONDS` (default: 60)
- Increase `SSH_TIMEOUT_SECONDS`, the time allowed for connecting (default: 10)

### No sensors appearing in Home Assistant

**Check:**
1. MQTT broker is running and accessible
2. MQTT credentials are correct
3. MQTT Discovery is enabled in HA (Settings → Devices & Services → MQTT)
4. Discovery prefix matches (default: `homeassistant`)

**Debug:**
```bash
# Check container logs
docker logs 8311-ha-bridge

# Verify MQTT messages with mosquitto_sub
mosquitto_sub -h YOUR_MQTT_BROKER -t "homeassistant/#" -v
```

### Sensors show "unavailable"

**Causes:**
1. Bridge lost connection to WAS-110
2. Bridge lost connection to MQTT broker
3. Container crashed

If Consecutive Errors still has a value, the bridge is running and the ONU has stopped answering. If the ONU has not answered since the bridge started, everything is unavailable.

**Check:**
```bash
docker logs --tail 50 8311-ha-bridge
docker ps | grep 8311
```

---

## Data Issues

### Incorrect optical power readings

**Symptoms:** Values seem wrong (e.g., -100 dBm constantly)

**Causes:**
1. No fiber connected. RX Power shows -100 when the module receives no light
2. The laser is off. TX Power shows -100 then

### Missing metrics

**Some sensors show data, others don't**

**Check:**
1. Turn on debug logs: `DEBUG_MODE=True` for Docker, or the logger setting at the top of this page for the integration
2. Verify 8311 firmware version supports all metrics
3. Some metrics require specific PON states (e.g., link must be up)

### GTC counters always zero

**Normal behavior** - GTC error counters only increment when errors occur. Zero means healthy fiber link.

### ISP showing "Unknown"

**Cause:** GPON serial prefix not in known ISP list

**Solutions:**
1. Check GPON Serial in diagnostics
2. Open issue to add your ISP's prefix

---

## Gateway-Specific Issues

### SSH Reconnections keeps rising (UniFi)

**Symptoms:** SSH Reconnections goes up at regular times, often every 15 minutes, and some polls fail.

**Cause:** The gateway uses an IP alias to reach the ONU. UniFi drops it each time the WAN renews its DHCP lease, which cuts the connection. [How this happens](UCG-Fiber-Setup#why-the-onu-disappears-dhcp-renewals)

**Solution:** Use the static route and remove the alias. With both in place, the connection is still cut. See [Moving From the Alias to the Route](UCG-Fiber-Setup#moving-from-the-alias-to-the-route).

### Silent monitoring failures

**Symptoms:** Container running but no data for hours/days

**Prevention:**
1. Monitor the `onu_uptime` sensor in HA (integration) or `bridge_uptime` (Docker)
2. Create an automation that alerts you when SSH Connection is off or unavailable for 10 minutes. See [Dashboard Examples](Dashboard-Examples#alert-when-monitoring-stops)

---

## Performance Issues

### High CPU usage

**Cause:** Too frequent polling

**Solution:**
- Integration: **Configure** → increase scan interval
- Docker: Increase `POLL_INTERVAL_SECONDS` (default: 60, try 120)

### ONU memory growth / SSH daemon overwhelmed

**Symptoms:** ONU Memory Usage sensor climbing steadily, SSH connections failing after hours/days

**Cause:** Prior to v2.2.0, the integration could leak SSH connections on the ONU (one per poll cycle). Each leaked connection left an orphaned `sshd` process on the ONU, consuming memory.

**Solution:** Upgrade to v2.2.0 or later. The SSH connection lifecycle is now properly managed via `asyncssh.is_closed()`. Monitor the Memory Usage and SSH Reconnections sensors to confirm stability.

**If still occurring:** Reboot the ONU to clear accumulated sshd processes, then verify you're running v2.2.0+.

### Diagnostic sensors not visible

**Symptoms:** Only main sensors visible, not health/diagnostic sensors

**Cause:** Home Assistant lists diagnostic entities in their own **Diagnostic** section of the device page, below the main sensors. They are enabled. Only GPON Serial and the Restart button are disabled by default.

**Solution:** Scroll to the Diagnostic section of the device page. To see GPON Serial, choose "Show disabled entities" (or the entity filter) and enable it. Restart is listed under **Configuration** instead.

---

## Getting Help

1. **Integration:** Download diagnostics (Settings → Devices & Services → 8311 ONU Monitor → device → Download diagnostics)
2. **Integration:** Check HA logs (Settings → System → Logs, filter for `was110_8311`)
3. **Docker:** Check logs: `docker logs 8311-ha-bridge`
4. Enable debug mode: `DEBUG_MODE=True` (Docker) or increase HA log level for `custom_components.was110_8311`
5. Open an issue on [GitHub](https://github.com/pentafive/8311-ha-bridge/issues) with logs and configuration (scrub credentials!)
