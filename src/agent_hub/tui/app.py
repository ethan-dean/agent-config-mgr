"""Textual TUI Application for Agent-Hub."""

import os
from pathlib import Path
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Header, Input, Static

from agent_hub.config import HubPaths, find_hub_dir
from agent_hub.core.fetcher import FetchError, fetch_source
from agent_hub.tui.profile_manager import ProfileManager
from agent_hub.tui.screens.diff_modal import DiffModal
from agent_hub.tui.widgets.inspector import InspectorDrawer
from agent_hub.tui.widgets.matrix import MatrixTable, MatrixView


class AgentHubApp(App):
    """Main Textual application for interactive agent configuration management."""

    CSS = """
    Screen {
        background: $surface;
    }

    #sync-banner {
        height: 1;
        dock: top;
        background: $primary-background;
        color: $text;
        padding: 0 1;
    }

    #main-container {
        height: 1fr;
    }

    #matrix-view {
        width: 62%;
        height: 100%;
        border-right: solid $primary;
        padding: 0 1;
    }

    #matrix-filter {
        dock: top;
        margin-bottom: 1;
        border: solid $accent;
    }

    #matrix-table {
        height: 1fr;
    }

    #inspector-drawer {
        width: 38%;
        height: 100%;
        padding: 0 1;
        overflow-y: auto;
    }
    """

    BINDINGS = [
        Binding("space", "cycle_cell", "Cycle State", priority=True),
        Binding("e", "open_editor", "Edit in $EDITOR"),
        Binding("slash", "focus_filter", "Search"),
        Binding("d", "open_diff", "Diff / Dry Run"),
        Binding("s", "save_and_sync", "Save & Sync"),
        Binding("f", "fetch_selected", "Fetch Remote"),
        Binding("r", "reload_all", "Reload"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, hub_paths: HubPaths | None = None, home: Path | None = None, **kwargs):
        super().__init__(**kwargs)
        self.paths = hub_paths or HubPaths(find_hub_dir())
        self.home = home or Path.home()
        self.manager = ProfileManager(self.paths, home=self.home)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(id="sync-banner")
        with Horizontal(id="main-container"):
            yield MatrixView(manager=self.manager, id="matrix-view")
            yield InspectorDrawer(manager=self.manager, id="inspector-drawer")
        yield Footer()

    def on_mount(self) -> None:
        self.title = "Agent-Hub Canonical Dotfiles Manager"
        self.sub_title = str(self.paths.root)
        self.update_sync_banner()
        self.update_inspector_selection()
        # Default focus to table for instant keyboard navigation
        self.query_one(MatrixTable).focus()

    def update_sync_banner(self) -> None:
        banner = self.query_one("#sync-banner", Static)
        text = Text("Fenced Rules Status: ", style="bold")

        for agent in ("claude", "codex", "antigravity"):
            stat = self.manager.get_fenced_status(agent)
            in_sync = stat.get("in_sync", False)
            label = stat.get("status", "unknown")
            text.append(f" {agent.capitalize()}: ")
            if in_sync:
                text.append(f"[✓ {label}]", style="bold green")
            else:
                text.append(f"[⚠ {label}]", style="bold yellow")

        if self.manager.dirty:
            text.append("  │  [DIRTY: Unsaved profile changes]", style="bold magenta")

        banner.update(text)

    def on_data_table_cell_highlighted(self, event: DataTable.CellHighlighted) -> None:
        self.update_inspector_selection()

    def update_inspector_selection(self) -> None:
        matrix_view = self.query_one(MatrixView)
        cell_info = matrix_view.get_selected_cell_info()
        inspector = self.query_one(InspectorDrawer)

        if cell_info:
            cat_name, item_id, col_name = cell_info
            inspector.update_cell(cat_name, item_id, col_name)
        else:
            inspector.update_cell("", "", "")

    def action_cycle_cell(self) -> None:
        matrix_view = self.query_one(MatrixView)
        cell_info = matrix_view.get_selected_cell_info()
        if not cell_info:
            return

        cat_name, item_id, col_name = cell_info
        if col_name in ("Type", "Resource"):
            return

        self.manager.toggle_cell(cat_name, item_id, col_name)
        matrix_view.populate_table()
        self.update_sync_banner()
        self.update_inspector_selection()

    def action_focus_filter(self) -> None:
        filter_input = self.query_one("#matrix-filter", Input)
        filter_input.focus()

    def action_open_diff(self) -> None:
        self.push_screen(DiffModal(manager=self.manager))

    def action_save_and_sync(self) -> None:
        self.push_screen(DiffModal(manager=self.manager, auto_sync_on_confirm=True))

    def action_reload_all(self) -> None:
        self.manager.reload()
        self.query_one(MatrixView).populate_table()
        self.update_sync_banner()
        self.update_inspector_selection()
        self.notify("Reloaded all catalog items and profiles from disk.", title="Reloaded")

    def action_fetch_selected(self) -> None:
        matrix_view = self.query_one(MatrixView)
        cell_info = matrix_view.get_selected_cell_info()
        if not cell_info:
            return

        _, item_id, _ = cell_info
        try:
            res = fetch_source(self.paths, item_id)
        except FetchError as fe:
            self.notify(str(fe), title="Fetch", severity="warning")
            return

        self.manager.reload()
        matrix_view.populate_table()
        self.update_sync_banner()
        self.update_inspector_selection()
        self.notify(res.message, title="Fetch Complete")

    def action_open_editor(self) -> None:
        matrix_view = self.query_one(MatrixView)
        cell_info = matrix_view.get_selected_cell_info()
        if not cell_info:
            return

        cat_name, item_id, col_name = cell_info
        editor = os.environ.get("EDITOR", os.environ.get("VISUAL", "vim"))

        file_to_open: Path | None = None
        cat_key = cat_name.lower()

        if col_name == "Base":
            file_to_open = self.paths.base_profile
        elif col_name in ("Claude", "Codex", "Antigravity"):
            file_to_open = self.paths.profiles_dir / f"{col_name.lower()}.toml"
        else:
            # Canonical file in catalog or external source
            if cat_key == "skills":
                skill = self.manager.catalog.skills.get(item_id)
                if skill and skill.source_info.kind == "git":
                    file_to_open = self.paths.sources_file
                elif skill and skill.source_info.kind == "local":
                    file_to_open = skill.skill_file if skill.skill_file.is_file() else skill.path
                else:
                    file_to_open = self.paths.skills_dir / item_id / "SKILL.md"
            elif cat_key == "rules":
                rule = self.manager.catalog.rules.get(item_id)
                if rule and rule.source_info.kind == "git":
                    file_to_open = self.paths.sources_file
                elif rule and rule.source_info.kind == "local":
                    file_to_open = rule.path
                else:
                    file_to_open = self.paths.rules_dir / f"{item_id}.md"
            elif cat_key == "mcps":
                mcp = self.manager.catalog.mcps.get(item_id)
                if mcp and mcp.source_info.kind in ("git", "local"):
                    file_to_open = self.paths.sources_file
                else:
                    file_to_open = self.paths.mcps_dir / f"{item_id}.toml"
            elif cat_key == "plugins":
                plugin = self.manager.catalog.plugins.get(item_id)
                if plugin and plugin.source_info.kind == "git":
                    file_to_open = self.paths.sources_file
                elif plugin:
                    for rel in ("plugin.json", ".claude-plugin/plugin.json"):
                        candidate = plugin.path / rel
                        if candidate.is_file():
                            file_to_open = candidate
                            break

        if file_to_open and file_to_open.exists():
            with self.suspend():
                os.system(f"{editor} '{file_to_open}'")
            self.action_reload_all()
        else:
            self.notify(f"File not found: {file_to_open}", title="Editor Error", severity="warning")
