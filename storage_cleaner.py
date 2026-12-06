"""Preview and clear user-scoped application cache folders."""

from __future__ import annotations

import os
import platform
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CacheFolder:
    name: str
    path: Path
    size_bytes: int


def cache_roots(system: str | None = None, home: Path | None = None) -> list[Path]:
    system = system or platform.system()
    home = home or Path.home()
    if system == "Darwin":
        roots = [home / "Library" / "Caches"]
    elif system == "Linux":
        roots = [Path(os.environ.get("XDG_CACHE_HOME", home / ".cache"))]
    elif system == "Windows":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if not local_app_data:
            return []
        local = Path(local_app_data)
        roots = [
            local / "Google" / "Chrome" / "User Data" / "Default" / "Cache",
            local / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache",
            local / "Microsoft" / "Windows" / "INetCache",
        ]
        packages = local / "Packages"
        if packages.is_dir() and not _is_link_or_reparse(packages):
            try:
                roots.extend(
                    package / "LocalCache"
                    for package in packages.iterdir()
                    if not _is_link_or_reparse(package)
                    and (package / "LocalCache").is_dir()
                    and not _is_link_or_reparse(package / "LocalCache")
                )
            except OSError:
                pass
    else:
        return []
    return [
        root for root in roots
        if root.is_dir() and not _is_link_or_reparse(root)
    ]


def format_size(size_bytes: int) -> str:
    value = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _is_link_or_reparse(path: Path) -> bool:
    try:
        info = os.stat(path, follow_symlinks=False)
    except OSError:
        return True
    reparse_point = getattr(info, "st_file_attributes", 0) & 0x400
    return path.is_symlink() or bool(reparse_point)


def _directory_size(path: Path) -> int:
    total = 0
    try:
        for root, directories, files in os.walk(path, followlinks=False):
            root_path = Path(root)
            directories[:] = [
                name for name in directories
                if not _is_link_or_reparse(root_path / name)
            ]
            for name in files:
                file_path = root_path / name
                try:
                    if not _is_link_or_reparse(file_path):
                        total += os.stat(file_path, follow_symlinks=False).st_size
                except OSError:
                    continue
    except OSError:
        return total
    return total


def scan_cache_folders(
    roots: list[Path] | None = None,
) -> list[CacheFolder]:
    folders: list[CacheFolder] = []
    for root in roots if roots is not None else cache_roots():
        if not root.is_dir() or _is_link_or_reparse(root):
            continue
        try:
            children = sorted(root.iterdir(), key=lambda item: item.name.casefold())
        except OSError:
            continue
        for child in children:
            if _is_link_or_reparse(child) or not child.is_dir():
                continue
            size = _directory_size(child)
            if size:
                folders.append(CacheFolder(child.name, child, size))
    return sorted(folders, key=lambda item: item.size_bytes, reverse=True)


def _remove_contents(path: Path) -> tuple[int, list[str]]:
    removed_bytes = 0
    errors: list[str] = []
    try:
        children = list(path.iterdir())
    except OSError as exc:
        return 0, [str(exc)]

    for child in children:
        if _is_link_or_reparse(child):
            continue
        try:
            if child.is_dir():
                size = _directory_size(child)
                shutil.rmtree(child)
                removed_bytes += size
            else:
                size = os.stat(child, follow_symlinks=False).st_size
                child.unlink()
                removed_bytes += size
        except OSError as exc:
            errors.append(f"{child.name}: {exc}")
    return removed_bytes, errors


def clear_cache_folders(
    selected: list[CacheFolder],
    roots: list[Path] | None = None,
) -> tuple[int, list[str]]:
    allowed_roots = roots if roots is not None else cache_roots()
    allowed = {
        root.resolve()
        for root in allowed_roots
        if root.is_dir() and not _is_link_or_reparse(root)
    }
    total_removed = 0
    errors: list[str] = []
    for folder in selected:
        path = folder.path
        if (
            path.parent.resolve() not in allowed
            or _is_link_or_reparse(path)
            or not path.is_dir()
        ):
            errors.append(f"{folder.name}: cache location changed; skipped")
            continue
        removed, folder_errors = _remove_contents(path)
        total_removed += removed
        errors.extend(f"{folder.name}/{error}" for error in folder_errors)
    return total_removed, errors
