"""Typer command-line interface for agent-hub."""

import shutil
import sys
from pathlib import Path
from typing import Annotated, Optional
import typer
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from agent_hub.adapters import DEFAULT_ENV_MODES
from agent_hub.config import HubPaths, find_hub_dir
from agent_hub.core.compiler import (
    check_fenced_rules_status,
    compile_hub_sync_plans,
    generate_plan_diffs,
    render_plan_diffs_rich,
)
from agent_hub.core.doctor import run_diagnostics
from agent_hub.core.env import get_combined_env
from agent_hub.core.executor import ExecutionError, execute_plan
from agent_hub.core.fetcher import (
    FetchError,
    ensure_cache_gitignore,
    fetch_all_sources,
    fetch_source,
    list_remote_entries,
    load_sources_manifest,
)
from agent_hub.core.loader import (
    load_all_agent_profiles,
    load_base_profile,
    load_catalog,
    load_lockfile,
    save_lockfile,
)
from agent_hub.core.resolver import resolve_hub
from agent_hub.models.resolved import OpKind

app = typer.Typer(
    name="agent-hub",
    help="Canonical dotfiles manager and adapter compiler for AI coding agents.",
    no_args_is_help=False,
)
console = Console()


def get_paths(hub_dir: Path | None) -> HubPaths:
    root = find_hub_dir(hub_dir)
    return HubPaths(root)


def require_hub_paths(hub_dir: Path | None) -> HubPaths:
    paths = get_paths(hub_dir)
    if not paths.catalog_dir.is_dir():
        console.print(f"[red]Error:[/red] No hub found at {paths.root}. Run `agent-hub init` first.")
        raise typer.Exit(1)
    return paths


@app.command()
def init(
    target_dir: Annotated[
        Optional[Path],
        typer.Option("--dir", "-d", help="Directory to initialize dotfiles hub in"),
    ] = None,
):
    """Scaffold a canonical dotfiles hub structure with starter catalog and profiles."""
    dest = target_dir or find_hub_dir()
    paths = HubPaths(dest)

    paths.skills_dir.mkdir(parents=True, exist_ok=True)
    paths.rules_dir.mkdir(parents=True, exist_ok=True)
    paths.mcps_dir.mkdir(parents=True, exist_ok=True)
    paths.plugins_dir.mkdir(parents=True, exist_ok=True)
    paths.profiles_dir.mkdir(parents=True, exist_ok=True)
    paths.state_dir.mkdir(parents=True, exist_ok=True)

    # Starter skills
    git_skill_dir = paths.skills_dir / "git-commit"
    git_skill_dir.mkdir(parents=True, exist_ok=True)
    (git_skill_dir / "SKILL.md").write_text(
        "# Git Commit Helper\n\nGenerate structured git commits following Conventional Commits format.\n",
        encoding="utf-8",
    )

    sql_skill_dir = paths.skills_dir / "sql-optimizer"
    sql_skill_dir.mkdir(parents=True, exist_ok=True)
    (sql_skill_dir / "SKILL.md").write_text(
        "# SQL Optimizer\n\nAnalyze query execution plans and suggest index optimizations.\n",
        encoding="utf-8",
    )

    # Starter rules
    (paths.rules_dir / "global-style.md").write_text(
        "# Global Code Style\n- Prefer explicit type annotations in Python and TypeScript.\n- Keep functions small and modular.\n",
        encoding="utf-8",
    )
    (paths.rules_dir / "security-checks.md").write_text(
        "# Security Guidelines\n- Never commit credentials or secrets.\n- Validate all user-supplied input.\n",
        encoding="utf-8",
    )

    # Starter MCPs
    (paths.mcps_dir / "github.toml").write_text(
        """id = "github"
description = "GitHub repository and PR operations"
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
description = "PostgreSQL schema and query tool"
transport = "stdio"
command = "npx"
args = ["-y", "@modelcontextprotocol/server-postgres", "${DATABASE_URL}"]
""",
        encoding="utf-8",
    )

    # Starter plugin bundle
    plugin_dir = paths.plugins_dir / "deploy-kit"
    (plugin_dir / "skills" / "deploy-check").mkdir(parents=True, exist_ok=True)
    (plugin_dir / "rules").mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(
        '{\n  "name": "deploy-kit",\n  "version": "0.1.0",\n  "description": "Starter plugin bundling deployment checks and rollout rules"\n}\n',
        encoding="utf-8",
    )
    (plugin_dir / "skills" / "deploy-check" / "SKILL.md").write_text(
        "# Deploy Check\n\nVerify build status, migrations, and health checks before deploying.\n",
        encoding="utf-8",
    )
    (plugin_dir / "rules" / "rollout.md").write_text(
        "# Rollout Guidelines\n- Always verify staging health checks before promoting to production.\n",
        encoding="utf-8",
    )

    # Starter profiles
    (paths.profiles_dir / "base.toml").write_text(
        """[skills]
enable = ["git-commit", "sql-optimizer"]

[rules]
enable = ["global-style", "security-checks"]

[mcps]
enable = ["github", "postgres"]

[plugins]
enable = []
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

[plugins]
add = ["deploy-kit"]
remove = []
""",
        encoding="utf-8",
    )

    (paths.profiles_dir / "codex.toml").write_text(
        """[skills]
add = []
remove = ["sql-optimizer"]

[rules]
add = []
remove = []

[mcps]
remove = ["postgres"]

[plugins]
add = []
remove = []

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

[plugins]
add = []
remove = []
""",
        encoding="utf-8",
    )

    # Starter lockfile
    if not paths.lock_file.is_file():
        paths.lock_file.write_text('{\n  "version": 1,\n  "agents": {}\n}\n', encoding="utf-8")

    # Starter sources.toml (active remote plugin example + commented templates) + git-ignored cache dir
    if not paths.sources_file.is_file():
        paths.sources_file.write_text(
            """# External skills, rules, MCPs, and plugins from public Git repos or local paths.
# Run `agent-hub fetch <id>` (or `agent-hub fetch --all`, or press 'f' in the TUI)
# to pull remote updates into state/cache/. Changes stay cached until `agent-hub sync`.

[[plugins]]
id = "i-have-adhd"
source = "https://github.com/ayghri/i-have-adhd.git"
path = ".claude-plugin/plugin.json"

# [[rules]]
# id = "react-style"
# source = "https://github.com/org/awesome-rules/blob/main/rules/react.md"
#
# [[skills]]
# id = "rust-analyzer"
# source = "https://github.com/org/agent-skills.git"
# path = "skills/rust-analyzer"
# ref = "main"
#
# [[rules]]
# id = "local-team-rules"
# source = "~/work/team-rules.md"
#
# [[mcps]]
# id = "linear"
# source = "https://github.com/org/mcp-catalog.git"
# path = "mcps/linear.toml"
""",
            encoding="utf-8",
        )
    ensure_cache_gitignore(paths.cache_dir)

    console.print(f"[green]✓[/green] Initialized canonical agent-hub at: [bold]{dest}[/bold]")


