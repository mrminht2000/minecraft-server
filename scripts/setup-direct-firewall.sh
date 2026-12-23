#!/usr/bin/env bash
# =============================================================================
# Direct Singapore VPS Anti-Flood / Anti-Scanner Firewall (Docker-Safe)
#
# Replaces TCPShield IP whitelist when using Direct VPS + Hidden Port + DNS SRV:
#   - Removes legacy TCPSHIELD_MC hooks & cron job
#   - Protects hidden Minecraft port (default 35421/tcp -> Velocity 25577/tcp)
#     with per-IP connection limit + NEW-connection rate limit
#   - Keeps direct UDP 24454 blocked by default unless explicitly enabled
# =============================================================================

set -euo pipefail

MC_PORT="${MC_PORT:-35421}"
PROXY_INTERNAL_PORT="${PROXY_INTERNAL_PORT:-25577}"
VOICE_PORT="${VOICE_PORT:-24454}"
ALLOW_DIRECT_VOICE_UDP="${ALLOW_DIRECT_VOICE_UDP:-false}"
CHAIN_NAME="MC1_DIRECT_GUARD"

if [[ "${EUID}" -ne 0 ]]; then
  echo "[ERROR] Please run as root (sudo)." >&2
  exit 1
fi

# --- 1. Remove legacy TCPShield cron & iptables hooks ---
rm -f /etc/cron.d/mc1-tcpshield-firewall

for tbl_chain in "DOCKER-USER" "INPUT"; do
  if iptables -L "${tbl_chain}" -n >/dev/null 2>&1; then
    while iptables -S "${tbl_chain}" | grep -q "TCPSHIELD_MC"; do
      RULE=$(iptables -S "${tbl_chain}" | grep "TCPSHIELD_MC" | head -n1 | sed 's/^-A /-D /')
      # shellcheck disable=SC2086
      iptables ${RULE} || break
    done
    while iptables -S "${tbl_chain}" | grep -q "${CHAIN_NAME}"; do
      RULE=$(iptables -S "${tbl_chain}" | grep "${CHAIN_NAME}" | head -n1 | sed 's/^-A /-D /')
      # shellcheck disable=SC2086
      iptables ${RULE} || break
    done
  fi
done

if iptables -L TCPSHIELD_MC -n >/dev/null 2>&1; then
  iptables -F TCPSHIELD_MC
  iptables -X TCPSHIELD_MC || true
fi

# --- 2. Build per-IP anti-flood chain for hidden MC port ---
iptables -N "${CHAIN_NAME}" 2>/dev/null || true
iptables -F "${CHAIN_NAME}"

iptables -A "${CHAIN_NAME}" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A "${CHAIN_NAME}" -s 127.0.0.0/8 -j RETURN
iptables -A "${CHAIN_NAME}" -s 172.16.0.0/12 -j RETURN
iptables -A "${CHAIN_NAME}" -s 10.0.0.0/8 -j RETURN
# Drop invalid TCP packets
iptables -A "${CHAIN_NAME}" -m conntrack --ctstate INVALID -j DROP
# Cap concurrent connections per IP (plenty for LAN/family playing together)
iptables -A "${CHAIN_NAME}" -p tcp --syn -m connlimit --connlimit-above 8 --connlimit-mask 32 -j DROP
# Cap NEW connection burst/rate per IP (allows server list refresh + reconnects, blocks floods)
iptables -A "${CHAIN_NAME}" -p tcp --syn -m hashlimit \
  --hashlimit-name mc1_syn \
  --hashlimit-mode srcip \
  --hashlimit-above 15/minute \
  --hashlimit-burst 20 -j DROP
iptables -A "${CHAIN_NAME}" -j RETURN

if iptables -L DOCKER-USER -n >/dev/null 2>&1; then
  iptables -I DOCKER-USER 1 -p tcp -m conntrack --ctorigdstport "${MC_PORT}" -j "${CHAIN_NAME}"
  iptables -I DOCKER-USER 2 -p tcp --dport "${PROXY_INTERNAL_PORT}" -j "${CHAIN_NAME}"
fi

# --- 3. Keep UDP Voice Chat port blocked unless opted in ---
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
  fi
fi

# --- 4. Persist rules ---
if command -v netfilter-persistent >/dev/null 2>&1; then
  netfilter-persistent save >/dev/null 2>&1 || true
fi

echo "[OK] Direct anti-flood firewall active for hidden port ${MC_PORT}/tcp (TCPShield removed)."
