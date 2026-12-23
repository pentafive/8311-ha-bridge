# KPI Reference Guide

Understanding what each sensor means and what to look for when monitoring your XGS-PON ONU.

---

## Quick Reference: What's Normal?

| Metric | Normal | Warning | Critical |
|--------|--------|---------|----------|
| **RX Power** | -8 to -25 dBm | -25 to -28 dBm | < -28 dBm |
| **TX Power** | +3 to +8 dBm | +2 to +3 dBm | < +2 dBm |
| **Optic Temperature** | < 60°C | 60-70°C | > 70°C |
| **CPU Temperature** | < 70°C | 70-85°C | > 85°C |
| **Voltage** | 3.2-3.4V | 3.0-3.2V or 3.4-3.5V | < 3.0V or > 3.5V |
| **TX Bias Current** | 4-15 mA | 15-20 mA | > 20 mA |
| **Memory Usage** | < 70% | 70-85% | > 85% |
| **PON State** | O5.1 (Associated) | O5.2 (Pending) | O1-O4, O6, O7 |

These are general values. **Optical Warning** uses the limits your own module was made with.

Temperatures here are in °C. Home Assistant shows °F if your system is set to it: 60°C is 140°F, 70°C is 158°F and 85°C is 185°F.

---

## Optical Power Metrics

### RX Power (Receive Power)

**What it measures:** The optical signal strength your ONU receives from the ISP's OLT (Optical Line Terminal).

**Units:** dBm (decibels relative to 1 milliwatt). More negative = weaker signal.

| Reading | Status | What It Means |
|---------|--------|---------------|
| -8 to -15 dBm | Excellent | Very strong signal, close to OLT |
| -15 to -22 dBm | Good | Ideal operating range |
| -22 to -25 dBm | Acceptable | Normal for longer fiber runs |
| -25 to -28 dBm | Marginal | Signal getting weak, may see occasional errors |
| < -28 dBm | Critical | Link will flap, expect disconnects |
| -40 dBm or lower | No Signal | Fiber disconnected or broken. The sensor shows -100 when the module receives no light at all |

**If RX power is below -25 dBm:**
1. Clean fiber connectors with a fiber cleaner
2. Check for tight bends or kinks in the fiber cable
3. Verify using SC/APC (green) connectors, not SC/UPC (blue)
4. Check the fiber patch cable for damage
5. Contact ISP if issue persists - may be an outside plant problem

**If RX power is above -8 dBm:**
- The signal may be too strong for the receiver. Modules store a limit for this: -8 dBm in the one we checked
- An attenuator lowers it. Ask your ISP first if the fiber equipment is theirs

### TX Power (Transmit Power)

**What it measures:** The optical signal strength your ONU transmits upstream to the ISP.

| Reading | Status | What It Means |
|---------|--------|---------------|
| +4 to +8 dBm | Normal | Healthy laser. A steady value matters more than the exact number |
| +3 to +4 dBm | Low end of normal | Watch whether it keeps falling |
| +2 to +3 dBm | Warning | Laser may be degrading |
| < +2 dBm | Critical | The ISP may no longer receive you reliably. The laser may be failing |
| > +8 dBm | High | Unusual, check temperature and TX bias |
| -40 dBm or lower | Off | Laser off or burned out. The sensor shows -100 when there is no output at all |

These ranges follow the limits stored in one module we checked, which warns below +3 dBm and above about +8 dBm. Yours may differ.

**If you see low or dropping TX power:**
1. Check temperature - overheating causes TX power drop
2. Add cooling (fan, heatsink) to the SFP module
3. Check power supply voltage
4. If persistent, the laser is aging - plan for replacement

**If you see fluctuating TX power:**
- Usually thermal related
- WAS-110 modules run hot and need active cooling
- Temperature changes cause TX power variations

### RX Power (mW) and TX Power (mW)

The same two readings in milliwatts instead of dBm. RX is a very small number: -15.6 dBm is 0.0275 mW. Use the dBm values to judge the signal, because the ranges above are in dBm.

---

## Temperature Metrics

### Optic Temperature

**What it measures:** Temperature of the SFP transceiver's optical components (laser/photodiode).

| Reading | Status | Notes |
|---------|--------|-------|
| < 55°C | Normal | Healthy operating temperature |
| 55-60°C | Warm | Within spec but monitor |
| 60-70°C | Warning | WAS-110 runs hot, add cooling |
| > 70°C | Critical | Risk of TX power degradation, reduced lifespan |

**If optic temperature is high:**
1. Ensure adequate airflow around the SFP port
2. Add a small fan pointing at the module
3. Consider a heatsink on the SFP body
4. Don't place in enclosed spaces without ventilation

### CPU0 and CPU1 Temperature

