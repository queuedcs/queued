#!/usr/bin/env bash
# Queued UDP relay (VPS side) for the home CS2 server.
#
# Run as root on a fresh Ubuntu/Debian VPS:
#   bash vps-setup.sh <home-wireguard-public-key>
#
# Forwards only UDP 27015 (game) and UDP 27020 (GOTV) through WireGuard to the
# home box at 10.66.0.2. TCP is never forwarded, so CS2 RCON stays local on the
# home box (127.0.0.1:27015). No home router changes are needed: the home box
# opens the WireGuard tunnel outbound and keeps it alive.
set -euo pipefail

HOME_WG_PUBKEY="${1:-}"
HOME_TUNNEL_IP="10.66.0.2"
VPS_TUNNEL_IP="10.66.0.1"
WG_PORT="51820"
GAME_PORTS=(27015 27020)

if [[ "$(id -u)" != "0" ]]; then
  echo "Run as root." >&2
  exit 1
fi
if [[ ! "$HOME_WG_PUBKEY" =~ ^[A-Za-z0-9+/]{43}=$ ]]; then
  echo "Usage: $0 <home WireGuard public key>" >&2
  exit 1
fi

IFACE="$(ip -4 route show default | awk '{for (i=1;i<=NF;i++) if ($i=="dev") {print $(i+1); exit}}')"
if [[ -z "$IFACE" || "$IFACE" == "wg0" ]]; then
  echo "Could not detect the public network interface." >&2
  exit 1
fi
echo "Public interface: $IFACE"

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y wireguard iptables iproute2

echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-queued-relay.conf
sysctl -q net.ipv4.ip_forward=1

install -d -m 700 /etc/wireguard
umask 077
if [[ ! -f /etc/wireguard/vps.key ]]; then
  wg genkey > /etc/wireguard/vps.key
fi
wg pubkey < /etc/wireguard/vps.key > /etc/wireguard/vps.pub

# Start clean if this is a re-run (PostDown removes the old rules).
systemctl disable --now wg-quick@wg0 >/dev/null 2>&1 || true

cat > /etc/wireguard/wg0.conf <<EOF
[Interface]
Address = ${VPS_TUNNEL_IP}/24
ListenPort = ${WG_PORT}
PrivateKey = $(cat /etc/wireguard/vps.key)
PostUp = iptables -A INPUT -p udp --dport ${WG_PORT} -j ACCEPT
PostUp = iptables -A INPUT -p udp --dport 27015 -j ACCEPT
PostUp = iptables -A INPUT -p udp --dport 27020 -j ACCEPT
PostUp = iptables -I FORWARD 1 -i wg0 -j ACCEPT
PostUp = iptables -I FORWARD 1 -o wg0 -j ACCEPT
PostUp = iptables -t nat -A POSTROUTING -o wg0 -j MASQUERADE
PostUp = iptables -t nat -A PREROUTING -i ${IFACE} -p udp --dport 27015 -j DNAT --to-destination ${HOME_TUNNEL_IP}:27015
PostUp = iptables -t nat -A PREROUTING -i ${IFACE} -p udp --dport 27020 -j DNAT --to-destination ${HOME_TUNNEL_IP}:27020
PostDown = iptables -D INPUT -p udp --dport ${WG_PORT} -j ACCEPT || true
PostDown = iptables -D INPUT -p udp --dport 27015 -j ACCEPT || true
PostDown = iptables -D INPUT -p udp --dport 27020 -j ACCEPT || true
PostDown = iptables -D FORWARD -i wg0 -j ACCEPT || true
PostDown = iptables -D FORWARD -o wg0 -j ACCEPT || true
PostDown = iptables -t nat -D POSTROUTING -o wg0 -j MASQUERADE || true
PostDown = iptables -t nat -D PREROUTING -i ${IFACE} -p udp --dport 27015 -j DNAT --to-destination ${HOME_TUNNEL_IP}:27015 || true
PostDown = iptables -t nat -D PREROUTING -i ${IFACE} -p udp --dport 27020 -j DNAT --to-destination ${HOME_TUNNEL_IP}:27020 || true

[Peer]
# Home CS2 box
PublicKey = ${HOME_WG_PUBKEY}
AllowedIPs = ${HOME_TUNNEL_IP}/32
EOF
chmod 600 /etc/wireguard/wg0.conf /etc/wireguard/vps.key

# If a local firewall is already active on this image, allow only what the
# relay needs (SSH is left as the provider configured it).
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow "${WG_PORT}/udp" >/dev/null
  ufw allow 27015/udp >/dev/null
  ufw allow 27020/udp >/dev/null
  ufw route allow in on wg0 >/dev/null || true
  ufw route allow out on wg0 >/dev/null || true
fi

systemctl enable --now wg-quick@wg0

echo
echo "VPS WireGuard public key: $(cat /etc/wireguard/vps.pub)"
echo "Relay target: ${HOME_TUNNEL_IP} UDP 27015 and UDP 27020 (no TCP forwarded)"
systemctl --no-pager --full status wg-quick@wg0 | head -n 12
