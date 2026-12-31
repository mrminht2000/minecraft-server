# Configuration

Two programs, two sets of settings:

- **The mod** (Fabric server mod) reads `config/mc1-human-ai.properties`. It writes that file with all defaults on the first start and never changes it afterwards. An environment variable of the same name goes before the line in the file. Settings are read when the server starts.
- **The director** (Python) reads environment variables only. With Docker Compose they come from `.env`, see `.env.example`.

Switches take `true/false`, `yes/no`, `on/off` or `1/0`. A broken value falls back to the default; the mod names the setting in its log, the director does not. The column "Compose" shows what this repository's `docker-compose.yml` sets when it differs from the default.

## The mod

| Setting | Default | Compose | What it does |
|---|---|---|---|
| `MC1_PLAY_TOGETHER` | `true` | | Hired NPCs, their chests, villagers and buildings are everybody's; `false`: each player has his own. The director sends its own value, so set it there. |
| `MC1_BUILD_OWNERSHIP` | `false` | | Only with `MC1_PLAY_TOGETHER=false`: hired NPCs neither build nor dig close to a Bell another player claimed. |
| `MC1_BRAM_OP_FREE` | `true` | | The builder takes no Emeralds from operators and builds on when materials are missing. |
| `BRAM_CONTRACT_V2` | `false` | | Builders work under a contract with a pay chest. The director sends its own value, so set it there. |
| `MC1_COMPANION_PVP` | `false` | | Hired fighters may fight other players. |
| `MC1_SIGNATURE_MOVES` | `true` | | Strong, announced moves of outlaws and bosses. Give the director the same value, it reckons with them. |
| `MC1_NPC_EFFECTS` | `true` | | Entrance and aura of NPCs, name and health bar of the bosses. |
| `MC1_NPC_CLAIM_GUARD` | `true` | | NPCs change no block and open no chest where the player they work for may not: spawn protection, claims of other mods. |
| `MC1_NPC_IDLE_LIFE` | `true` | | Idle merchants and friendly NPCs stroll, sit and look around while a player is near. |
| `MC1_PLAYER_MOB_CAPS` | `false` | `true` | Changes the game's mob spawning: each player gets a hostile mob cap of his own. |
| `MC1_COMBAT_BARKS` | `true` | | NPCs shout during a fight. Also read by the director. |
| `MC1_COMBAT_BARK_SECONDS` | `20` | | Seconds between two shouts of one NPC, 10-120. |
| `MC1_PVP_BLINK_COOLDOWN_PERCENT` | `100` | | Wait between two teleports of an NPC in a fight, 50-300; `200` = half as often. Also read by the director. |
| `MC1_NAV_BLINK_COOLDOWN_SECONDS` | `5` | | Wait between two teleports of an NPC that is stuck outside a fight, 2-30. |
| `MC1_AIRSUPPORT_SECONDS` | `60` | | Optional [helicopter](air-support.md): how long it stays, 10-120. |
| `MC1_AIRSUPPORT_RADIUS` | `24` | | Radius of its circle in blocks, 16-40. |
| `MC1_AIRSUPPORT_HEIGHT` | `18` | | Its height above the ground in blocks, 12-40. |
| `MC1_AIRSUPPORT_SPIN_TICKS` | `20` | | Ticks until its gun fires at full speed, 10-60. |

A number outside its range becomes the nearest allowed one.

## The director

### Connection and files

| Setting | Default | Compose | What it does |
|---|---|---|---|
| `AI_DIRECTOR_ENABLED` | `true` | | `false`: the director starts and does nothing. |
| `RCON_HOST`, `RCON_PORT` | `mc`, `25575` | | Where the server's RCON listens. Never open that port to the internet. |
| `RCON_PASSWORD` | none | | The same as in `server.properties`. Keep it out of Git. |
| `MC_DATA_DIR` | `/mc-data` | | The folder of the Minecraft server (`server.properties`, `ops.json`, the world). The world's name is taken from `level-name`. |
| `MC_LOG_PATH` | `/mc-data/logs/latest.log` | | The server's log; chat and events arrive through it. |
| `AI_DB_PATH` | `/data/ai-director/memory.db` | | Memory of the NPCs. A copy goes to `ai-director-backup/` in `MC_DATA_DIR` every six hours. |
| `AI_PERSONAS_DIR` | `/app/personas` | | The YAML files of the NPCs; mount your own folder and point here to change them without a new image. |

### Operators and the server's own settings

| Setting | Default | Compose | What it does |
|---|---|---|---|
| `OPS_USERS` | empty | | Names, separated by commas, that may use `!spawntoggle`, `!npc together on/off`, `!npc spawn_traders` and `!npc spawn_roaming`. |
| `WHITELIST_USERS` | empty | | Names for `whitelist.json`, only used with the next setting. |
| `AI_SYNC_WHITELIST_OPS` | `false` | `true` | At every start the director adds `WHITELIST_USERS` to `whitelist.json` and **replaces** `ops.json` with `OPS_USERS`, with offline UUIDs. Does nothing unless `server.properties` says `online-mode=false`. Leave it off behind a proxy that forwards Mojang's UUIDs. |
| `AI_SYNC_SLEEP_PERCENTAGE` | `false` | `true` | The director sets the gamerule `players_sleeping_percentage`, so that NPCs do not count for skipping the night. Without it the game counts them as players: set a low percentage yourself. |

