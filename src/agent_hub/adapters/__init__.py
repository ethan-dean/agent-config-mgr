"""Target adapters for AI coding agents."""

from pathlib import Path

from agent_hub.adapters.antigravity import AntigravityAdapter
from agent_hub.adapters.base import (
    AgentAdapter,
    extract_fenced_block,
    hash_text,
    merge_fenced_rules,
    render_fenced_rules,
)
from agent_hub.adapters.claude import ClaudeAdapter
from agent_hub.adapters.codex import CodexAdapter

ADAPTERS: dict[str, AgentAdapter] = {
    "claude": ClaudeAdapter(),
    "codex": CodexAdapter(),
    "antigravity": AntigravityAdapter(),
}

DEFAULT_ENV_MODES: dict[str, str] = {
    name: adapter.default_env_mode for name, adapter in ADAPTERS.items()
}


def get_adapter(name: str) -> AgentAdapter | None:
    return ADAPTERS.get(name)


__all__ = [
    "ADAPTERS",
    "DEFAULT_ENV_MODES",
    "AgentAdapter",
    "AntigravityAdapter",
    "ClaudeAdapter",
    "CodexAdapter",
    "extract_fenced_block",
    "get_adapter",
    "hash_text",
    "merge_fenced_rules",
    "render_fenced_rules",
]
