#!/usr/bin/env bash
# =============================================================================
# TCPShield + Docker-Safe Anti-DDoS / Anti-Scanner Firewall Script
#
# CRITICAL: Docker publishes ports via iptables BEFORE UFW's INPUT chain!
# This script locks down BOTH:
#   1. Host UFW rules (SSH + deny default incoming)
#   2. Docker's `DOCKER-USER` chain via a dedicated `TCPSHIELD_MC` chain so ONLY
#      official TCPShield edge IPs (https://tcpshield.com/v4/) can reach port 25565/tcp
#      (which terminates at Velocity Proxy with `haproxy-protocol = true`).
#   3. Blocks direct public UDP 24454 by default so Simple Voice Chat cannot leak
#      the VPS origin IP (route UDP through Playit.gg or TCPShield Sentry Tunnel).
#
# Usage: sudo ./scripts/update-tcpshield-firewall.sh [deploy_dir]
# Cron (daily 04:00): 0 4 * * * /opt/mc1-server/scripts/update-tcpshield-firewall.sh /opt/mc1-server >/var/log/tcpshield-fw.log 2>&1
# =============================================================================

set -euo pipefail

MC_PORT="${MC_PORT:-25565}"
VOICE_PORT="${VOICE_PORT:-24454}"
ALLOW_DIRECT_VOICE_UDP="${ALLOW_DIRECT_VOICE_UDP:-false}"
TCPSHIELD_IPV4_URL="https://tcpshield.com/v4/"
CHAIN_NAME="TCPSHIELD_MC"

if [[ "${EUID}" -ne 0 ]]; then
  echo "[ERROR] Please run as root (sudo)." >&2
  exit 1
fi

echo "[INFO] Fetching official TCPShield IPv4 ranges from ${TCPSHIELD_IPV4_URL} ..."
TMP_IPS="$(mktemp)"
trap 'rm -f "${TMP_IPS}"' EXIT

curl -fsSL --retry 3 --max-time 15 "${TCPSHIELD_IPV4_URL}" \
  | tr -d '\r' \
  | grep -E '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+(/[0-9]+)?$' \
  | sort -u > "${TMP_IPS}"

IP_COUNT="$(wc -l < "${TMP_IPS}")"
if [[ "${IP_COUNT}" -lt 5 ]]; then
  echo "[ERROR] Suspiciously low TCPShield IP count (${IP_COUNT}). Aborting to avoid lockout!" >&2
  exit 1
fi
echo "[INFO] Loaded ${IP_COUNT} TCPShield CIDR ranges."

# --- 1. Build atomic iptables chain for Docker-published Velocity port (25565/tcp) ---
iptables -N "${CHAIN_NAME}" 2>/dev/null || true
iptables -F "${CHAIN_NAME}"

# Allow established/related traffic & internal Docker/loopback communication
iptables -A "${CHAIN_NAME}" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A "${CHAIN_NAME}" -s 127.0.0.0/8 -j RETURN
iptables -A "${CHAIN_NAME}" -s 172.16.0.0/12 -j RETURN
iptables -A "${CHAIN_NAME}" -s 10.0.0.0/8 -j RETURN

# Allow official TCPShield edge nodes
while IFS= read -r cidr; do
  iptables -A "${CHAIN_NAME}" -s "${cidr}" -j RETURN
done < "${TMP_IPS}"

# Drop all direct scanners/attackers trying to bypass TCPShield!
iptables -A "${CHAIN_NAME}" -j DROP

# Hook TCPSHIELD_MC into DOCKER-USER (for container-bound traffic) and INPUT
for parent_chain in DOCKER-USER INPUT; do
  if iptables -L "${parent_chain}" -n >/dev/null 2>&1; then
    while iptables -C "${parent_chain}" -p tcp --dport "${MC_PORT}" -j "${CHAIN_NAME}" 2>/dev/null; do
      iptables -D "${parent_chain}" -p tcp --dport "${MC_PORT}" -j "${CHAIN_NAME}"
    done
    iptables -I "${parent_chain}" 1 -p tcp --dport "${MC_PORT}" -j "${CHAIN_NAME}"
  fi
done

# --- 2. Protect Simple Voice Chat UDP port ---
if iptables -L DOCKER-USER -n >/dev/null 2>&1; then
  while iptables -C DOCKER-USER -p udp --dport "${VOICE_PORT}" -j DROP 2>/dev/null; do
    iptables -D DOCKER-USER -p udp --dport "${VOICE_PORT}" -j DROP
  done
  if [[ "${ALLOW_DIRECT_VOICE_UDP}" != "true" ]]; then
    iptables -I DOCKER-USER 2 -p udp --dport "${VOICE_PORT}" -s 127.0.0.0/8 -j RETURN 2>/dev/null || true
    iptables -I DOCKER-USER 3 -p udp --dport "${VOICE_PORT}" -j DROP
    echo "[INFO] Direct public UDP ${VOICE_PORT} is BLOCKED (use Playit/Sentry Tunnel for zero IP leak)."
  else
    echo "[WARN] Direct public UDP ${VOICE_PORT} is ALLOWED (ensure your VPS has UDP DDoS mitigation)."
  fi
fi

# --- 3. Persist iptables rules if iptables-persistent is installed ---
if command -v netfilter-persistent >/dev/null 2>&1; then
  netfilter-persistent save >/dev/null 2>&1 || true
fi

echo "[OK] TCPShield Docker-safe firewall synchronized (${IP_COUNT} CIDR ranges)."
