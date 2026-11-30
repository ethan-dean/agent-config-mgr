"""Codex CLI adapter."""

from pathlib import Path
import tomlkit
from tomlkit.items import Table

from agent_hub.adapters.base import (
    hash_text,
    merge_fenced_rules,
    plan_symlinks,
    render_fenced_rules,
)
from agent_hub.models.catalog import Catalog, McpDefinition
from agent_hub.models.lock import AgentLockState
from agent_hub.models.resolved import AgentSyncPlan, OpKind, PlannedOp, ResolvedAgentConfig


def mcp_to_toml_table(mcp: McpDefinition) -> Table:
    """Create a tomlkit Table for an MCP entry."""
    table = tomlkit.table()
    if mcp.transport == "stdio":
        if mcp.command:
            table.add("command", mcp.command)
        if mcp.args:
            table.add("args", mcp.args)
        if mcp.cwd:
            table.add("cwd", mcp.cwd)
    else:
        if mcp.url:
            table.add("url", mcp.url)
        if mcp.headers:
            t_hdr = tomlkit.table()
            for k, v in mcp.headers.items():
                t_hdr.add(k, v)
            table.add("headers", t_hdr)

    if mcp.env:
        t_env = tomlkit.table()
        for k, v in mcp.env.items():
            t_env.add(k, v)
        table.add("env", t_env)

    return table


def plan_codex_toml_mcp(
    target_path: Path,
    active_mcps: dict[str, McpDefinition],
    tracked_mcp_ids: list[str],
) -> list[PlannedOp]:
    """Non-destructive merge of [mcp_servers] in ~/.codex/config.toml using tomlkit."""
    ops: list[PlannedOp] = []
    old_content: str | None = None

    if target_path.is_file():
        try:
            old_content = target_path.read_text(encoding="utf-8")
            doc = tomlkit.parse(old_content)
        except Exception as e:
            ops.append(
                PlannedOp(
                    kind=OpKind.CONFLICT,
                    target_path=target_path,
                    description=f"Failed to parse existing TOML config: {e}",
                )
            )
            return ops
    else:
        doc = tomlkit.document()

    if "mcp_servers" not in doc:
        doc["mcp_servers"] = tomlkit.table()

    mcp_servers_table = doc["mcp_servers"]

    # Remove stale tracked servers
    active_keys = set(active_mcps.keys())
    for old_id in tracked_mcp_ids:
        if old_id not in active_keys and old_id in mcp_servers_table:
            del mcp_servers_table[old_id]

    # Upsert active servers
    for mcp_id, mcp in active_mcps.items():
        mcp_servers_table[mcp_id] = mcp_to_toml_table(mcp)

    new_content = tomlkit.dumps(doc)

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


class CodexAdapter:
    name = "codex"
    default_env_mode = "resolve"

    def compile(
        self,
        resolved: ResolvedAgentConfig,
        catalog: Catalog,
        lock: AgentLockState,
        home: Path,
    ) -> AgentSyncPlan:
        plan = AgentSyncPlan(agent=self.name)
        codex_dir = home / ".codex"

        # 1. Rules: ~/.codex/AGENTS.md
        agents_md = codex_dir / "AGENTS.md"
        old_content = agents_md.read_text(encoding="utf-8") if agents_md.is_file() else None
        rendered_block = render_fenced_rules(resolved.rules, catalog.rules)
        new_content = merge_fenced_rules(old_content, rendered_block)
        fenced_hash = hash_text(rendered_block) if rendered_block else ""

        if old_content != new_content:
            plan.ops.append(
                PlannedOp(
                    kind=OpKind.FILE_WRITE,
                    target_path=agents_md,
                    old_content=old_content,
                    new_content=new_content,
                    description=f"Update managed rules in {agents_md}",
                    is_managed_block=True,
                    fenced_hash=fenced_hash,
                )
            )

        # 2. Skills: ~/.codex/skills/<id>/
        skills_dir = codex_dir / "skills"
        plan.ops.extend(
            plan_symlinks(
                target_dir=skills_dir,
                active_ids=resolved.skills,
                catalog_items=catalog.skills,
                tracked_symlinks=lock.skill_symlinks,
                is_dir=True,
            )
        )

        # 3. MCPs: ~/.codex/config.toml
        config_toml = codex_dir / "config.toml"
        plan.ops.extend(
            plan_codex_toml_mcp(
                target_path=config_toml,
                active_mcps=resolved.mcps,
                tracked_mcp_ids=lock.mcp_ids,
            )
        )

        return plan
