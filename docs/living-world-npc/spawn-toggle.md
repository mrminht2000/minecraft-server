# Global NPC spawn suppression

## Player commands

| Chat command | Effect |
|---|---|
| `!spawntoggle` | Toggle global mode (operators only). |
| `!spawntoggle on` | Remove existing project NPCs/merchants and suppress future project NPC spawning. |
| `!spawntoggle off` | Allow normal **future** spawns. Never restore/replay the removed population. |
| `!spawntoggle status` | Read-only status; any player may query. |

ON means **suppression**, not “spawning enabled”. Mutations use the existing configured
`OPS_USERS` operator allowlist (case-insensitive) or the server's own `ops.json`
(level 2 or higher, by UUID), not the general player whitelist.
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

Authenticated ON installs durable Java suppression/generation invalidation immediately,
**before** waiting for NPC chat/LLM or other in-flight director operations. Existing
loaded actors are removed in that server-thread operation. Settlement then drains old
operations (rather than abandoning paid work), captures final balances and acknowledges
completion. Already-admitted bounded payment/change helpers and durable refund delivery
may finish; new payments and stale NPC mutations are rejected. Status stays readable
while settlement is pending; OFF still waits for settlement. Ordinary chat remains concurrent.

Unloaded owned auxiliaries are rejected on their next load **even after OFF and a
restart**, using their persisted generation and the durable removal watermark. Native
Carpet and director fake-create requests capture the original generation before async
profile lookup; duplicate attempts cannot overwrite it. Delayed owned fake-player joins
from an older generation are rejected even if OFF has already followed ON. An unmarked legacy bot cannot safely be distinguished
from someone else's Carpet bot: leave it untouched rather than deleting by name.

## Persistence and Java/Python protocol

- Java owns `<world>/mc1-spawn-mode.txt`: `2 on|off <generation> true|false <removal-generation>`
  (boolean is settlement pending). ON advances both epochs; OFF retains the last removal
  watermark. Version-1 files are read compatibly, inferring the last ON from their
  generation; the next write upgrades atomically. A new world defaults OFF with zero
  epochs. Atomic rename failure leaves the running policy unchanged; corrupt/unreadable
  data fails closed.
- `<world>/mc1-npc-names.txt` supplements the bundled names before Python starts.
  `humanai spawnnames <name>` validates one configured name and atomically saves it with the
  others. The argument is a vanilla word, so it cannot hold a comma. A refused name is only logged.
- While NPCs are off or not ready, `@name` and `!commands` get one line a minute that says so.
- Status is `SPAWNMODE on|off epoch=N pending=true|false healthy=true|false`.
- Director mutations are wrapped as `humanai npccommand <epoch> <command>`.
  Java validates mode/generation and dispatches in the same server-thread turn.
  Detached Python tasks retain their original generation. Human utilities, notices,
  read-only queries and narrowly scoped ledger settlement are exempt.
- Carpet `createFake` rejects configured NPC names while ON, including manual
  `/player NAME spawn`. Allowed native requests also record an epoch, but names alone
  do not grant ownership: native joins still require existing project ownership before
  removal; director-created requests explicitly carry ownership intent.
- Entity creation stamps scoped auxiliaries with vanilla-persisted scoreboard tag
  `mc1_spawn_epoch_<generation>`. Chunk loads validate against the removal watermark
  regardless of current ON/OFF; they never refresh a stale stamp. Legacy tagged entities
  without a stamp are generation zero (preserved until the first removal, rejected
  thereafter). Malformed/ambiguous scoped stamps fail closed; untagged vanilla entities
  and human players remain unaffected. Fresh OFF-generation entities survive normal reload.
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
- Pending Bram payment tokens and Kestrel payment claims are resolved using the existing
  at-most-once command ledger. Ambiguous results keep settlement pending and OFF blocked
  instead of dropping credit. Payment helpers admitted before ON finish their bounded
  change/partial-refund sequence; durable owed-item delivery remains available.
