"""Textual pilot tests for AgentHubApp."""

import pytest
from pathlib import Path

from agent_hub.config import HubPaths
from agent_hub.tui.app import AgentHubApp
from agent_hub.tui.screens.diff_modal import DiffModal
from agent_hub.tui.widgets.matrix import MatrixTable


@pytest.mark.asyncio
async def test_tui_app_lifecycle_and_keybindings(sample_hub: HubPaths, fake_home: Path):
    app = AgentHubApp(hub_paths=sample_hub, home=fake_home)

    async with app.run_test() as pilot:
        # Check initial state
        assert app.is_running
        table = app.query_one(MatrixTable)
        assert table.row_count > 0

        # Select a cell on an agent column (row 0, col 3 is Claude)
        table.move_cursor(row=0, column=3)
        await pilot.pause()

        # Vim-style hjkl directional navigation
        await pilot.press("j")
        await pilot.pause()
        assert table.cursor_coordinate.row == 1
        assert table.cursor_coordinate.column == 3

        await pilot.press("l")
        await pilot.pause()
        assert table.cursor_coordinate.column == 4

        await pilot.press("h")
        await pilot.pause()
        assert table.cursor_coordinate.column == 3

        await pilot.press("k")
        await pilot.pause()
        assert table.cursor_coordinate.row == 0

        # Space key toggles cell and preserves cursor position
        initial_dirty = app.manager.dirty
        await pilot.press("space")
        await pilot.pause()
        assert app.manager.dirty != initial_dirty
        assert table.cursor_coordinate.row == 0
        assert table.cursor_coordinate.column == 3

        # Move to another row/col and verify Space keeps cursor there too
        table.move_cursor(row=2, column=4)
        await pilot.pause()
        await pilot.press("space")
        await pilot.pause()
        assert table.cursor_coordinate.row == 2
        assert table.cursor_coordinate.column == 4

        # Open diff modal with 'd'
        await pilot.press("d")
        await pilot.pause()
        assert any(isinstance(screen, DiffModal) for screen in app.screen_stack)

        # Close diff modal with 'escape'
        await pilot.press("escape")
        await pilot.pause()
        assert not any(isinstance(screen, DiffModal) for screen in app.screen_stack)

        # Focus filter input with '/'
        await pilot.press("slash")
        await pilot.pause()
        assert app.screen.focused.id == "matrix-filter"