@app.command()
def uninit(
    target_dir: Annotated[
        Optional[Path],
        typer.Option("--dir", "-d", help="Hub directory to remove"),
    ] = None,
    yes: Annotated[
        bool,
        typer.Option("--yes", "-y", help="Skip confirmation prompt"),
    ] = False,
    prune: Annotated[
        bool,
        typer.Option("--prune", help="Also prune deployed symlinks, fenced rules, and MCPs before removing hub"),
    ] = False,
):
    """Remove an initialized agent-hub directory (optionally pruning deployed targets first)."""
    dest = target_dir or find_hub_dir()
    paths = HubPaths(dest)

    if not paths.root.exists():
        console.print(f"[yellow]Nothing to remove:[/yellow] {paths.root} does not exist.")
        return

    if not (paths.catalog_dir.is_dir() or paths.profiles_dir.is_dir() or paths.state_dir.is_dir()):
        console.print(
            f"[red]Refusing to remove:[/red] {paths.root} does not look like an agent-hub directory."
        )
        raise typer.Exit(1)

    if not yes:
        msg = f"Remove agent-hub directory at {paths.root}?"
        if prune:
            msg = f"Prune deployed agent targets AND remove agent-hub directory at {paths.root}?"
        if not typer.confirm(msg, default=False):
            console.print("[dim]Aborted.[/dim]")
            raise typer.Exit(0)

    if prune and paths.catalog_dir.is_dir():
        lock = load_lockfile(paths.lock_file)
        catalog = load_catalog(paths.catalog_dir)
        from agent_hub.models.profile import BaseProfile
        from agent_hub.core.loader import KNOWN_AGENTS
        from agent_hub.models.profile import AgentProfile

        empty_profiles = {a: AgentProfile() for a in KNOWN_AGENTS}
        resolved_empty = resolve_hub(
            catalog=catalog,
            base=BaseProfile(),
            profiles=empty_profiles,
            agent_defaults=DEFAULT_ENV_MODES,
        )
        plans = compile_hub_sync_plans(resolved_empty, lock)
        count, _, _ = execute_plan(plans, resolved_empty, lock, force=False)
        console.print(f"[cyan]•[/cyan] Pruned {count} deployed target entries.")

    shutil.rmtree(paths.root)
    console.print(f"[green]✓[/green] Removed agent-hub at: [bold]{paths.root}[/bold]")


