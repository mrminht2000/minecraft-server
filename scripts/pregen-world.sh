#!/usr/bin/env bash
# =============================================================================
# Pre-generate world chunks using Chunky via internal RCON
# Auto-detects the running Minecraft container (works with Dokploy Compose!)
#
# Usage: ./scripts/pregen-world.sh [overworld_radius] [nether_radius]
# Default: Overworld 3000 blocks (6000x6000), Nether 1000 blocks (2000x2000)
# =============================================================================

set -euo pipefail

OVERWORLD_RADIUS="${1:-3000}"
NETHER_RADIUS="${2:-1000}"
CONTAINER="${CONTAINER:-$(docker ps --filter "ancestor=itzg/minecraft-server:java25" --format "{{.Names}}" | head -n1)}"

if [[ -z "${CONTAINER}" ]]; then
  echo "[ERROR] Could not find running itzg/minecraft-server:java25 container." >&2
  echo "        Pass explicitly via: CONTAINER=<container_name> ./scripts/pregen-world.sh" >&2
  exit 1
fi

echo "[INFO] Queueing Chunky pre-generation on container '${CONTAINER}'..."
echo "       Overworld radius: ${OVERWORLD_RADIUS} blocks"
echo "       Nether radius:    ${NETHER_RADIUS} blocks"

docker exec "${CONTAINER}" rcon-cli "chunky world minecraft:overworld"
docker exec "${CONTAINER}" rcon-cli "chunky center 0 0"
docker exec "${CONTAINER}" rcon-cli "chunky radius ${OVERWORLD_RADIUS}"
docker exec "${CONTAINER}" rcon-cli "chunky start"

echo "[OK] Overworld pre-generation started! Monitor progress with:"
echo "     docker logs -f ${CONTAINER} | grep -i chunky"
echo ""
echo "Once Overworld finishes, run Nether pre-gen with:"
echo "     docker exec ${CONTAINER} rcon-cli 'chunky world minecraft:the_nether' && \\"
echo "     docker exec ${CONTAINER} rcon-cli 'chunky radius ${NETHER_RADIUS}' && \\"
echo "     docker exec ${CONTAINER} rcon-cli 'chunky start'"
