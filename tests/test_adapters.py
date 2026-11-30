"""Tests for adapter compilation across Claude, Codex, and Antigravity."""

import json
from pathlib import Path
import tomlkit

from agent_hub.adapters import DEFAULT_ENV_MODES, extract_fenced_block, merge_fenced_rules
from agent_hub.config import HubPaths
from agent_hub.core.compiler import check_fenced_rules_status, compile_hub_sync_plans
from agent_hub.core.env import get_combined_env
from agent_hub.core.loader import load_all_agent_profiles, load_base_profile, load_catalog
from agent_hub.core.resolver import resolve_hub
from agent_hub.models.lock import Lockfile
from agent_hub.models.resolved import OpKind


def test_merge_fenced_rules_preserves_surrounding_content():
    custom_content = """# My Custom Header Notes
Do not wipe these notes.

<!-- BEGIN AGENT-HUB MANAGED RULES (do not edit between markers) -->
Old rules here
<!-- END AGENT-HUB MANAGED RULES -->

# My Custom Footer
End of notes.
"""
    new_block = "<!-- BEGIN AGENT-HUB MANAGED RULES (do not edit between markers) -->\nNew rules!\n<!-- END AGENT-HUB MANAGED RULES -->"
    merged = merge_fenced_rules(custom_content, new_block)

    assert "# My Custom Header Notes" in merged
    assert "# My Custom Footer" in merged
    assert "New rules!" in merged
    assert "Old rules here" not in merged


def test_adapters_compile_and_fenced_status(sample_hub: HubPaths, fake_home: Path):
    catalog = load_catalog(sample_hub.catalog_dir)
    base = load_base_profile(sample_hub.base_profile)
    profiles = load_all_agent_profiles(sample_hub.profiles_dir)
    env_map = get_combined_env(sample_hub.env_file)
    lock = Lockfile()

    resolved_hub = resolve_hub(
        catalog=catalog,
        base=base,
        profiles=profiles,
        env_map=env_map,
        agent_defaults=DEFAULT_ENV_MODES,
    )
    plans = compile_hub_sync_plans(resolved_hub, lock, home=fake_home)

    # 1. Claude Plan
    claude_plan = plans["claude"]
    assert claude_plan.has_changes
    target_files = [str(op.target_path) for op in claude_plan.ops]
    assert str(fake_home / ".claude" / "CLAUDE.md") in target_files
    assert str(fake_home / ".claude.json") in target_files
    # Symlinks for skills
    assert any(
        op.kind == OpKind.SYMLINK_CREATE and op.target_path == fake_home / ".claude" / "skills" / "git-commit"
        for op in claude_plan.ops
    )

    # 2. Codex Plan
    codex_plan = plans["codex"]
    assert str(fake_home / ".codex" / "AGENTS.md") in [str(op.target_path) for op in codex_plan.ops]
    assert str(fake_home / ".codex" / "config.toml") in [str(op.target_path) for op in codex_plan.ops]

    # Check toml mcp content has read-only override
    mcp_op = next(op for op in codex_plan.ops if op.target_path == fake_home / ".codex" / "config.toml")
    parsed_toml = tomlkit.parse(mcp_op.new_content)
    assert "--read-only" in parsed_toml["mcp_servers"]["github"]["args"]
    assert "postgres" not in parsed_toml["mcp_servers"]

    # 3. Antigravity Plan
    agy_plan = plans["antigravity"]
    assert str(fake_home / ".gemini" / "GEMINI.md") in [str(op.target_path) for op in agy_plan.ops]
    assert str(fake_home / ".gemini" / "antigravity" / "mcp_config.json") in [str(op.target_path) for op in agy_plan.ops]
    assert any(
        op.kind == OpKind.SYMLINK_CREATE and op.target_path == fake_home / ".gemini" / "antigravity" / "skills" / "git-commit"
        for op in agy_plan.ops
    )
