"""Constants for the 8311 ONU Monitor integration."""
from __future__ import annotations

from typing import Final

DOMAIN: Final = "was110_8311"
MANUFACTURER: Final = "8311 Community"
MODEL: Final = "XGS-PON ONU"

# Configuration
CONF_SCAN_INTERVAL: Final = "scan_interval"

# Defaults
DEFAULT_PORT: Final = 22
DEFAULT_USERNAME: Final = "root"
DEFAULT_SCAN_INTERVAL: Final = 60

# Attributes
ATTR_STATE_CODE: Final = "state_code"
ATTR_STATE_NAME: Final = "state_name"
ATTR_TIME_IN_STATE: Final = "time_in_state_seconds"
ATTR_TIME_IN_STATE_FORMATTED: Final = "time_in_state_formatted"
ATTR_CONSECUTIVE_ERRORS: Final = "consecutive_errors"
ATTR_ALARM_TYPES: Final = "alarm_types"
ATTR_OUT_OF_RANGE: Final = "out_of_range"
