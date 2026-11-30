"""Edge case and non-destructive merge tests."""

import json
from pathlib import Path
import pytest
import tomlkit

from agent_hub.adapters.codex import CodexAdapter
from agent_hub.adapters.claude import ClaudeAdapter
from agent_hub.core.compiler import compile_hub_sync_plans
from agent_hub.core.env import substitute_env
from agent_hub.core.executor import ExecutionError, execute_plan
from agent_hub.core.resolver import resolve_hub
from agent_hub.models.catalog import Catalog, McpDefinition
from agent_hub.models.lock import AgentLockState, Lockfile
from agent_hub.models.profile import AgentProfile, BaseProfile
from agent_hub.models.resolved import ResolvedAgentConfig


def test_env_substitution_defaults_and_errors():
    env_map = {"SET_VAR": "val123"}

    # Default fallback
    assert substitute_env("${UNSET_VAR:-fallback_val}", env_map) == "fallback_val"
    # Existing var
    assert substitute_env("${SET_VAR:-fallback_val}", env_map) == "val123"
    # Missing var without fail
    assert substitute_env("${UNSET_VAR}", env_map, fail_on_missing=False) == "${UNSET_VAR}"

    # Missing var with fail
    with pytest.raises(KeyError):
        substitute_env("${UNSET_VAR}", env_map, fail_on_missing=True)


def test_codex_preserves_toml_comments_and_other_sections(fake_home: Path):
    codex_dir = fake_home / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    config_file = codex_dir / "config.toml"

    original_toml = """# Codex User Configuration
model = "o3-mini"
temperature = 0.2

[auth]
token = "user-auth-secret"

# Existing MCP server manually added
[mcp_servers.custom_server]
command = "python3"
args = ["-m", "custom"]
"""
    config_file.write_text(original_toml, encoding="utf-8")

    adapter = CodexAdapter()
    catalog = Catalog()
    resolved = ResolvedAgentConfig(
        agent_name="codex",
        mcps={
            "hub_mcp": McpDefinition(id="hub_mcp", command="hub-bin", args=["run"])
        },
    )
    plan = adapter.compile(resolved, catalog, AgentLockState(), fake_home)
    assert plan.has_changes

    write_op = next(op for op in plan.ops if op.target_path == config_file)
    new_content = write_op.new_content

    assert "# Codex User Configuration" in new_content
    assert 'model = "o3-mini"' in new_content
    assert '[auth]' in new_content
    assert '[mcp_servers.custom_server]' in new_content
    assert '[mcp_servers.hub_mcp]' in new_content


def test_claude_preserves_unrelated_json_keys(fake_home: Path):
    claude_json = fake_home / ".claude.json"
    initial_data = {
        "theme": "dark",
        "telemetry": False,
        "mcpServers": {
            "unmanaged_server": {
                "command": "custom_mcp"
            }
        }
    }
    claude_json.write_text(json.dumps(initial_data, indent=2), encoding="utf-8")

    adapter = ClaudeAdapter()
    catalog = Catalog()
    resolved = ResolvedAgentConfig(
        agent_name="claude",
        mcps={
            "managed_mcp": McpDefinition(id="managed_mcp", command="npx", args=["-y", "pkg"])
        },
    )
    plan = adapter.compile(resolved, catalog, AgentLockState(), fake_home)

    write_op = next(op for op in plan.ops if op.target_path == claude_json)
    merged = json.loads(write_op.new_content)

    assert merged["theme"] == "dark"
    assert merged["telemetry"] is False
    assert "unmanaged_server" in merged["mcpServers"]
    assert "managed_mcp" in merged["mcpServers"]


def test_conflict_detection_on_existing_unmanaged_file(fake_home: Path):
    # Existing real directory where a skill symlink should be created
    target_skill_dir = fake_home / ".claude" / "skills" / "git-commit"
    target_skill_dir.mkdir(parents=True, exist_ok=True)
    (target_skill_dir / "user_file.txt").write_text("don't delete me", encoding="utf-8")

    adapter = ClaudeAdapter()
    catalog = Catalog(
        skills={
            "git-commit": {
                "id": "git-commit",
                "path": Path("/fake/catalog/skills/git-commit"),
                "skill_file": Path("/fake/catalog/skills/git-commit/SKILL.md"),
            }
        }
    )
    resolved = ResolvedAgentConfig(
        agent_name="claude",
        skills=["git-commit"],
    )
    plan = adapter.compile(resolved, catalog, AgentLockState(), fake_home)

    # Should detect conflict
    conflict_ops = [op for op in plan.ops if op.kind.value == "conflict"]
    assert len(conflict_ops) > 0

    # Executing without force must raise ExecutionError
    plans = {"claude": plan}
    resolved_hub = resolve_hub(
        catalog=catalog,
        base=BaseProfile(),
        profiles={"claude": AgentProfile()},
    )
    with pytest.raises(ExecutionError):
        execute_plan(plans, resolved_hub, Lockfile(), force=False)
