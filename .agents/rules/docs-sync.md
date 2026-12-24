---
trigger: always_on
---

# Mandatory Documentation Sync Rule

Whenever any change is made to business logic, NPC mechanics, AI/LLM routing, combat systems, spawn rules, economy/loot tables, data schemas, or deployment flows:

1. **Always update the canonical documentation** under `docs/living-world-npc/` in the same commit or task before reporting completion.
2. Keep every diagram, table, YAML example, command list, and numerical constant in `docs/living-world-npc/` strictly synchronized with the actual source code.
3. Run `codegraph sync` after adding/modifying source files so CodeGraph indexes stay accurate alongside the docs.