@app.command()
def status(
    ctx: typer.Context,
    hub_dir: Annotated[
        Optional[Path],
        typer.Option("--hub-dir", help="Path to dotfiles agent-hub directory"),
    ] = None,
):
    """Inspect resolved configurations, cell states, and drift status across agents."""
    effective_hub_dir = hub_dir or (ctx.obj.get("hub_dir") if isinstance(ctx.obj, dict) else None)
    paths = require_hub_paths(effective_hub_dir)

    catalog = load_catalog(paths.catalog_dir)
    base = load_base_profile(paths.base_profile)
    profiles = load_all_agent_profiles(paths.profiles_dir)
    env_map = get_combined_env(paths.env_file)
    lock = load_lockfile(paths.lock_file)

    resolved_hub = resolve_hub(
        catalog=catalog,
        base=base,
        profiles=profiles,
        env_map=env_map,
        agent_defaults=DEFAULT_ENV_MODES,
    )
    plans = compile_hub_sync_plans(resolved_hub, lock)

    # 1. Summary table
    table = Table(title=f"Agent-Hub Status ({paths.root})")
    table.add_column("Agent", style="bold cyan")
    table.add_column("Skills", justify="center")
    table.add_column("Rules", justify="center")
    table.add_column("MCPs", justify="center")
    table.add_column("Plugins", justify="center")
    table.add_column("Fenced Rules Status", justify="center")
    table.add_column("Sync State", justify="center")

    for agent_name, resolved in resolved_hub.agents.items():
        fenced_stat = check_fenced_rules_status(agent_name, resolved, catalog, Path.home())
        plan = plans.get(agent_name)

        fenced_display = (
            f"[green]✓ {fenced_stat['status']}[/green]"
            if fenced_stat["in_sync"]
            else f"[yellow]⚠ {fenced_stat['status']}[/yellow]"
        )

        if plan and plan.has_changes:
            sync_display = f"[yellow]Pending Changes ({len(plan.ops)})[/yellow]"
        elif plan and plan.conflicts:
            sync_display = f"[red]Conflicts ({len(plan.conflicts)})[/red]"
        else:
            sync_display = "[green]In Sync[/green]"

        table.add_row(
            agent_name,
            str(len(resolved.skills)),
            str(len(resolved.rules)),
            str(len(resolved.mcps)),
            str(len(resolved.plugins)),
            fenced_display,
            sync_display,
        )

    console.print(table)
    console.print()

    # 2. Matrix table
    matrix = Table(title="Canonical Matrix View")
    matrix.add_column("Resource Type", style="bold")
    matrix.add_column("Resource ID", style="bold")
    matrix.add_column("Base", justify="center")
    for agent_name in resolved_hub.agents:
        matrix.add_column(agent_name.capitalize(), justify="center")

    categories = [
        ("Skills", sorted(catalog.skills.keys()), "skills", base.skills.enable),
        ("Rules", sorted(catalog.rules.keys()), "rules", base.rules.enable),
        ("MCPs", sorted(catalog.mcps.keys()), "mcps", base.mcps.enable),
        ("Plugins", sorted(catalog.plugins.keys()), "plugins", base.plugins.enable),
    ]

    for cat_name, item_ids, cat_key, base_list in categories:
        for item_id in item_ids:
            in_base_str = "[✓]" if item_id in base_list else "[ ]"
            agent_glyphs = []
            for agent_name, resolved in resolved_hub.agents.items():
                cell = resolved.provenance.get(cat_key, {}).get(item_id)
                glyph = cell.glyph if cell else "[ ]"
                if "[✓]" in glyph:
                    agent_glyphs.append(f"[green]{glyph}[/green]")
                elif "[+]" in glyph:
                    agent_glyphs.append(f"[cyan]{glyph}[/cyan]")
                elif "[-]" in glyph:
                    agent_glyphs.append(f"[red]{glyph}[/red]")
                else:
                    agent_glyphs.append(f"[dim]{glyph}[/dim]")

            matrix.add_row(cat_name, item_id, in_base_str, *agent_glyphs)

    console.print(matrix)
    console.print("\nLegend: [green]\\[✓][/green] inherited, [cyan]\\[+][/cyan] added, [red]\\[-][/red] removed, [dim]\\[ ][/dim] disabled, * overridden")


