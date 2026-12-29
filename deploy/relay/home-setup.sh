#!/usr/bin/env bash
# Queued UDP relay (home CS2 box side).
#
# Run on the Linux CS2 box:
#   bash home-setup.sh <VPS public IPv4> <VPS WireGuard public key>
#
# Brings up a WireGuard tunnel to the VPS (10.66.0.1) so the home CS2 server's
# UDP 27015/27020 traffic can be relayed without touching the home router. The
# home box initiates the tunnel (outbound UDP 51820) and keeps it alive. RCON
# stays on 127.0.0.1:27015 and is not forwarded by the relay.
set -euo pipefail

VPS_IP="${1:-}"
VPS_WG_PUBKEY="${2:-}"
HOME_TUNNEL_IP="10.66.0.2"
VPS_TUNNEL_IP="10.66.0.1"

if [[ ! "$VPS_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
  echo "Usage: $0 <VPS public IPv4> <VPS WireGuard public key>" >&2
  exit 1
fi
if [[ ! "$VPS_WG_PUBKEY" =~ ^[A-Za-z0-9+/]{43}=$ ]]; then
  echo "Usage: $0 <VPS public IPv4> <VPS WireGuard public key>" >&2
  exit 1
fi

SUDO=""
if [[ "$(id -u)" != "0" ]]; then
  SUDO="sudo"
fi

$SUDO apt-get update -y
$SUDO apt-get install -y wireguard-tools
$SUDO install -d -m 700 /etc/wireguard

if ! $SUDO test -f /etc/wireguard/home.key; then
  $SUDO sh -c 'umask 077; wg genkey > /etc/wireguard/home.key'
fi
HOME_PRIV="$($SUDO cat /etc/wireguard/home.key)"
HOME_PUB="$(printf '%s' "$HOME_PRIV" | wg pubkey)"

$SUDO tee /etc/wireguard/wg0.conf >/dev/null <<EOF
[Interface]
Address = ${HOME_TUNNEL_IP}/24
PrivateKey = ${HOME_PRIV}

[Peer]
# Relay VPS
PublicKey = ${VPS_WG_PUBKEY}
Endpoint = ${VPS_IP}:51820
AllowedIPs = ${VPS_TUNNEL_IP}/32
PersistentKeepalive = 25
EOF
$SUDO chmod 600 /etc/wireguard/wg0.conf /etc/wireguard/home.key
$SUDO systemctl enable --now wg-quick@wg0 >/dev/null 2>&1 || $SUDO systemctl enable wg-quick@wg0
$SUDO systemctl restart wg-quick@wg0

echo
echo "Home WireGuard public key: ${HOME_PUB}"
sleep 3
$SUDO wg show wg0 || true
ping -c 3 -W 2 "$VPS_TUNNEL_IP" || true
