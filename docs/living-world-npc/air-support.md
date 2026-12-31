# Helicopter air support (Fabric 26.4.1)

## Scope and commands

- `!airsupport` starts one flight for the connected **MoonGrumKnight** profile only. `!airsupport status` reads status; `!airsupport cancel` exits. Other players cannot activate, cancel or supply input for it, including Carpet fake players.
- Server authorization checks the actual connection's exact profile name AND Minecraft's offline UUID `e75f0426-9932-3b63-aeb8-733510d5ed25`, using `UUIDUtil.createOfflinePlayerUUID`. No username, target, damage or origin is accepted in a client packet. This follows this repository's **existing offline-mode trust**; it is NOT proof of Microsoft/Mojang account ownership. Proxy, whitelist, login and forwarding policies are unchanged.
- NPCs and ordinary play remain vanilla-client compatible. **This feature requires the optional input companion**; a resource pack alone cannot report physical left-button release. It is independent of NPC spawn suppression and never registers the helicopter as an NPC.

## Install (caller)

1. Use **Minecraft Java 26.4.1**, **Java 25+**, **Fabric Loader 0.20.1+**, and matching **Fabric API 0.170.1+26.4.1**.
2. Remove the old `mc1-air-support-client-1.0.0.jar` first (do not keep both versions). Install `modpack/overrides/mods/mc1-air-support-client-1.0.1.jar` into that profile's `mods/` directory, or install the updated project `.mrpack` / manual `-mods.zip`. BOTH formats include the companion. The client-only jar must not be installed on the dedicated server.
3. Accept/load the current MC1 resource pack. Wait up to five seconds for the capability/asset handshake, then call `!airsupport` from safe solid ground in an open, loaded area. Missing/wrong companion or missing model resources refuses activation with install guidance.
4. **Hold physical LEFT mouse:** barrels accelerate; after one second the server emits repeated hitscan bullet traces. **Release:** stop/reset; every later hold spins up again. Attack-key rebinding does not change the physical button. Menus, focus loss and mouse release reset firing; a fresh press is required after suspension. Escape/disconnect and cancellation chat remain available.

Observers with the resource pack see the model without a companion. Observers declining the optional pack do not see the detailed custom models; the existing optional-pack policy remains unchanged. Local installation does not alter any account credential.

## Defaults and bounds

| Environment variable | Default | Accepted clamp |
|---|---:|---:|
| MC1_AIRSUPPORT_SECONDS | 60 seconds | 10–120 |
| MC1_AIRSUPPORT_RADIUS | 24 blocks | 16–40 |
| MC1_AIRSUPPORT_HEIGHT | 18 blocks above original feet | 12–40 |
| MC1_AIRSUPPORT_SPIN_TICKS | 20 server ticks | 10–60 |

The fixed center is the original dimension/X/Y/Z, not the player's moving seat position. One revolution takes 480 ticks; model bank is 12° inward. Feet follow the banked inward open-door hardpoint; the camera remains upright and look angles are preserved with relative-rotation teleports. Flight duration and spin use server ticks (60 seconds at 20 TPS). Activation attempts have a five-second throttle.

Server fires at most once per two ticks, range up to 96 blocks. Each bullet uses a **fully drawn Power V bow at nominal launch speed: 15–23 raw damage (7.5–11.5 hearts), uniformly rolled with vanilla critical RNG**, plus **Punch II and Flame**. Player-attributed arrow-type damage preserves projectile protection; the damage-source position is the physical muzzle, so directional shields and normal knockback do not use the offset seat. Normal armor/shields, damage callbacks and vanilla hurt-resistance remain effective; visual bullets do not bypass immunity frames. The eye ray selects the crosshair point and the gun converges toward it. Muzzle-to-target block/entity occlusion is independently checked. Rays stop before unloaded chunks, build bounds or world border. No explosive, terrain damage, block editing, spawned projectile loot, or pickup ammunition is used. Protected workers/armor stands/invulnerable entities, sanctuary bell zones, AFK protection, PVP-disabled worlds and team rules are respected; Fabric attack and normal living-entity damage callbacks can veto hits.

### Bow-equivalent bullet semantics (server-only upgrade)

