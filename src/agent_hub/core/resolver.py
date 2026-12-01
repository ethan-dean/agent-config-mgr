"""Deterministic inheritance resolver and deep-merge engine."""

import copy
from typing import Any

from agent_hub.core.env import substitute_env
from agent_hub.models.catalog import Catalog, McpDefinition
from agent_hub.models.profile import AgentProfile, BaseProfile
from agent_hub.models.resolved import (
    CellState,
    CellStatus,
    ResolvedAgentConfig,
    ResolvedHubState,
)


def deep_merge_mcp(base_mcp: McpDefinition, override_dict: dict[str, Any]) -> McpDefinition:
    """Deep-merge an MCP override dictionary on top of a canonical MCP definition."""
    data = base_mcp.model_dump()
    for key, value in override_dict.items():
        if key in ("env", "headers") and isinstance(value, dict):
            # Dict merge
            data[key] = {**data.get(key, {}), **value}
        else:
            # Replace lists and scalar values
            data[key] = value
    return McpDefinition(**data)


def resolve_category(
    base_enabled: list[str],
    add_list: list[str],
    remove_list: list[str],
    all_known_ids: set[str],
    override_keys: set[str] | None = None,
) -> tuple[list[str], dict[str, CellState]]:
    """Resolve active IDs and cell provenance for a single category."""
    override_keys = override_keys or set()
    base_set = set(base_enabled)
    remove_set = set(remove_list)
    add_set = set(add_list)

    # 1. Deterministic list: (base - remove) + (add - remove)
    active_ids: list[str] = []
    seen = set()

    for item in base_enabled:
        if item not in remove_set and item not in seen:
            active_ids.append(item)
            seen.add(item)

    for item in add_list:
        if item not in remove_set and item not in seen:
            active_ids.append(item)
            seen.add(item)

    # 2. Provenance map for all known items
    provenance: dict[str, CellState] = {}
    combined_ids = sorted(all_known_ids | base_set | add_set | remove_set)

    for item_id in combined_ids:
        in_base = item_id in base_set
        in_remove = item_id in remove_set
        in_add = item_id in add_set

        if in_base:
            if in_remove:
                status = CellStatus.REMOVED
            else:
                status = CellStatus.INHERITED
        else:
            if in_add and not in_remove:
                status = CellStatus.ADDED
            else:
                status = CellStatus.DISABLED

        provenance[item_id] = CellState(
            status=status,
            has_override=(item_id in override_keys),
            in_base=in_base,
        )

    return active_ids, provenance


