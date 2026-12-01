"""Git and local source fetcher with git-ignored cache management."""

from dataclasses import dataclass
from pathlib import Path
import subprocess
import tomllib

from agent_hub.config import HubPaths
from agent_hub.models.sources import (
    SourceEntry,
    SourcesManifest,
    is_git_url,
    parse_git_source,
    repo_cache_key,
)


class FetchError(Exception):
    """Raised when fetching a remote source fails."""


@dataclass
class FetchResult:
    """Outcome of fetching a single source entry."""

    id: str
    category: str
    repo_url: str
    commit: str
    updated: bool
    cache_path: Path
    message: str


def load_sources_manifest(sources_file: Path) -> SourcesManifest:
    """Load catalog/sources.toml if present."""
    if not sources_file.is_file():
        return SourcesManifest()
    data = tomllib.loads(sources_file.read_text(encoding="utf-8"))
    return SourcesManifest(**data)


def _run_git(args: list[str], cwd: Path | None = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or f"git {' '.join(args)} failed"
        raise FetchError(err)
    return proc.stdout.strip()


def ensure_cache_gitignore(cache_dir: Path) -> None:
    """Ensure state/cache/ is git-ignored automatically."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    gitignore = cache_dir / ".gitignore"
    if not gitignore.is_file():
        gitignore.write_text("*\n!.gitignore\n", encoding="utf-8")


def get_cached_commit(repo_dir: Path) -> str | None:
    """Return HEAD commit SHA of a cached git repository, or None."""
    if not (repo_dir / ".git").exists():
        return None
    try:
        return _run_git(["rev-parse", "HEAD"], cwd=repo_dir)
    except FetchError:
        return None


def fetch_git_repo(repo_url: str, ref: str | None, cache_dir: Path) -> tuple[Path, str, bool]:
    """Clone or update a remote git repository inside cache_dir.

    Returns (repo_dir, commit_sha, changed).
    """
    ensure_cache_gitignore(cache_dir)
    key = repo_cache_key(repo_url, ref)
    repo_dir = cache_dir / key

    old_commit = get_cached_commit(repo_dir)

    if not (repo_dir / ".git").exists():
        if repo_dir.exists():
            # Clean incomplete directory if needed
            import shutil
            shutil.rmtree(repo_dir)

        clone_args = ["clone", "--depth", "1"]
        if ref:
            clone_args.extend(["--branch", ref])
        clone_args.extend([repo_url, str(repo_dir)])

        try:
            _run_git(clone_args)
        except FetchError:
            if ref:
                # Fallback for commit SHAs or refs not directly cloneable via --branch
                _run_git(["clone", repo_url, str(repo_dir)])
                _run_git(["checkout", ref], cwd=repo_dir)
            else:
                raise
    else:
        if ref:
            try:
                _run_git(["fetch", "--depth", "1", "origin", ref], cwd=repo_dir)
                _run_git(["reset", "--hard", "FETCH_HEAD"], cwd=repo_dir)
            except FetchError:
                _run_git(["fetch", "origin"], cwd=repo_dir)
                _run_git(["checkout", ref], cwd=repo_dir)
        else:
            _run_git(["fetch", "--depth", "1", "origin"], cwd=repo_dir)
            _run_git(["reset", "--hard", "FETCH_HEAD"], cwd=repo_dir)

    new_commit = get_cached_commit(repo_dir) or ""
    changed = old_commit != new_commit
    return repo_dir, new_commit, changed


def find_source_entry(manifest: SourcesManifest, item_id: str) -> tuple[str, SourceEntry] | None:
    """Find a SourceEntry by ID across skills, rules, mcps, and plugins."""
    for category, entries in (
        ("skills", manifest.skills),
        ("rules", manifest.rules),
        ("mcps", manifest.mcps),
        ("plugins", manifest.plugins),
    ):
        for entry in entries:
            if entry.id == item_id:
                return category, entry
    return None


def list_remote_entries(manifest: SourcesManifest) -> list[tuple[str, SourceEntry]]:
    """Return all (category, SourceEntry) pairs that reference Git URLs."""
    results: list[tuple[str, SourceEntry]] = []
    for category, entries in (
        ("skills", manifest.skills),
        ("rules", manifest.rules),
        ("mcps", manifest.mcps),
        ("plugins", manifest.plugins),
    ):
        for entry in entries:
            if is_git_url(entry.source):
                results.append((category, entry))
    return results


def fetch_source(hub_paths: HubPaths, item_id: str) -> FetchResult:
    """Fetch/update a single source entry by ID into state/cache/."""
    manifest = load_sources_manifest(hub_paths.sources_file)
    found = find_source_entry(manifest, item_id)
    if not found:
        raise FetchError(f"Source '{item_id}' not found in {hub_paths.sources_file}")

    category, entry = found
    if not is_git_url(entry.source):
        local_path = Path(entry.source).expanduser()
        return FetchResult(
            id=entry.id,
            category=category,
            repo_url=str(local_path),
            commit="local",
            updated=False,
            cache_path=local_path,
            message=f"'{entry.id}' is a local path ({local_path}); no remote fetch needed.",
        )

    repo_url, ref, _ = parse_git_source(entry.source, entry.ref, entry.path)
    repo_dir, commit, changed = fetch_git_repo(repo_url, ref, hub_paths.cache_dir)
    status_msg = "updated" if changed else "already up to date"
    return FetchResult(
        id=entry.id,
        category=category,
        repo_url=repo_url,
        commit=commit[:8] if commit else "",
        updated=changed,
        cache_path=repo_dir,
        message=f"Fetched '{entry.id}' ({status_msg} @ {commit[:8]})",
    )


def fetch_all_sources(hub_paths: HubPaths) -> list[FetchResult]:
    """Fetch/update all Git sources declared in catalog/sources.toml."""
    manifest = load_sources_manifest(hub_paths.sources_file)
    remotes = list_remote_entries(manifest)
    results: list[FetchResult] = []
    seen_repos: dict[tuple[str, str | None], tuple[Path, str, bool]] = {}

    for category, entry in remotes:
        repo_url, ref, _ = parse_git_source(entry.source, entry.ref, entry.path)
        repo_key = (repo_url, ref)
        if repo_key not in seen_repos:
            seen_repos[repo_key] = fetch_git_repo(repo_url, ref, hub_paths.cache_dir)
        repo_dir, commit, changed = seen_repos[repo_key]
        status_msg = "updated" if changed else "already up to date"
        results.append(
            FetchResult(
                id=entry.id,
                category=category,
                repo_url=repo_url,
                commit=commit[:8] if commit else "",
                updated=changed,
                cache_path=repo_dir,
                message=f"Fetched '{entry.id}' ({status_msg} @ {commit[:8]})",
            )
        )

    return results
