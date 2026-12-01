"""Models and URL/path helpers for external catalog sources."""

import hashlib
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field

GITHUB_WEB_RE = re.compile(
    r"^https?://github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/(?:tree|blob)/(?P<ref>[^/]+)(?:/(?P<subpath>.+))?$"
)


def is_git_url(source: str) -> bool:
    """Return True if source looks like a Git repository URL."""
    s = source.strip()
    return s.startswith(("https://", "http://", "ssh://", "git://", "git@", "file://")) or s.endswith(".git")


def parse_git_source(
    source: str,
    explicit_ref: str | None = None,
    explicit_path: str | None = None,
) -> tuple[str, str | None, str | None]:
    """Normalize a Git source URL, supporting GitHub /tree/<ref>/<path> and /blob/<ref>/<path> URLs.

    Returns (repo_url, ref, subpath).
    """
    s = source.strip()
    match = GITHUB_WEB_RE.match(s)
    if match:
        owner = match.group("owner")
        repo = match.group("repo")
        repo_url = f"https://github.com/{owner}/{repo}.git"
        ref = explicit_ref or match.group("ref")
        subpath = explicit_path or match.group("subpath")
        return repo_url, ref, subpath

    return s, explicit_ref, explicit_path


def repo_cache_key(repo_url: str, ref: str | None = None) -> str:
    """Deterministic filesystem-safe cache directory name for a repo + ref."""
    parsed = urlparse(repo_url)
    raw_name = Path(parsed.path or repo_url).stem or "repo"
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", raw_name).strip("-") or "repo"
    digest = hashlib.sha256(f"{repo_url}@{ref or ''}".encode("utf-8")).hexdigest()[:10]
    return f"{slug}-{digest}"


class SourceInfo(BaseModel):
    """Runtime provenance metadata attached to loaded catalog items."""

    kind: Literal["catalog", "local", "git"] = "catalog"
    source: str | None = None
    ref: str | None = None
    subpath: str | None = None
    cached: bool = True
    commit: str | None = None


class SourceEntry(BaseModel):
    """A single entry in catalog/sources.toml."""

    id: str
    source: str
    path: str | None = None
    ref: str | None = None
    description: str = ""


class SourcesManifest(BaseModel):
    """Manifest loaded from catalog/sources.toml."""

    skills: list[SourceEntry] = Field(default_factory=list)
    rules: list[SourceEntry] = Field(default_factory=list)
    mcps: list[SourceEntry] = Field(default_factory=list)
    plugins: list[SourceEntry] = Field(default_factory=list)
