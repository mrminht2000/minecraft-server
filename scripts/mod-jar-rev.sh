#!/usr/bin/env bash
# Prints the MODS_SYNC_REV that belongs to the committed Java source of `mc1-human-ai`.
# With --check: fails when docker-compose.yml carries another one, i.e. the jar in mods-custom is out of date.
# The build-mod workflow writes the value; a changed value also makes Docker recreate `mc`, so it loads the new jar.

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

REV="jar-$(git rev-parse HEAD:mods-src/mc1-human-ai/src/main HEAD:scripts/build-human-ai-mod.sh | sha256sum | cut -c1-12)"
if [[ "${1:-}" == "--check" ]] && ! grep -qF "MODS_SYNC_REV: \"${REV}\"" docker-compose.yml; then
  echo "ERROR: mods-custom/mc1-human-ai-1.0.0.jar was not built from this source (expected MODS_SYNC_REV ${REV})." >&2
  echo "Push the source to a branch and wait for the 'CI - Build Java Mod' workflow to commit the jar." >&2
  exit 1
fi
echo "${REV}"
