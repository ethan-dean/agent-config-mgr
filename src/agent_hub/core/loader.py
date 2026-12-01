"""File loader for canonical catalog, external sources, profiles, and state lockfile."""

import json
import tomllib
from pathlib import Path
from typing import Any

from agent_hub.core.fetcher import get_cached_commit, load_sources_manifest
from agent_hub.models.catalog import Catalog, McpDefinition, RuleDefinition, SkillDefinition
from agent_hub.models.lock import Lockfile
from agent_hub.models.profile import AgentProfile, BaseProfile
from agent_hub.models.sources import SourceEntry, SourceInfo, is_git_url, parse_git_source, repo_cache_key


KNOWN_AGENTS = ("claude", "codex", "antigravity")


def _extract_md_description(content: str) -> str:
    for line in content.splitlines():
        line = line.strip()
        if line.startswith("# "):
            return line[2:].strip()
        elif line and not line.startswith("---"):
            return line
    return ""


def _parse_json_mcp_entry(mcp_id: str, raw: dict[str, Any], source_info: SourceInfo) -> McpDefinition:
    """Normalize a standard .mcp.json / mcp_config.json server dict into McpDefinition."""
    if "mcpServers" in raw and isinstance(raw["mcpServers"], dict):
        servers = raw["mcpServers"]
        if mcp_id in servers:
            server_data = dict(servers[mcp_id])
        elif len(servers) == 1:
            server_data = dict(next(iter(servers.values())))
        else:
            raise ValueError(
                f"JSON MCP file contains multiple servers ({', '.join(servers.keys())}) "
                f"and none matches id '{mcp_id}'"
            )
    else:
        server_data = dict(raw)

    transport = server_data.get("transport")
    if not transport:
        transport = "http" if "url" in server_data else "stdio"

    return McpDefinition(
        id=mcp_id,
        description=server_data.get("description", ""),
        transport=transport,
        command=server_data.get("command"),
        args=server_data.get("args", []),
        cwd=server_data.get("cwd"),
        url=server_data.get("url"),
        headers=server_data.get("headers", {}),
        env=server_data.get("env", {}),
        enabled=server_data.get("enabled", True),
        source_info=source_info,
    )


def _resolve_entry_location(
    entry: SourceEntry,
    hub_root: Path,
    cache_dir: Path,
) -> tuple[Path, SourceInfo]:
    """Resolve a SourceEntry to its filesystem path and SourceInfo."""
    if is_git_url(entry.source):
        repo_url, ref, subpath = parse_git_source(entry.source, entry.ref, entry.path)
        repo_dir = cache_dir / repo_cache_key(repo_url, ref)
        is_repo_cached = (repo_dir / ".git").exists()
        commit = get_cached_commit(repo_dir) if is_repo_cached else None
        target_path = (repo_dir / subpath) if subpath else repo_dir
        is_cached = is_repo_cached and target_path.exists()
        info = SourceInfo(
            kind="git",
            source=repo_url,
            ref=ref,
            subpath=subpath,
            cached=is_cached,
            commit=commit[:8] if commit else None,
        )
        return target_path, info

    raw_path = Path(entry.source).expanduser()
    if not raw_path.is_absolute():
        raw_path = (hub_root / raw_path).resolve()
    target_path = (raw_path / entry.path) if entry.path else raw_path
    info = SourceInfo(
        kind="local",
        source=str(raw_path),
        subpath=entry.path,
        cached=target_path.exists(),
    )
    return target_path, info


