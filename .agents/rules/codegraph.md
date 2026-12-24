---
trigger: always_on
---

# CodeGraph First Exploration Rule

This repository is indexed with **CodeGraph** (`.codegraph/`). When exploring architecture, tracing call paths, finding callers/callees, or assessing impact before editing Python (`ai-director/`) or Java (`mods-src/`):

1. Prefer **CodeGraph MCP tools** (`codegraph_explore`, `codegraph_node`, `codegraph_callers`, `codegraph_callees`, `codegraph_impact`) — or CLI equivalents (`/home/ubuntu/.local/bin/codegraph explore|node|callers|callees|impact|files`) — before doing broad recursive grep/read scans.
2. After major refactors or adding new files, run `codegraph sync` to keep the local knowledge graph current.
3. Reference the canonical NPC architecture & implementation docs under `docs/living-world-npc/` before making behavioral changes to the Living World NPC system.
