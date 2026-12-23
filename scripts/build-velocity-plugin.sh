#!/usr/bin/env bash
# Compiles the lightweight Velocity 4.4.1 Auto-Reconnect plugin against the
# exact velocity jar from the running proxy-data volume using Java 25.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="${REPO_ROOT}/mods-src/mc1-velocity-reconnect"
OUT_DIR="${REPO_ROOT}/proxy-plugins"
JAR_NAME="mc1-velocity-reconnect-1.0.0.jar"

PROXY_CONTAINER="${PROXY_CONTAINER:-$(docker ps --format '{{.Names}}' | grep -E 'minecraft-server.*-proxy-1$' | head -n1 || true)}"
if [[ -z "${PROXY_CONTAINER}" ]]; then
  echo "ERROR: Could not locate running Velocity proxy container." >&2
  exit 1
fi

PROXY_DATA_VOL="$(docker inspect "${PROXY_CONTAINER}" --format '{{range .Mounts}}{{if eq .Destination "/server"}}{{.Name}}{{end}}{{end}}')"
if [[ -z "${PROXY_DATA_VOL}" ]]; then
  echo "ERROR: Could not locate /server Docker volume on ${PROXY_CONTAINER}." >&2
  exit 1
fi

mkdir -p "${OUT_DIR}"
echo "[BUILD] Compiling ${JAR_NAME} against volume ${PROXY_DATA_VOL} using eclipse-temurin:25-jdk..."

docker run --rm \
  -v "${PROXY_DATA_VOL}:/proxydata:ro" \
  -v "${SRC_DIR}:/src:ro" \
  -v "${OUT_DIR}:/out" \
  eclipse-temurin:25-jdk bash -euo pipefail -c '
    mkdir -p /tmp/classes
    VEL_JAR="$(ls /proxydata/velocity-*.jar | head -n1)"
    find /src/src/main/java -name "*.java" > /tmp/sources.txt
    javac --release 21 -cp "${VEL_JAR}" -d /tmp/classes @/tmp/sources.txt
    cp -r /src/src/main/resources/* /tmp/classes/
    jar cf "/out/'"${JAR_NAME}"'" -C /tmp/classes .
    echo "[OK] Built /out/'"${JAR_NAME}"' ($(stat -c%s /out/'"${JAR_NAME}"') bytes)"
  '

ls -lh "${OUT_DIR}/${JAR_NAME}"
