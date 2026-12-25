#!/usr/bin/env bash
# Reproducibly compiles the 100% server-side Fabric 26.4.1 mod `mc1-human-ai`
# against the exact unobfuscated Minecraft 26.4.1 + Fabric API + Carpet jars
# using Java 25 (eclipse-temurin:25-jdk).
# Set MC_CLASSPATH_DIR to a directory containing only the extracted .jar files
# (`versions/26.4.1/server-26.4.1.jar`, `mods/fabric-{api,carpet}-*.jar`, `libraries/**/*.jar`)
# to build without mounting the production mc-data volume.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="${REPO_ROOT}/mods-src/mc1-human-ai"
OUT_DIR="${REPO_ROOT}/mods-custom"
JAR_NAME="mc1-human-ai-1.0.0.jar"
BUILD_CPUS="${BUILD_CPUS:-1}"
BUILD_MEM="${BUILD_MEM:-1g}"

if [[ -n "${MC_CLASSPATH_DIR:-}" ]]; then
  if [[ ! -d "${MC_CLASSPATH_DIR}" ]]; then
    echo "ERROR: MC_CLASSPATH_DIR does not exist: ${MC_CLASSPATH_DIR}" >&2
    exit 1
  fi
  DATA_MOUNT="${MC_CLASSPATH_DIR}:/mcdata:ro"
  echo "[BUILD] Compiling ${JAR_NAME} against MC_CLASSPATH_DIR=${MC_CLASSPATH_DIR} using eclipse-temurin:25-jdk..."
else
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
  DATA_MOUNT="${MC_DATA_VOL}:/mcdata:ro"
  echo "[BUILD] Compiling ${JAR_NAME} against volume ${MC_DATA_VOL} using eclipse-temurin:25-jdk..."
fi

mkdir -p "${OUT_DIR}"

docker run --rm \
  --cpus="${BUILD_CPUS}" \
  --memory="${BUILD_MEM}" \
  --memory-swap="${BUILD_MEM}" \
  --network none \
  -v "${DATA_MOUNT}" \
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
