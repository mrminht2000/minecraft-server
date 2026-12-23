#!/usr/bin/env bash
# Reproducibly compiles the 100% server-side Fabric 26.4.1 mod `mc1-human-ai`
# against the exact unobfuscated Minecraft 26.4.1 + Fabric API + Carpet jars
# from the running mc-data Docker volume using Java 25 (eclipse-temurin:25-jdk).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="${REPO_ROOT}/mods-src/mc1-human-ai"
OUT_DIR="${REPO_ROOT}/mods-custom"
JAR_NAME="mc1-human-ai-1.0.0.jar"

MC_CONTAINER="${MC_CONTAINER:-$(docker ps --format '{{.Names}}' | grep -E 'minecraft-server.*-mc-1$' | head -n1 || true)}"
if [[ -z "${MC_CONTAINER}" ]]; then
  echo "ERROR: Could not locate running Minecraft server container." >&2
  exit 1
fi

MC_DATA_VOL="$(docker inspect "${MC_CONTAINER}" --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}')"
if [[ -z "${MC_DATA_VOL}" ]]; then
  echo "ERROR: Could not locate /data Docker volume on ${MC_CONTAINER}." >&2
  exit 1
fi

mkdir -p "${OUT_DIR}"
echo "[BUILD] Compiling ${JAR_NAME} against volume ${MC_DATA_VOL} using eclipse-temurin:25-jdk..."

docker run --rm \
  -v "${MC_DATA_VOL}:/mcdata:ro" \
  -v "${SRC_DIR}:/src:ro" \
  -v "${OUT_DIR}:/out" \
  eclipse-temurin:25-jdk bash -euo pipefail -c '
    mkdir -p /tmp/fapi /tmp/classes
    cd /tmp/fapi
    jar xf /mcdata/mods/fabric-api-*.jar META-INF/jars

    CP=""
    for j in /mcdata/versions/26.4.1/server-26.4.1.jar \
             /mcdata/mods/fabric-carpet-*.jar \
             /tmp/fapi/META-INF/jars/*.jar \
             $(find /mcdata/libraries -name "*.jar"); do
      CP="${CP:+${CP}:}${j}"
    done

    find /src/src/main/java -name "*.java" > /tmp/sources.txt
    javac --release 25 -Xlint:deprecation -Xlint:unchecked -cp "${CP}" -d /tmp/classes @/tmp/sources.txt
    cp -r /src/src/main/resources/* /tmp/classes/
    jar cf "/out/'"${JAR_NAME}"'" -C /tmp/classes .
    echo "[OK] Built /out/'"${JAR_NAME}"' ($(stat -c%s /out/'"${JAR_NAME}"') bytes)"
  '

ls -lh "${OUT_DIR}/${JAR_NAME}"