**What they measure:** Temperature of the two cores of the ONU's embedded processor. They are usually within a degree or two of each other.

| Reading | Status | Notes |
|---------|--------|-------|
| < 60°C | Normal | Healthy operation |
| 60-70°C | Warm | Acceptable under load |
| 70-85°C | Warning | May cause performance issues |
| > 85°C | Critical | Thermal throttling likely |

**If CPU temperature is high:**
- Same remediation as optic temperature
- CPU temp usually follows optic temp trends

---

## Electrical Metrics

### Voltage (VCC)

**What it measures:** Power supply voltage to the SFP transceiver. Should be stable around 3.3V.

| Reading | Status | What It Means |
|---------|--------|---------------|
| 3.2-3.4V | Normal | Healthy power supply |
| 3.0-3.2V | Low Warning | Check the device it is plugged into |
| 3.4-3.5V | High | Some modules read about 3.46 V all the time. Look for changes rather than the value |
| < 3.0V | Critical | Insufficient power, laser may underperform |
| > 3.5V | Critical | Risk of component damage |

**If voltage is abnormal:**
- The module gets its power from the SFP+ port, so try another port or device
- Check the power supply of the router, switch or media converter it is plugged into

### TX Bias Current

**What it measures:** Electrical current driving the laser. Increases over time as laser ages.

| Reading | Status | What It Means |
|---------|--------|---------------|
| 4-10 mA | Normal | Healthy laser |
| 10-15 mA | Acceptable | Normal for some modules |
| 15-20 mA | Elevated | Laser compensating for aging |
| > 20 mA | Warning | Laser end-of-life approaching |

**Understanding TX Bias:**
- The laser driver automatically increases bias current to maintain constant TX power
- Rising bias current over months/years indicates laser aging
- Sudden jumps may indicate thermal stress
- Track this value over time as a "laser health" indicator
- Modules differ, and some allow far more than 20 mA. A steady value is fine; a rising one is the warning sign

---

### Optical Warning

**What it measures:** Whether temperature, voltage, TX bias, TX power or RX power is outside the limits the module's maker stored in it, or the module has raised a warning itself. The `out_of_range` attribute lists which, for example "RX power low". "alarm" marks the outer limit.

A reading just past a warning limit has to last for three polls to turn it on, and be back inside for three to turn it off, so a module that sits right at a limit does not flip back and forth. Past the outer limit it turns on at once.

If the module holds no limits, the sensor is "unknown". These are the module's limits, not your ISP's: a weak signal can cause trouble before this turns on.

---

## System Metrics

### Memory Usage

**What it measures:** RAM utilization on the embedded Linux system. **Memory Used** is the same reading in kB.

| Reading | Status | Notes |
|---------|--------|-------|
| < 50% | Normal | Plenty of headroom |
| 50-70% | Acceptable | Normal operation |
| 70-85% | Warning | May indicate memory leak |
| > 85% | Critical | System instability possible |

**If memory is high:**
- Reboot the ONU to clear memory
- If persistently high after reboot, may be firmware issue
- Check for firmware updates

### CPU Load (1m, 5m, 15m)

**What it measures:** How busy the ONU's processor is, averaged over 1, 5 and 15 minutes. These are Linux load averages, not percentages.

**What to look for:**
- Well below 1 is normal
- A 15-minute value that stays high means something on the ONU keeps running

### ONU Uptime

**What it measures:** Time since last reboot in seconds.

**What to look for:**
- Low uptime with no user reboot = unexpected reset
- Track correlation between resets and error events
- Frequent resets may indicate power issues or thermal problems

**Last Reboot Detected** shows when the ONU last started, worked out from this value. It is an estimate and can move by a few seconds, so use the reboot count to trigger automations. **ONU Reboot Count** counts the restarts seen since the integration or the Docker bridge started.

### Ethernet Speed

**What it measures:** Negotiated speed on the eth0_0 interface.

| Reading | What It Means |
|---------|---------------|
| 10000 Mbps | 10 Gbps - Full XGS-PON speed |
| 2500 Mbps | 2.5 Gbps - Common for some routers |
| 1000 Mbps | 1 Gbps - Limiting your connection |

**If speed is lower than expected:**
- Check router/switch port capabilities
- Verify cable quality (Cat6 or better for 10G)
- Check for auto-negotiation issues

---

## PON State

### Understanding PON States

The ONU goes through a state machine when connecting to the ISP's network.

