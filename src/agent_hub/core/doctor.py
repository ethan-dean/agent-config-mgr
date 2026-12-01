"""Diagnostic checks for catalog, profiles, executables, and environment variables."""

from dataclasses import dataclass, field
import shutil
from pathlib import Path
from typing import Literal

from agent_hub.config import HubPaths
from agent_hub.core.env import extract_env_vars, get_combined_env
from agent_hub.core.loader import (
    load_all_agent_profiles,
    load_base_profile,
    load_catalog,
    load_lockfile,
)
from agent_hub.core.resolver import resolve_hub
from agent_hub.adapters import DEFAULT_ENV_MODES


@dataclass
class DiagnosticIssue:
    level: Literal["ERROR", "WARNING", "INFO"]
    category: str
    message: str


@dataclass
class DoctorReport:
    issues: list[DiagnosticIssue] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(i.level == "ERROR" for i in self.issues)

    @property
    def has_warnings(self) -> bool:
        return any(i.level == "WARNING" for i in self.issues)


def run_diagnostics(hub_paths: HubPaths, home: Path | None = None) -> DoctorReport:
    """Run comprehensive health checks on the agent-hub."""
    report = DoctorReport()
    home_dir = home or Path.home()

    # 1. Directory presence
    if not hub_paths.catalog_dir.is_dir():
        report.issues.append(
            DiagnosticIssue("ERROR", "Hub", f"Missing catalog directory at {hub_paths.catalog_dir}")
        )
        return report

    # 2. Load catalog
    try:
        catalog = load_catalog(hub_paths.catalog_dir)
        report.issues.append(
            DiagnosticIssue(
                "INFO",
                "Catalog",
                f"Loaded {len(catalog.skills)} skills, {len(catalog.rules)} rules, {len(catalog.mcps)} MCPs, {len(catalog.plugins)} plugins",
            )
        )
    except Exception as e:
        report.issues.append(
            DiagnosticIssue("ERROR", "Catalog", f"Failed to load catalog: {e}")
        )
        return report

    # Check skills for SKILL.md and external source cache status
    for skill_id, skill in catalog.skills.items():
        if not skill.source_info.cached:
            level = "WARNING" if skill.source_info.kind == "git" else "ERROR"
            hint = f"Run 'agent-hub fetch {skill_id}'" if skill.source_info.kind == "git" else f"Missing local path: {skill.path}"
            report.issues.append(
                DiagnosticIssue(level, "Sources", f"Skill '{skill_id}' is not available ({hint})")
            )
        elif not (skill.path / "SKILL.md").is_file():
            report.issues.append(
                DiagnosticIssue(
                    "WARNING",
                    "Skills",
                    f"Skill '{skill_id}' is missing SKILL.md at {skill.path}",
                )
            )

    for rule_id, rule in catalog.rules.items():
        if not rule.source_info.cached:
            level = "WARNING" if rule.source_info.kind == "git" else "ERROR"
            hint = f"Run 'agent-hub fetch {rule_id}'" if rule.source_info.kind == "git" else f"Missing local path: {rule.path}"
            report.issues.append(
                DiagnosticIssue(level, "Sources", f"Rule '{rule_id}' is not available ({hint})")
            )

    for mcp_id, mcp in catalog.mcps.items():
        if not mcp.source_info.cached:
            level = "WARNING" if mcp.source_info.kind == "git" else "ERROR"
            hint = f"Run 'agent-hub fetch {mcp_id}'" if mcp.source_info.kind == "git" else "Missing local MCP file"
            report.issues.append(
                DiagnosticIssue(level, "Sources", f"MCP '{mcp_id}' is not available ({hint})")
            )

    for plugin_id, plugin in catalog.plugins.items():
        if not plugin.source_info.cached:
            level = "WARNING" if plugin.source_info.kind == "git" else "ERROR"
            hint = f"Run 'agent-hub fetch {plugin_id}'" if plugin.source_info.kind == "git" else f"Missing local path: {plugin.path}"
            report.issues.append(
                DiagnosticIssue(level, "Sources", f"Plugin '{plugin_id}' is not available ({hint})")
            )
        elif plugin.unsupported_extras:
            extras_str = ", ".join(plugin.unsupported_extras)
            report.issues.append(
                DiagnosticIssue(
                    "INFO",
                    "Plugins",
                    f"Plugin '{plugin_id}' contains agent-specific extras ({extras_str}) that are not compiled cross-agent",
                )
            )

    # 3. Base profile checks
    base = load_base_profile(hub_paths.base_profile)
    for s in base.skills.enable:
        if s not in catalog.skills:
            report.issues.append(
                DiagnosticIssue("ERROR", "Profiles", f"base.toml references missing skill '{s}'")
            )
    for r in base.rules.enable:
        if r not in catalog.rules:
            report.issues.append(
                DiagnosticIssue("ERROR", "Profiles", f"base.toml references missing rule '{r}'")
            )
    for m in base.mcps.enable:
        if m not in catalog.mcps:
            report.issues.append(
                DiagnosticIssue("ERROR", "Profiles", f"base.toml references missing MCP '{m}'")
            )
    for p in base.plugins.enable:
        if p not in catalog.plugins:
            report.issues.append(
                DiagnosticIssue("ERROR", "Profiles", f"base.toml references missing plugin '{p}'")
            )

    # 4. Agent profiles and resolution
    profiles = load_all_agent_profiles(hub_paths.profiles_dir)
    combined_env = get_combined_env(hub_paths.env_file)
    resolved_hub = resolve_hub(
        catalog=catalog,
        base=base,
        profiles=profiles,
        env_map=combined_env,
        agent_defaults=DEFAULT_ENV_MODES,
    )

    # 5. Check executables and required env vars for active MCPs
    for agent_name, agent_cfg in resolved_hub.agents.items():
        for mcp_id, mcp in agent_cfg.mcps.items():
            # Check executable in PATH
            if mcp.transport == "stdio" and mcp.command:
                if not shutil.which(mcp.command):
                    report.issues.append(
                        DiagnosticIssue(
                            "WARNING",
                            "Executables",
                            f"[{agent_name}] MCP '{mcp_id}' command '{mcp.command}' not found in PATH",
                        )
                    )

            # Check required env vars
            needed_vars = extract_env_vars(mcp.env)
            needed_vars.update(extract_env_vars(mcp.args))
            if mcp.url:
                needed_vars.update(extract_env_vars(mcp.url))
            if mcp.headers:
                needed_vars.update(extract_env_vars(mcp.headers))

            for var in needed_vars:
                if var not in combined_env:
                    report.issues.append(
                        DiagnosticIssue(
                            "WARNING",
                            "Environment",
                            f"[{agent_name}] MCP '{mcp_id}' requires env var '${{{var}}}' which is unset",
                        )
                    )

    # 6. Check lockfile and broken symlinks
    lock = load_lockfile(hub_paths.lock_file)
    for agent_name, lock_state in lock.agents.items():
        for symlink_str in lock_state.skill_symlinks + lock_state.rule_symlinks:
            p = Path(symlink_str)
            if p.is_symlink() and not p.exists():
                report.issues.append(
                    DiagnosticIssue(
                        "WARNING",
                        "Filesystem",
                        f"[{agent_name}] Broken symlink detected: {p} -> {p.readlink()}",
                    )
                )

    return report
