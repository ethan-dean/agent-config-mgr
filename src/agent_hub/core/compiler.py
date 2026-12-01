"""Compiler orchestrator that turns resolved configurations into sync plans."""

import difflib
from pathlib import Path
from typing import Any

from rich.console import Group, RenderableType
from rich.syntax import Syntax
from rich.text import Text

from agent_hub.adapters import ADAPTERS, extract_fenced_block, hash_text, render_fenced_rules
from agent_hub.core.resolver import effective_catalog_for_agent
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

    eff_catalog = effective_catalog_for_agent(catalog, resolved)
    expected_block = render_fenced_rules(resolved.rules, eff_catalog.rules)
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
        eff_catalog = effective_catalog_for_agent(resolved_hub.catalog, resolved)
        plan = adapter.compile(
            resolved=resolved,
            catalog=eff_catalog,
            lock=agent_lock,
            home=home_dir,
        )
        plans[name] = plan

    return plans


def generate_plan_diffs(plans: dict[str, AgentSyncPlan]) -> list[str]:
    """Generate human-readable unified diffs for all planned file changes."""
    diff_lines: list[str] = []

    for agent_name, plan in plans.items():
        file_sections: list[str] = []
        symlink_lines: list[str] = []
        conflict_lines: list[str] = []

        for op in plan.ops:
            if op.kind == OpKind.FILE_WRITE and op.new_content is not None:
                old_lines = (op.old_content or "").splitlines()
                new_lines = op.new_content.splitlines()
                diff = list(
                    difflib.unified_diff(
                        old_lines,
                        new_lines,
                        fromfile=f"a/{op.target_path.name} (current)",
                        tofile=f"b/{op.target_path.name} (planned)",
                        lineterm="",
                    )
                )
                if diff:
                    file_sections.append(f"File: {op.target_path}")
                    file_sections.extend(diff)
            elif op.kind == OpKind.SYMLINK_CREATE and op.source_path:
                symlink_lines.append(f"  + Create symlink: {op.target_path} -> {op.source_path}")
            elif op.kind == OpKind.SYMLINK_REMOVE:
                symlink_lines.append(f"  - Prune symlink: {op.target_path}")
            elif op.kind == OpKind.CONFLICT:
                conflict_lines.append(f"  ! Conflict: {op.description}")

        if file_sections or symlink_lines or conflict_lines:
            diff_lines.append(f"=== Agent: {agent_name} ===")
            diff_lines.extend(file_sections)
            if symlink_lines:
                diff_lines.append("Symlinks:")
                diff_lines.extend(symlink_lines)
            if conflict_lines:
                diff_lines.append("Conflicts:")
                diff_lines.extend(conflict_lines)
            diff_lines.append("")

    return diff_lines


def render_plan_diffs_rich(plans: dict[str, AgentSyncPlan]) -> RenderableType | None:
    """Render planned diffs and symlink/conflict operations as Rich renderables."""
    renderables: list[RenderableType] = []

    for agent_name, plan in plans.items():
        agent_items: list[RenderableType] = []
        symlink_items: list[Text] = []
        conflict_items: list[Text] = []

        for op in plan.ops:
            if op.kind == OpKind.FILE_WRITE and op.new_content is not None:
                old_lines = (op.old_content or "").splitlines()
                new_lines = op.new_content.splitlines()
                diff = list(
                    difflib.unified_diff(
                        old_lines,
                        new_lines,
                        fromfile=f"a/{op.target_path.name} (current)",
                        tofile=f"b/{op.target_path.name} (planned)",
                        lineterm="",
                    )
                )
                if diff:
                    agent_items.append(Text(f"File: {op.target_path}", style="bold white"))
                    agent_items.append(
                        Syntax("\n".join(diff), "diff", theme="monokai", line_numbers=False, word_wrap=True)
                    )
            elif op.kind == OpKind.SYMLINK_CREATE and op.source_path:
                symlink_items.append(Text(f"  + Create symlink: {op.target_path} -> {op.source_path}", style="green"))
            elif op.kind == OpKind.SYMLINK_REMOVE:
                symlink_items.append(Text(f"  - Prune symlink: {op.target_path}", style="red"))
            elif op.kind == OpKind.CONFLICT:
                conflict_items.append(Text(f"  ! Conflict: {op.description}", style="bold red"))

        if agent_items or symlink_items or conflict_items:
            renderables.append(Text(f"=== Agent: {agent_name} ===", style="bold cyan"))
            renderables.extend(agent_items)
            if symlink_items:
                renderables.append(Text("Symlinks:", style="bold yellow"))
                renderables.extend(symlink_items)
            if conflict_items:
                renderables.append(Text("Conflicts:", style="bold red"))
                renderables.extend(conflict_items)
            renderables.append(Text(""))

    if not renderables:
        return None
    return Group(*renderables)
