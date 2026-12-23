# Alternative Deployments

Beyond Docker Compose, here are other ways to run 8311 HA Bridge.

## systemd Service (Bare Metal)

For running directly on a Linux host without Docker. Needs Python 3.11 or newer (Debian 12, Ubuntu 24.04).

### Setup

```bash
# Clone and setup
cd /opt
git clone https://github.com/pentafive/8311-ha-bridge.git
cd 8311-ha-bridge
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Configure
cp .env.example .env
nano .env  # Edit your settings
```

### Service File

Create `/etc/systemd/system/8311-ha-bridge.service`:

```ini
[Unit]
Description=8311 HA Bridge - WAS-110 to Home Assistant
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/8311-ha-bridge
Environment=PATH=/opt/8311-ha-bridge/.venv/bin:/usr/bin
EnvironmentFile=/opt/8311-ha-bridge/.env
ExecStart=/opt/8311-ha-bridge/.venv/bin/python3 8311-ha-bridge.py
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

### Enable and Start

```bash
systemctl daemon-reload
systemctl enable 8311-ha-bridge
systemctl start 8311-ha-bridge
systemctl status 8311-ha-bridge
```

### Logs

```bash
journalctl -u 8311-ha-bridge -f
```

## Proxmox LXC Container

Lightweight alternative to full VM.

### Create Container

1. Create Debian/Ubuntu LXC container
2. Ensure network access to WAS-110 subnet
3. Install dependencies:

```bash
apt update && apt install -y python3 python3-venv python3-pip git
```

4. Follow systemd setup above

### Network Notes

- LXC may need bridge configuration for 192.168.11.0/24 access
- Check Proxmox firewall rules

## Synology NAS (Docker)

### Via Container Manager

1. Build the image from the Dockerfile. There is no ready-made image to download
2. Create container with environment variables
3. Map `/etc/localtime` for correct timestamps

### Via SSH

```bash
# SSH to Synology
cd /volume1/docker
git clone https://github.com/pentafive/8311-ha-bridge.git
cd 8311-ha-bridge
cp .env.example .env
nano .env

# Run with Docker Compose
docker compose up -d --build
```

## SSH Key for the Docker Bridge (Optional)

The 8311 firmware usually lets `root` log in without a password. To use a key instead:

```bash
# In the 8311-ha-bridge folder
mkdir -p ssh_keys
ssh-keygen -t ed25519 -f ssh_keys/id_ed25519 -N ""
ssh-copy-id -i ssh_keys/id_ed25519.pub root@192.168.11.1
```

Then remove the `#` before `- ./ssh_keys:/root/.ssh:ro` in `docker-compose.yaml` and run `docker compose up -d`.

## Native Home Assistant Integration

**Recommended for most users.** The integration runs natively in Home Assistant without containers:

1. Install "8311 ONU Monitor" from Settings → Marketplace (HACS on Home Assistant older than 2026.11)
2. Configure via Settings → Devices & Services
3. No Docker, MQTT, or external dependencies

See [Installation](https://github.com/pentafive/8311-ha-bridge#installation) in the README.

## Kubernetes / k3s

There is no ready-made image. Build one and push it to a registry your cluster can reach:

```bash
docker build -t REGISTRY/8311-ha-bridge:2.4.0 .
docker push REGISTRY/8311-ha-bridge:2.4.0
```

Then deploy it, with your registry in place of `REGISTRY`:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: 8311-ha-bridge
spec:
  replicas: 1
  selector:
    matchLabels:
      app: 8311-ha-bridge
  template:
    metadata:
      labels:
        app: 8311-ha-bridge
    spec:
      containers:
      - name: 8311-ha-bridge
        image: REGISTRY/8311-ha-bridge:2.4.0
        env:
        - name: WAS_110_HOST
          value: "192.168.11.1"
        - name: HA_MQTT_BROKER
          valueFrom:
            secretKeyRef:
              name: 8311-secrets
              key: mqtt-broker
        - name: HA_MQTT_PASS
          valueFrom:
            secretKeyRef:
              name: 8311-secrets
              key: mqtt-password
```

**Note:** Ensure pod network can reach 192.168.11.0/24.

## Contributing

Have another deployment method working? Add it here!
