"""File loader for canonical catalog, profiles, and state lockfile."""

import json
import tomllib
from pathlib import Path
import tomlkit

from agent_hub.models.catalog import Catalog, McpDefinition, RuleDefinition, SkillDefinition
from agent_hub.models.lock import Lockfile
from agent_hub.models.profile import AgentProfile, BaseProfile


KNOWN_AGENTS = ("claude", "codex", "antigravity")


def load_catalog(catalog_dir: Path) -> Catalog:
    """Load canonical skills, rules, and MCP definitions from disk."""
    catalog = Catalog()

    # Skills: subdirectories inside catalog/skills/
    skills_dir = catalog_dir / "skills"
    if skills_dir.is_dir():
        for item in sorted(skills_dir.iterdir()):
            if item.is_dir() and not item.name.startswith("."):
                skill_file = item / "SKILL.md"
                desc = ""
                if skill_file.is_file():
                    content = skill_file.read_text(encoding="utf-8")
                    # Grab first line or heading for description
                    for line in content.splitlines():
                        line = line.strip()
                        if line.startswith("# "):
                            desc = line[2:].strip()
                            break
                        elif line and not line.startswith("---"):
                            desc = line
                            break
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
            desc = ""
            for line in content.splitlines():
                line = line.strip()
                if line.startswith("# "):
                    desc = line[2:].strip()
                    break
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