| Code | State | What It Means |
|------|-------|---------------|
| 10 | O1 - Initial | Just powered on, searching for signal |
| 11 | O1.1 - Off-sync | Lost synchronization, searching |
| 20 | O2 - Stand-by | Found signal, waiting for OLT |
| 23 | O2.3 - Serial Number | Sending serial number to OLT |
| 30 | O3 - Serial Number | Authentication in progress |
| 40 | O4 - Ranging | Measuring distance/timing to OLT |
| **50** | **O5 - Operation** | **Connected and working** |
| **51** | **O5.1 - Associated** | **Normal operation - this is good!** |
| 52 | O5.2 - Pending | Connected but waiting for config |
| 60 | O6 - Intermittent LOS | Lost signal, trying to recover |
| 70 | O7 - Emergency Stop | Disabled by OLT (rogue ONU protection) |

Other states can appear for a moment while the ONU connects.

**Normal operation:** You want to see **O5.1 (Associated)** - state code 51.

**If stuck in O1-O4:**
- O1: Check fiber connection, cleaning, signal levels
- O2/O3: Authentication issue - verify serial number matches ISP records
- O4: Ranging failed - may be distance or timing issue

**If you see O6 (Intermittent LOS):**
- Temporary signal loss
- Should return to O5 quickly
- If frequent, check fiber connections

**If you see O7 (Emergency Stop):**
- OLT has disabled your ONU
- May happen if serial number is rejected
- Contact ISP or verify configuration

### PON Previous State

Shows the state before the current one. **O4 - Ranging** is normal: it is the last step before O5, so it stays there for as long as the link holds. Useful for diagnosing:
- What state the ONU was in before reaching O5
- If transitioning between O5 and O6 repeatedly = intermittent signal

### PON Time in State

How long the ONU has been in the current state (seconds).
- Long time in O5.1 = stable connection
- Short times with state changes = unstable link

---

### PON Link Drops

**What it measures:** How often the fiber link went down and came back since the integration or the Docker bridge started. Drops shorter than the scan interval are counted too, because the ONU reports how long the link has been up. If the link drops several times between two polls, that counts as one. ONU reboots are not counted.

**What to look for:**
- 0 is normal
- A slowly rising count points to a dirty connector, a bent fiber or work on the ISP's side

---

### PON Alarms

**What it measures:** Whether the ONU itself reports an active alarm on the fiber side, such as LOS (no signal), LODS (lost sync) or LOF (lost framing). The `alarm_types` attribute lists them.

- Off is normal
- On together with a low RX Power points to the fiber or a connector

---

## Fiber Traffic

**GEM Downstream** and **GEM Upstream** count the bytes received and sent over the fiber since the ONU started. They are counted at the fiber, so they can differ a little from what your router counts. After an ONU reboot they start again at 0, which Home Assistant's statistics handle. For traffic per hour, see the graph in the [example dashboard](Dashboard-Examples#full-dashboard).

**GEM Key Errors** counts data that could not be decrypted. 0 is normal. A rising count is worth reporting to your ISP.

---

## GTC Diagnostics (Error Counters)

These counters track errors at the GTC (GPON Transmission Convergence) layer.

### GTC BIP Errors (Bit Interleaved Parity)

**What it measures:** Bit errors detected in downstream traffic using parity checking.

| Count | Meaning |
|-------|---------|
| 0 | Perfect - no errors detected |
| Low (< 100/day) | Minor noise, usually acceptable |
| High (> 1000/day) | Signal quality issue, investigate |

**If BIP errors are increasing:**
1. Check RX power levels
2. Clean fiber connectors
3. Look for fiber damage
4. Contact ISP if outside plant issue suspected

### GTC FEC Corrected

**What it measures:** Forward Error Correction codewords that had errors but were successfully corrected.

| Count | Meaning |
|-------|---------|
| 0-Low | Good signal quality |
| Moderate | FEC is working, some line noise |
| High | Signal marginal but FEC compensating |

**Note:** FEC corrected counts are informational. The errors were fixed automatically. High counts indicate the link is working harder to maintain quality.

### GTC FEC Uncorrected

**What it measures:** Errors that Forward Error Correction could NOT fix. These cause actual data loss.

| Count | Meaning |
|-------|---------|
| 0 | Perfect - all errors corrected |
| Any increase | **Concerning** - data corruption occurring |
| Steadily increasing | **Critical** - link quality degrading |

**If FEC uncorrected is increasing:**
- This is the most serious error counter
- Indicates errors beyond FEC's correction capability (> 8 bit errors per block)
- Check all physical connections
- Verify RX power is in acceptable range
- Contact ISP for line testing

### GTC LODS Events (Loss of Downstream Sync)

**What it measures:** Number of times the ONU lost synchronization with the OLT.

| Count | Meaning |
|-------|---------|
| 0 or 1 | Stable connection. 1 is common right after the ONU starts, and stays there |
| Occasional (< 1/day) | Minor, possibly power fluctuation |
| Frequent (> 10/day) | **Problem** - investigate signal issues |