Who is operator on the server (level 2 or higher in `ops.json`) is operator for the director as well, with nothing to set. The UUID he plays with decides, not his name. Names in `OPS_USERS` count by name alone, so on an online-mode server leave that list empty and use `/op`. On an offline-mode server anybody who may join can take any name, and with it that name's rights: use a whitelist and a login at the proxy. When the server gives no clear answer, nobody is operator.

### How much happens

| Setting | Default | What it does |
|---|---|---|
| `AI_ROAMING_MAX_ACTIVE`, `AI_ROAMING_HARD_CAP` | `2`, `6` | Outlaws and wanderers at a time: the usual number, and the most there are when the players are spread out. |
| `AI_ROAMING_SPAWN_INTERVAL_SEC` | `1200` | Seconds between two of them for one group. |
| `AI_ROAMING_DESPAWN_IDLE_SEC` | `1200` | One nobody deals with leaves after this. |
| `AI_ROAMING_MIN_DIST`, `AI_ROAMING_MAX_DIST` | `45`, `80` | How far from the player they appear, in blocks. |
| `AI_SPECIAL_MAX_ACTIVE`, `AI_SPECIAL_HARD_CAP` | `2`, `4` | Visiting merchants at a time, in the same way. |
| `AI_SPECIAL_VISIT_INTERVAL_SEC`, `AI_SPECIAL_STAY_SEC` | `1080`, `1200` | Seconds between two visits, and how long a merchant stays. |
| `AI_SPECIAL_FIRST_VISIT_DELAY_SEC` | `150` | Quiet time after the first player has joined. |
| `AI_SPECIAL_MIN_DIST`, `AI_SPECIAL_MAX_DIST` | `22`, `42` | How far from the player they appear, in blocks. |
| `AI_TRIAL_COOLDOWN_SEC` | `86400` | A trial or a brawl pays the same player once in this time. |
| `AI_GOD_IDLE_TIMEOUT_SEC` | `120` | The god leaves when nobody has talked to him for so long. |
| `AI_NEARBY_CHAT_RADIUS` | `18` | From how far NPCs hear what is said, in blocks. |
| `AI_CHAT_COOLDOWN_SEC` | `4` | Seconds between two answers to one player. |
| `MC1_PVP_POWER` | `true` | Outlaws are equipped after the combat power of the player; `false`: after the material of his gear. |
| `MC1_PVP_TRICK_PAYOUT` | `false` | Less gear for beating an NPC with the same one-sided trick again and again. |
| `MC1_COMBAT_BARK_LLM` | `true` | The language model writes some of the shouts, when there is one. |
| `HARDCORE` | empty | `true` tells the director that the world is hardcore. |

### NPCs for hire

| Setting | Default | What it does |
|---|---|---|
| `AI_WORKER_MIRA`, `AI_WORKER_TOMAS`, `AI_WORKER_DORIN`, `AI_WORKER_KESTREL`, `AI_WORKER_ODETTE` | `false` | Storage sorter, farmer, miner, scout, broker. |
| `BRAM_CONTRACT_V2` | `false` | Builders with a contract and a pay chest. |
| `BRAM_MOVE_ENABLED` | `false` | The builder may move whole buildings. |
| `AI_COMPANION_V2` | `false` | Fighters with a pay chest, levels and tactics. |
| `MC1_PLAY_TOGETHER` | `true` | Everybody uses every hired NPC. `!npc together on/off` goes before this, also after a restart. |
| `AI_WORKER_MODE` | `rotate` | `rotate`: one worker of a kind serves the players in turn; `multiple`: a second one can be hired. |
| `AI_WORKER_ROTATE_MINUTES` | `30` | How long a turn is, 5-240. |
| `AI_WORKER_MAX_PER_TYPE`, `AI_WORKER_MAX_ONLINE` | `2`, `6` | Workers of one kind, and of all kinds, at a time. |
| `AI_WORKER_EXTRA_PRICE_PERCENT` | `50` | What the second worker costs more. |
| `AI_WORKER_EXTRA_MAX_MSPT` | `35` | No second worker while a tick of the server takes longer than this many ms. |

Prices are in `personas/workers.yaml`.

### Language model (optional)

Without one the NPCs answer from their own lines. A provider without a key is not used, so a server that sets no key needs nothing here.

