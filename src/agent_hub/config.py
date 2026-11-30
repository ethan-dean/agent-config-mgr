"""Configuration and path discovery for agent-hub."""

import os
from pathlib import Path

DEFAULT_DOTFILES_HUB = Path.home() / ".dotfiles" / "agent-hub"
ENV_HUB_DIR = "AGENT_HUB_DIR"


def find_hub_dir(custom_path: Path | str | None = None) -> Path:
    """Locate the agent-hub directory.
    
    Priority:
    1. custom_path parameter (if provided)
    2. AGENT_HUB_DIR environment variable
    3. Current working directory if it contains catalog/ or profiles/
    4. ~/.dotfiles/agent-hub
    """
    if custom_path:
        p = Path(custom_path).expanduser().resolve()
        return p
    
    if env_dir := os.environ.get(ENV_HUB_DIR):
        p = Path(env_dir).expanduser().resolve()
        return p

    cwd = Path.cwd().resolve()
    if (cwd / "catalog").is_dir() or (cwd / "profiles").is_dir():
        return cwd

    return DEFAULT_DOTFILES_HUB.resolve()


class HubPaths:
    """Paths relative to an agent-hub directory."""

    def __init__(self, root: Path | str):
        self.root = Path(root).expanduser().resolve()

    @property
    def catalog_dir(self) -> Path:
        return self.root / "catalog"

    @property
    def skills_dir(self) -> Path:
        return self.catalog_dir / "skills"

    @property
    def rules_dir(self) -> Path:
        return self.catalog_dir / "rules"

    @property
    def mcps_dir(self) -> Path:
        return self.catalog_dir / "mcps"

    @property
    def profiles_dir(self) -> Path:
        return self.root / "profiles"

    @property
    def base_profile(self) -> Path:
        return self.profiles_dir / "base.toml"

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def lock_file(self) -> Path:
        return self.state_dir / "lock.json"

    @property
    def env_file(self) -> Path:
        return self.root / ".env"
