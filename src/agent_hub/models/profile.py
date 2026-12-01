"""Profile models for base configuration and agent overrides."""

from typing import Any, Literal
from pydantic import BaseModel, Field


class BaseEnableList(BaseModel):
    """Enable list for base profile."""

    enable: list[str] = Field(default_factory=list)


class BaseProfile(BaseModel):
    """Canonical base profile (profiles/base.toml)."""

    skills: BaseEnableList = Field(default_factory=BaseEnableList)
    rules: BaseEnableList = Field(default_factory=BaseEnableList)
    mcps: BaseEnableList = Field(default_factory=BaseEnableList)
    plugins: BaseEnableList = Field(default_factory=BaseEnableList)


class OverrideList(BaseModel):
    """Add / remove lists for agent overrides."""

    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)


class McpOverrideList(OverrideList):
    """Add / remove / override mapping for MCPs in an agent profile."""

    override: dict[str, dict[str, Any]] = Field(default_factory=dict)


class AgentSettings(BaseModel):
    """Per-agent adapter settings."""

    rules_mode: Literal["fenced", "symlink"] = "fenced"
    env_mode: Literal["preserve", "resolve"] | None = None
    mcp_target: str | None = None


class AgentProfile(BaseModel):
    """Agent override profile (profiles/<agent>.toml)."""

    skills: OverrideList = Field(default_factory=OverrideList)
    rules: OverrideList = Field(default_factory=OverrideList)
    mcps: McpOverrideList = Field(default_factory=McpOverrideList)
    plugins: OverrideList = Field(default_factory=OverrideList)
    settings: AgentSettings = Field(default_factory=AgentSettings)
