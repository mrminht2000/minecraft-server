#!/usr/bin/env bash
# =============================================================================
# TCPShield + Docker-Safe Anti-DDoS / Anti-Scanner Firewall Script
#
# CRITICAL:
#   1. Docker publishes ports via PREROUTING DNAT -> FORWARD -> DOCKER-USER,
#      bypassing UFW's INPUT chain AND rewriting dst port (25565 -> 25577).
#   2. This script hooks `TCPSHIELD_MC` into `DOCKER-USER` matching BOTH
#      conntrack original port (`--ctorigdstport 25565`) and container port
#      (`--dport 25577`), allowing ONLY official TCPShield IPv4 CIDRs
#      (`https://tcpshield.com/v4/` + `https://tcpshield.com/v4-cf/`).
#   3. Blocks direct public UDP 24454 by default so Simple Voice Chat cannot leak
#      the VPS origin IP (route UDP through Playit.gg or TCPShield Sentry Tunnel).
#
# Usage: sudo ./scripts/update-tcpshield-firewall.sh
# Cron (daily 04:00): 0 4 * * * root /usr/local/sbin/update-tcpshield-firewall.sh >/var/log/tcpshield-fw.log 2>&1
# =============================================================================

set -euo pipefail

MC_PORT="${MC_PORT:-25565}"
PROXY_INTERNAL_PORT="${PROXY_INTERNAL_PORT:-25577}"
VOICE_PORT="${VOICE_PORT:-24454}"
ALLOW_DIRECT_VOICE_UDP="${ALLOW_DIRECT_VOICE_UDP:-false}"
TCPSHIELD_URLS=(
  "https://tcpshield.com/v4/"
  "https://tcpshield.com/v4-cf/"
)
CHAIN_NAME="TCPSHIELD_MC"

if [[ "${EUID}" -ne 0 ]]; then
  echo "[ERROR] Please run as root (sudo)." >&2
  exit 1
fi

echo "[INFO] Fetching official TCPShield IPv4 ranges..."
TMP_RAW="$(mktemp)"
TMP_IPS="$(mktemp)"
trap 'rm -f "${TMP_RAW}" "${TMP_IPS}"' EXIT

for url in "${TCPSHIELD_URLS[@]}"; do
  if curl -fsSL --retry 3 --max-time 15 "${url}" >> "${TMP_RAW}"; then
    printf '\n' >> "${TMP_RAW}"
  else
    echo "[WARN] Failed to fetch ${url}" >&2
  fi
done

tr -d '\r' < "${TMP_RAW}" \
  | grep -E '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+(/[0-9]+)?$' \
  | sort -u > "${TMP_IPS}"

IP_COUNT="$(wc -l < "${TMP_IPS}")"
if [[ "${IP_COUNT}" -lt 2 ]]; then
  echo "[ERROR] Suspiciously low TCPShield IP count (${IP_COUNT}). Aborting to avoid lockout!" >&2
  exit 1
fi
echo "[INFO] Loaded ${IP_COUNT} unique TCPShield IPv4 CIDR ranges."

# --- 1. Build atomic iptables chain for Docker-published Velocity port ---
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

# Hook TCPSHIELD_MC into DOCKER-USER (after PREROUTING DNAT: match both ctorigdstport and container port)
if iptables -L DOCKER-USER -n >/dev/null 2>&1; then
  # Clean up any previous hooks
  while iptables -C DOCKER-USER -p tcp -m conntrack --ctorigdstport "${MC_PORT}" -j "${CHAIN_NAME}" 2>/dev/null; do
    iptables -D DOCKER-USER -p tcp -m conntrack --ctorigdstport "${MC_PORT}" -j "${CHAIN_NAME}"
  done
  while iptables -C DOCKER-USER -p tcp --dport "${PROXY_INTERNAL_PORT}" -j "${CHAIN_NAME}" 2>/dev/null; do
    iptables -D DOCKER-USER -p tcp --dport "${PROXY_INTERNAL_PORT}" -j "${CHAIN_NAME}"
  done
  while iptables -C DOCKER-USER -p tcp --dport "${MC_PORT}" -j "${CHAIN_NAME}" 2>/dev/null; do
    iptables -D DOCKER-USER -p tcp --dport "${MC_PORT}" -j "${CHAIN_NAME}"
  done

  iptables -I DOCKER-USER 1 -p tcp -m conntrack --ctorigdstport "${MC_PORT}" -j "${CHAIN_NAME}"
  iptables -I DOCKER-USER 2 -p tcp --dport "${PROXY_INTERNAL_PORT}" -j "${CHAIN_NAME}"
fi

# Also guard host INPUT chain on MC_PORT
if iptables -L INPUT -n >/dev/null 2>&1; then
  while iptables -C INPUT -p tcp --dport "${MC_PORT}" -j "${CHAIN_NAME}" 2>/dev/null; do
    iptables -D INPUT -p tcp --dport "${MC_PORT}" -j "${CHAIN_NAME}"
  done
  iptables -I INPUT 1 -p tcp --dport "${MC_PORT}" -j "${CHAIN_NAME}"
fi

# --- 2. Protect Simple Voice Chat UDP port ---
if iptables -L DOCKER-USER -n >/dev/null 2>&1; then
  while iptables -C DOCKER-USER -p udp --dport "${VOICE_PORT}" -j DROP 2>/dev/null; do
    iptables -D DOCKER-USER -p udp --dport "${VOICE_PORT}" -j DROP
  done
  while iptables -C DOCKER-USER -p udp --dport "${VOICE_PORT}" -s 127.0.0.0/8 -j RETURN 2>/dev/null; do
    iptables -D DOCKER-USER -p udp --dport "${VOICE_PORT}" -s 127.0.0.0/8 -j RETURN
  done
  if [[ "${ALLOW_DIRECT_VOICE_UDP}" != "true" ]]; then
    iptables -I DOCKER-USER 3 -p udp --dport "${VOICE_PORT}" -s 127.0.0.0/8 -j RETURN
    iptables -I DOCKER-USER 4 -p udp --dport "${VOICE_PORT}" -j DROP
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