@app.command()
def diff(
    ctx: typer.Context,
    hub_dir: Annotated[
        Optional[Path],
        typer.Option("--hub-dir", help="Path to dotfiles agent-hub directory"),
    ] = None,
    agent: Annotated[
        Optional[str],
        typer.Option("--agent", "-a", help="Comma-separated agent names to diff"),
    ] = None,
):
    """Preview unified diffs and symlink changes before syncing."""
    effective_hub_dir = hub_dir or (ctx.obj.get("hub_dir") if isinstance(ctx.obj, dict) else None)
    paths = require_hub_paths(effective_hub_dir)
    catalog = load_catalog(paths.catalog_dir)
    base = load_base_profile(paths.base_profile)
    profiles = load_all_agent_profiles(paths.profiles_dir)
    env_map = get_combined_env(paths.env_file)
    lock = load_lockfile(paths.lock_file)

    resolved_hub = resolve_hub(
        catalog=catalog,
        base=base,
        profiles=profiles,
        env_map=env_map,
        agent_defaults=DEFAULT_ENV_MODES,
    )
    target_agents = [a.strip() for a in agent.split(",")] if agent else None
    plans = compile_hub_sync_plans(resolved_hub, lock, target_agents=target_agents)

    rendered_diffs = render_plan_diffs_rich(plans)
    if rendered_diffs is None:
        console.print("[green]No drift detected. All target files and symlinks are in sync.[/green]")
        return

    console.print(rendered_diffs)


@app.command()
def sync(
    ctx: typer.Context,
    hub_dir: Annotated[
        Optional[Path],
        typer.Option("--hub-dir", help="Path to dotfiles agent-hub directory"),
    ] = None,
    agent: Annotated[
        Optional[str],
        typer.Option("--agent", "-a", help="Comma-separated agent names to sync"),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview changes without writing to disk"),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", "-f", help="Overwrite conflicting unmanaged files"),
    ] = False,
):
    """Compile and apply canonical definitions to all agent target configurations."""
    effective_hub_dir = hub_dir or (ctx.obj.get("hub_dir") if isinstance(ctx.obj, dict) else None)
    paths = require_hub_paths(effective_hub_dir)
    catalog = load_catalog(paths.catalog_dir)
    base = load_base_profile(paths.base_profile)
    profiles = load_all_agent_profiles(paths.profiles_dir)
    env_map = get_combined_env(paths.env_file)
    lock = load_lockfile(paths.lock_file)

    resolved_hub = resolve_hub(
        catalog=catalog,
        base=base,
        profiles=profiles,
        env_map=env_map,
        agent_defaults=DEFAULT_ENV_MODES,
    )
    target_agents = [a.strip() for a in agent.split(",")] if agent else None
    plans = compile_hub_sync_plans(resolved_hub, lock, target_agents=target_agents)

    if dry_run:
        console.print("[bold yellow]Dry-run mode enabled. No changes will be written.[/bold yellow]\n")
        rendered_diffs = render_plan_diffs_rich(plans)
        if rendered_diffs is not None:
            console.print(rendered_diffs)
        else:
            console.print("[green]Everything is already in sync.[/green]")
        return

    try:
        count, errors, new_lock = execute_plan(plans, resolved_hub, lock, force=force)
        save_lockfile(paths.lock_file, new_lock)

        if errors:
            console.print("[yellow]Sync completed with warnings/non-fatal errors:[/yellow]")
            for err in errors:
                console.print(f"  - {err}")

        console.print(f"[green]✓[/green] Successfully applied [bold]{count}[/bold] filesystem operations.")
    except ExecutionError as ee:
        console.print(f"[red]Sync failed due to conflicts:[/red]\n{ee}")
        console.print("Use `--force` to overwrite unmanaged files.")
        raise typer.Exit(1)


