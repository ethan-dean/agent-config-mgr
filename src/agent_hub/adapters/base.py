"""Base adapter classes and shared file manipulation helpers."""

import hashlib
import json
from pathlib import Path
from typing import Any, Protocol

from agent_hub.models.catalog import Catalog, McpDefinition, RuleDefinition, SkillDefinition
from agent_hub.models.lock import AgentLockState
from agent_hub.models.profile import AgentSettings
from agent_hub.models.resolved import AgentSyncPlan, OpKind, PlannedOp, ResolvedAgentConfig

FENCE_START = "<!-- BEGIN AGENT-HUB MANAGED RULES (do not edit between markers) -->"
FENCE_END = "<!-- END AGENT-HUB MANAGED RULES -->"


def hash_text(text: str) -> str:
    """Compute sha256 hash of string content."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def render_fenced_rules(rule_ids: list[str], catalog_rules: dict[str, RuleDefinition]) -> str:
    """Render markdown rules inside standard fenced comment markers."""
    if not rule_ids:
        return ""

    lines = [FENCE_START, ""]
    for rid in rule_ids:
        rule = catalog_rules.get(rid)
        if not rule:
            continue
        lines.append(f"<!-- source: catalog/rules/{rid}.md -->")
        lines.append(rule.content.rstrip())
        lines.append("")
    lines.append(FENCE_END)
    return "\n".join(lines)


def extract_fenced_block(content: str) -> tuple[str, str | None, str]:
    """Split content into (prefix, managed_block_inclusive, suffix)."""
    start_idx = content.find(FENCE_START)
    if start_idx == -1:
        return content, None, ""

    end_idx = content.find(FENCE_END, start_idx)
    if end_idx == -1:
        # Malformed: start without end
        return content, None, ""

    end_idx += len(FENCE_END)
    prefix = content[:start_idx]
    block = content[start_idx:end_idx]
    suffix = content[end_idx:]
    return prefix, block, suffix


def merge_fenced_rules(existing_content: str | None, new_block: str) -> str:
    """Insert or replace fenced block while preserving surrounding custom content."""
    if existing_content is None:
        return new_block + ("\n" if new_block else "")

    prefix, current_block, suffix = extract_fenced_block(existing_content)

    if not new_block:
        # Remove managed block if it was present
        if current_block is not None:
            # Clean up trailing whitespace
            cleaned = (prefix.rstrip() + "\n" + suffix.lstrip()).strip()
            return cleaned + ("\n" if cleaned else "")
        return existing_content

    if current_block is not None:
        # Replace existing block
        return prefix + new_block + suffix
    else:
        # Append managed block to existing content
        stripped = existing_content.rstrip()
        if stripped:
            return stripped + "\n\n" + new_block + "\n"
        return new_block + "\n"


def plan_symlinks(
    target_dir: Path,
    active_ids: list[str],
    catalog_items: dict[str, SkillDefinition | RuleDefinition],
    tracked_symlinks: list[str],
    is_dir: bool = True,
    file_suffix: str = "",
) -> list[PlannedOp]:
    """Plan symlink creations, updates, and orphan removals."""
    ops: list[PlannedOp] = []
    tracked_set = set(Path(p).resolve() for p in tracked_symlinks)
    target_dir_resolved = target_dir.resolve()

    # 1. Planned creations
    active_paths: set[Path] = set()
    for item_id in active_ids:
        item = catalog_items.get(item_id)
        if not item:
            continue
        if not item.source_info.cached:
            ops.append(
                PlannedOp(
                    kind=OpKind.WARNING,
                    target_path=target_dir / f"{item_id}{file_suffix}",
                    description=f"'{item_id}' is not fetched/available at {item.path}; run 'agent-hub fetch {item_id}'",
                )
            )
            continue
        link_name = f"{item_id}{file_suffix}"
        link_path = target_dir / link_name
        active_paths.add(link_path.resolve())

        source_path = item.path.resolve()

        if link_path.is_symlink():
            current_target = link_path.readlink().resolve()
            if current_target != source_path:
                ops.append(
                    PlannedOp(
                        kind=OpKind.SYMLINK_CREATE,
                        target_path=link_path,
                        source_path=source_path,
                        description=f"Update symlink to {source_path}",
                        is_dir_symlink=is_dir,
                    )
                )
        elif link_path.exists():
            ops.append(
                PlannedOp(
                    kind=OpKind.CONFLICT,
                    target_path=link_path,
                    description=f"Existing real file/directory blocks symlink: {link_path}",
                )
            )
        else:
            ops.append(
                PlannedOp(
                    kind=OpKind.SYMLINK_CREATE,
                    target_path=link_path,
                    source_path=source_path,
                    description=f"Create symlink -> {source_path}",
                    is_dir_symlink=is_dir,
                )
            )

    # 2. Orphan removals from lockfile
    for old_path_str in tracked_symlinks:
        old_path = Path(old_path_str)
        if old_path.resolve() not in active_paths:
            if old_path.is_symlink() or old_path.exists():
                ops.append(
                    PlannedOp(
                        kind=OpKind.SYMLINK_REMOVE,
                        target_path=old_path,
                        description=f"Prune orphan symlink: {old_path}",
                        is_dir_symlink=is_dir,
                    )
                )

    return ops


def mcp_to_standard_dict(mcp: McpDefinition) -> dict[str, Any]:
    """Convert McpDefinition to Claude/Antigravity standard JSON format."""
    entry: dict[str, Any] = {}
    if mcp.transport == "stdio":
        if mcp.command:
            entry["command"] = mcp.command
        if mcp.args:
            entry["args"] = mcp.args
        if mcp.cwd:
            entry["cwd"] = mcp.cwd
    else:
        if mcp.url:
            entry["url"] = mcp.url
        if mcp.headers:
            entry["headers"] = mcp.headers

    if mcp.env:
        entry["env"] = mcp.env

    return entry


def plan_json_mcp_file(
    target_path: Path,
    active_mcps: dict[str, McpDefinition],
    tracked_mcp_ids: list[str],
    root_key: str = "mcpServers",
) -> list[PlannedOp]:
    """Non-destructive merge for JSON MCP configuration file."""
    ops: list[PlannedOp] = []

    old_content: str | None = None
    existing_data: dict[str, Any] = {}

    if target_path.is_file():
        try:
            old_content = target_path.read_text(encoding="utf-8")
            existing_data = json.loads(old_content)
        except Exception as e:
            ops.append(
                PlannedOp(
                    kind=OpKind.CONFLICT,
                    target_path=target_path,
                    description=f"Failed to parse existing JSON file: {e}",
                )
            )
            return ops

    # Shallow copy root dict
    new_data = dict(existing_data)
    servers: dict[str, Any] = dict(new_data.get(root_key, {}))

    # Remove stale tracked servers
    active_keys = set(active_mcps.keys())
    for old_id in tracked_mcp_ids:
        if old_id not in active_keys and old_id in servers:
            del servers[old_id]

    # Upsert active servers
    for mcp_id, mcp in active_mcps.items():
        servers[mcp_id] = mcp_to_standard_dict(mcp)

    if servers:
        new_data[root_key] = servers
    elif root_key in new_data:
        # If no servers remain and was created by us, can leave as empty dict or delete key
        new_data[root_key] = {}

    new_content = json.dumps(new_data, indent=2, ensure_ascii=False) + "\n"

    if old_content is None or old_content != new_content:
        ops.append(
            PlannedOp(
                kind=OpKind.FILE_WRITE,
                target_path=target_path,
                old_content=old_content,
                new_content=new_content,
                description=f"Update MCP servers in {target_path}",
            )
        )

    return ops


class AgentAdapter(Protocol):
    """Protocol for agent target adapters."""

    name: str
    default_env_mode: str

    def compile(
        self,
        resolved: ResolvedAgentConfig,
        catalog: Catalog,
        lock: AgentLockState,
        home: Path,
    ) -> AgentSyncPlan:
        """Compile resolved config into filesystem sync plan."""
        ...