The exact 26.4.1 reference is `BowItem.getPowerForTime(20) = 1`, launch speed `1 × 3`, and a critical arrow. `AbstractArrow` starts with base damage 2; vanilla Power V adds `1 + (5−1) × 0.5 = 3` before velocity scaling. Impact damage is `ceil(speed × modifiedBaseDamage)`; critical bonus is `nextInt(damage / 2 + 2)`. At the chosen nominal speed this is **15 + nextInt(9)**, not fixed 18. Each eligible hit draws server-side RNG; armor, projectile protection, shields, absorption, damage callbacks and normal hurt resistance still determine actual health loss. Rapid bullets do **not** guarantee repeated full damage: equal/lower rolls during the vanilla cooldown are rejected, and a higher roll can apply only its native damage difference.

This is a consistent **nominal-launch hitscan equivalent**, not a claim that every physical Power V arrow deals this range at every distance. Real arrows include launch spread, inherited shooter movement, drag, gravity and changed impact velocity. Hitscan has none of those or distance damage falloff. The fixed profile follows the bundled vanilla enchantment data; custom datapack changes to Power/Punch/Flame are not dynamically evaluated. No enchanted bow is put in the player’s inventory, and no projectile, pickup arrow or ammunition is spawned.

On accepted damage, Punch II mirrors `AbstractArrow.doKnockback`: normalize the physical firing direction in X/Z, multiply by `2 × 0.6 × max(0, 1−KNOCKBACK_RESISTANCE)`, then native `push(x, 0.1, z)` only if horizontal impulse is nonzero. This is additional to ordinary hit knockback; it does not call melee knockback or apply resistance twice. Pure vertical shots and full knockback resistance add no Punch lift.

Flame uses native `igniteForSeconds(5)` **before** damage, as a flaming arrow does (important for lethal-hit burning/loot state). Native `BURNING_TIME` modifiers apply and longer existing fire is never shortened. Fire-immune entities are not ignited; fire resistance, subsequent fire damage, extinguishing and death handling remain native. Rejected damage—including shields, immunity frames and Fabric veto—or an exception restores the previous fire and frozen ticks exactly and adds no Punch. Eligibility/attack-callback vetoes occur before any effects. This rollback is deliberately stricter than the arrow’s conditional deflection rollback, because a protected hitscan hit must not leave burning or thawing behind. No terrain fire or explosions occur.

**Client companion 1.0.1 and resource pack are unchanged.** Only the matching updated server JAR/revision is required for the combat upgrade; existing updated clients need no reinstall.

## Input/session safety

Companion 1.0.1 advertises capability version **2** (packet layouts/IDs unchanged), so the server refuses the old companion. Readiness checks actual loaded item-atlas sprites as well as model files; a stale pack with model JSON but missing textures no longer passes. Three versioned fixed-size payloads: hello (5 bytes), input (21 bytes), state (26 bytes). Input is only session UUID, sequence and held state. The server owns start time, origin, position, damage, shot cadence and hit geometry. Token and exact live player instance fence old connections/sessions; malformed/truncated packets fail codec decoding; stale/negative/out-of-bound input resets the trigger. No received input for more than eight server ticks resets spin. Ordered same-tick heartbeats are idempotent; release then press in the same batch starts a new full spin-up. A 64-packet-per-tick processing budget resets on excess, with release always stopping. The client retains its token-associated sequence across local state-watchdog suspension and requires fresh physical input on recovery. Release always resets, including a same-tick edge burst; physical sub-tick edges are sent immediately, not inferred from repeated vanilla attacks.

Only the active caller's packet handlers block movement, vehicle input, attacks/punches, use/mining/place/drop/swap, inventory/hotbar/creative edits, abilities, commands and unrelated custom companion payloads. Rotation is accepted after finite/range checks. The companion temporarily selects first-person camera and restores the previous perspective on exit. Client keys and vanilla attack/use/scroll are suppressed too; first-person held-item/hand submission is hidden without touching inventory; cancellation chat and normal safety UI remain possible. This does not freeze any other human or NPC. Unknown third-party client UI integrations still need compatibility testing, but their server gameplay packets do not bypass these guards.

## World safety and recovery

Before mutation: require alive/awake/unmounted/non-spectator/on-ground caller, safe original landing, and a conservative obstruction-free loaded orbit within border/build height. The full orbit is sampled with overlapping 16×8×16-block clearance boxes; the next pose is checked every tick. No flight chunk tickets are created and the flight does not generate chunks. Loss of a display, dimension change, death, disconnect, shutdown, expiry or obstruction ends the session and discards only owned item displays.

