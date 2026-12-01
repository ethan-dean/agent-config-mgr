"""Tests for external local and Git sources (catalog/sources.toml, fetch, cache, TUI)."""

from pathlib import Path
import subprocess
import pytest
from typer.testing import CliRunner

from agent_hub.cli import app
from agent_hub.config import HubPaths
from agent_hub.core.fetcher import fetch_all_sources, fetch_source
from agent_hub.core.loader import load_catalog
from agent_hub.models.sources import parse_git_source
from agent_hub.tui.app import AgentHubApp
from agent_hub.tui.widgets.matrix import MatrixTable


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _create_temp_git_repo(repo_dir: Path) -> str:
    """Create a local git repo with a rule, skill, and .mcp.json, returning file:// URL."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(["init", "-b", "main"], cwd=repo_dir)
    _git(["config", "user.email", "test@example.com"], cwd=repo_dir)
    _git(["config", "user.name", "Test User"], cwd=repo_dir)

    (repo_dir / "rules").mkdir()
    (repo_dir / "rules" / "remote-rule.md").write_text("# Remote Rule\nVersion 1 rule.\n", encoding="utf-8")

    (repo_dir / "skills" / "remote-skill").mkdir(parents=True)
    (repo_dir / "skills" / "remote-skill" / "SKILL.md").write_text("# Remote Skill\nSkill v1.\n", encoding="utf-8")

    (repo_dir / ".mcp.json").write_text(
        '{"mcpServers": {"remote-mcp": {"command": "npx", "args": ["-y", "remote-pkg"]}}}\n',
        encoding="utf-8",
    )

    _git(["add", "."], cwd=repo_dir)
    _git(["commit", "-m", "initial commit"], cwd=repo_dir)
    return f"file://{repo_dir.resolve()}"


def test_parse_github_tree_and_blob_urls():
    repo, ref, subpath = parse_git_source("https://github.com/org/repo/tree/main/skills/my-skill")
    assert repo == "https://github.com/org/repo.git"
    assert ref == "main"
    assert subpath == "skills/my-skill"

    repo2, ref2, subpath2 = parse_git_source("https://github.com/org/repo/blob/v1.2/rules/style.md")
    assert repo2 == "https://github.com/org/repo.git"
    assert ref2 == "v1.2"
    assert subpath2 == "rules/style.md"


def test_local_source_loading(sample_hub: HubPaths, tmp_path: Path):
    local_rule = tmp_path / "external-local-rule.md"
    local_rule.write_text("# Local External Rule\nLoaded directly from disk.\n", encoding="utf-8")

    sample_hub.sources_file.write_text(
        f"""[[rules]]
id = "local-ext"
source = "{local_rule}"
""",
        encoding="utf-8",
    )

    catalog = load_catalog(sample_hub.catalog_dir)
    assert "local-ext" in catalog.rules
    rule = catalog.rules["local-ext"]
    assert rule.source_info.kind == "local"
    assert rule.source_info.cached is True
    assert "Loaded directly from disk." in rule.content


def test_git_source_fetch_single_and_update_into_cache(sample_hub: HubPaths, tmp_path: Path):
    upstream_repo = tmp_path / "upstream"
    repo_url = _create_temp_git_repo(upstream_repo)

    sample_hub.sources_file.write_text(
        f"""[[rules]]
id = "remote-rule"
source = "{repo_url}"
path = "rules/remote-rule.md"
ref = "main"

[[skills]]
id = "remote-skill"
source = "{repo_url}"
path = "skills/remote-skill"
ref = "main"

[[mcps]]
id = "remote-mcp"
source = "{repo_url}"
path = ".mcp.json"
ref = "main"
""",
        encoding="utf-8",
    )

    # Before fetch: items are registered but marked uncached
    cat_before = load_catalog(sample_hub.catalog_dir)
    assert cat_before.rules["remote-rule"].source_info.cached is False
    assert cat_before.skills["remote-skill"].source_info.cached is False
    assert cat_before.mcps["remote-mcp"].source_info.cached is False

    # Fetch single item (note: shares repo cache with others on same repo+ref)
    res = fetch_source(sample_hub, "remote-rule")
    assert res.updated is True
    assert (sample_hub.cache_dir / ".gitignore").is_file()

    cat_after = load_catalog(sample_hub.catalog_dir)
    assert cat_after.rules["remote-rule"].source_info.cached is True
    assert "Version 1 rule." in cat_after.rules["remote-rule"].content
    assert cat_after.skills["remote-skill"].source_info.cached is True
    assert cat_after.mcps["remote-mcp"].source_info.cached is True
    assert cat_after.mcps["remote-mcp"].command == "npx"

    # Push an upstream change and fetch --all
    (upstream_repo / "rules" / "remote-rule.md").write_text("# Remote Rule\nVersion 2 rule.\n", encoding="utf-8")
    _git(["add", "."], cwd=upstream_repo)
    _git(["commit", "-m", "v2"], cwd=upstream_repo)

    results = fetch_all_sources(sample_hub)
    assert any(r.id == "remote-rule" and r.updated for r in results)

    cat_v2 = load_catalog(sample_hub.catalog_dir)
    assert "Version 2 rule." in cat_v2.rules["remote-rule"].content


def test_cli_fetch_command(sample_hub: HubPaths, tmp_path: Path):
    upstream_repo = tmp_path / "upstream_cli"
    repo_url = _create_temp_git_repo(upstream_repo)

    sample_hub.sources_file.write_text(
        f"""[[rules]]
id = "remote-rule"
source = "{repo_url}"
path = "rules/remote-rule.md"
ref = "main"
""",
        encoding="utf-8",
    )

    runner = CliRunner()
    # Without args or --all, lists available remote sources and exits 1
    list_res = runner.invoke(app, ["fetch", "--hub-dir", str(sample_hub.root)])
    assert list_res.exit_code == 1
    assert "remote-rule" in list_res.stdout

    # Fetch single ID
    one_res = runner.invoke(app, ["fetch", "remote-rule", "--hub-dir", str(sample_hub.root)])
    assert one_res.exit_code == 0
    assert "Fetched 'remote-rule'" in one_res.stdout

    # Fetch --all
    all_res = runner.invoke(app, ["fetch", "--all", "--hub-dir", str(sample_hub.root)])
    assert all_res.exit_code == 0
    assert "already up to date" in all_res.stdout


@pytest.mark.asyncio
async def test_tui_fetch_keybinding(sample_hub: HubPaths, fake_home: Path, tmp_path: Path):
    upstream_repo = tmp_path / "upstream_tui"
    repo_url = _create_temp_git_repo(upstream_repo)

    sample_hub.sources_file.write_text(
        f"""[[rules]]
id = "remote-rule"
source = "{repo_url}"
path = "rules/remote-rule.md"
ref = "main"
""",
        encoding="utf-8",
    )

    tui_app = AgentHubApp(hub_paths=sample_hub, home=fake_home)
    async with tui_app.run_test() as pilot:
        table = tui_app.query_one(MatrixTable)
        # Find the row index for rules:remote-rule
        row_keys = list(tui_app.query_one("#matrix-view").row_metadata.keys())
        target_row = row_keys.index("rules:remote-rule")
        table.move_cursor(row=target_row, column=1)
        await pilot.pause()

        assert tui_app.manager.catalog.rules["remote-rule"].source_info.cached is False

        await pilot.press("f")
        await pilot.pause()

        assert tui_app.manager.catalog.rules["remote-rule"].source_info.cached is True
        assert "Version 1 rule." in tui_app.manager.catalog.rules["remote-rule"].content
