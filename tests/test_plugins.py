"""Tests for plugin bundles (catalog/plugins/, sources.toml, resolution, sync, and TUI)."""

import json
from pathlib import Path
import subprocess
import pytest

from agent_hub.adapters import DEFAULT_ENV_MODES
from agent_hub.config import HubPaths
from agent_hub.core.compiler import compile_hub_sync_plans
from agent_hub.core.doctor import run_diagnostics
from agent_hub.core.env import get_combined_env
from agent_hub.core.executor import execute_plan
from agent_hub.core.fetcher import fetch_source
from agent_hub.core.loader import load_all_agent_profiles, load_base_profile, load_catalog
from agent_hub.core.resolver import resolve_hub
from agent_hub.models.lock import Lockfile
from agent_hub.tui.app import AgentHubApp
from agent_hub.tui.widgets.matrix import MatrixTable


def _create_sample_plugin(plugin_dir: Path) -> None:
    (plugin_dir / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (plugin_dir / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "deploy-kit", "version": "1.2.0", "description": "Deployment bundle"}),
        encoding="utf-8",
    )

    # Bundled skill
    skill_dir = plugin_dir / "skills" / "deploy-check"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Deploy Check\nVerify rollout health.\n", encoding="utf-8")

    # Bundled rule
    rules_dir = plugin_dir / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    (rules_dir / "rollout.md").write_text("# Rollout Rule\nAlways run smoke tests first.\n", encoding="utf-8")

    # Bundled .mcp.json using ${CLAUDE_PLUGIN_ROOT}
    (plugin_dir / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "deploy-mcp": {
                        "command": "python3",
                        "args": ["${CLAUDE_PLUGIN_ROOT}/scripts/server.py"],
                        "env": {"DEPLOY_TOKEN": "${GITHUB_TOKEN}"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    # Agent-specific extra
    (plugin_dir / "hooks.json").write_text('{"PreToolUse": []}', encoding="utf-8")


def test_plugin_bundle_load_resolve_sync_and_prune(sample_hub: HubPaths, fake_home: Path):
    plugin_dir = sample_hub.plugins_dir / "deploy-kit"
    _create_sample_plugin(plugin_dir)

    # Enable plugin in base.toml, remove from codex.toml
    sample_hub.base_profile.write_text(
        sample_hub.base_profile.read_text(encoding="utf-8")
        + '\n[plugins]\nenable = ["deploy-kit"]\n',
        encoding="utf-8",
    )
    codex_toml = sample_hub.profiles_dir / "codex.toml"
    codex_toml.write_text(
        codex_toml.read_text(encoding="utf-8") + '\n[plugins]\nremove = ["deploy-kit"]\n',
        encoding="utf-8",
    )

    catalog = load_catalog(sample_hub.catalog_dir)
    assert "deploy-kit" in catalog.plugins
    plugin = catalog.plugins["deploy-kit"]
    assert plugin.version == "1.2.0"
    assert "deploy-check" in plugin.skills
    assert "deploy-kit/rollout" in plugin.rules
    assert "deploy-mcp" in plugin.mcps
    assert "hooks.json" in plugin.unsupported_extras
    # ${CLAUDE_PLUGIN_ROOT} substituted
    assert str(plugin_dir.resolve()) in plugin.mcps["deploy-mcp"].args[0]

    base = load_base_profile(sample_hub.base_profile)
    profiles = load_all_agent_profiles(sample_hub.profiles_dir)
    env_map = get_combined_env(sample_hub.env_file)
    resolved_hub = resolve_hub(catalog, base, profiles, env_map=env_map, agent_defaults=DEFAULT_ENV_MODES)

    # Claude has plugin; Codex removed it
    assert "deploy-kit" in resolved_hub.agents["claude"].plugins
    assert "deploy-check" in resolved_hub.agents["claude"].skills
    assert "deploy-kit/rollout" in resolved_hub.agents["claude"].rules
    assert "deploy-mcp" in resolved_hub.agents["claude"].mcps
    assert "deploy-kit" not in resolved_hub.agents["codex"].plugins
    assert "deploy-check" not in resolved_hub.agents["codex"].skills
    assert "deploy-mcp" not in resolved_hub.agents["codex"].mcps

    # Sync and verify target files
    lock = Lockfile()
    plans = compile_hub_sync_plans(resolved_hub, lock, home=fake_home)
    _, errors, lock = execute_plan(plans, resolved_hub, lock)
    assert errors == []

    assert (fake_home / ".claude" / "skills" / "deploy-check").is_symlink()
    assert "Always run smoke tests first." in (fake_home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
    claude_json = json.loads((fake_home / ".claude.json").read_text(encoding="utf-8"))
    assert "deploy-mcp" in claude_json["mcpServers"]

    # Doctor reports INFO about unsupported hooks.json
    report = run_diagnostics(sample_hub, home=fake_home)
    assert any("hooks.json" in issue.message for issue in report.issues)

    # Now disable plugin for Claude and re-sync -> must prune skill symlink, rule, and MCP
    profiles["claude"].plugins.remove.append("deploy-kit")
    resolved_hub_2 = resolve_hub(catalog, base, profiles, env_map=env_map, agent_defaults=DEFAULT_ENV_MODES)
    plans_2 = compile_hub_sync_plans(resolved_hub_2, lock, home=fake_home)
    _, errors_2, _ = execute_plan(plans_2, resolved_hub_2, lock)
    assert errors_2 == []
    assert not (fake_home / ".claude" / "skills" / "deploy-check").exists()
    claude_json_2 = json.loads((fake_home / ".claude.json").read_text(encoding="utf-8"))
    assert "deploy-mcp" not in claude_json_2["mcpServers"]


def test_remote_git_plugin_fetch(sample_hub: HubPaths, tmp_path: Path):
    upstream = tmp_path / "upstream_plugin"
    _create_sample_plugin(upstream / "plugins" / "deploy-kit")
    subprocess.run(["git", "init", "-b", "main"], cwd=str(upstream), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=str(upstream), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=str(upstream), check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=str(upstream), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(upstream), check=True, capture_output=True)

    sample_hub.sources_file.write_text(
        f"""[[plugins]]
id = "deploy-kit"
source = "file://{upstream.resolve()}"
path = "plugins/deploy-kit/.claude-plugin/plugin.json"
ref = "main"
""",
        encoding="utf-8",
    )

    cat_before = load_catalog(sample_hub.catalog_dir)
    assert cat_before.plugins["deploy-kit"].source_info.cached is False

    res = fetch_source(sample_hub, "deploy-kit")
    assert res.updated is True

    cat_after = load_catalog(sample_hub.catalog_dir)
    p = cat_after.plugins["deploy-kit"]
    assert p.source_info.cached is True
    assert "deploy-check" in p.skills
    assert "deploy-mcp" in p.mcps


@pytest.mark.asyncio
async def test_tui_displays_and_toggles_plugin(sample_hub: HubPaths, fake_home: Path):
    _create_sample_plugin(sample_hub.plugins_dir / "deploy-kit")

    tui_app = AgentHubApp(hub_paths=sample_hub, home=fake_home)
    async with tui_app.run_test() as pilot:
        table = tui_app.query_one(MatrixTable)
        row_keys = list(tui_app.query_one("#matrix-view").row_metadata.keys())
        assert "plugins:deploy-kit" in row_keys

        target_row = row_keys.index("plugins:deploy-kit")
        table.move_cursor(row=target_row, column=3)  # Claude column
        await pilot.pause()

        await pilot.press("space")
        await pilot.pause()
        assert tui_app.manager.dirty is True
        assert "deploy-kit" in tui_app.manager.resolved_hub.agents["claude"].plugins
