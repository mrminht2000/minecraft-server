"""Centralized runtime configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _load_secret_or_file(env_name: str, file_path: str) -> str:
    val = os.environ.get(env_name, "").strip()
    if val and val != "sk-9router-internal":
        return val
    try:
        p = Path(file_path)
        if p.is_file():
            return p.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return ""


@dataclass(frozen=True)
class Settings:
    # Master switch
    ai_enabled: bool = _env_bool("AI_DIRECTOR_ENABLED", True)

    # Minecraft RCON & log bridge
    rcon_host: str = os.environ.get("RCON_HOST", "mc")
    rcon_port: int = _env_int("RCON_PORT", 25575)
    rcon_password: str = os.environ.get("RCON_PASSWORD", "")
    mc_log_path: Path = Path(os.environ.get("MC_LOG_PATH", "/mc-data/logs/latest.log"))
    mc_data_dir: Path = Path(os.environ.get("MC_DATA_DIR", "/mc-data"))
    whitelist_users: tuple[str, ...] = tuple(
        u.strip() for u in os.environ.get("WHITELIST_USERS", "").split(",") if u.strip()
    )
    ops_users: tuple[str, ...] = tuple(
        u.strip() for u in os.environ.get("OPS_USERS", "").split(",") if u.strip()
    )

    # Both change how the server itself works, so they are off unless asked for (docker-compose.yml asks)
    sync_whitelist_ops: bool = _env_bool("AI_SYNC_WHITELIST_OPS", False)  # the two lists above go into whitelist.json and ops.json
    sync_sleep_percentage: bool = _env_bool("AI_SYNC_SLEEP_PERCENTAGE", False)  # NPCs do not count for skipping the night

    # 9Router-Style Dual-Combo Failover Routing:
    #   - chat_combo:      Fast low-latency models for real-time in-game NPC dialogue (~1-2s)
    #   - reasoning_combo: Strongest reasoning models for Combat Harness & Memory Consolidation
    # Any *_API_KEY accepts comma-separated multi-account keys for automatic round-robin + per-key 429 cooldown!
    llm_chat_combo: tuple[str, ...] = tuple(
        p.strip().lower()
        for p in os.environ.get(
            "LLM_CHAT_COMBO",
            os.environ.get("LLM_ROUTING_ORDER", "qwen4,9router_chat,gemini,openai,claude"),
        ).split(",")
        if p.strip()
    )
    llm_reasoning_combo: tuple[str, ...] = tuple(
        p.strip().lower()
        for p in os.environ.get(
            "LLM_REASONING_COMBO",
            "claude_reason,openai_reason,gemini_reason,9router_reason,qwen4_reason,qwen4",
        ).split(",")
        if p.strip()
    )
    llm_failover_timeout_sec: float = _env_float("LLM_FAILOVER_TIMEOUT_SEC", 28.0)
    llm_reasoning_timeout_sec: float = _env_float("LLM_REASONING_TIMEOUT_SEC", 55.0)
    llm_chat_concurrency: int = _env_int("LLM_CHAT_CONCURRENCY", 4)

    # [Local GPU] Qwen4 via mllm-gateway (fast no-think alias + deep thinking reasoning model)
    mllm_base_url: str = os.environ.get("MLLM_BASE_URL", "http://mllm-gateway:8090/v1")
    mllm_api_key: str = os.environ.get("MLLM_API_KEY", "")
    mllm_model: str = os.environ.get("MLLM_MODEL", "qwen4-35b-npc")
    mllm_reasoning_model: str = os.environ.get("MLLM_REASONING_MODEL", "qwen4-35B-A3B")
    # Options: "alias" (recommended for qwen4-35b-npc), "chat_template_kwargs", "reasoning_effort", "none"
    mllm_disable_thinking_mode: str = os.environ.get(
        "MLLM_DISABLE_THINKING_MODE", "alias"
    ).strip().lower()
    # Options: "json_schema", "json_object", "text"
    mllm_response_format: str = os.environ.get(
        "MLLM_RESPONSE_FORMAT", "json_schema"
    ).strip().lower()
    mllm_timeout_sec: float = _env_float("MLLM_TIMEOUT_SEC", 15.0)
    mllm_circuit_fail_threshold: int = _env_int("MLLM_CIRCUIT_FAIL_THRESHOLD", 1)
    mllm_circuit_open_sec: int = _env_int("MLLM_CIRCUIT_OPEN_SEC", 90)
    mllm_max_tokens: int = _env_int("MLLM_MAX_TOKENS", 220)
    mllm_temperature: float = _env_float("MLLM_TEMPERATURE", 0.72)

    # [Optional External / Integrated 9Router Gateway] (https://github.com/decolua/9router)
    ninerouter_base_url: str = os.environ.get("NINEROUTER_BASE_URL", "http://ninerouter:20128/v1")
    ninerouter_api_key: str = _load_secret_or_file(
        "NINEROUTER_API_KEY",
        os.environ.get("NINEROUTER_API_KEY_FILE", "/data/ai-director/ninerouter.key"),
    )
    ninerouter_chat_model: str = os.environ.get("NINEROUTER_CHAT_MODEL", "combo-chat")
    ninerouter_reasoning_model: str = os.environ.get("NINEROUTER_REASONING_MODEL", "combo-reasoning")

    # [Claude] Native Anthropic API OR custom OpenAI-compatible proxy (supports comma-separated keys)
    claude_api_key: str = os.environ.get("CLAUDE_API_KEY", "")
    claude_base_url: str = os.environ.get("CLAUDE_BASE_URL", "https://api.anthropic.com/v1")
    claude_model: str = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-5")
    claude_reasoning_model: str = os.environ.get("CLAUDE_REASONING_MODEL", "claude-sonnet-4-5")
    claude_api_style: str = os.environ.get("CLAUDE_API_STYLE", "auto").strip().lower()  # auto|anthropic|openai

    # [ChatGPT / OpenAI] Official API OR custom OpenAI-compatible proxy (supports comma-separated keys)
    openai_api_key: str = os.environ.get("OPENAI_API_KEY", "")
    openai_base_url: str = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
    openai_model: str = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    openai_reasoning_model: str = os.environ.get("OPENAI_REASONING_MODEL", "o4-mini")

    # [Gemini] Google OpenAI-compatible endpoint OR custom proxy (supports comma-separated keys)
    gemini_api_key: str = os.environ.get("GEMINI_API_KEY", "")
    gemini_base_url: str = os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    gemini_model: str = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    gemini_reasoning_model: str = os.environ.get("GEMINI_REASONING_MODEL", "gemini-2.5-pro")

    # Storage & Persona paths
    db_path: Path = Path(os.environ.get("AI_DB_PATH", "/data/ai-director/memory.db"))
    personas_dir: Path = Path(os.environ.get("AI_PERSONAS_DIR", "/app/personas"))

    # Gameplay pacing & resource caps
    chat_cooldown_sec: int = _env_int("AI_CHAT_COOLDOWN_SEC", 4)
    god_idle_timeout_sec: int = _env_int("AI_GOD_IDLE_TIMEOUT_SEC", 120)
    roaming_max_active: int = _env_int("AI_ROAMING_MAX_ACTIVE", 2)
    roaming_hard_cap: int = _env_int("AI_ROAMING_HARD_CAP", 6)
    roaming_spawn_interval_sec: int = _env_int("AI_ROAMING_SPAWN_INTERVAL_SEC", 1200)
    roaming_despawn_idle_sec: int = _env_int("AI_ROAMING_DESPAWN_IDLE_SEC", 1200)
    roaming_min_dist: int = _env_int("AI_ROAMING_MIN_DIST", 45)
    roaming_max_dist: int = _env_int("AI_ROAMING_MAX_DIST", 80)
    # Natural visiting schedule for the 4 Special Role NPCs (no commands needed!)
    special_max_active: int = _env_int("AI_SPECIAL_MAX_ACTIVE", 2)
    special_hard_cap: int = _env_int("AI_SPECIAL_HARD_CAP", 4)
    special_visit_interval_sec: int = _env_int("AI_SPECIAL_VISIT_INTERVAL_SEC", 1080)
    special_stay_sec: int = _env_int("AI_SPECIAL_STAY_SEC", 1200)
    special_first_visit_delay_sec: int = _env_int("AI_SPECIAL_FIRST_VISIT_DELAY_SEC", 150)
    special_min_dist: int = _env_int("AI_SPECIAL_MIN_DIST", 22)
    special_max_dist: int = _env_int("AI_SPECIAL_MAX_DIST", 42)
    nearby_chat_radius: float = _env_float("AI_NEARBY_CHAT_RADIUS", 18.0)
    trial_cooldown_sec: int = _env_int("AI_TRIAL_COOLDOWN_SEC", 86400)
    bram_move_enabled: bool = _env_bool("BRAM_MOVE_ENABLED", False)
    play_together: bool = _env_bool("MC1_PLAY_TOGETHER", True)  # hired NPCs serve everybody; false: each player has his own
    pvp_blink_cooldown_percent: int = max(50, min(300, _env_int("MC1_PVP_BLINK_COOLDOWN_PERCENT", 100)))
    pvp_power: bool = _env_bool("MC1_PVP_POWER", True)  # false: PvP opponents are scaled by gear tier as before
    nav_blink_cooldown_seconds: int = max(2, min(30, _env_int("MC1_NAV_BLINK_COOLDOWN_SECONDS", 5)))
    combat_barks: bool = _env_bool("MC1_COMBAT_BARKS", True)
    combat_bark_llm: bool = _env_bool("MC1_COMBAT_BARK_LLM", True)
    pvp_trick_payout: bool = _env_bool("MC1_PVP_TRICK_PAYOUT", False)
    combat_bark_seconds: int = max(10, min(120, _env_int("MC1_COMBAT_BARK_SECONDS", 20)))
    # H0.6 Worker fleet configuration & milestone feature flags (ALL default OFF!)
    worker_mode: str = "multiple" if os.environ.get("AI_WORKER_MODE", "rotate").strip().lower() == "multiple" else "rotate"
    worker_rotate_minutes: int = max(5, min(240, _env_int("AI_WORKER_ROTATE_MINUTES", 30)))
    worker_max_per_type: int = max(1, min(16, _env_int("AI_WORKER_MAX_PER_TYPE", 2)))
    worker_max_online: int = max(1, min(32, _env_int("AI_WORKER_MAX_ONLINE", 6)))
    worker_extra_price_percent: int = max(0, min(500, _env_int("AI_WORKER_EXTRA_PRICE_PERCENT", 50)))
    worker_extra_max_mspt: float = max(10.0, min(50.0, _env_float("AI_WORKER_EXTRA_MAX_MSPT", 35.0)))
    worker_mira: bool = _env_bool("AI_WORKER_MIRA", False)
    worker_tomas: bool = _env_bool("AI_WORKER_TOMAS", False)
    worker_odette: bool = _env_bool("AI_WORKER_ODETTE", False)
    worker_dorin: bool = _env_bool("AI_WORKER_DORIN", False)
    worker_kestrel: bool = _env_bool("AI_WORKER_KESTREL", False)
    companion_v2: bool = _env_bool("AI_COMPANION_V2", False)
    bram_contract_v2: bool = _env_bool("BRAM_CONTRACT_V2", False)


def load_settings() -> Settings:
    raw_wmode = os.environ.get("AI_WORKER_MODE", "rotate").strip().lower()
    return Settings(
        combat_barks=_env_bool("MC1_COMBAT_BARKS", True),
        combat_bark_llm=_env_bool("MC1_COMBAT_BARK_LLM", True),
        pvp_trick_payout=_env_bool("MC1_PVP_TRICK_PAYOUT", False),
        combat_bark_seconds=max(10, min(120, _env_int("MC1_COMBAT_BARK_SECONDS", 20))),
        worker_mode="multiple" if raw_wmode == "multiple" else "rotate",
        worker_rotate_minutes=max(5, min(240, _env_int("AI_WORKER_ROTATE_MINUTES", 30))),
        worker_max_per_type=max(1, min(16, _env_int("AI_WORKER_MAX_PER_TYPE", 2))),
        worker_max_online=max(1, min(32, _env_int("AI_WORKER_MAX_ONLINE", 6))),
        worker_extra_price_percent=max(0, min(500, _env_int("AI_WORKER_EXTRA_PRICE_PERCENT", 50))),
        worker_extra_max_mspt=max(10.0, min(50.0, _env_float("AI_WORKER_EXTRA_MAX_MSPT", 35.0))),
        worker_mira=_env_bool("AI_WORKER_MIRA", False),
        worker_tomas=_env_bool("AI_WORKER_TOMAS", False),
        worker_odette=_env_bool("AI_WORKER_ODETTE", False),
        worker_dorin=_env_bool("AI_WORKER_DORIN", False),
        worker_kestrel=_env_bool("AI_WORKER_KESTREL", False),
        companion_v2=_env_bool("AI_COMPANION_V2", False),
        bram_contract_v2=_env_bool("BRAM_CONTRACT_V2", False),
    )
