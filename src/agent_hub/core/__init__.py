"""Core logic modules for agent-hub."""

from agent_hub.core.compiler import (
    check_fenced_rules_status,
    compile_hub_sync_plans,
    generate_plan_diffs,
)
from agent_hub.core.doctor import DoctorReport, run_diagnostics
from agent_hub.core.env import extract_env_vars, get_combined_env, substitute_env
from agent_hub.core.executor import ExecutionError, execute_plan
from agent_hub.core.fetcher import (
    FetchError,
    FetchResult,
    fetch_all_sources,
    fetch_source,
    load_sources_manifest,
)
from agent_hub.core.loader import (
    load_agent_profile,
    load_all_agent_profiles,
    load_base_profile,
    load_catalog,
    load_lockfile,
    save_lockfile,
)
from agent_hub.core.resolver import deep_merge_mcp, resolve_agent, resolve_hub

__all__ = [
    "DoctorReport",
    "ExecutionError",
    "FetchError",
    "FetchResult",
    "check_fenced_rules_status",
    "compile_hub_sync_plans",
    "deep_merge_mcp",
    "execute_plan",
    "extract_env_vars",
    "fetch_all_sources",
    "fetch_source",
    "generate_plan_diffs",
    "get_combined_env",
    "load_agent_profile",
    "load_all_agent_profiles",
    "load_base_profile",
    "load_catalog",
    "load_lockfile",
    "load_sources_manifest",
    "resolve_agent",
    "resolve_hub",
    "run_diagnostics",
    "save_lockfile",
    "substitute_env",
]
