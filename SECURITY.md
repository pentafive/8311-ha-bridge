# Security Policy

## Supported Versions

Only the latest release gets security fixes. Please update before reporting a problem.

## Reporting a Vulnerability

If you discover a security vulnerability in 8311 HA Bridge, please report it responsibly:

1. **Do NOT open a public issue**
2. **Email**: pentafive@gmail.com with subject "8311-ha-bridge Security Issue"
3. **Include**:
   - Description of the vulnerability
   - Steps to reproduce
   - Potential impact
   - Any suggested fixes (optional)

## Response Timeline

- **Acknowledgment**: Within 48 hours
- **Initial assessment**: Within 1 week
- **Fix timeline**: Depends on severity, typically 1-4 weeks

## Security Considerations

### Credentials

- **Integration:** Home Assistant stores the SSH username and password in its configuration folder, unencrypted, and includes them in backups. Downloaded diagnostics leave out the password and the serial numbers
- **Docker bridge:** SSH and MQTT credentials are stored in environment variables
- **Never commit `.env` files** - only `.env.example` with placeholders
- Consider using Docker secrets or a secrets manager in production

### Network Security

- Both versions connect to the ONU over SSH (port 22)
- The bridge connects to the MQTT broker (default port 1883) without encryption. TLS is not supported, so keep the broker on a network you trust
- Restrict network access to the bridge container

### Restart Button

- The Restart button reboots the ONU and is off by default in both versions
- With `RESTART_BUTTON_ENABLED=True`, anyone who can publish to your MQTT broker can reboot the ONU. Use broker accounts and access rules to limit this
- Apart from this button, both versions only read from the ONU

### SSH Security

- Both versions use the `asyncssh` library
- The SSH host key of the ONU is not checked, so another device that takes over its address would not be noticed. Keep the ONU on a network you trust
- 8311 firmware allows root login without a password until you set one. Consider setting one on the ONU

### Logging

- Debug mode may log sensitive information
- Keep `DEBUG_MODE=False` in production
- Review logs before sharing in issue reports

## Scope

This security policy covers:
- The Home Assistant integration (`custom_components/was110_8311`)
- The Docker/MQTT bridge (`8311-ha-bridge.py`)
- Docker configuration files
- Example configurations

It does NOT cover:
- WAS-110 device security (see [8311 community](https://github.com/up-n-atom/8311))
- Home Assistant security
- MQTT broker security