@app.command()
def doctor(
    ctx: typer.Context,
    hub_dir: Annotated[
        Optional[Path],
        typer.Option("--hub-dir", help="Path to dotfiles agent-hub directory"),
    ] = None,
):
    """Validate catalog schemas, executables in PATH, and environment variable references."""
    effective_hub_dir = hub_dir or (ctx.obj.get("hub_dir") if isinstance(ctx.obj, dict) else None)
    paths = get_paths(effective_hub_dir)
    report = run_diagnostics(paths)

    table = Table(title="Agent-Hub Diagnostic Report")
    table.add_column("Level", style="bold")
    table.add_column("Category")
    table.add_column("Details")

    for issue in report.issues:
        level_style = {
            "ERROR": "[red]ERROR[/red]",
            "WARNING": "[yellow]WARNING[/yellow]",
            "INFO": "[cyan]INFO[/cyan]",
        }.get(issue.level, issue.level)
        table.add_row(level_style, issue.category, issue.message)

    console.print(table)

    if report.has_errors:
        console.print("\n[red]Diagnostics failed with errors.[/red]")
        raise typer.Exit(1)
    elif report.has_warnings:
        console.print("\n[yellow]Diagnostics passed with warnings.[/yellow]")
    else:
        console.print("\n[green]All diagnostic checks passed clean.[/green]")


@app.command()
def fetch(
    ctx: typer.Context,
    item_id: Annotated[
        Optional[str],
        typer.Argument(help="ID of the remote skill, rule, or MCP from catalog/sources.toml"),
    ] = None,
    all_sources: Annotated[
        bool,
        typer.Option("--all", help="Fetch updates for all remote sources in catalog/sources.toml"),
    ] = False,
    hub_dir: Annotated[
        Optional[Path],
        typer.Option("--hub-dir", help="Path to dotfiles agent-hub directory"),
    ] = None,
):
    """Fetch remote Git sources into the git-ignored cache without modifying target agents."""
    effective_hub_dir = hub_dir or (ctx.obj.get("hub_dir") if isinstance(ctx.obj, dict) else None)
    paths = require_hub_paths(effective_hub_dir)

    if not item_id and not all_sources:
        manifest = load_sources_manifest(paths.sources_file)
        remotes = list_remote_entries(manifest)
        if not remotes:
            console.print(f"[dim]No remote sources configured in {paths.sources_file}.[/dim]")
            return
        console.print("Available remote sources:")
        for category, entry in remotes:
            console.print(f"  - [cyan]{entry.id}[/cyan] ({category}): {entry.source}")
        console.print("\nRun [bold]agent-hub fetch <id>[/bold] or [bold]agent-hub fetch --all[/bold].")
        raise typer.Exit(1)

    try:
        if all_sources:
            results = fetch_all_sources(paths)
            if not results:
                console.print(f"[dim]No remote sources configured in {paths.sources_file}.[/dim]")
                return
            for res in results:
                icon = "[green]✓[/green]" if res.updated else "[cyan]•[/cyan]"
                console.print(f"{icon} {res.message}")
            console.print("\n[dim]Cached in state/cache/. Run `agent-hub diff` or `agent-hub sync` to apply.[/dim]")
        elif item_id:
            res = fetch_source(paths, item_id)
            icon = "[green]✓[/green]" if res.updated else "[cyan]•[/cyan]"
            console.print(f"{icon} {res.message}")
            if res.commit != "local":
                console.print("[dim]Cached in state/cache/. Run `agent-hub diff` or `agent-hub sync` to apply.[/dim]")
    except FetchError as fe:
        console.print(f"[red]Fetch failed:[/red] {fe}")
        raise typer.Exit(1)


@app.command()
def tui(
    ctx: typer.Context,
    hub_dir: Annotated[
        Optional[Path],
        typer.Option("--hub-dir", help="Path to dotfiles agent-hub directory"),
    ] = None,
):
    """Launch interactive TUI for matrix toggles, override editing, and diff preview."""
    from agent_hub.tui.app import AgentHubApp

    effective_hub_dir = hub_dir or (ctx.obj.get("hub_dir") if isinstance(ctx.obj, dict) else None)
    paths = require_hub_paths(effective_hub_dir)
    app_instance = AgentHubApp(hub_paths=paths)
    app_instance.run()


@app.callback(invoke_without_command=True)
def main_callback(
    ctx: typer.Context,
    hub_dir: Annotated[
        Optional[Path],
        typer.Option("--hub-dir", help="Path to dotfiles agent-hub directory"),
    ] = None,
):
    """Interactive TUI (default when run interactively) or CLI dispatcher."""
    ctx.ensure_object(dict)
    if hub_dir is not None:
        ctx.obj["hub_dir"] = hub_dir
    if ctx.invoked_subcommand is None:
        if sys.stdin.isatty():
            from agent_hub.tui.app import AgentHubApp
            paths = require_hub_paths(hub_dir)
            app_instance = AgentHubApp(hub_paths=paths)
            app_instance.run()
        else:
            console.print(ctx.get_help())


def main():
    app()


if __name__ == "__main__":
    main()
