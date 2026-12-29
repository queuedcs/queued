# VPS relay for the home CS2 server

When the home router cannot be configured (for example a Spectrum SAX1V1S router
that is managed only by the account holder in the My Spectrum app, with no local
admin page and no UPnP IGD), a small public VPS can relay the game traffic. The
home router is not touched: the Linux box opens an outbound WireGuard tunnel and
the VPS forwards only UDP 27015 (game) and UDP 27020 (GOTV) through it.

```
players ── UDP 27015/27020 ──► VPS public IPv4
                                  │  DNAT + SNAT
                                  ▼
                         WireGuard 10.66.0.0/24
                                  │  (home box dials out, keepalive 25s)
                                  ▼
                     home Linux box: QueuedReporter + CS2 :27015
                                  ▲ RCON only on 127.0.0.1:27015 (never relayed)
```

This is an application-transparent IP relay (unlike playit.gg, which lists
Counter-Strike 2 as unsupported), so all plugin, warmup, and RCON behavior on
the home box stays exactly as documented in `deploy/LINUX.md`. It adds one
network hop; choose a VPS close to the home box (Palm Harbor, FL -> Miami is
the lowest-latency option; Atlanta or Dallas are next).

## What to rent

- A small Ubuntu 24.04/26.04 VPS with a public IPv4, 1 vCPU / 1 GB RAM is
  plenty for WireGuard forwarding. Pick **Miami** (Vultr or Linode, about
  $5/month with hourly billing) or **Atlanta/Dallas** if Miami is unavailable.
- 1 TB+ monthly transfer is plenty: a 10-player CS2 match uses roughly
  0.5-1.5 Mbps, well under a gigabyte for 40 minutes.
- Oracle Cloud Always Free (US East) also works if signup succeeds, but has no
  Miami location and more signup friction; a $5/month VPS is simpler.
- Do **not** enable a provider cloud firewall that blocks UDP 27015/27020 or
  UDP 51820. SSH stays open to you only.

## Setup

The scripts are in `deploy/relay/`:

- `vps-setup.sh` runs as root on the VPS and installs WireGuard, enables IPv4
  forwarding, and installs the DNAT/SNAT rules through `wg-quick` so they come
  back after reboot.
- `home-setup.sh` runs on the Linux CS2 box (needs `sudo`) and creates the
  tunnel to the VPS with `PersistentKeepalive = 25`.

1. Make an SSH key on the Linux box for the VPS (or reuse your own):
   `ssh-keygen -t ed25519 -f ~/.ssh/queued_relay_ed25519 -N ""`.
   Add the `.pub` file as an SSH key when creating the VPS (Vultr/Linode both
   let you paste it at deploy time). Do not paste passwords into chat or Git.
2. From the Linux box, copy `deploy/relay/vps-setup.sh` to the VPS and run it
   with the home box's WireGuard **public** key (not the private key; step 3
   prints it). Keep the VPS public key it prints at the end.
3. On the Linux box run:
   `sudo bash deploy/relay/home-setup.sh <VPS_IP> <VPS_WG_PUBKEY>`.
4. Verify the tunnel from the box: `sudo wg show` shows a handshake and
   `ping -c 3 10.66.0.1` succeeds.
5. Point the Queued server entry and the plugin at the VPS address:
   - `QueuedReporter.json`: `"ServerAddr": "<VPS_IP>:27015"`
   - `python3 owner/add_server.py --region NA --addr <VPS_IP>:27015 --rcon-addr 127.0.0.1:27015 --label "Official NA" --max-matches 1`
   - `python3 owner/set_server.py --addr <VPS_IP>:27015 --open`
   RCON stays on the home box loopback; players only ever see `VPS_IP:27015`.
6. Test from outside the home network (not from the same Wi-Fi): send a
   Source A2S_INFO query to `<VPS_IP>:27015` and expect a reply with the
   server name, or confirm the connect flow with a real player. A query from
   the home box itself also loops through the VPS and home tunnel, but a
   cellular/other-network check is the real proof.

## Precautions

- **Only UDP 27015 and UDP 27020 are forwarded.** Never add TCP 27015 to the
  VPS relay. RCON uses `127.0.0.1:27015` on the box and
  `queued-rcon-guard.service` drops non-loopback TCP 27015 there.
- WireGuard keys never go in chat, Git, or the website. The VPS allows only
  the staff-side SSH key; keep that private key chmod 600.
- Keep Ethernet (`enp0s31f6`, `192.168.1.31`) as the IPv4 default route; the
  box has a Wi-Fi interface too (`192.168.1.138`) but its route metric is
  higher, so game traffic and the tunnel use Ethernet.
- The home box must stay awake and online. If it loses power or Internet,
  matches stop even though the VPS is up. Use `systemctl --user enable
  cs2-server.service` (already enabled) and disable sleep on the box.
- The VPS public IP is the only address players see; it hides the home IP and
  absorbs scanning/DoS. A cheap VPS can still be null-routed under a large
  DDoS; the relay is not a guarantee against a determined attacker.
- If the host ISP changes the home IP, the tunnel still works because the box
  dials out. If the VPS IP changes, update `ServerAddr` and the `servers` row.
- The relay itself does not add regions. It serves the region where the VPS
  lives (NA here). EU/AS servers need their own host; use DatHost
  pay-as-you-go only when there is real demand in those regions.
- This costs about $5/month. If a one-time payment to the account holder for
  the two router rules would be cheaper and the rules are verified working
  before paying, that removes the relay hop and monthly fee; otherwise the
  relay is the dependable, permission-free route.
