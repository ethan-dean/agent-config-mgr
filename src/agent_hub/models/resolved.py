"""Resolved configuration models and planned execution operations."""

from enum import Enum
from pathlib import Path
from typing import Any
from pydantic import BaseModel, Field

from agent_hub.models.catalog import Catalog, McpDefinition
from agent_hub.models.profile import AgentSettings, BaseProfile


class CellStatus(str, Enum):
    INHERITED = "inherited"  # [✓]
    ADDED = "added"          # [+]
    REMOVED = "removed"      # [-]
    DISABLED = "disabled"    # [ ]


class CellState(BaseModel):
    """Provenance and display state of a resource for an agent."""

    status: CellStatus
    has_override: bool = False
    in_base: bool = False

    @property
    def glyph(self) -> str:
        base_glyph = {
            CellStatus.INHERITED: "[✓]",
            CellStatus.ADDED: "[+]",
            CellStatus.REMOVED: "[-]",
            CellStatus.DISABLED: "[ ]",
        }[self.status]
        if self.has_override:
            return f"{base_glyph}*"
        return base_glyph


class ResolvedAgentConfig(BaseModel):
    """Fully resolved configuration for an individual agent."""

    agent_name: str
    skills: list[str] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)
    mcps: dict[str, McpDefinition] = Field(default_factory=dict)
    plugins: list[str] = Field(default_factory=list)
    provenance: dict[str, dict[str, CellState]] = Field(default_factory=dict)
    settings: AgentSettings = Field(default_factory=AgentSettings)


class ResolvedHubState(BaseModel):
    """Aggregate resolved state of the entire hub."""

    catalog: Catalog
    base: BaseProfile
    agents: dict[str, ResolvedAgentConfig] = Field(default_factory=dict)


class OpKind(str, Enum):
    FILE_WRITE = "file_write"
    SYMLINK_CREATE = "symlink_create"
    FILE_REMOVE = "file_remove"
    SYMLINK_REMOVE = "symlink_remove"
    CONFLICT = "conflict"
    WARNING = "warning"


class PlannedOp(BaseModel):
    """A discrete filesystem operation planned by an adapter."""

    kind: OpKind
    target_path: Path
    source_path: Path | None = None
    description: str = ""
    old_content: str | None = None
    new_content: str | None = None
    is_managed_block: bool = False
    fenced_hash: str | None = None
    is_dir_symlink: bool = False


class AgentSyncPlan(BaseModel):
    """Planned operations and drift status for a single agent."""

    agent: str
    ops: list[PlannedOp] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return any(
            op.kind in (OpKind.FILE_WRITE, OpKind.SYMLINK_CREATE, OpKind.FILE_REMOVE, OpKind.SYMLINK_REMOVE)
            for op in self.ops
        )

    @property
    def is_in_sync(self) -> bool:
        return not self.has_changes and len(self.conflicts) == 0