- Complete paid operations (merchant exchange, cleansing, God offerings/recall/tether,
  tolls, companion hire/prepayment, legacy builder charges and v2 inventory fallback,
  and Odette goods delivery) journal inventory intents in SQLite under
  `npc_purchase:<token>` **before** dispatch. Each debit/refund/delivery uses a
  Minecraft result token. This journal grants **no** exemption to service/spawn/work
  commands: ON still fences their continuation immediately.
- A failed/interrupted operation resolves its recorded inventory results, subtracts
  already-returned items/change, and atomically transfers remaining debits to durable
  owed-item rows. Emerald blocks/change are normalized by value. Unknown results keep
  the claim and block ON settlement acknowledgment/OFF; recovery queries/voids old
  tokens, never replays a purchase or debit. Startup (even OFF) and normal owed-item
  upkeep recover orphaned claims; active purchases are excluded. Refund delivery uses
  the existing at-most-once owed-item protocol, including offline owners/lost replies.
- Companion prepayments and Bram v2 inventory charges atomically transfer journal
  ownership to their durable contract records before normal contract settlement owns
  the refund. Odette delivery transfers to its persisted `crediting` quest state.
  ON resolves that profile-only credit idempotently (also offline/after restart),
  without retaking goods or spawning Odette; unconfirmed credit keeps OFF blocked.
  The bounded SQLite ownership transfer stays owned through task cancellation.
  If a COMMIT waiter is cancelled, serialized rollback/readback confirms the actual
  outcome before runtime balances are reverted: committed companion credit, Bram
  inventory-payment ownership and Odette crediting state remain authoritative. ON
  still installs its fence promptly, but cannot overtake that unfinished handoff.
  No LLM/chat handler or service/spawn command gains a cancellation shield.
  Existing native worker, Kestrel and
  ordinary quest-turn-in ledgers remain authoritative; they are not double-journaled.
  ON also resolves pending ordinary quest debit tokens before acknowledgment; unknown
  results keep suppression pending rather than losing a turn-in or declaring it settled.
- Recovery is deliberately conservative: a service or non-currency item may already
  have been delivered before an unrelated later exception/crash. In that case the
  customer can receive a refund too; the service is never replayed. This favors no
  player loss over charging for an unconfirmed complete operation, not an ACID
  transaction spanning world state and SQLite.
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
- A letter to a merchant that is still on its way is cancelled and its fee returned.
  Merchants who live in the village move out for good, like every other removed NPC;
  players may invite them again after OFF.
- The fee of a building job that is cut short comes back in full (`job_fee` in the
  builder contract). A cancellation already under way is settled first, for the
  unbuilt share only; while its result is unknown the switch stays pending.
- A practice duel ends at once: the player gets back health, hunger and effects. Its
  five seconds of rest still run out while NPCs are switched off.
- A caving trip with Dorin ends: unused full minutes become credit of the contract, which
  is returned with the ore he carries like all worker holdings. A caving fee taken from the
  player's pack whose start is unconfirmed (`cave_claims`) is resolved first and blocks the
  acknowledgment while its result is unknown. The glowing marks of rare veins are removed.
- Experience of hired companions (`companion_bonds`) is kept.
- A running trial waits ten minutes at its wave, like a lost one.
- Offers, wake queues, chat sessions and pending divine/build requests are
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
safety and all auxiliary tag predicates. `NpcSpawnLifecycleTest` covers native requests
held across ON/OFF, duplicate epoch preservation, legacy/stamped unloaded auxiliaries,
OFF restart, subsequent generations and version-1 migration. Python held-LLM tests
assert Java ON/removal before release and stale spawn rejection; paid-operation tests
assert partial refunds and durable/delivered refunds finish before acknowledgment.
`tests.test_purchase_ledger` exercises real full-charge merchant/cleansing and multi-item
offering/tether races, unknown debit blocking, restart recovery, lost refund replies,
and companion/builder handoffs with inventory conservation. `tests.test_purchase_handoff`
cancels actual tasks before/after SQLite COMMIT, then verifies ON/repeated recovery,
Bram/Odette ownership and that repeated cancellation cannot detach a pending write.
Run the full Java suite as described in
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