| Setting | Default | What it does |
|---|---|---|
| `LLM_CHAT_COMBO` | `qwen4,9router_chat,gemini,openai,claude` | Providers for talk, tried in this order. |
| `LLM_REASONING_COMBO` | `claude_reason,openai_reason,gemini_reason,9router_reason,qwen4_reason,qwen4` | Providers for thinking about lost fights and for memory. |
| `OPENAI_API_KEY`, `CLAUDE_API_KEY`, `GEMINI_API_KEY`, `NINEROUTER_API_KEY`, `MLLM_API_KEY` | none | Keys; several of one provider separated by commas. Secrets: only in `.env`. |
| `NINEROUTER_API_KEY_FILE` | `/data/ai-director/ninerouter.key` | A file with that key instead. |
| `OPENAI_BASE_URL`, `CLAUDE_BASE_URL`, `GEMINI_BASE_URL`, `NINEROUTER_BASE_URL`, `MLLM_BASE_URL` | the provider's own | Address; any OpenAI-compatible server fits `OPENAI_BASE_URL` or `MLLM_BASE_URL`. |
| `OPENAI_MODEL`, `CLAUDE_MODEL`, `GEMINI_MODEL`, `NINEROUTER_CHAT_MODEL`, `MLLM_MODEL` | see `.env.example` | Models for talk. |
| `OPENAI_REASONING_MODEL`, `CLAUDE_REASONING_MODEL`, `GEMINI_REASONING_MODEL`, `NINEROUTER_REASONING_MODEL`, `MLLM_REASONING_MODEL` | see `.env.example` | Models for thinking. |
| `CLAUDE_API_STYLE` | `auto` | `anthropic` or `openai`, when the address does not tell. |
| `LLM_FAILOVER_TIMEOUT_SEC`, `LLM_REASONING_TIMEOUT_SEC`, `MLLM_TIMEOUT_SEC` | `28`, `55`, `15` | Seconds before the next provider is asked. |
| `LLM_CHAT_CONCURRENCY` | `4` | Answers written at the same time. |
| `MLLM_DISABLE_THINKING_MODE`, `MLLM_RESPONSE_FORMAT`, `MLLM_MAX_TOKENS`, `MLLM_TEMPERATURE` | `alias`, `json_schema`, `220`, `0.72` | How the local model is asked. |
| `MLLM_CIRCUIT_FAIL_THRESHOLD`, `MLLM_CIRCUIT_OPEN_SEC` | `1`, `90` | After so many failures a provider rests for so many seconds. |

## Your own NPCs

Outlaws, friends and fighters are in `personas/roaming_npcs.yaml`, merchants in `personas/special_roles.yaml`, workers in `personas/workers.yaml`. Restart the director after a change.

**Another name:** change `mc_name`, `display_name` and `triggers`, and keep the `id`. The rest of the program knows an NPC by its `id`; a changed `id` is a new NPC, and the old one counts as removed.

**Remove:** delete the entry. What cannot be done without that NPC is off, and the director says so in one line when it starts (`Off, because their NPCs are not in personas/*.yaml: ...`): a trial goes on without the missing foe and is off when no foe is left, a worker cannot be hired when the merchant who hires him out is gone. Contracts made before go on. What NPCs know about each other leaves out who is not there; fixed lines in `messages.yaml` and in the lines of other NPCs may still name him and are yours to change.

**Add an outlaw** (`roaming_npcs.yaml`, under `npcs`). He comes by himself, takes part in practice duels and has a rank like the others, but is in no trial, brawl or event.

```yaml
  - id: ragna                 # 2-16 of a-z 0-9 _
    mc_name: Ragna            # 2-16 letters, digits, _; must be nobody else's
    display_name: Ragna the Red
    title: River Pirate (Tier 2)
    chat_color: red
    icon: "⚔"
    tier: 2                   # 1-5: bounty and experience
    difficulty: medium        # easy, medium, hard, boss
    spawn_weight: 20
    combat_style: knight      # rogue swordsman archer knight reaver voidwalker cleric hexblade lancer squire bruiser smasher
    initial_stance: warning   # warning or hostile; with is_bandit: false also friendly
    equipment: {mainhand: "minecraft:iron_axe"}   # a sword, axe, trident or spear; the rest follows the player's strength
    triggers: [ragna]
    fallback_speech: "Your boat or your boots!"
    system_prompt: "You are Ragna, a river pirate."
    lore: {does: "robs boats on the river", job: "I take what floats by.", past: "I had a ship once."}   # optional
```

**Add a merchant** (`special_roles.yaml`, under `npcs`): `id`, `mc_name`, `display_name`, `title`, `chat_color`, `icon`, `triggers`, `fallback_speech`, `system_prompt`, `profession` (such as `minecraft:fisherman`), and `trades` like those of the others. He visits players anywhere in his `dimension`. His wares are bought in the trade window; buying by chat without a language model works for the original merchants only.

An entry with something missing is left out with a warning in the log. A new NPC has the game's default skin until `personas/pinned_skins.json` and the mod have a signed one for it (`scripts/pack-npc-skins.py`).
