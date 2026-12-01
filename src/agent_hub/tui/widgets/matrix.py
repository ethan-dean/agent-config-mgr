"""Interactive 2D Matrix view for catalog resources and agents."""

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import DataTable, Input, Static

from agent_hub.tui.profile_manager import ProfileManager

COLUMNS = ["Type", "Resource", "Base", "Claude", "Codex", "Antigravity"]


class MatrixTable(DataTable):
    """Custom DataTable configured for cell-level matrix navigation."""

    BINDINGS = [
        Binding("h", "cursor_left", "Left", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("l", "cursor_right", "Right", show=False),
    ]


class MatrixView(Vertical):
    """Container with search/filter bar and 2D Matrix table."""

    def __init__(self, manager: ProfileManager, **kwargs):
        super().__init__(**kwargs)
        self.manager = manager
        self.filter_query: str = ""
        # Mapping row_key -> (category, item_id)
        self.row_metadata: dict[str, tuple[str, str]] = {}

    def compose(self) -> ComposeResult:
        yield Input(placeholder="Search / filter resources (/ to focus)...", id="matrix-filter")
        yield MatrixTable(id="matrix-table", cursor_type="cell")

    def on_mount(self) -> None:
        table = self.query_one(MatrixTable)
        for col in COLUMNS:
            table.add_column(col, key=col)
        self.populate_table()

    def populate_table(self) -> None:
        table = self.query_one(MatrixTable)
        prev_coord = table.cursor_coordinate
        table.clear()
        self.row_metadata.clear()

        catalog = self.manager.catalog
        base = self.manager.base_profile
        resolved_hub = self.manager.resolved_hub
        if not resolved_hub:
            return

        categories = [
            ("Skills", sorted(catalog.skills.keys()), "skills", base.skills.enable),
            ("Rules", sorted(catalog.rules.keys()), "rules", base.rules.enable),
            ("MCPs", sorted(catalog.mcps.keys()), "mcps", base.mcps.enable),
            ("Plugins", sorted(catalog.plugins.keys()), "plugins", base.plugins.enable),
        ]

        query = self.filter_query.strip().lower()

        for cat_name, item_ids, cat_key, base_list in categories:
            for item_id in item_ids:
                if query and (query not in item_id.lower() and query not in cat_name.lower()):
                    continue

                row_key = f"{cat_key}:{item_id}"
                self.row_metadata[row_key] = (cat_name, item_id)

                # Format Base cell
                in_base = item_id in base_list
                base_text = Text("[✓]", style="bold green") if in_base else Text("[ ]", style="dim")

                # Format agent cells
                agent_cells = []
                for agent_name in ("claude", "codex", "antigravity"):
                    resolved = resolved_hub.agents.get(agent_name)
                    cell = resolved.provenance.get(cat_key, {}).get(item_id) if resolved else None
                    glyph = cell.glyph if cell else "[ ]"

                    if "[✓]" in glyph:
                        style = "bold green"
                    elif "[+]" in glyph:
                        style = "bold cyan"
                    elif "[-]" in glyph:
                        style = "bold red"
                    else:
                        style = "dim"

                    agent_cells.append(Text(glyph, style=style))

                table.add_row(
                    Text(cat_name, style="bold cyan"),
                    Text(item_id, style="bold white"),
                    base_text,
                    *agent_cells,
                    key=row_key,
                )

        if prev_coord is not None and table.row_count > 0:
            target_row = min(prev_coord.row, table.row_count - 1)
            target_col = min(prev_coord.column, len(COLUMNS) - 1)
            table.move_cursor(row=target_row, column=target_col)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "matrix-filter":
            self.filter_query = event.value
            self.populate_table()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "matrix-filter":
            self.query_one(MatrixTable).focus()

    def get_selected_cell_info(self) -> tuple[str, str, str] | None:
        """Return (category, item_id, column_name) for current cursor position."""
        table = self.query_one(MatrixTable)
        if table.row_count == 0 or table.cursor_coordinate is None:
            return None
        if not table.is_valid_coordinate(table.cursor_coordinate):
            return None

        row_idx, col_idx = table.cursor_coordinate
        row_key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        col_name = COLUMNS[col_idx]

        meta = self.row_metadata.get(row_key)
        if not meta:
            return None

        cat_name, item_id = meta
        return cat_name, item_id, col_name