**If LODS is increasing:**
- Each new LODS event means a brief disconnect
- ONU transitions to O6 state then back to O5
- Check for intermittent signal issues
- May indicate loose connector or fiber damage

---

## Device Information

### ISP

Detected from the GPON serial number prefix. Shows which ISP provisioned the serial.

| Prefix | ISP |
|--------|-----|
| HUMA | AT&T (Humax gateway) |
| NOKA | AT&T (Nokia gateway) |
| COMM | AT&T (CommScope gateway) |
| FTRO | Frontier |
| ALCL | Bell Canada |
| SMBS | Bell Canada (Sagemcom) |
| HWTC | Huawei ISP |
| ZTEG | ZTE ISP |
| UBNT | Ubiquiti |

Any other prefix shows "Unknown". Open an issue to have yours added.

### OLT Vendor

The maker of the ISP's equipment at the other end of the fiber, as a four-letter code. `ALCL` is Nokia (formerly Alcatel-Lucent).

### Vendor, Part Number, Hardware Revision

Read from the module itself. They identify the hardware and do not change.

### GPON Serial and PON Vendor ID

What the ONU tells the ISP it is. GPON Serial is disabled by default because it identifies your connection: leave it out of screenshots and bug reports.

### Module Type

The SFP module type detected (e.g., WAS-110, BFW SFP+).

### PON Mode

Operating mode of the PON network:
- **XGS-PON**: 10G symmetric (most common for new deployments)
- **XG-PON**: 10G down / 2.5G up
- **GPON**: 2.5G down / 1.25G up (older networks)

### Firmware Version

The 8311 firmware version running now. **Standby Firmware Version** is the one in the other bank, as found by the firmware when it started.

### Active Firmware Bank

Which firmware bank is active (A or B). ONU typically has dual banks for safe upgrades.

---

## Monitoring Health

These say how well the monitoring itself works, not the fiber. They start again when the integration or the Docker bridge restarts.

| Sensor | What it shows | Normal |
|--------|---------------|--------|
| **Availability** | Share of the last 60 polls that worked | 100% |
| **Error Rate** | Failed polls compared with successful ones, since the start | Close to 0% |
| **Consecutive Errors** | Failed polls in a row | 0 |
| **SSH Reconnections** | How often the SSH session had to be opened again | Rises only when something cut the connection, such as an ONU reboot or a network change |
| **Total Updates** | Successful polls | Rises steadily |
| **SSH Connection** | Whether the last polls reached the ONU | Connected |
| **Bridge Uptime** (Docker only) | How long the bridge has been running | |

Soon after a restart there are only a few polls to count, so a single failed one lowers Availability a lot. With 60 polls it costs about 1.7%, and it is gone after 60 more.

One failed poll keeps the last values. After the second in a row, the ONU's sensors become unavailable. A refused login makes them unavailable at once.

If SSH Reconnections keeps rising, or polls fail at the same minutes of every hour, the cause is usually the network and not the ONU. On a UniFi gateway, see [why the ONU disappears](UCG-Fiber-Setup#why-the-onu-disappears-dhcp-renewals).

---

## Troubleshooting Flowchart

```
Link Problems?
├── Check PON State
│   ├── O5.1 → Link OK, check speeds
│   ├── O1-O4 → Authentication issue
│   │   └── Verify serial number, contact ISP
│   ├── O6 → Signal loss events
│   │   └── Check fiber, connectors, RX power
│   └── O7 → Disabled by OLT
│       └── Contact ISP
│
├── RX Power OK? (-8 to -25 dBm)
│   ├── Too low (< -25) → Clean connectors, check cable
│   └── No signal (-40 or lower) → Fiber disconnected
│
├── Errors increasing?
│   ├── BIP/FEC Corrected → Signal marginal
│   ├── FEC Uncorrected → Critical, check fiber
│   └── LODS keeps rising → Intermittent signal
│
└── Performance issues?
    ├── High temperature → Add cooling
    ├── Low TX power → Overheating or aging laser
    └── Low voltage → Check the device it is plugged into

Sensors unavailable, or polls failing?
└── See Monitoring Health: usually the network, not the fiber
```

---

## Additional Resources

- [PON.wiki WAS-110 Documentation](https://pon.wiki/xgs-pon/ont/bfw-solutions/was-110/)
- [8311 Community GitHub](https://github.com/up-n-atom/8311)
- [Hack GPON - Authentication States](https://hack-gpon.org/gpon-auth/)
- [ITU-T G.9807.1 XGS-PON Standard](https://www.itu.int/rec/T-REC-G.9807.1)

---

## Contributing

Found an error or have additional insights? Open a PR or issue on GitHub.
