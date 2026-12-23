# Home Assistant Dashboard Examples

Example Lovelace configurations for displaying 8311 HA Bridge data.

## Screenshots

### Dashboard

The [full dashboard](#full-dashboard) with every sensor:

![Dashboard](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/dashboard-main.png)

### Sensors List

The main sensors:

![Sensors List](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/sensors-list.png)

### Diagnostic Sensors

Diagnostic sensors include fiber traffic, error counters, warnings and the health of the monitoring itself. The firmware versions are covered in this picture:

![Diagnostic Sensors](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/sensors-diagnostic.png)

---

## Entity ID Format

Entity IDs vary based on deployment method:

| Deployment | Example Entity ID |
|------------|-------------------|
| Docker/MQTT | `sensor.8311_onu_was110_xgspon_rx_power` |
| Integration | `sensor.8311_onu_<serial>_rx_power` |

For Docker, `xgspon` is the first 6 characters of your module's part number, so it may differ. Update the entity IDs in the examples below to match your setup.

---

## Basic Card

Simple entities card showing key metrics:

```yaml
type: entities
title: Fiber ONT Status
entities:
  - entity: sensor.8311_onu_was110_xgspon_rx_power
    name: RX Power
  - entity: sensor.8311_onu_was110_xgspon_tx_power
    name: TX Power
  - entity: sensor.8311_onu_was110_xgspon_optic_temperature
    name: Temperature
  - entity: sensor.8311_onu_was110_xgspon_isp
    name: ISP
  - entity: binary_sensor.8311_onu_was110_xgspon_pon_link
    name: PON Link
```

## Device Info Card

Show ISP, module type, and uptime:

```yaml
type: entities
title: ONU Device Info
entities:
  - entity: sensor.8311_onu_was110_xgspon_isp
    name: ISP
  - entity: sensor.8311_onu_was110_xgspon_vendor
    name: Vendor
  - entity: sensor.8311_onu_was110_xgspon_module_type
    name: Module Type
  - entity: sensor.8311_onu_was110_xgspon_onu_uptime
    name: ONU Uptime
  - entity: sensor.8311_onu_was110_xgspon_memory_usage
    name: Memory Usage
  - entity: sensor.8311_onu_was110_xgspon_pon_state
    name: PON State
```

## Cards with Color Thresholds

The icon turns orange or red when a value leaves its normal range. Requires [Mushroom](https://github.com/piitaya/lovelace-mushroom) from HACS:

```yaml
type: grid
columns: 3
square: false
cards:
  - type: custom:mushroom-template-card
    entity: sensor.8311_onu_was110_xgspon_rx_power
    primary: RX Power
    secondary: "{{ states('sensor.8311_onu_was110_xgspon_rx_power', with_unit=True) }}"
    icon: mdi:arrow-down-bold
    icon_color: >-
      {% set v = states('sensor.8311_onu_was110_xgspon_rx_power') | float(0) %}
      {{ 'grey' if not has_value('sensor.8311_onu_was110_xgspon_rx_power') else 'red' if v < -28 else 'orange' if v < -25 else 'green' }}
  - type: custom:mushroom-template-card
    entity: sensor.8311_onu_was110_xgspon_tx_power
    primary: TX Power
    secondary: "{{ states('sensor.8311_onu_was110_xgspon_tx_power', with_unit=True) }}"
    icon: mdi:arrow-up-bold
    icon_color: >-
      {% set v = states('sensor.8311_onu_was110_xgspon_tx_power') | float(0) %}
      {{ 'grey' if not has_value('sensor.8311_onu_was110_xgspon_tx_power') else 'red' if v < 2 or v > 9 else 'orange' if v < 3 or v > 8 else 'green' }}
  - type: custom:mushroom-template-card
    entity: sensor.8311_onu_was110_xgspon_optic_temperature
    primary: Optic Temp
    secondary: "{{ states('sensor.8311_onu_was110_xgspon_optic_temperature', with_unit=True) }}"
    icon: mdi:thermometer
    icon_color: >-
      {% set v = states('sensor.8311_onu_was110_xgspon_optic_temperature') | float(0) %}
      {% if state_attr('sensor.8311_onu_was110_xgspon_optic_temperature', 'unit_of_measurement') == '°F' %}{% set v = (v - 32) / 1.8 %}{% endif %}
      {{ 'grey' if not has_value('sensor.8311_onu_was110_xgspon_optic_temperature') else 'red' if v > 70 else 'orange' if v > 60 else 'green' }}
```

## GTC Diagnostics Card

Monitor fiber error counters:

```yaml
type: entities
title: GTC Diagnostics
entities:
  - entity: sensor.8311_onu_was110_xgspon_gtc_bip_errors
    name: BIP Errors
  - entity: sensor.8311_onu_was110_xgspon_gtc_fec_corrected
    name: FEC Corrected
  - entity: sensor.8311_onu_was110_xgspon_gtc_fec_uncorrected
    name: FEC Uncorrected
  - entity: sensor.8311_onu_was110_xgspon_gtc_lods_events
    name: LODS Events
```

## History Graph

Track optical performance over time:

```yaml
type: history-graph
title: Fiber Optical Performance
hours_to_show: 24
entities:
  - entity: sensor.8311_onu_was110_xgspon_rx_power
    name: RX Power
  - entity: sensor.8311_onu_was110_xgspon_tx_power
    name: TX Power
```

## Full Dashboard

Shows every sensor except GPON Serial, which is disabled by default. The Restart button is left out so that nobody presses it by accident.

Requires [Mushroom](https://github.com/piitaya/lovelace-mushroom) and [mini-graph-card](https://github.com/kalkih/mini-graph-card) from HACS. The large graphs are Home Assistant's own cards. Earlier versions of this dashboard used history-explorer-card, which is no longer maintained.

To use it, open a dashboard, edit it, add a view, choose **Edit in YAML** and replace everything there with the file.

**Choose based on your deployment:**
- [Integration Dashboard](https://github.com/pentafive/8311-ha-bridge/blob/main/examples/home_assistant_dashboard_hacs.yaml) - For users of the integration
- [Docker Dashboard](https://github.com/pentafive/8311-ha-bridge/blob/main/examples/home_assistant_dashboard_docker.yaml) - For Docker/MQTT bridge users

The main difference is entity ID format:
- Integration: `sensor.8311_onu_<serial>_rx_power`
- Docker: `sensor.8311_onu_was110_xgspon_rx_power`

---

## Useful Automations

### Alert on Connection Loss

```yaml
alias: "Alert: Fiber Link Down"
triggers:
  - trigger: state
    entity_id: binary_sensor.8311_onu_was110_xgspon_pon_link
    to: "off"
    for:
      minutes: 5
actions:
  - action: notify.mobile_app
    data:
      title: "Fiber Connection Lost"
      message: "PON link is down on 8311 ONU"
```

### Alert When Monitoring Stops

SSH Connection turns off, or becomes unavailable, after two failed polls in a row, or at once if the ONU refuses the login.

```yaml
alias: "Alert: ONU Monitoring Stopped"
triggers:
  - trigger: state
    entity_id: binary_sensor.8311_onu_was110_xgspon_ssh_connection
    to:
      - "off"
      - unavailable
    for:
      minutes: 10
actions:
  - action: notify.mobile_app
    data:
      title: "ONU Monitoring Stopped"
      message: "Home Assistant has not reached the 8311 ONU for 10 minutes"
```

### Alert on Optical Warning

```yaml
alias: "Alert: Fiber Optical Warning"
triggers:
  - trigger: state
    entity_id: binary_sensor.8311_onu_was110_xgspon_optical_warning
    to: "on"
actions:
  - action: notify.mobile_app
    data:
      title: "Fiber Optical Warning"
      message: "Out of range: {{ state_attr('binary_sensor.8311_onu_was110_xgspon_optical_warning', 'out_of_range') | join(', ') }}"
```

### Alert on Low RX Power

```yaml
alias: "Alert: Low Fiber RX Power"
triggers:
  - trigger: numeric_state
    entity_id: sensor.8311_onu_was110_xgspon_rx_power
    below: -27
    for:
      minutes: 10
actions:
  - action: notify.mobile_app
    data:
      title: "Fiber Signal Warning"
      message: "RX power is {{ states('sensor.8311_onu_was110_xgspon_rx_power') }} dBm"
```

### Alert on FEC Errors Increasing

```yaml
alias: "Alert: Fiber FEC Errors"
triggers:
  - trigger: state
    entity_id: sensor.8311_onu_was110_xgspon_gtc_fec_uncorrected
actions:
  - condition: template
    value_template: >
      {{ trigger.from_state.state | is_number and trigger.to_state.state | is_number
         and trigger.to_state.state | int > trigger.from_state.state | int }}
  - action: notify.mobile_app
    data:
      title: "Fiber Quality Warning"
      message: "Uncorrectable FEC errors increased to {{ states('sensor.8311_onu_was110_xgspon_gtc_fec_uncorrected') }}"
```

---

## Contributing

Share your dashboard configs! Open a PR or submit an issue with your setup.
