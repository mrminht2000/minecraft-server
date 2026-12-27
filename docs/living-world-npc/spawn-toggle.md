# Global NPC spawn suppression

## Player commands

| Chat command | Effect |
|---|---|
| `!spawntoggle` | Toggle global mode (operators only). |
| `!spawntoggle on` | Remove existing project NPCs/merchants and suppress future project NPC spawning. |
| `!spawntoggle off` | Allow normal **future** spawns. Never restore/replay the removed population. |
| `!spawntoggle status` | Read-only status; any player may query. |

ON means **suppression**, not “spawning enabled”. Mutations use the existing configured
`OPS_USERS` operator allowlist (case-insensitive), not the general player whitelist.
The native `/humanai spawntoggle [on|off|status]` command retains the root's
GAMEMASTER permission. Empty arguments toggle; repeated explicit ON/OFF is idempotent.
The director reports an unconfirmed result on transport/storage failure; it never
blindly retries a toggle after an ambiguous RCON reply.

## Scope and safety

Removal targets Carpet `EntityPlayerMPFake` players only when positively owned:
`mc1_owned` tag, registered Java NPC/merchant/god/builder/worker, or a project
`mc1_` scoreboard team. A reserved persona **name alone is not removal authority**.
Real humans are never disconnected by this feature, even if they have a matching
name, tag or team. Unrelated Carpet bots and vanilla mobs/animals remain.

Project non-player auxiliaries are discarded only with these ownership tags:
`mc1_npc`, `mc1_roaming`, `mc1_role`, `mc1_guard`, `mc1_minion`,
`mc1_probe`, `mc1_bubble`, `mc1_mount`, `mc1_seat`. Existing camps and
temporary blocks are reverted by their existing cleanup mechanisms. Completed
player builds, human inventories, reputation, memories and unrelated economy
records are not reset. Removed NPC inventory/merchant offers are not snapshotted.

ON pauses NPC chat/actions, random encounters, merchants, God, trials, companions,
Bram and worker wake/reconciliation. Help/status, human AFK and sleep-percentage
maintenance remain available. OFF resumes normal scheduling and new hires: the same
persona may appear later as a **new** encounter, not a restored actor.

The toggle waits for in-flight director operations to finish before settlement;
ordinary chat remains concurrent. Once Java accepts ON, owned loaded entities are
removed in that server-thread operation; unloaded owned auxiliaries are removed
when loaded. Delayed fake-player joins from an older generation are rejected even
if OFF has already followed ON. An unmarked legacy bot cannot safely be distinguished
from someone else's Carpet bot: leave it untouched rather than deleting by name.

## Persistence and Java/Python protocol

- Java owns `<world>/mc1-spawn-mode.txt`: `1 on|off <generation> true|false`
  (last field is settlement pending). A new world defaults OFF. Atomic rename failure
  leaves the running policy unchanged; corrupt/unreadable data fails closed.
- `<world>/mc1-npc-names.txt` supplements the bundled names before Python starts.
  `humanai spawnnames <csv>` validates and atomically saves configured names.
- Status is `SPAWNMODE on|off epoch=N pending=true|false healthy=true|false`.
- Director mutations are wrapped as `humanai npccommand <epoch> <command>`.
  Java validates mode/generation and dispatches in the same server-thread turn.
  Detached Python tasks retain their original generation. Human utilities, notices,
  read-only queries and narrowly scoped ledger settlement are exempt.
- Carpet `createFake` rejects configured NPC names while ON, including manual
  `/player NAME spawn`. The entity-add/load hooks reject tagged auxiliaries.
  Native worker creation, builder start/resume and Kestrel dispatch are also blocked.
- Startup reads Java state **before** old cleanup/adoption/spawning. An unavailable
  server pauses NPC initialization and retries, preserving locally banked paid metadata.
- ON is saved with pending=true before cancellation. Python settles its SQLite state
  and sends `humanai spawnack <epoch>`; Java verifies its world/ledger saves before
  clearing pending. OFF is refused until this handshake completes. A stopped director
  does not undo ON; restart resumes settlement. Status itself never cancels or acks.

## Contract settlement (not restoration)

- Companion unused prepaid Emeralds become durable owed-item entries in the same
  SQLite transaction that clears active/paused companion and builder/worker metadata.
  `spawn_settled_epoch` makes that transaction idempotent. Long-term NPC/personality,
  quest, reputation and other economy data stay intact.
- Pending Bram payment tokens are resolved using the existing at-most-once command
  ledger. Ambiguous payment results keep settlement pending instead of dropping credit.
- Java workers (including Bram) enter closing/refund state. Borrowed tools, carried
  items and unused credit return through existing chests/owner inventory; anything
  undeliverable stays in durable closing escrow and retries without waking a worker.
- Active builder jobs are cancelled. MOVE escrow uses existing vanilla-drop refund
  semantics, with all refund chest locations/containers preflighted before transfer;
  no occupied-block fallback or sixteen-chest truncation. Insufficient empty space or
  an unavailable dimension keeps the job/escrow pending and OFF blocked for recovery.
  Already placed permanent construction is not rolled back.
- Kestrel undelivered trips close with refunds: unused proportional guide fee;
  full paid fee for other undelivered services. Refund delivery does not wake Kestrel.
- Offers, trials, wake queues, chat sessions and pending divine/build requests are
  discarded. No automatic re-hire or replay when OFF.

These are existing SaveGuard/NBT and SQLite/command-ledger durability conventions,
not a new cross-database transaction or a claim of power-loss-proof world storage.
Back up the mode/names files with the world and the SQLite database together. Do not
reset/delete the mode file or forge an acknowledgment to bypass pending settlement.

## Verification and operations

Run Python regressions with `PYTHONPATH=ai-director python -m unittest discover -s ai-director/tests -t ai-director`.
`tests.test_spawn_toggle` covers auth, status purity, ON/OFF, no restore, automatic/manual
entry points, restart, atomic refunds, failures, delayed generations and concurrency.
`NpcSpawnPolicyTest` covers disk failures, persistence, stale epochs, human/unrelated-bot
safety and all auxiliary tag predicates. Run the full Java suite as described in
[Deployment & Testing](deployment-and-reproduction.md).

Before release, use an **isolated staging world**, not a live server, to verify actual
Fabric/Carpet mixin application, occupied human-name safety, existing/new NPC removal,
auxiliary chunk loading, simultaneous hire/ON/OFF, refund chests and restarts of each
process. Unit tests and source compilation do not prove those live integration cases.
If pending remains, inspect the reported RCON/ledger/save error, restore access or
provide safe refund space, then retry explicit ON/status with the director running.

Both Java and Python must be released together. The checked-in JAR is not regenerated
by source edits alone: the existing approved branch-build workflow builds/tests the
JAR and updates `MODS_SYNC_REV`. Wait for `mod-jar` success before any authorized merge.
Do not publish/deploy merely to test this feature.
