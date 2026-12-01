"""Tests for Typer CLI commands."""

from pathlib import Path
from typer.testing import CliRunner

from agent_hub.cli import app
from agent_hub.config import HubPaths

runner = CliRunner()


def test_cli_init_command(tmp_path: Path):
    init_target = tmp_path / "new_hub"
    result = runner.invoke(app, ["init", "--dir", str(init_target)])
    assert result.exit_code == 0
    assert (init_target / "catalog" / "skills" / "git-commit" / "SKILL.md").is_file()
    assert (init_target / "catalog" / "mcps" / "github.toml").is_file()
    assert (init_target / "catalog" / "plugins" / "deploy-kit" / "plugin.json").is_file()
    assert (init_target / "catalog" / "sources.toml").is_file()
    assert (init_target / "state" / "cache" / ".gitignore").is_file()
    assert (init_target / "profiles" / "base.toml").is_file()


def test_cli_uninit_command(tmp_path: Path):
    hub_dir = tmp_path / "hub_to_remove"
    assert runner.invoke(app, ["init", "--dir", str(hub_dir)]).exit_code == 0
    assert hub_dir.is_dir()

    res = runner.invoke(app, ["uninit", "--dir", str(hub_dir), "--yes"])
    assert res.exit_code == 0
    assert not hub_dir.exists()

    # Refuses to remove arbitrary directory without hub markers
    non_hub = tmp_path / "not_a_hub"
    non_hub.mkdir()
    (non_hub / "important.txt").write_text("keep", encoding="utf-8")
    bad_res = runner.invoke(app, ["uninit", "--dir", str(non_hub), "--yes"])
    assert bad_res.exit_code == 1
    assert non_hub.exists()


def test_cli_status_and_diff(sample_hub: HubPaths, monkeypatch):
    monkeypatch.setenv("AGENT_HUB_DIR", str(sample_hub.root))

    status_res = runner.invoke(app, ["status"])
    assert status_res.exit_code == 0
    assert "Agent-Hub Status" in status_res.stdout
    assert "git-commit" in status_res.stdout

    diff_res = runner.invoke(app, ["diff"])
    assert diff_res.exit_code == 0


def test_cli_doctor(sample_hub: HubPaths, monkeypatch):
    monkeypatch.setenv("AGENT_HUB_DIR", str(sample_hub.root))

    doc_res = runner.invoke(app, ["doctor"])
    assert "Agent-Hub Diagnostic Report" in doc_res.stdout
    # Should exit 0 because no fatal errors exist
    assert doc_res.exit_code == 0


def test_cli_missing_hub_dir_shows_clean_error(tmp_path: Path):
    missing_dir = tmp_path / "does_not_exist"
    for cmd in ("status", "diff", "sync", "tui"):
        res = runner.invoke(app, [cmd, "--hub-dir", str(missing_dir)])
        assert res.exit_code == 1
        assert "No hub found at" in res.stdout
        assert "agent-hub init" in res.stdout


def test_cli_root_hub_dir_option_forwarded(sample_hub: HubPaths):
    res = runner.invoke(app, ["--hub-dir", str(sample_hub.root), "status"])
    assert res.exit_code == 0
    assert "Agent-Hub Status" in res.stdout
