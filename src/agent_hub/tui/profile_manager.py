"""In-memory profile manager using tomlkit for non-destructive edits."""

from pathlib import Path
from typing import Any
import tomlkit
from tomlkit.items import Array

from agent_hub.adapters import DEFAULT_ENV_MODES
from agent_hub.config import HubPaths
from agent_hub.core.compiler import check_fenced_rules_status, compile_hub_sync_plans
from agent_hub.core.env import get_combined_env
from agent_hub.core.loader import load_catalog, load_lockfile, save_lockfile
from agent_hub.core.resolver import resolve_hub
from agent_hub.models.catalog import Catalog
from agent_hub.models.lock import Lockfile
from agent_hub.models.profile import AgentProfile, BaseProfile
from agent_hub.models.resolved import ResolvedHubState


class ProfileManager:
    """Manages base and agent profiles with tomlkit to preserve comments and layout."""

    def __init__(self, hub_paths: HubPaths, home: Path | None = None):
        self.paths = hub_paths
        self.home = home or Path.home()
        self.catalog = Catalog()
        self.base_profile = BaseProfile()
        self.agent_profiles: dict[str, AgentProfile] = {}
        self.lock = Lockfile()
        self.combined_env: dict[str, str] = {}
        self.resolved_hub: ResolvedHubState | None = None

        # tomlkit documents for preserving edits
        self.base_doc: tomlkit.TOMLDocument = tomlkit.document()
        self.agent_docs: dict[str, tomlkit.TOMLDocument] = {}
        self.dirty = False

        self.reload()

    def reload(self) -> None:
        """Reload all files from disk."""
        self.catalog = load_catalog(self.paths.catalog_dir)
        self.lock = load_lockfile(self.paths.lock_file)
        self.combined_env = get_combined_env(self.paths.env_file)

        # Base TOML
        if self.paths.base_profile.is_file():
            self.base_doc = tomlkit.parse(self.paths.base_profile.read_text(encoding="utf-8"))
        else:
            self.base_doc = tomlkit.document()
            self.base_doc["skills"] = {"enable": []}
            self.base_doc["rules"] = {"enable": []}
            self.base_doc["mcps"] = {"enable": []}
            self.base_doc["plugins"] = {"enable": []}

        # Agent TOMLs
        self.agent_docs = {}
        for agent_name in ("claude", "codex", "antigravity"):
            p_file = self.paths.profiles_dir / f"{agent_name}.toml"
            if p_file.is_file():
                self.agent_docs[agent_name] = tomlkit.parse(p_file.read_text(encoding="utf-8"))
            else:
                doc = tomlkit.document()
                doc["skills"] = {"add": [], "remove": []}
                doc["rules"] = {"add": [], "remove": []}
                doc["mcps"] = {"add": [], "remove": []}
                doc["plugins"] = {"add": [], "remove": []}
                self.agent_docs[agent_name] = doc

        self.recompute_resolved()
        self.dirty = False

    def recompute_resolved(self) -> None:
        """Reconstruct Pydantic profiles and recompute ResolvedHubState."""
        # Base
        base_data = self.base_doc.unwrap()
        self.base_profile = BaseProfile(**base_data)

        # Agents
        self.agent_profiles = {}
        for name, doc in self.agent_docs.items():
            self.agent_profiles[name] = AgentProfile(**doc.unwrap())

        self.resolved_hub = resolve_hub(
            catalog=self.catalog,
            base=self.base_profile,
            profiles=self.agent_profiles,
            env_map=self.combined_env,
            agent_defaults=DEFAULT_ENV_MODES,
        )

    def _ensure_array(self, table: Any, key: str) -> Array:
        if key not in table:
            table[key] = tomlkit.array()
        val = table[key]
        if not isinstance(val, Array):
            arr = tomlkit.array()
            for x in val:
                arr.append(x)
            table[key] = arr
            val = arr
        return val

    def toggle_cell(self, category: str, item_id: str, col_name: str) -> None:
        """Cycle the state of a cell."""
        cat_key = category.lower()  # "skills", "rules", "mcps"

        if col_name == "Base":
            if cat_key not in self.base_doc:
                self.base_doc[cat_key] = tomlkit.table()
            enable_arr = self._ensure_array(self.base_doc[cat_key], "enable")
            if item_id in enable_arr:
                enable_arr.remove(item_id)
            else:
                enable_arr.append(item_id)
            self.dirty = True
        else:
            agent_name = col_name.lower()
            if agent_name not in self.agent_docs:
                return

            agent_doc = self.agent_docs[agent_name]
            if cat_key not in agent_doc:
                agent_doc[cat_key] = tomlkit.table()

            add_arr = self._ensure_array(agent_doc[cat_key], "add")
            remove_arr = self._ensure_array(agent_doc[cat_key], "remove")

            # Check if item is enabled in Base
            base_section = getattr(self.base_profile, cat_key, None)
            base_enable = base_section.enable if base_section else []
            in_base = item_id in base_enable

            if in_base:
                # Cycle: Inherited -> Removed -> Inherited
                if item_id in remove_arr:
                    remove_arr.remove(item_id)
                else:
                    remove_arr.append(item_id)
            else:
                # Cycle: Disabled -> Added -> Disabled
                if item_id in add_arr:
                    add_arr.remove(item_id)
                else:
                    add_arr.append(item_id)

            self.dirty = True

        self.recompute_resolved()

    def save_profiles(self) -> None:
        """Write dirty profile TOMLs to disk."""
        self.paths.profiles_dir.mkdir(parents=True, exist_ok=True)
        self.paths.base_profile.write_text(tomlkit.dumps(self.base_doc), encoding="utf-8")

        for name, doc in self.agent_docs.items():
            p_file = self.paths.profiles_dir / f"{name}.toml"
            p_file.write_text(tomlkit.dumps(doc), encoding="utf-8")

        self.dirty = False

    def get_fenced_status(self, agent_name: str) -> dict[str, Any]:
        """Check status of fenced rules for a specific agent."""
        if not self.resolved_hub:
            return {"status": "unknown", "in_sync": False}
        resolved_agent = self.resolved_hub.agents.get(agent_name)
        if not resolved_agent:
            return {"status": "unknown", "in_sync": False}
        return check_fenced_rules_status(
            agent_name=agent_name,
            resolved=resolved_agent,
            catalog=self.catalog,
            home=self.home,
        )
