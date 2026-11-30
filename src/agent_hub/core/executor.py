"""Atomic filesystem executor and lockfile updater."""

import os
from pathlib import Path

from agent_hub.models.lock import AgentLockState, Lockfile
from agent_hub.models.resolved import AgentSyncPlan, OpKind, ResolvedHubState


class ExecutionError(Exception):
    """Raised when plan execution encounters blocking conflicts."""
    pass


def execute_plan(
    plans: dict[str, AgentSyncPlan],
    resolved_hub: ResolvedHubState,
    lock: Lockfile,
    force: bool = False,
) -> tuple[int, list[str], Lockfile]:
    """Execute all planned operations safely and return (op_count, errors, new_lock)."""
    errors: list[str] = []
    executed_count = 0

    # 1. Check for blocking conflicts first
    for agent_name, plan in plans.items():
        for op in plan.ops:
            if op.kind == OpKind.CONFLICT:
                msg = f"[{agent_name}] Conflict: {op.description}"
                if not force:
                    errors.append(msg)

    if errors and not force:
        raise ExecutionError("\n".join(errors))

    # 2. Execute operations per agent
    new_lock = lock.model_copy(deep=True)

    for agent_name, plan in plans.items():
        agent_lock = new_lock.agents.get(agent_name, AgentLockState())
        resolved_agent = resolved_hub.agents.get(agent_name)

        active_skill_links: set[str] = set(agent_lock.skill_symlinks)
        active_rule_links: set[str] = set(agent_lock.rule_symlinks)
        fenced_hashes = dict(agent_lock.fenced_hashes)
        managed_files = set(agent_lock.managed_files)

        for op in plan.ops:
            try:
                if op.kind == OpKind.FILE_WRITE and op.new_content is not None:
                    target = op.target_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Atomic write
                    tmp_file = target.with_suffix(f".tmp.{os.getpid()}")
                    tmp_file.write_text(op.new_content, encoding="utf-8")
                    tmp_file.replace(target)
                    executed_count += 1

                    if op.is_managed_block:
                        managed_files.add(str(target))
                        if op.fenced_hash is not None:
                            fenced_hashes[str(target)] = op.fenced_hash

                elif op.kind == OpKind.SYMLINK_CREATE and op.source_path:
                    target = op.target_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.is_symlink() or target.exists():
                        target.unlink()
                    target.symlink_to(op.source_path, target_is_directory=op.is_dir_symlink)
                    executed_count += 1

                    if op.is_dir_symlink:
                        active_skill_links.add(str(target))
                    else:
                        active_rule_links.add(str(target))

                elif op.kind == OpKind.SYMLINK_REMOVE:
                    target = op.target_path
                    if target.is_symlink() or target.exists():
                        target.unlink()
                        executed_count += 1

                    if str(target) in active_skill_links:
                        active_skill_links.discard(str(target))
                    if str(target) in active_rule_links:
                        active_rule_links.discard(str(target))

            except Exception as ex:
                errors.append(f"[{agent_name}] Error executing {op.kind} on {op.target_path}: {ex}")

        # Update lock state for this agent
        if resolved_agent:
            agent_lock.mcp_ids = list(resolved_agent.mcps.keys())
        agent_lock.skill_symlinks = sorted(active_skill_links)
        agent_lock.rule_symlinks = sorted(active_rule_links)
        agent_lock.managed_files = sorted(managed_files)
        agent_lock.fenced_hashes = fenced_hashes
        new_lock.agents[agent_name] = agent_lock

    return executed_count, errors, new_lock
