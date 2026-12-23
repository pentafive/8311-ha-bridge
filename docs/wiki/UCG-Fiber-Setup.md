# UniFi Gateway Setup

If your ONU is plugged into a UniFi gateway (UCG-Fiber, UDM-Pro, UDM-SE and others), the gateway has to be told where to find the ONU's management address, `192.168.11.1`. One static route does that. It needs no SSH and no scripts. It is part of UniFi's own settings, so it stays in place.

```
[Home Assistant or Docker host] --> [UniFi gateway] --> [ONU]
          (your LAN)                  (WAN port)     192.168.11.1
```

## Add the Static Route

These steps are from UniFi Network 11.1.61. They were tested on a UCG-Fiber. Other versions may name things a little differently.

1. Open UniFi Network and go to **Settings → Routing Table**
2. Select **Create Route**, then **Static**
3. Enter a name, for example `ONU`
4. Leave **Device** on **Gateway**
5. Select **Interface** and choose the WAN that the ONU is plugged into
6. Under **Destination**, enter the network `192.168.11.1/32`
7. Select **Add**

![Adding the static route](https://raw.githubusercontent.com/pentafive/8311-ha-bridge/main/images/unifi-static-route.png)

## Check It

From the computer that runs Home Assistant or the Docker bridge:

```bash
ping -c 3 192.168.11.1
```

If it answers, you are done. The ONU's own web page at `https://192.168.11.1` works from your LAN now too.

If it does not answer:
- Check that the route uses the WAN the ONU is plugged into
- Check that the ONU's address is still `192.168.11.1`. If you changed it in the 8311 firmware, use your address in the route
- On a Docker host, see [Docker Host Uses the Same Network](#docker-host-uses-the-same-network)
- If the route does not work on your gateway, try the [IP alias](#alternative-ip-alias)

## Alternative: IP Alias

Instead of the route, you can give the gateway's WAN port a second address in the ONU's network, `192.168.11.2/24`. Try the static route first. The alias has two drawbacks:
- UniFi does not know about it and drops it, for example [when the WAN renews its DHCP lease](#why-the-onu-disappears-dhcp-renewals). A script has to put it back, and polls can fail each time
- An update of the gateway's firmware can delete the cron job that runs the script

**Use the route or the alias, not both.** With both, the gateway uses the alias for its connection to the ONU, so you keep the drawbacks.

1. Connect to the gateway over SSH and find the port the ONU is plugged into. `ip -br link` lists them. On a UCG-Fiber it is often `eth6`
2. Set `IFACE` to that port and run:

```bash
IFACE="eth6"  # your port

mkdir -p /data/scripts
cat > /data/scripts/check-was110-alias.sh << EOF
#!/bin/sh
# Put the alias back if UniFi has dropped it
if ! ip addr show $IFACE | grep -q "192.168.11.2/"; then
    ip addr add 192.168.11.2/24 dev $IFACE
    logger -t was110-alias "Restored 192.168.11.2/24 alias to $IFACE"
fi
EOF
chmod +x /data/scripts/check-was110-alias.sh

# Add the alias now, then check it every minute
/data/scripts/check-was110-alias.sh
(crontab -l 2>/dev/null | grep -v check-was110-alias; \
 echo "* * * * * /data/scripts/check-was110-alias.sh") | crontab -
```

3. [Check it](#check-it) as for the route. After a firmware update, run `crontab -l` to see whether the job is still there

## Moving From the Alias to the Route

Earlier versions of this guide used the alias. If it works for you, you can keep it. The route avoids the regular dropouts:

1. Add the static route as described above
2. Connect to the gateway over SSH and stop whatever restores the alias:
   - Run `crontab -e` and delete the line with `check-was110-alias.sh`
   - Delete the scripts: `rm -f /data/scripts/check-was110-alias.sh /data/on-boot.d/20-add-was110-alias.sh`
3. Remove the alias: `ip addr del 192.168.11.2/24 dev eth6`, with your port in place of `eth6`
4. Check that `ping -c 3 192.168.11.1` still answers

One more poll may fail when the alias goes. After that, **SSH Reconnections** should stop rising.

### Why the ONU Disappears: DHCP Renewals

With the alias, the ONU drops out at regular times:

1. Your ISP lends the WAN its address for a limited time, the DHCP lease. The gateway renews it when about half of that time has passed, so a 30-minute lease is renewed every 15 minutes.
2. At each renewal, UniFi sets up the addresses of the WAN port again. The alias is not part of its settings, so it is dropped. Your internet is not affected.
3. Without a route, the ONU cannot be reached until something restores the alias. With a route it stays reachable, but the open SSH connection is still cut.

In Home Assistant, **SSH Reconnections** goes up and **Availability** drops at the same minutes of every hour. The gateway's log shows the renewals:

```bash
journalctl --since "1 hour ago" --no-pager | grep -iE "udhcpc.*renew|was110-alias"
```

On a UCG-Fiber with a 30-minute lease, polls failed at many of the renewals with the alias. With the route alone, none did.

## Docker Host Uses the Same Network

If a Docker network on the host already uses `192.168.11.0/24`, the host looks for the ONU there and not on your LAN. Send that one address to the gateway:

```bash
# GATEWAY_IP: your UniFi gateway's LAN address
# INTERFACE: the host's network interface
ip route add 192.168.11.1/32 via GATEWAY_IP dev INTERFACE
```

To keep it after a reboot on Debian or Ubuntu with `/etc/network/interfaces`, add this under the interface:

```
up ip route add 192.168.11.1/32 via GATEWAY_IP dev INTERFACE
```
