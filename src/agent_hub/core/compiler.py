"""Compiler orchestrator that turns resolved configurations into sync plans."""

import difflib
from pathlib import Path
from typing import Any

from agent_hub.adapters import ADAPTERS, extract_fenced_block, hash_text, render_fenced_rules
from agent_hub.models.catalog import Catalog
from agent_hub.models.lock import AgentLockState, Lockfile
from agent_hub.models.resolved import AgentSyncPlan, OpKind, PlannedOp, ResolvedAgentConfig, ResolvedHubState


def check_fenced_rules_status(
    agent_name: str,
    resolved: ResolvedAgentConfig,
    catalog: Catalog,
    home: Path,
) -> dict[str, Any]:
    """Check whether an agent's managed fenced block on disk is in sync with resolved config."""
    if agent_name == "claude":
        target_file = home / ".claude" / "CLAUDE.md"
    elif agent_name == "codex":
        target_file = home / ".codex" / "AGENTS.md"
    elif agent_name == "antigravity":
        target_file = home / ".gemini" / "GEMINI.md"
    else:
        return {"file_path": None, "in_sync": True, "status": "n/a"}

    expected_block = render_fenced_rules(resolved.rules, catalog.rules)
    expected_hash = hash_text(expected_block) if expected_block else ""

    if not target_file.is_file():
        if not expected_block:
            return {
                "file_path": target_file,
                "in_sync": True,
                "status": "in_sync (empty)",
                "expected_hash": "",
                "actual_hash": "",
            }
        return {
            "file_path": target_file,
            "in_sync": False,
            "status": "missing_file",
            "expected_hash": expected_hash,
            "actual_hash": None,
        }

    disk_content = target_file.read_text(encoding="utf-8")
    _, actual_block, _ = extract_fenced_block(disk_content)
    actual_hash = hash_text(actual_block) if actual_block else ""

    in_sync = (expected_hash == actual_hash)
    if in_sync:
        status = "in_sync"
    elif actual_block is None and expected_block:
        status = "unmanaged (no block)"
    else:
        status = "drifted"

    return {
        "file_path": target_file,
        "in_sync": in_sync,
        "status": status,
        "expected_hash": expected_hash,
        "actual_hash": actual_hash,
    }


def compile_hub_sync_plans(
    resolved_hub: ResolvedHubState,
    lock: Lockfile,
    home: Path | None = None,
    target_agents: list[str] | None = None,
) -> dict[str, AgentSyncPlan]:
    """Compile sync plans for all (or specified) agents."""
    home_dir = home or Path.home()
    plans: dict[str, AgentSyncPlan] = {}

    for name, resolved in resolved_hub.agents.items():
        if target_agents and name not in target_agents:
            continue

        adapter = ADAPTERS.get(name)
        if not adapter:
            # Custom or unsupported agent
            plan = AgentSyncPlan(agent=name)
            plan.warnings.append(f"No built-in adapter for agent '{name}'")
            plans[name] = plan
            continue

        agent_lock = lock.agents.get(name, AgentLockState())
        plan = adapter.compile(
            resolved=resolved,
            catalog=resolved_hub.catalog,
            lock=agent_lock,
            home=home_dir,
        )
        plans[name] = plan

    return plans


def generate_plan_diffs(plans: dict[str, AgentSyncPlan]) -> list[str]:
    """Generate human-readable unified diffs for all planned file changes."""
    diff_lines: list[str] = []

    for agent_name, plan in plans.items():
        agent_diffs: list[str] = []
        for op in plan.ops:
            if op.kind == OpKind.FILE_WRITE and op.new_content is not None:
                old_lines = (op.old_content or "").splitlines(keepends=True)
                new_lines = op.new_content.splitlines(keepends=True)
                diff = list(
                    difflib.unified_diff(
                        old_lines,
                        new_lines,
                        fromfile=f"a/{op.target_path.name} (current)",
                        tofile=f"b/{op.target_path.name} (planned)",
                    )
                )
                if diff:
                    agent_diffs.append(f"--- File: {op.target_path} ---")
                    agent_diffs.extend("".join(diff).splitlines())
            elif op.kind == OpKind.SYMLINK_CREATE and op.source_path:
                agent_diffs.append(f"+ SYMLINK {op.target_path} -> {op.source_path}")
            elif op.kind == OpKind.SYMLINK_REMOVE:
                agent_diffs.append(f"- PRUNE SYMLINK {op.target_path}")
            elif op.kind == OpKind.CONFLICT:
                agent_diffs.append(f"! CONFLICT: {op.description}")

        if agent_diffs:
            diff_lines.append(f"=== Agent: {agent_name} ===")
            diff_lines.extend(agent_diffs)
            diff_lines.append("")

    return diff_lines