def _load_external_sources(catalog: Catalog, catalog_dir: Path, cache_dir: Path) -> None:
    """Load items declared in catalog/sources.toml into the Catalog."""
    sources_file = catalog_dir / "sources.toml"
    if not sources_file.is_file():
        return

    manifest = load_sources_manifest(sources_file)
    hub_root = catalog_dir.parent

    # 1. External Skills
    for entry in manifest.skills:
        target_path, info = _resolve_entry_location(entry, hub_root, cache_dir)
        if info.cached and target_path.is_dir():
            skill_file = target_path / "SKILL.md"
            desc = entry.description
            if not desc and skill_file.is_file():
                desc = _extract_md_description(skill_file.read_text(encoding="utf-8"))
            catalog.skills[entry.id] = SkillDefinition(
                id=entry.id,
                path=target_path,
                skill_file=skill_file if skill_file.is_file() else target_path,
                description=desc,
                source_info=info,
            )
        else:
            catalog.skills[entry.id] = SkillDefinition(
                id=entry.id,
                path=target_path,
                skill_file=target_path / "SKILL.md",
                description=entry.description,
                source_info=info.model_copy(update={"cached": False}),
            )

    # 2. External Rules
    for entry in manifest.rules:
        target_path, info = _resolve_entry_location(entry, hub_root, cache_dir)
        content = ""
        desc = entry.description
        if info.cached and target_path.is_file():
            content = target_path.read_text(encoding="utf-8")
            if not desc:
                desc = _extract_md_description(content)
        elif info.cached and target_path.is_dir():
            md_files = sorted(target_path.glob("*.md"))
            if md_files:
                content = "\n\n".join(f.read_text(encoding="utf-8").rstrip() for f in md_files)
                if not desc:
                    desc = _extract_md_description(content)
            else:
                info = info.model_copy(update={"cached": False})

        catalog.rules[entry.id] = RuleDefinition(
            id=entry.id,
            path=target_path,
            description=desc,
            content=content,
            source_info=info,
        )

    # 3. External MCPs
    for entry in manifest.mcps:
        target_path, info = _resolve_entry_location(entry, hub_root, cache_dir)
        mcp_file: Path | None = None
        if info.cached:
            if target_path.is_file():
                mcp_file = target_path
            elif target_path.is_dir():
                for candidate in (
                    target_path / f"{entry.id}.toml",
                    target_path / ".mcp.json",
                    target_path / "mcp_config.json",
                ):
                    if candidate.is_file():
                        mcp_file = candidate
                        break

        if mcp_file is not None:
            if mcp_file.suffix == ".toml":
                data = tomllib.loads(mcp_file.read_text(encoding="utf-8"))
                data["id"] = entry.id
                data["source_info"] = info
                catalog.mcps[entry.id] = McpDefinition(**data)
            else:
                raw_json = json.loads(mcp_file.read_text(encoding="utf-8"))
                catalog.mcps[entry.id] = _parse_json_mcp_entry(entry.id, raw_json, info)
        else:
            catalog.mcps[entry.id] = McpDefinition(
                id=entry.id,
                description=entry.description,
                source_info=info.model_copy(update={"cached": False}),
            )


def load_catalog(catalog_dir: Path, cache_dir: Path | None = None) -> Catalog:
    """Load canonical skills, rules, MCP definitions, and external sources from disk."""
    catalog = Catalog()
    resolved_cache = cache_dir or (catalog_dir.parent / "state" / "cache")

    # Skills: subdirectories inside catalog/skills/
    skills_dir = catalog_dir / "skills"
    if skills_dir.is_dir():
        for item in sorted(skills_dir.iterdir()):
            if item.is_dir() and not item.name.startswith("."):
                skill_file = item / "SKILL.md"
                desc = ""
                if skill_file.is_file():
                    desc = _extract_md_description(skill_file.read_text(encoding="utf-8"))
                catalog.skills[item.name] = SkillDefinition(
                    id=item.name,
                    path=item,
                    skill_file=skill_file if skill_file.is_file() else item,
                    description=desc,
                )

    # Rules: markdown files inside catalog/rules/
    rules_dir = catalog_dir / "rules"
    if rules_dir.is_dir():
        for file_path in sorted(rules_dir.glob("*.md")):
            content = file_path.read_text(encoding="utf-8")
            rule_id = file_path.stem
            desc = _extract_md_description(content)
            catalog.rules[rule_id] = RuleDefinition(
                id=rule_id,
                path=file_path,
                description=desc,
                content=content,
            )

    # MCPs: toml files inside catalog/mcps/
    mcps_dir = catalog_dir / "mcps"
    if mcps_dir.is_dir():
        for file_path in sorted(mcps_dir.glob("*.toml")):
            data = tomllib.loads(file_path.read_text(encoding="utf-8"))
            if "id" not in data:
                data["id"] = file_path.stem
            catalog.mcps[data["id"]] = McpDefinition(**data)

    # External sources (catalog/sources.toml)
    _load_external_sources(catalog, catalog_dir, resolved_cache)

    return catalog


def load_base_profile(path: Path) -> BaseProfile:
    """Load profiles/base.toml if present."""
    if not path.is_file():
        return BaseProfile()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return BaseProfile(**data)


def load_agent_profile(path: Path) -> AgentProfile:
    """Load profiles/<agent>.toml if present."""
    if not path.is_file():
        return AgentProfile()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return AgentProfile(**data)


def load_all_agent_profiles(profiles_dir: Path) -> dict[str, AgentProfile]:
    """Load all agent profiles, ensuring known agents exist."""
    profiles: dict[str, AgentProfile] = {}
    for agent in KNOWN_AGENTS:
        profile_path = profiles_dir / f"{agent}.toml"
        profiles[agent] = load_agent_profile(profile_path)

    if profiles_dir.is_dir():
        for path in sorted(profiles_dir.glob("*.toml")):
            agent_name = path.stem
            if agent_name != "base" and agent_name not in profiles:
                profiles[agent_name] = load_agent_profile(path)

    return profiles


def load_lockfile(path: Path) -> Lockfile:
    """Load state/lock.json if present."""
    if not path.is_file():
        return Lockfile()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Lockfile(**data)
    except Exception:
        return Lockfile()


def save_lockfile(path: Path, lock: Lockfile) -> None:
    """Atomically write lockfile."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(lock.model_dump(), indent=2) + "\n", encoding="utf-8")
    temp_path.replace(path)
