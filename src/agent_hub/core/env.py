"""Environment variable loading, inspection, and substitution."""

import os
import re
from pathlib import Path
from typing import Any

ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def parse_dotenv(dotenv_path: Path) -> dict[str, str]:
    """Parse a simple .env file without external dependencies."""
    if not dotenv_path.is_file():
        return {}

    env_map: dict[str, str] = {}
    content = dotenv_path.read_text(encoding="utf-8")
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            # Strip quotes if present
            if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
                val = val[1:-1]
            env_map[key] = val
    return env_map


def get_combined_env(hub_env_path: Path | None = None) -> dict[str, str]:
    """Return OS environment updated with definitions from hub root .env."""
    env = dict(os.environ)
    if hub_env_path and hub_env_path.is_file():
        file_env = parse_dotenv(hub_env_path)
        # file env provides defaults; os.environ takes precedence
        file_env.update(env)
        return file_env
    return env


def extract_env_vars(val: Any) -> set[str]:
    """Recursively extract all variable names from ${VAR} or ${VAR:-default} patterns."""
    found: set[str] = set()
    if isinstance(val, str):
        for match in ENV_PATTERN.finditer(val):
            found.add(match.group(1))
    elif isinstance(val, list):
        for item in val:
            found.update(extract_env_vars(item))
    elif isinstance(val, dict):
        for k, v in val.items():
            found.update(extract_env_vars(k))
            found.update(extract_env_vars(v))
    return found


def substitute_env(val: Any, env_map: dict[str, str], fail_on_missing: bool = False) -> Any:
    """Recursively resolve ${VAR} and ${VAR:-default} placeholders."""
    if isinstance(val, str):
        def repl(match: re.Match[str]) -> str:
            var_name = match.group(1)
            default_val = match.group(2)
            if var_name in env_map:
                return env_map[var_name]
            if default_val is not None:
                return default_val
            if fail_on_missing:
                raise KeyError(f"Required environment variable '{var_name}' is not set")
            # Preserve original if missing and not failing
            return match.group(0)

        return ENV_PATTERN.sub(repl, val)
    elif isinstance(val, list):
        return [substitute_env(item, env_map, fail_on_missing) for item in val]
    elif isinstance(val, dict):
        return {k: substitute_env(v, env_map, fail_on_missing) for k, v in val.items()}
    return val
