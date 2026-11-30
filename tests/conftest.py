"""Test fixtures and temporary filesystem setup."""

import pytest
from pathlib import Path

from agent_hub.config import HubPaths


@pytest.fixture
def fake_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    return home


@pytest.fixture
def sample_hub(tmp_path: Path) -> HubPaths:
    root = tmp_path / "hub"
    paths = HubPaths(root)

    # Catalog directories
    paths.skills_dir.mkdir(parents=True, exist_ok=True)
    paths.rules_dir.mkdir(parents=True, exist_ok=True)
    paths.mcps_dir.mkdir(parents=True, exist_ok=True)
    paths.profiles_dir.mkdir(parents=True, exist_ok=True)
    paths.state_dir.mkdir(parents=True, exist_ok=True)

    # 1. Skills
    git_dir = paths.skills_dir / "git-commit"
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "SKILL.md").write_text("# Git Commit Skill\nConventional commit formatting.", encoding="utf-8")

    sql_dir = paths.skills_dir / "sql-optimizer"
    sql_dir.mkdir(parents=True, exist_ok=True)
    (sql_dir / "SKILL.md").write_text("# SQL Optimizer Skill\nQuery planner suggestions.", encoding="utf-8")

    rust_dir = paths.skills_dir / "rust-borrow-checker"
    rust_dir.mkdir(parents=True, exist_ok=True)
    (rust_dir / "SKILL.md").write_text("# Rust Borrow Checker\nLifetime debugging.", encoding="utf-8")

    # 2. Rules
    (paths.rules_dir / "global-style.md").write_text("# Global Style\nUse strict types.", encoding="utf-8")
    (paths.rules_dir / "security-checks.md").write_text("# Security\nNo hardcoded secrets.", encoding="utf-8")
    (paths.rules_dir / "codex-guidelines.md").write_text("# Codex Rules\nSandbox guidelines.", encoding="utf-8")

    # 3. MCPs
    (paths.mcps_dir / "github.toml").write_text(
        """id = "github"
description = "GitHub operations"
transport = "stdio"
command = "npx"
args = ["-y", "@modelcontextprotocol/server-github"]

[env]
GITHUB_PERSONAL_ACCESS_TOKEN = "${GITHUB_TOKEN}"
""",
        encoding="utf-8",
    )

    (paths.mcps_dir / "postgres.toml").write_text(
        """id = "postgres"
description = "Postgres DB"
transport = "stdio"
command = "npx"
args = ["-y", "@modelcontextprotocol/server-postgres"]

[env]
DATABASE_URL = "${DB_URL:-postgres://localhost:5432/dev}"
""",
        encoding="utf-8",
    )

    # 4. Profiles
    (paths.profiles_dir / "base.toml").write_text(
        """[skills]
enable = ["git-commit", "sql-optimizer"]

[rules]
enable = ["global-style", "security-checks"]

[mcps]
enable = ["github", "postgres"]
""",
        encoding="utf-8",
    )

    (paths.profiles_dir / "claude.toml").write_text(
        """[skills]
add = []
remove = []

[rules]
add = []
remove = []

[mcps]
add = []
remove = []
""",
        encoding="utf-8",
    )

    (paths.profiles_dir / "codex.toml").write_text(
        """[skills]
add = ["rust-borrow-checker"]
remove = ["sql-optimizer"]

[rules]
add = ["codex-guidelines"]
remove = []

[mcps]
remove = ["postgres"]

[mcps.override.github]
args = ["-y", "@modelcontextprotocol/server-github", "--read-only"]
""",
        encoding="utf-8",
    )

    (paths.profiles_dir / "antigravity.toml").write_text(
        """[skills]
add = []
remove = []

[rules]
add = []
remove = []

[mcps]
add = []
remove = []
""",
        encoding="utf-8",
    )

    # 5. Env
    (paths.root / ".env").write_text("GITHUB_TOKEN=secret-token-123\n", encoding="utf-8")

    return paths
