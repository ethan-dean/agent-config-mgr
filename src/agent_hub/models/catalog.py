"""Canonical catalog models."""

from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field, model_validator

from agent_hub.models.sources import SourceInfo


class McpDefinition(BaseModel):
    """Canonical definition of an MCP server."""

    id: str
    description: str = ""
    transport: Literal["stdio", "http", "sse"] = "stdio"
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    cwd: str | None = None
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    source_info: SourceInfo = Field(default_factory=SourceInfo)

    @model_validator(mode="after")
    def validate_transport_requirements(self) -> "McpDefinition":
        if self.enabled and self.source_info.cached:
            if self.transport == "stdio" and not self.command:
                raise ValueError(f"MCP '{self.id}' with transport 'stdio' requires 'command'")
            if self.transport in ("http", "sse") and not self.url:
                raise ValueError(f"MCP '{self.id}' with transport '{self.transport}' requires 'url'")
        return self


class RuleDefinition(BaseModel):
    """Canonical definition of a rule."""

    id: str
    path: Path
    description: str = ""
    content: str
    source_info: SourceInfo = Field(default_factory=SourceInfo)


class SkillDefinition(BaseModel):
    """Canonical definition of a skill directory."""

    id: str
    path: Path
    skill_file: Path
    description: str = ""
    source_info: SourceInfo = Field(default_factory=SourceInfo)


class PluginDefinition(BaseModel):
    """Canonical definition of a plugin bundle (skills, rules, and MCPs)."""

    id: str
    path: Path
    name: str = ""
    description: str = ""
    version: str = ""
    skills: dict[str, SkillDefinition] = Field(default_factory=dict)
    rules: dict[str, RuleDefinition] = Field(default_factory=dict)
    mcps: dict[str, McpDefinition] = Field(default_factory=dict)
    unsupported_extras: list[str] = Field(default_factory=list)
    source_info: SourceInfo = Field(default_factory=SourceInfo)


class Catalog(BaseModel):
    """Aggregated canonical catalog."""

    skills: dict[str, SkillDefinition] = Field(default_factory=dict)
    rules: dict[str, RuleDefinition] = Field(default_factory=dict)
    mcps: dict[str, McpDefinition] = Field(default_factory=dict)
    plugins: dict[str, PluginDefinition] = Field(default_factory=dict)
