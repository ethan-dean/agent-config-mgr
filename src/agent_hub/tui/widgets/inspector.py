"""Inspector drawer showing resolved resource configuration and drift details."""

import json
from pathlib import Path
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Static

from agent_hub.adapters.codex import mcp_to_toml_table
import tomlkit
from agent_hub.adapters.base import mcp_to_standard_dict
from agent_hub.tui.profile_manager import ProfileManager


class InspectorDrawer(Static):
    """Drawer displaying detailed inspector preview for selected cell."""

    def __init__(self, manager: ProfileManager, **kwargs):
        super().__init__(**kwargs)
        self.manager = manager
        self.current_cat: str = ""
        self.current_id: str = ""
        self.current_col: str = ""

    def update_cell(self, category: str, item_id: str, col_name: str) -> None:
        """Update inspector view for selected row and column."""
        self.current_cat = category
        self.current_id = item_id
        self.current_col = col_name
        self.refresh_content()

    def refresh_content(self) -> None:
        if not self.current_id:
            self.update(Panel(Text("No item selected.", style="dim"), title="Inspector"))
            return

        cat_key = self.current_cat.lower()
        item_id = self.current_id
        col = self.current_col
        lines: list[Text] = []

        # 1. Header info
        title_text = f"Inspector: {self.current_cat} / {item_id}"
        lines.append(Text(f"Resource: {item_id}", style="bold white"))
        lines.append(Text(f"Type: {self.current_cat}", style="cyan"))

        # Catalog description and source info
        catalog = self.manager.catalog
        item_obj = None
        if cat_key == "skills" and item_id in catalog.skills:
            item_obj = catalog.skills[item_id]
            if item_obj.description:
                lines.append(Text(f"Description: {item_obj.description}", style="italic"))
            lines.append(Text(f"Path: {item_obj.path}", style="dim"))
        elif cat_key == "rules" and item_id in catalog.rules:
            item_obj = catalog.rules[item_id]
            if item_obj.description:
                lines.append(Text(f"Description: {item_obj.description}", style="italic"))
            lines.append(Text(f"Path: {item_obj.path}", style="dim"))
        elif cat_key == "mcps" and item_id in catalog.mcps:
            item_obj = catalog.mcps[item_id]
            if item_obj.description:
                lines.append(Text(f"Description: {item_obj.description}", style="italic"))
            lines.append(Text(f"Transport: {item_obj.transport}", style="green"))
        elif cat_key == "plugins" and item_id in catalog.plugins:
            item_obj = catalog.plugins[item_id]
            if item_obj.name and item_obj.name != item_id:
                lines.append(Text(f"Name: {item_obj.name}", style="bold"))
            if item_obj.version:
                lines.append(Text(f"Version: {item_obj.version}", style="dim"))
            if item_obj.description:
                lines.append(Text(f"Description: {item_obj.description}", style="italic"))
            lines.append(Text(f"Path: {item_obj.path}", style="dim"))
            bundle_summary = (
                f"Bundles: {len(item_obj.skills)} skills, "
                f"{len(item_obj.rules)} rules, "
                f"{len(item_obj.mcps)} MCPs"
            )
            lines.append(Text(bundle_summary, style="green"))
            if item_obj.unsupported_extras:
                lines.append(
                    Text(
                        f"Extras (not cross-compiled): {', '.join(item_obj.unsupported_extras)}",
                        style="yellow",
                    )
                )

        if item_obj is not None:
            s_info = item_obj.source_info
            if s_info.kind == "git":
                ref_str = f" @ {s_info.commit or s_info.ref or 'HEAD'}"
                lines.append(Text(f"Origin: git ({s_info.source}{ref_str})", style="cyan"))
                if s_info.subpath:
                    lines.append(Text(f"Subpath: {s_info.subpath}", style="dim"))
                if not s_info.cached:
                    lines.append(Text("Status: Not fetched yet — press 'f' to fetch", style="bold yellow"))
                else:
                    lines.append(Text("Press 'f' to pull latest remote changes into cache", style="yellow"))
            elif s_info.kind == "local":
                lines.append(Text(f"Origin: local ({s_info.source})", style="cyan"))
                if not s_info.cached:
                    lines.append(Text("Status: Local source path missing!", style="bold red"))

        lines.append(Text("─" * 40, style="dim"))

        # 2. Column specific info
        if col in ("Type", "Resource"):
            lines.append(Text("Press 'e' to edit canonical definition in $EDITOR", style="yellow"))
        elif col == "Base":
            base_section = getattr(self.manager.base_profile, cat_key, None)
            in_base = item_id in (base_section.enable if base_section else [])
            status_str = "Enabled in Base [✓]" if in_base else "Disabled in Base [ ]"
            lines.append(Text(f"Base Profile Status: {status_str}", style="bold green" if in_base else "dim"))
            lines.append(Text("Press 'Space' to toggle in base profile", style="yellow"))
            lines.append(Text("Press 'e' to edit profiles/base.toml", style="yellow"))
        else:
            agent_name = col.lower()
            resolved = self.manager.resolved_hub.agents.get(agent_name) if self.manager.resolved_hub else None
            cell = resolved.provenance.get(cat_key, {}).get(item_id) if resolved else None

            glyph = cell.glyph if cell else "[ ]"
            status_desc = {
                "[✓]": "Inherited from Base",
                "[+]": "Explicitly added by agent",
                "[-]": "Explicitly removed by agent",
                "[ ]": "Disabled",
            }.get(glyph.replace("*", ""), "Unknown")

            lines.append(Text(f"Agent: {col}", style="bold magenta"))
            lines.append(Text(f"State: {glyph} {status_desc}", style="bold"))
            if cell and cell.has_override:
                lines.append(Text("Overrides: Active (tweaked in profile)", style="bold yellow"))

            lines.append(Text("─" * 40, style="dim"))

            # Fenced rules sync status
            if cat_key == "rules":
                fenced_stat = self.manager.get_fenced_status(agent_name)
                sync_label = fenced_stat.get("status", "unknown")
                is_sync = fenced_stat.get("in_sync", False)
                sync_style = "bold green" if is_sync else "bold yellow"
                lines.append(Text(f"Fenced Block on Disk: {sync_label}", style=sync_style))
                lines.append(Text(f"Target: {fenced_stat.get('file_path')}", style="dim"))

            # Native adapter preview
            lines.append(Text(f"Compiled Native Preview ({agent_name}):", style="bold"))
            if cat_key == "mcps":
                mcp_resolved = resolved.mcps.get(item_id) if resolved else None
                if mcp_resolved:
                    if agent_name == "codex":
                        tbl = mcp_to_toml_table(mcp_resolved)
                        doc = tomlkit.document()
                        doc[f"mcp_servers.{item_id}"] = tbl
                        preview_str = tomlkit.dumps(doc)
                    else:
                        mcp_dict = {item_id: mcp_to_standard_dict(mcp_resolved)}
                        preview_str = json.dumps(mcp_dict, indent=2)
                    lines.append(Text(preview_str, style="cyan"))
                else:
                    lines.append(Text("(MCP not active for this agent)", style="dim"))
            elif cat_key == "skills":
                if item_id in (resolved.skills if resolved else []):
                    lines.append(Text(f"Symlink -> ~/.{agent_name}/skills/{item_id}", style="green"))
                else:
                    lines.append(Text("(Skill not active for this agent)", style="dim"))
            elif cat_key == "rules":
                if item_id in (resolved.rules if resolved else []):
                    lines.append(Text("Included in managed fenced rules block", style="green"))
                else:
                    lines.append(Text("(Rule not active for this agent)", style="dim"))
            elif cat_key == "plugins":
                if item_id in (resolved.plugins if resolved else []):
                    plugin = catalog.plugins.get(item_id)
                    if plugin:
                        if plugin.skills:
                            lines.append(Text(f"Skills: {', '.join(plugin.skills.keys())}", style="green"))
                        if plugin.rules:
                            lines.append(Text(f"Rules: {', '.join(plugin.rules.keys())}", style="green"))
                        if plugin.mcps:
                            lines.append(Text(f"MCPs: {', '.join(plugin.mcps.keys())}", style="green"))
                else:
                    lines.append(Text("(Plugin not active for this agent)", style="dim"))

            lines.append(Text("─" * 40, style="dim"))
            lines.append(Text("Keybindings:", style="bold"))
            lines.append(Text("  [Space] Cycle state", style="yellow"))
            lines.append(Text(f"  [e] Edit profiles/{agent_name}.toml in $EDITOR", style="yellow"))

        rendered_text = Text("\n").join(lines)
        self.update(Panel(rendered_text, title=title_text, border_style="blue"))
