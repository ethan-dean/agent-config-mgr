"""Tests for resolver and set inheritance logic."""

from pathlib import Path

from agent_hub.adapters import DEFAULT_ENV_MODES
from agent_hub.config import HubPaths
from agent_hub.core.env import get_combined_env
from agent_hub.core.loader import load_all_agent_profiles, load_base_profile, load_catalog
from agent_hub.core.resolver import resolve_hub
from agent_hub.models.resolved import CellStatus


def test_resolver_inheritance_and_overrides(sample_hub: HubPaths):
    catalog = load_catalog(sample_hub.catalog_dir)
    base = load_base_profile(sample_hub.base_profile)
    profiles = load_all_agent_profiles(sample_hub.profiles_dir)
    env_map = get_combined_env(sample_hub.env_file)

    resolved_hub = resolve_hub(
        catalog=catalog,
        base=base,
        profiles=profiles,
        env_map=env_map,
        agent_defaults=DEFAULT_ENV_MODES,
    )

    # Base checks
    assert base.skills.enable == ["git-commit", "sql-optimizer"]

    # Claude checks (no overrides: inherits base directly)
    claude = resolved_hub.agents["claude"]
    assert claude.skills == ["git-commit", "sql-optimizer"]
    assert claude.rules == ["global-style", "security-checks"]
    assert set(claude.mcps.keys()) == {"github", "postgres"}
    # Check env mode is preserve for Claude: placeholder kept
    assert claude.mcps["github"].env["GITHUB_PERSONAL_ACCESS_TOKEN"] == "${GITHUB_TOKEN}"
    # Cell provenance
    assert claude.provenance["skills"]["git-commit"].status == CellStatus.INHERITED

    # Codex checks (override: add rust, remove sql-optimizer, remove postgres, override github args, resolve env)
    codex = resolved_hub.agents["codex"]
    assert "rust-borrow-checker" in codex.skills
    assert "sql-optimizer" not in codex.skills
    assert codex.rules == ["global-style", "security-checks", "codex-guidelines"]
    assert list(codex.mcps.keys()) == ["github"]
    # Overridden args
    assert codex.mcps["github"].args == ["-y", "@modelcontextprotocol/server-github", "--read-only"]
    # Env mode is resolve for Codex: literal substituted from .env
    assert codex.mcps["github"].env["GITHUB_PERSONAL_ACCESS_TOKEN"] == "secret-token-123"

    # Cell provenance for Codex
    assert codex.provenance["skills"]["rust-borrow-checker"].status == CellStatus.ADDED
    assert codex.provenance["skills"]["sql-optimizer"].status == CellStatus.REMOVED
    assert codex.provenance["mcps"]["github"].has_override is True
