"""Diff and Dry-Run modal screen."""

from rich.syntax import Syntax
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Header, Static

from agent_hub.core.compiler import compile_hub_sync_plans, generate_plan_diffs
from agent_hub.core.executor import execute_plan
from agent_hub.core.loader import save_lockfile
from agent_hub.tui.profile_manager import ProfileManager


class DiffModal(ModalScreen[bool]):
    """Modal rendering unified diffs and symlink changes before syncing."""

    BINDINGS = [
        Binding("escape", "dismiss_modal", "Close"),
        Binding("d", "dismiss_modal", "Close"),
        Binding("s", "confirm_sync", "Execute Sync"),
    ]

    DEFAULT_CSS = """
    DiffModal {
        align: center middle;
    }

    #diff-container {
        width: 90%;
        height: 85%;
        border: thick $primary;
        background: $surface;
        padding: 1 2;
    }

    #diff-scroll {
        height: 1fr;
        border: solid $accent;
        padding: 1;
    }

    #diff-actions {
        height: auto;
        dock: bottom;
        margin-top: 1;
        align: right middle;
    }
    """

    def __init__(self, manager: ProfileManager, auto_sync_on_confirm: bool = False, **kwargs):
        super().__init__(**kwargs)
        self.manager = manager
        self.auto_sync_on_confirm = auto_sync_on_confirm

    def compose(self) -> ComposeResult:
        with Vertical(id="diff-container"):
            yield Static("[bold cyan]Target Configuration Diffs & Dry Run[/bold cyan]", id="diff-title")
            with VerticalScroll(id="diff-scroll"):
                yield Static(id="diff-content")
            with Vertical(id="diff-actions"):
                yield Static("[dim]Press [bold yellow]'s'[/bold yellow] to execute sync, or [bold yellow]'Escape'[/bold yellow] to cancel.[/dim]")

    def on_mount(self) -> None:
        self.refresh_diff()

    def refresh_diff(self) -> None:
        if not self.manager.resolved_hub:
            return

        plans = compile_hub_sync_plans(
            resolved_hub=self.manager.resolved_hub,
            lock=self.manager.lock,
            home=self.manager.home,
        )
        diff_lines = generate_plan_diffs(plans)

        content_widget = self.query_one("#diff-content", Static)
        if not diff_lines:
            content_widget.update("[green]All target files and symlinks are fully in sync with current hub state.[/green]")
        else:
            diff_text = "\n".join(diff_lines)
            content_widget.update(Syntax(diff_text, "diff", theme="monokai", line_numbers=False))

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)

    def action_confirm_sync(self) -> None:
        if not self.manager.resolved_hub:
            self.dismiss(False)
            return

        # 1. Save dirty profiles first
        self.manager.save_profiles()

        # 2. Compile and execute
        plans = compile_hub_sync_plans(
            resolved_hub=self.manager.resolved_hub,
            lock=self.manager.lock,
            home=self.manager.home,
        )
        try:
            count, errors, new_lock = execute_plan(
                plans=plans,
                resolved_hub=self.manager.resolved_hub,
                lock=self.manager.lock,
                force=False,
            )
            self.manager.lock = new_lock
            save_lockfile(self.manager.paths.lock_file, new_lock)
            self.app.notify(f"Successfully synced {count} changes!", title="Sync Complete", severity="information")
            self.dismiss(True)
        except Exception as e:
            self.app.notify(f"Sync failed: {e}", title="Sync Error", severity="error")
            self.dismiss(False)