The world-root `mc1-air-support-recovery.json` is atomically written and file-forced before teleport/gravity changes. It contains only the allowed UUID, original dimension/coordinates/angles and prior no-gravity flag. **Inventory, selected slot, gamemode and abilities are never replaced or granted**, eliminating restoration duplication paths. The prior gravity flag is restored, velocity/fall distance cleared, player data saved, then the actual compressed player file is read back to verify dimension/position/no-gravity and forced along with its directory before journal deletion. Vanilla save returning normally alone is not sufficient: it can swallow failures. Missing/stale/corrupt/unflushed data retains the journal, disables new flights and fences repeated in-memory return teleports; restart retries recovery. Death waits for a live respawn; a journal survives restart and is checked for the allowed live profile. Loaded stale entities are discarded only when they are item displays carrying this feature's unique tag, not arbitrary living entities or project NPCs.

Return uses the exact original coordinates if safe; otherwise it searches nearby safe full-block ground within 16 horizontal blocks (near original height first, then surface). Recovery may load the original chunk, like a normal return teleport; it creates no permanent ticket. If the dimension is gone or no safe landing exists, the player is unlocked, the journal retained and operator guidance shown. That exceptional recovery needs operator action; there is no claim that unit tests prove every changed-world landing safe. Invalid/oversized recovery journals disable new activation, preserve evidence and log an error; do not delete them without inspecting the original return location. A failed journal delete never repeatedly teleports a successfully restored player.

## Art and visual limits

Original **MC1 Kestrel-H** game art: 135 authored cuboid elements in six item-display models. Cockpit glazing/framing/consoles, open sliding cabin doors and interior seats, panel seams/rivets, engine intakes/exhausts, landing skids, footplate, tapered tail, fin/stabilizer, main/tail rotors, gun pedestal/receiver and six distinct rotating barrels. Materials/textures and geometry are authored locally, no purchased/generated third-party assets and no music. Regenerate with `python3 scripts/build-air-support-assets.py --preview-dir <directory>` (Pillow needed only for asset authoring).

[Offline front preview](images/air-support-front.png) · [Offline open-door/gun preview](images/air-support-door.png).

Native first-person projection evidence (not gameplay): [before](images/air-support-gunner-before.png) · [after](images/air-support-gunner-after.png).

The item-atlas extension `assets/minecraft/atlases/items.json` includes `textures/air/`; storing those PNGs alone is insufficient in 26.4.1. Native atlas loading/PNG decoding is regression-tested for all 810 model faces and 10 materials.

The standing anchor is local X=-1.60. The gun pivot is 0.45 blocks above its mount; gun scale is 0.50 and pedestal scale is 0.45/1.35. Actual muzzle distance is the same scaled 0.90 blocks used by ray/particle placement. Native projections with a 96-block aim target at FOV70, 16:9, downward pitch 0–40 degrees and yaw +/-30 degrees around inward aim leave the upper 73% clear; typical 20-degree aim shows only the gun top at the bottom. This is a physical world model change, not a first-person-only fake muzzle. Physical placement alone does not preserve bottom-only framing at steep ground aim. Companion 1.0.1 therefore applies a **pilot-only cutaway** to this session’s receiver, barrels and mount: native item quads are clipped above the bottom 10% of the current viewport. Retained vertices remain on their original world surfaces with interpolated UVs; no camera, gun, muzzle, ray or observer geometry is relocated. At some steep angles the gun is entirely out of the pilot view rather than showing a floating fake muzzle. The server marks the three model types with its session token; inactive/other-session/unmarked/third-person/other-player views retain the original quads. Aim is never limited. The screen-space cut edge is an intentional presentation tradeoff, not physical repositioning.

The production clip is checked over **7,920** native projection cases: pitch0–70°, yaw±75°, FOV70/90, targets8/24/96 blocks, three barrel phases, camera tangent offsets0/±0.35 and conservative combined camera/display offsets±0.664. Every retained polygon remains below90% screen height. The reviewer’s pitch50/yaw30 and pitch60/yaw60 cases are included. This sensitivity sweep is not live packet synchronization or GPU/shader QA. Extreme directions, actual reload/GPU presentation, shader integrations and subjective feel remain gameplay QA cases.

Steep-angle offline evidence: [50°/30° before](images/air-support-steep50-before.png) · [after](images/air-support-steep50-after.png) · [60°/60° before](images/air-support-steep60-before.png) · [after](images/air-support-steep60-after.png).

