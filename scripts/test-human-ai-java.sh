#!/usr/bin/env bash
# Compiles and runs standalone Java unit tests for `mc1-human-ai` against the
# built jar (`mods-custom/mc1-human-ai-1.0.0.jar`) and Minecraft/Fabric/Carpet jars.
# Usage:
#   MC_CLASSPATH_DIR=/home/ubuntu/mc1-build-classpath bash scripts/test-human-ai-java.sh

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="${REPO_ROOT}/mods-src/mc1-human-ai"
OUT_DIR="${REPO_ROOT}/mods-custom"
JAR_NAME="mc1-human-ai-1.0.0.jar"
BUILD_CPUS="${BUILD_CPUS:-1}"
BUILD_MEM="${BUILD_MEM:-2g}"

if [[ ! -f "${OUT_DIR}/${JAR_NAME}" ]]; then
  echo "ERROR: Missing built jar ${OUT_DIR}/${JAR_NAME}. Run scripts/build-human-ai-mod.sh first." >&2
  exit 1
fi

if [[ -n "${MC_CLASSPATH_DIR:-}" ]]; then
  if [[ ! -d "${MC_CLASSPATH_DIR}" ]]; then
    echo "ERROR: MC_CLASSPATH_DIR does not exist: ${MC_CLASSPATH_DIR}" >&2
    exit 1
  fi
  DATA_MOUNT="${MC_CLASSPATH_DIR}:/mcdata:ro"
else
  MC_CONTAINER="${MC_CONTAINER:-$(docker ps --format '{{.Names}}' | grep -E 'minecraft-server.*-mc-1$' | head -n1 || true)}"
  if [[ -z "${MC_CONTAINER}" ]]; then
    echo "ERROR: Set MC_CLASSPATH_DIR or have a running Minecraft server container." >&2
    exit 1
  fi
  MC_DATA_VOL="$(docker inspect "${MC_CONTAINER}" --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}')"
  if [[ -z "${MC_DATA_VOL}" ]]; then
    echo "ERROR: Could not locate /data Docker volume on ${MC_CONTAINER}." >&2
    exit 1
  fi
  DATA_MOUNT="${MC_DATA_VOL}:/mcdata:ro"
fi

docker run --rm \
  --cpus="${BUILD_CPUS}" \
  --memory="${BUILD_MEM}" \
  --memory-swap="${BUILD_MEM}" \
  --network none \
  -v "${DATA_MOUNT}" \
  -v "${SRC_DIR}:/src:ro" \
  -v "${OUT_DIR}:/modjar:ro" \
  eclipse-temurin:25-jdk bash -euo pipefail -c '
    mkdir -p /tmp/fapi /tmp/test-classes
    cd /tmp/fapi
    jar xf /mcdata/mods/fabric-api-*.jar META-INF/jars

    CP="/modjar/'"${JAR_NAME}"'"
    for j in /mcdata/versions/26.4.1/server-26.4.1.jar \
             /mcdata/mods/fabric-carpet-*.jar \
             /tmp/fapi/META-INF/jars/*.jar \
             $(find /mcdata/libraries -name "*.jar"); do
      CP="${CP}:${j}"
    done

    find /src/src/test/java -name "*.java" | sort > /tmp/test-sources.txt
    javac --release 25 -cp "${CP}" -d /tmp/test-classes @/tmp/test-sources.txt
    TEST_CLASSES=$(cd /tmp/test-classes && find . -name "*Test.class" | sed -e "s|^\./||" -e "s|\.class$||" -e "s|/|.|g" | sort)
    if [[ -z "${TEST_CLASSES}" ]]; then
      echo "ERROR: No *Test classes compiled." >&2
      exit 1
    fi
    for cls in ${TEST_CLASSES}; do
      echo "=== Running ${cls} ==="
      java -cp "/tmp/test-classes:${CP}" "${cls}"
    done
  '
