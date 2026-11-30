# agent-hub

A single-source-of-truth canonical dotfiles manager, compiler, headless CLI, and Textual TUI for AI coding agents (**Claude Code**, **Codex CLI**, and **Antigravity**).

---

## Features

- **Single Source of Truth:** Manage skills, rules, and MCP servers once in canonical directories (`catalog/skills/`, `catalog/rules/`, `catalog/mcps/`).
- **Deterministic Inheritance:** All agents inherit from a shared `profiles/base.toml` with deterministic set arithmetic `(base.enable ∪ agent.add) \ agent.remove` and deep-merging per-agent `[mcps.override.<id>]`.
- **Managed Fenced Blocks with Live Sync Detection:** Rules are compiled into native markdown files (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.gemini/GEMINI.md`) inside comment-fenced blocks. Custom user notes outside the fences are preserved, and the TUI/CLI alerts you whenever target files on disk drift from the canonical definitions.
- **Non-Destructive Target Merging:**
  - `~/.codex/config.toml`: Merged with `tomlkit` preserving existing comments, formatting, and unrelated tables.
  - `~/.claude.json` / `mcp_config.json`: Merges `mcpServers` while preserving top-level telemetry, theme, and unmanaged keys.
- **Lockfile & Safe Orphan Pruning:** `state/lock.json` tracks deployed symlinks and MCP IDs, safely removing stale items when toggled off while protecting user-created files with conflict detection.
- **Smart Env Resolution:** Adapters preserve `${VAR}` runtime interpolation where supported (Claude Code, Antigravity) and resolve literal values from `.env`/`os.environ` where required (Codex), overridable per agent profile.
- **Interactive TUI:** Full keyboard-driven terminal UI built with Textual featuring a 2D matrix view, inspector drawer, `$EDITOR` suspension, live fuzzy search, and diff/dry-run modal.
- **Git Hook Ready:** Headless `agent-hub doctor`, `agent-hub diff`, and `agent-hub sync` commands for automated CI and Git `post-merge` hooks.

---

## Directory Architecture

```text
~/.dotfiles/agent-hub/
├── catalog/
│   ├── skills/
│   │   ├── git-commit/          # Contains SKILL.md + optional scripts/assets
│   │   └── sql-optimizer/
│   ├── rules/
│   │   ├── global-style.md
│   │   └── security-checks.md
│   └── mcps/
│       ├── github.toml          # Canonical MCP definition
│       └── postgres.toml
├── profiles/
│   ├── base.toml                # Default enabled items for all agents
│   ├── claude.toml              # Claude Code overrides
│   ├── codex.toml               # Codex CLI overrides
│   └── antigravity.toml         # Antigravity overrides
├── state/
│   └── lock.json                # Tracks managed symlinks/files for safe cleanup
└── .env                         # Optional local environment variables
```

---

## Installation

```bash
# Clone or place in your dotfiles
cd /path/to/agent-config-mgr

# Install in editable mode or via uv / pipx
pip install -e .
# Or with pipx
pipx install .
```

---

## CLI Usage

### Initialize a new Hub
```bash
agent-hub init --dir ~/.dotfiles/agent-hub
```

### Check Status & Fenced Rules Sync
```bash
agent-hub status
```
Displays:
- Summary table with resource counts and fenced rules sync status (`in_sync`, `drifted`, `missing`)
- 2D Canonical Matrix View: `[✓]` inherited, `[+]` added, `[-]` removed, `[ ]` disabled, `*` overridden.

### Preview Changes (Diff)
```bash
agent-hub diff
```

### Apply Changes (Sync)
```bash
# Standard sync
agent-hub sync

# Dry-run
agent-hub sync --dry-run

# Force overwrite if an unmanaged file conflicts
agent-hub sync --force
```

### Diagnostics & Validation (Doctor)
```bash
agent-hub doctor
```
Validates:
- Skill directory schemas (`SKILL.md`)
- MCP TOML syntax and transport parameters
- Required environment variable references (`${VAR}`)
- Required executable binaries in `$PATH` (`npx`, `python3`, etc.)
- Broken symlinks across agent home directories

---

## Interactive TUI

Launch the TUI with:
```bash
agent-hub
# or
agent-hub tui
```

### Keybindings

| Key | Action |
| :--- | :--- |
| `Space` | Cycle cell state (`inherit -> remove -> inherit` or `disabled -> add -> disabled`) |
| `e` | Open canonical resource or profile TOML in `$EDITOR` (`vim`, `nano`, etc.) |
| `/` | Focus search / filter bar |
| `d` | Open Diff & Dry-Run preview modal |
| `s` | Save dirty profile TOMLs and execute Sync |
| `r` | Reload catalog and profiles from disk |
| `q` | Quit TUI |

---

## Git `post-merge` Hook Integration

To automatically sync changes whenever you pull your dotfiles repo:

Add to `.git/hooks/post-merge` inside your dotfiles repository:

```bash
#!/usr/bin/env bash
echo "Running agent-hub sync..."
agent-hub sync --hub-dir "$HOME/.dotfiles/agent-hub"
```

Make it executable:
```bash
chmod +x .git/hooks/post-merge
```
