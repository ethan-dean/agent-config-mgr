# agent-hub

A single-source-of-truth canonical dotfiles manager, compiler, headless CLI, and Textual TUI for AI coding agents (**Claude Code**, **Codex CLI**, and **Antigravity**).

---

## Features

- **Single Source of Truth:** Manage skills, rules, MCP servers, and plugin bundles once in canonical directories (`catalog/skills/`, `catalog/rules/`, `catalog/mcps/`, `catalog/plugins/`).
- **External Git & Local Sources (`catalog/sources.toml`):** Reference skills, rules, MCPs, or plugins directly from public Git repositories (`source = "https://github.com/..."`) or local paths (`source = "~/work/..."`). Remote repos are fetched into a git-ignored cache (`state/cache/`) and stay staged until you run `agent-hub sync`.
- **Cross-Agent Plugin Bundles:** Author or import plugins (`plugin.json` / `.claude-plugin/plugin.json`) bundling `skills/`, `rules/`, and `mcps/` (with `${CLAUDE_PLUGIN_ROOT}` / `${PLUGIN_ROOT}` expansion) and compile them uniformly across Claude Code, Codex CLI, and Antigravity.
- **Deterministic Inheritance:** All agents inherit from a shared `profiles/base.toml` with deterministic set arithmetic `(base.enable ∪ agent.add) \ agent.remove` and deep-merging per-agent `[mcps.override.<id>]`.
- **Managed Fenced Blocks with Live Sync Detection:** Rules are compiled into native markdown files (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.gemini/GEMINI.md`) inside comment-fenced blocks. Custom user notes outside the fences are preserved, and the TUI/CLI alerts you whenever target files on disk drift from the canonical definitions.
- **Non-Destructive Target Merging:**
  - `~/.codex/config.toml`: Merged with `tomlkit` preserving existing comments, formatting, and unrelated tables.
  - `~/.claude.json` / `mcp_config.json`: Merges `mcpServers` while preserving top-level telemetry, theme, and unmanaged keys.
- **Lockfile & Safe Orphan Pruning:** `state/lock.json` tracks deployed symlinks and MCP IDs, safely removing stale items when toggled off while protecting user-created files with conflict detection.
- **Smart Env Resolution:** Adapters preserve `${VAR}` runtime interpolation where supported (Claude Code, Antigravity) and resolve literal values from `.env`/`os.environ` where required (Codex), overridable via `env_mode = "preserve" | "resolve"` in an agent's profile.
- **Interactive TUI:** Full keyboard-driven terminal UI built with Textual featuring a 2D matrix view (`hjkl` + arrow navigation), inspector drawer, remote `fetch`, `$EDITOR` suspension, live search, and diff/dry-run modal.
- **Git Hook Ready:** Headless `agent-hub doctor`, `agent-hub diff`, and `agent-hub sync` commands for automated CI and Git `post-merge` hooks.

---

## Directory Architecture

```text
~/.dotfiles/agent-hub/   (or ~/.config/agent-hub/)
├── catalog/
│   ├── skills/
│   │   ├── git-commit/          # Contains SKILL.md + optional scripts/assets
│   │   └── sql-optimizer/
│   ├── rules/
│   │   ├── global-style.md
│   │   └── security-checks.md
│   ├── mcps/
│   │   ├── github.toml          # Canonical MCP definition
│   │   └── postgres.toml
│   ├── plugins/
│   │   └── deploy-kit/          # Plugin bundle (plugin.json, skills/, rules/, .mcp.json)
│   └── sources.toml             # Optional external Git / local source entries
├── profiles/
│   ├── base.toml                # Default enabled items for all agents
│   ├── claude.toml              # Claude Code overrides
│   ├── codex.toml               # Codex CLI overrides
│   └── antigravity.toml         # Antigravity overrides
├── state/
│   ├── cache/                   # Git-ignored cache for remote sources
│   └── lock.json                # Tracks managed symlinks/files for safe cleanup
└── .env                         # Optional local environment variables
```

---

## Installation

```bash
cd /path/to/agent-config-mgr

# Install in editable mode
pip install -e .
```

If `agent-hub` isn't on your `$PATH`, symlink it into `~/.local/bin`:
```bash
mkdir -p ~/.local/bin
ln -sf /path/to/agent-config-mgr/.venv/bin/agent-hub ~/.local/bin/agent-hub
```

---

## External Sources (`catalog/sources.toml`)

Reference third-party or shared resources without copying them manually into your dotfiles:

```toml
# GitHub tree/blob URLs are auto-parsed into repo + ref + path
[[rules]]
id = "react-style"
source = "https://github.com/org/awesome-rules/blob/main/rules/react.md"

[[skills]]
id = "rust-analyzer"
source = "https://github.com/org/agent-skills.git"
path = "skills/rust-analyzer"
ref = "main"

[[plugins]]
id = "deploy-tools"
source = "https://github.com/org/claude-plugins.git"
path = "plugins/deploy-tools"

# Local paths are read live from disk
[[rules]]
id = "local-team-rules"
source = "~/work/team-rules.md"
```

Fetch updates into `state/cache/` (changes are not applied to agents until `agent-hub sync`):
```bash
agent-hub fetch react-style      # Fetch a single remote source
agent-hub fetch --all            # Fetch all remote sources
```

---

## CLI Usage

### Initialize or Remove a Hub
```bash
# Scaffold starter skills, rules, MCPs, plugin bundle, and sources.toml
agent-hub init --dir ~/.config/agent-hub

# Remove an initialized hub (use --prune to also clean deployed agent targets)
agent-hub uninit --dir ~/.config/agent-hub
agent-hub uninit --dir ~/.config/agent-hub --prune --yes
```

### Check Status & Fenced Rules Sync
```bash
agent-hub status
```
Displays:
- Summary table with resource counts (Skills, Rules, MCPs, Plugins) and fenced rules sync status (`in_sync`, `drifted`, `missing_file`).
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
- External source cache/path availability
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
agent-hub tui --hub-dir ~/.config/agent-hub
```

### Keybindings

| Key | Action |
| :--- | :--- |
| `Arrows` / `hjkl` | Navigate matrix cells |
| `Space` | Cycle cell state (`inherit -> remove -> inherit` or `disabled -> add -> disabled`) |
| `f` | Fetch/pull remote Git source for the selected skill/rule/MCP/plugin into `state/cache/` |
| `e` | Open canonical resource, `sources.toml`, or profile TOML in `$EDITOR` |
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
agent-hub sync --hub-dir "$HOME/.config/agent-hub"
```

Make it executable:
```bash
chmod +x .git/hooks/post-merge
```