Companion 1.0.1 smooths only the active local first-person **camera render position** (50ms exponential response, maximum 0.35-block lag). Player position, view angles, collision, input, teleport acknowledgements and server hit logic are untouched. Session reset clears smoothing; discontinuities over four blocks or render pauses over 250ms snap instead of drifting. Slower visual rotor/tail/barrel steps (0.25/0.40/0.40 rad per server tick) reduce sampling aliasing without changing firing cadence. These address proven teleport interpolation loss and near-eye geometry; there is no evidence that bandwidth caused all flicker, and no claim of perfect live smoothness.

The style is detailed Minecraft low-poly, **not a photorealistic aircraft**. Glazing is opaque tinted/reflective pixel material, not a physically transparent optical shader. Rotors/barrels use server-tick quaternion interpolation and can alias at high RPM; the player camera does not roll. Teleport-follow motion and shader/entity-culling compatibility require in-game QA. Offline preview PNGs are explicitly labeled **not in-game screenshots** and consume pose matrices captured from actual 26.4.1 item submission, including centering, renderer Y-pi, compensating right rotation, block units and banked anchors. `scripts/air-support-tests/render-poses.json` is checked against the native renderer by the boundary harness.

## Reproduction and verification

```sh
# Isolated classpaths only; never use production volume fallback for feature QA.
python3 scripts/validate-and-build-pack.py --mc-version 26.4.1 --server-classpath /path/to/server-cp
MC_CLASSPATH_DIR=/path/to/server-cp bash scripts/build-human-ai-mod.sh
MC_CLASSPATH_DIR=/path/to/server-cp bash scripts/test-human-ai-java.sh
python3 scripts/validate-and-build-pack.py --mc-version 26.4.1 --client-classpath /path/to/client-cp
python3 scripts/build-air-support-client.py --classpath /path/to/client-cp
python3 scripts/build-air-support-client.py --classpath /path/to/client-cp --check
python3 scripts/test-air-support-assets.py
python3 scripts/build-resource-pack.py
python3 scripts/build-resource-pack.py --check
```

Client build uses explicitly supplied jars only, JDK 25+ with `--release 25`, and fixed ZIP metadata. CI verifies source/jar agreement and both pack routes. Server build follows the existing source/JAR/`MODS_SYNC_REV` contract. Direct push/deployment remains gated by independent review and the caller's authorization; local checks do not authorize production access.

Focused bow-upgrade check (isolated dependencies, no world/EULA):

`python3 scripts/test-air-support-boundaries.py --artifacts <isolated-artifact-root> --bow-only`

This invokes real 26.4.1 enchantment helpers, seeded native arrow impacts, native Punch and ignition methods, and transformed Fabric damage rejection in a disposable prelaunch process. Test-only entity/world shells are not a live gameplay session.

### Acceptance matrix

Automated: exact offline UUID/name/fake exclusion policy; 1,200 orbit/bank samples and fixed-center closure; full spin/hold/release/re-spin/heartbeat expiry/stale/negative/bounded-sequence/rate rules; actual MC AABB ray intersections; recovery record validation; packet sizes/round-trips/all truncated input lengths; source-level action/ownership guards; model schema/bounds/material references/six barrels; actual exported companion bytes in both clientpack formats. Existing Java suite is also run (42 test mains). `python3 scripts/test-air-support-boundaries.py --artifacts <isolated-artifact-root>` additionally executes actual transformed Fabric/Carpet receiver paths with zero locked side effects and positive unlocked/unrelated-player controls; full teleport-ACK pending-state/anchor/look handling; actual client watchdog state plus server trigger; vanilla swallowed player-save failure; 240 native renderer coordinate checks, native item-atlas enumeration/PNG decoding, before/after gun projections and transformed camera-hook scope/smoothing checks. The test process uses test-only uninitialized shells/counting endpoints and exits before any world/login/EULA. Payload guard ordering is explicitly priority 500 (applied after dependencies so its HEAD injection precedes them); shared position-change guarding leaves ACK bookkeeping intact.

Before production confidence, run an authorized isolated world/client matrix: first-person steady aim through full orbit; press/hold/release over air/entities/blocks; rapid edges/focus/menu/lag; every inventory/action shortcut including third-party QoL mods; rejected unauthorized and old-session input; pack failure/version mismatch; shots behind cover/at teammates/sanctuary/AFK; caller death/logout/limbo/restart; obstruction during flight and original landing fallback; old tagged display cleanup with unrelated entities untouched; NPC suppression independently ON/OFF. No live-world or shader compatibility result is implied by compilation or an offline preview.
