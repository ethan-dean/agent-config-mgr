"""Lockfile models for tracking deployed state and orphan pruning."""

from pydantic import BaseModel, Field


class AgentLockState(BaseModel):
    """Tracks deployed items and managed targets for a single agent."""

    mcp_ids: list[str] = Field(default_factory=list)
    skill_symlinks: list[str] = Field(default_factory=list)
    rule_symlinks: list[str] = Field(default_factory=list)
    managed_files: list[str] = Field(default_factory=list)
    fenced_hashes: dict[str, str] = Field(default_factory=dict)


class Lockfile(BaseModel):
    """Persisted state at state/lock.json."""

    version: int = 1
    agents: dict[str, AgentLockState] = Field(default_factory=dict)
