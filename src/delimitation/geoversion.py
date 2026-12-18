"""Corrected geography versions (e.g. "geo2"): silver tables rebuilt with the fixes listed in config
`boundary_corrections`, written to data/silver/<version>/ so the original silver tables (and every run and page
built on them) stay exactly as they are. Raw (bronze) files are never edited (golden rule 9).

A scenario opts in with `geo: <version>`. Readers use `SilverDir`: `silver / "graph_nodes.parquet"` gives the
version's copy when it exists and the main silver file otherwise (tables the fixes do not touch, e.g. the census
tables, are shared).
"""
from __future__ import annotations

from pathlib import Path


class SilverDir:
    """Path-like view of data/silver for one geography version (None = the original tables)."""

    def __init__(self, base: Path, version: str | None = None):
        self.base, self.version = Path(base), (version or None)

    def __truediv__(self, name: str) -> Path:
        if self.version:
            p = self.base / self.version / name
            if p.exists() or not (self.base / name).exists():
                return p
        return self.base / name

    def out(self, name: str) -> Path:
        """Where a builder writes `name` for this version."""
        d = self.base / self.version if self.version else self.base
        d.mkdir(parents=True, exist_ok=True)
        return d / name

    def __fspath__(self) -> str:          # os.fspath(silver) -> the version folder (or the main folder)
        return str(self.base / self.version if self.version else self.base)

    def __repr__(self) -> str:
        return f"SilverDir({self.base}, {self.version!r})"


def silver_dir(data_dir: Path, scenario: dict | None = None, version: str | None = None) -> SilverDir:
    return SilverDir(Path(data_dir) / "silver", version or (scenario or {}).get("geo"))


def corrections(cfg, version: str | None) -> dict:
    """The fixes for one version from config `boundary_corrections` ({} for the original tables)."""
    if not version:
        return {}
    allv = cfg.rule("boundary_corrections") if "boundary_corrections" in cfg.rules else {}
    if version not in allv:
        raise ValueError(f"No boundary_corrections for geography version '{version}' in config")
    return allv[version] or {}
