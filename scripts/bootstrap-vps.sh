#!/usr/bin/env bash
# =============================================================================
# One-Time Dokploy VPS Security Hardening Script (Ubuntu / Debian)
# Keeps Dokploy / Traefik ports (80/443) + SSH open while locking down
# Minecraft port 25565/tcp in iptables DOCKER-USER strictly to TCPShield IPs!
#
# Usage: sudo ./scripts/bootstrap-vps.sh
# =============================================================================

set -euo pipefail

SSH_PORT="${SSH_PORT:-22}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FW_INSTALL_PATH="/usr/local/sbin/update-tcpshield-firewall.sh"

if [[ "${EUID}" -ne 0 ]]; then
  echo "[ERROR] Please run as root (sudo)." >&2
  exit 1
fi

echo "=== 1. Installing base security tools ==="
apt-get update -y
apt-get install -y ca-certificates curl ufw fail2ban iptables-persistent

echo "=== 2. Hardening UFW Firewall (preserving SSH + Dokploy Traefik 80/443) ==="
ufw default deny incoming
ufw default allow outgoing
ufw allow "${SSH_PORT}/tcp" comment "SSH access"
ufw allow 80/tcp comment "Dokploy / Traefik HTTP"
ufw allow 443/tcp comment "Dokploy / Traefik HTTPS"
ufw --force enable

echo "=== 3. Enabling Fail2Ban for SSH ==="
systemctl enable --now fail2ban

echo "=== 4. Installing TCPShield Docker-safe firewall script & daily cron ==="
install -m 755 "${SCRIPT_DIR}/update-tcpshield-firewall.sh" "${FW_INSTALL_PATH}"
"${FW_INSTALL_PATH}"

CRON_FILE="/etc/cron.d/mc1-tcpshield-firewall"
cat > "${CRON_FILE}" <<EOF
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/sbin:/bin:/usr/sbin:/usr/bin
0 4 * * * root ${FW_INSTALL_PATH} >/var/log/tcpshield-fw.log 2>&1
EOF
chmod 644 "${CRON_FILE}"
echo "[OK] Installed daily cron job at ${CRON_FILE}"

echo ""
echo "=== Dokploy VPS Hardening Complete! ==="
echo "Next steps:"
echo "  1. Create a Compose service in Dokploy connected to your GitHub repo (branch: main)."
echo "  2. Paste variables from .env.example into Dokploy -> Environment tab & click Deploy."
echo "  3. After first startup, run: /carpet setDefault accurateBlockPlacement true"
echo "  4. Pre-generate chunks: ./scripts/pregen-world.sh 3000 1000"