def resolve_agent(
    agent_name: str,
    base: BaseProfile,
    profile: AgentProfile,
    catalog: Catalog,
    env_map: dict[str, str] | None = None,
    default_env_mode: str = "preserve",
) -> ResolvedAgentConfig:
    """Resolve full configuration for a single agent."""
    env_map = env_map or {}
    env_mode = profile.settings.env_mode or default_env_mode

    # 1. Skills
    all_skill_ids = set(catalog.skills.keys())
    resolved_skills, skill_prov = resolve_category(
        base_enabled=base.skills.enable,
        add_list=profile.skills.add,
        remove_list=profile.skills.remove,
        all_known_ids=all_skill_ids,
    )

    # 2. Rules
    all_rule_ids = set(catalog.rules.keys())
    resolved_rules, rule_prov = resolve_category(
        base_enabled=base.rules.enable,
        add_list=profile.rules.add,
        remove_list=profile.rules.remove,
        all_known_ids=all_rule_ids,
    )

    # 3. MCPs
    all_mcp_ids = set(catalog.mcps.keys())
    override_mcp_ids = set(profile.mcps.override.keys())
    resolved_mcp_ids, mcp_prov = resolve_category(
        base_enabled=base.mcps.enable,
        add_list=profile.mcps.add,
        remove_list=profile.mcps.remove,
        all_known_ids=all_mcp_ids,
        override_keys=override_mcp_ids,
    )

    # 4. Plugins
    all_plugin_ids = set(catalog.plugins.keys())
    resolved_plugins, plugin_prov = resolve_category(
        base_enabled=base.plugins.enable,
        add_list=profile.plugins.add,
        remove_list=profile.plugins.remove,
        all_known_ids=all_plugin_ids,
    )

    # Unpack active plugins into skills, rules, and MCPs
    plugin_mcps: dict[str, McpDefinition] = {}
    for plugin_id in resolved_plugins:
        plugin = catalog.plugins.get(plugin_id)
        if not plugin or not plugin.source_info.cached:
            continue
        for sid in plugin.skills:
            if sid not in resolved_skills:
                resolved_skills.append(sid)
        for rid in plugin.rules:
            if rid not in resolved_rules:
                resolved_rules.append(rid)
        for mid, mdef in plugin.mcps.items():
            if mid not in plugin_mcps:
                plugin_mcps[mid] = mdef

    # Compile resolved MCP dictionary with overrides and env substitution
    resolved_mcps: dict[str, McpDefinition] = {}
    all_active_mcp_ids = list(resolved_mcp_ids)
    for mid in plugin_mcps:
        if mid not in resolved_mcps and mid not in all_active_mcp_ids:
            all_active_mcp_ids.append(mid)

    for mcp_id in all_active_mcp_ids:
        base_mcp = catalog.mcps.get(mcp_id) or plugin_mcps.get(mcp_id)
        if not base_mcp:
            # If not in catalog, create a basic placeholder
            base_mcp = McpDefinition(id=mcp_id)

        # Apply overrides
        if mcp_id in profile.mcps.override:
            mcp = deep_merge_mcp(base_mcp, profile.mcps.override[mcp_id])
        else:
            mcp = copy.deepcopy(base_mcp)

        # Apply env mode
        if env_mode == "resolve":
            mcp.env = substitute_env(mcp.env, env_map)
            mcp.args = substitute_env(mcp.args, env_map)
            if mcp.url:
                mcp.url = substitute_env(mcp.url, env_map)
            if mcp.headers:
                mcp.headers = substitute_env(mcp.headers, env_map)

        resolved_mcps[mcp_id] = mcp

    return ResolvedAgentConfig(
        agent_name=agent_name,
        skills=resolved_skills,
        rules=resolved_rules,
        mcps=resolved_mcps,
        plugins=resolved_plugins,
        provenance={
            "skills": skill_prov,
            "rules": rule_prov,
            "mcps": mcp_prov,
            "plugins": plugin_prov,
        },
        settings=profile.settings,
    )


def effective_catalog_for_agent(catalog: Catalog, resolved: ResolvedAgentConfig) -> Catalog:
    """Return a Catalog view augmented with skills and rules from active plugins."""
    if not resolved.plugins:
        return catalog

    skills = dict(catalog.skills)
    rules = dict(catalog.rules)
    for plugin_id in resolved.plugins:
        plugin = catalog.plugins.get(plugin_id)
        if not plugin or not plugin.source_info.cached:
            continue
        for sid, sdef in plugin.skills.items():
            skills.setdefault(sid, sdef)
        for rid, rdef in plugin.rules.items():
            rules.setdefault(rid, rdef)

    return Catalog(
        skills=skills,
        rules=rules,
        mcps=catalog.mcps,
        plugins=catalog.plugins,
    )


def resolve_hub(
    catalog: Catalog,
    base: BaseProfile,
    profiles: dict[str, AgentProfile],
    env_map: dict[str, str] | None = None,
    agent_defaults: dict[str, str] | None = None,
) -> ResolvedHubState:
    """Resolve full hub state for all known agents."""
    env_map = env_map or {}
    agent_defaults = agent_defaults or {}

    resolved_agents: dict[str, ResolvedAgentConfig] = {}
    for name, profile in profiles.items():
        default_env = agent_defaults.get(name, "preserve")
        resolved_agents[name] = resolve_agent(
            agent_name=name,
            base=base,
            profile=profile,
            catalog=catalog,
            env_map=env_map,
            default_env_mode=default_env,
        )

    return ResolvedHubState(
        catalog=catalog,
        base=base,
        agents=resolved_agents,
    )
