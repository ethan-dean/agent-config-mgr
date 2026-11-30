"""Tests for executor, atomic writes, orphan pruning, and lockfile updates."""

import json
from pathlib import Path

from agent_hub.adapters import DEFAULT_ENV_MODES
from agent_hub.config import HubPaths
from agent_hub.core.compiler import check_fenced_rules_status, compile_hub_sync_plans
from agent_hub.core.env import get_combined_env
from agent_hub.core.executor import execute_plan
from agent_hub.core.loader import (
    load_all_agent_profiles,
    load_base_profile,
    load_catalog,
    save_lockfile,
)
from agent_hub.core.resolver import resolve_hub
from agent_hub.models.lock import Lockfile
from agent_hub.models.profile import AgentProfile, OverrideList


def test_executor_sync_and_orphan_pruning(sample_hub: HubPaths, fake_home: Path):
    catalog = load_catalog(sample_hub.catalog_dir)
    base = load_base_profile(sample_hub.base_profile)
    profiles = load_all_agent_profiles(sample_hub.profiles_dir)
    env_map = get_combined_env(sample_hub.env_file)
    lock = Lockfile()

    # Step 1: Initial Sync
    resolved_hub = resolve_hub(
        catalog=catalog,
        base=base,
        profiles=profiles,
        env_map=env_map,
        agent_defaults=DEFAULT_ENV_MODES,
    )
    plans = compile_hub_sync_plans(resolved_hub, lock, home=fake_home)
    count, errors, lock = execute_plan(plans, resolved_hub, lock)

    assert errors == []
    assert count > 0

    # Verify files created on disk
    claude_md = fake_home / ".claude" / "CLAUDE.md"
    claude_json = fake_home / ".claude.json"
    claude_skill_link = fake_home / ".claude" / "skills" / "git-commit"

    assert claude_md.is_file()
    assert claude_json.is_file()
    assert claude_skill_link.is_symlink()

    # Check fenced sync status is now In Sync
    fenced_status = check_fenced_rules_status("claude", resolved_hub.agents["claude"], catalog, fake_home)
    assert fenced_status["in_sync"] is True
    assert fenced_status["status"] == "in_sync"

    # Verify lockfile recorded deployed assets
    assert "git-commit" in str(lock.agents["claude"].skill_symlinks)
    assert "github" in lock.agents["claude"].mcp_ids

    # Step 2: Now remove skill 'git-commit' from Claude and re-sync
    profiles["claude"].skills.remove.append("git-commit")
    resolved_hub_2 = resolve_hub(
        catalog=catalog,
        base=base,
        profiles=profiles,
        env_map=env_map,
        agent_defaults=DEFAULT_ENV_MODES,
    )
    plans_2 = compile_hub_sync_plans(resolved_hub_2, lock, home=fake_home)

    # Must plan orphan removal
    assert any("git-commit" in str(op.target_path) for op in plans_2["claude"].ops)

    count_2, errors_2, lock_2 = execute_plan(plans_2, resolved_hub_2, lock)
    assert not claude_skill_link.exists()
    assert not claude_skill_link.is_symlink()
