"""Canonical catalog models."""

from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field, model_validator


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

    @model_validator(mode="after")
    def validate_transport_requirements(self) -> "McpDefinition":
        if self.enabled:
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


class SkillDefinition(BaseModel):
    """Canonical definition of a skill directory."""

    id: str
    path: Path
    skill_file: Path
    description: str = ""


class Catalog(BaseModel):
    """Aggregated canonical catalog."""

    skills: dict[str, SkillDefinition] = Field(default_factory=dict)
    rules: dict[str, RuleDefinition] = Field(default_factory=dict)
    mcps: dict[str, McpDefinition] = Field(default_factory=dict)
