"""Claude Code adapter."""

from pathlib import Path

from agent_hub.adapters.base import (
    hash_text,
    merge_fenced_rules,
    plan_json_mcp_file,
    plan_symlinks,
    render_fenced_rules,
)
from agent_hub.models.catalog import Catalog
from agent_hub.models.lock import AgentLockState
from agent_hub.models.resolved import AgentSyncPlan, OpKind, PlannedOp, ResolvedAgentConfig


class ClaudeAdapter:
    name = "claude"
    default_env_mode = "preserve"

    def compile(
        self,
        resolved: ResolvedAgentConfig,
        catalog: Catalog,
        lock: AgentLockState,
        home: Path,
    ) -> AgentSyncPlan:
        plan = AgentSyncPlan(agent=self.name)
        claude_dir = home / ".claude"

        # 1. Rules
        rules_mode = resolved.settings.rules_mode
        if rules_mode == "symlink":
            rules_dir = claude_dir / "rules"
            plan.ops.extend(
                plan_symlinks(
                    target_dir=rules_dir,
                    active_ids=resolved.rules,
                    catalog_items=catalog.rules,
                    tracked_symlinks=lock.rule_symlinks,
                    is_dir=False,
                    file_suffix=".md",
                )
            )
        else:
            # Fenced block in ~/.claude/CLAUDE.md
            claude_md = claude_dir / "CLAUDE.md"
            old_content = claude_md.read_text(encoding="utf-8") if claude_md.is_file() else None
            rendered_block = render_fenced_rules(resolved.rules, catalog.rules)
            new_content = merge_fenced_rules(old_content, rendered_block)
            fenced_hash = hash_text(rendered_block) if rendered_block else ""

            if old_content != new_content:
                plan.ops.append(
                    PlannedOp(
                        kind=OpKind.FILE_WRITE,
                        target_path=claude_md,
                        old_content=old_content,
                        new_content=new_content,
                        description=f"Update managed rules in {claude_md}",
                        is_managed_block=True,
                        fenced_hash=fenced_hash,
                    )
                )

        # 2. Skills
        skills_dir = claude_dir / "skills"
        plan.ops.extend(
            plan_symlinks(
                target_dir=skills_dir,
                active_ids=resolved.skills,
                catalog_items=catalog.skills,
                tracked_symlinks=lock.skill_symlinks,
                is_dir=True,
            )
        )

        # 3. MCPs
        mcp_target = resolved.settings.mcp_target
        if mcp_target:
            mcp_path = Path(mcp_target).expanduser()
            if not mcp_path.is_absolute():
                mcp_path = home / mcp_target
        else:
            mcp_path = home / ".claude.json"

        plan.ops.extend(
            plan_json_mcp_file(
                target_path=mcp_path,
                active_mcps=resolved.mcps,
                tracked_mcp_ids=lock.mcp_ids,
                root_key="mcpServers",
            )
        )

        return plan
