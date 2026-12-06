"""Local SQLite storage for explicitly saved DeviceGlance snapshots."""

from __future__ import annotations

import os
import platform
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator


@dataclass(frozen=True)
class SavedSnapshot:
    snapshot_id: int
    saved_at: str
    device_model: str


def database_path() -> Path:
    system = platform.system()
    if system == "Windows":
        root = os.environ.get("LOCALAPPDATA")
        base = Path(root) if root else Path.home() / "AppData" / "Local"
    elif system == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        root = os.environ.get("XDG_DATA_HOME")
        base = (
            Path(root)
            if root and Path(root).is_absolute()
            else Path.home() / ".local" / "share"
        )
    return base / "DeviceGlance" / "snapshots.sqlite3"


@contextmanager
def _database(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    connection = sqlite3.connect(path, timeout=5)
    try:
        if os.name != "nt":
            os.chmod(path, 0o600)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS snapshots (
                snapshot_id INTEGER PRIMARY KEY,
                saved_at TEXT NOT NULL,
                device_model TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS snapshot_fields (
                snapshot_id INTEGER NOT NULL REFERENCES snapshots(snapshot_id)
                    ON DELETE CASCADE,
                field_name TEXT NOT NULL,
                field_value TEXT NOT NULL,
                PRIMARY KEY (snapshot_id, field_name)
            );
            """
        )
        with connection:
            yield connection
    finally:
        connection.close()


def save_snapshot(
    report: Mapping[str, str],
    path: Path | None = None,
) -> int:
    if not report or any(
        not isinstance(key, str)
        or not isinstance(value, str)
        for key, value in report.items()
    ):
        raise ValueError("A snapshot must contain string field names and values.")

    target = path or database_path()
    saved_at = datetime.now().astimezone().isoformat(timespec="seconds")
    device_model = report.get("Device model", "Unknown device")
    with _database(target) as connection:
        cursor = connection.execute(
            "INSERT INTO snapshots (saved_at, device_model) VALUES (?, ?)",
            (saved_at, device_model),
        )
        snapshot_id = cursor.lastrowid
        if snapshot_id is None:
            raise sqlite3.DatabaseError("SQLite did not return a snapshot identifier.")
        connection.executemany(
            """
            INSERT INTO snapshot_fields (snapshot_id, field_name, field_value)
            VALUES (?, ?, ?)
            """,
            (
                (snapshot_id, field_name, field_value)
                for field_name, field_value in report.items()
            ),
        )
    return snapshot_id


def list_snapshots(path: Path | None = None) -> list[SavedSnapshot]:
    target = path or database_path()
    if not target.is_file():
        return []
    with _database(target) as connection:
        rows = connection.execute(
            """
            SELECT snapshot_id, saved_at, device_model
            FROM snapshots
            ORDER BY snapshot_id DESC
            """
        ).fetchall()
    return [
        SavedSnapshot(snapshot_id, saved_at, device_model)
        for snapshot_id, saved_at, device_model in rows
    ]


def load_snapshot(
    snapshot_id: int,
    path: Path | None = None,
) -> dict[str, str] | None:
    target = path or database_path()
    if not target.is_file():
        return None
    with _database(target) as connection:
        rows = connection.execute(
            """
            SELECT field_name, field_value
            FROM snapshot_fields
            WHERE snapshot_id = ?
            ORDER BY field_name
            """,
            (snapshot_id,),
        ).fetchall()
    if not rows:
        return None
    return {field_name: field_value for field_name, field_value in rows}


def delete_snapshot(snapshot_id: int, path: Path | None = None) -> bool:
    target = path or database_path()
    if not target.is_file():
        return False
    with _database(target) as connection:
        cursor = connection.execute(
            "DELETE FROM snapshots WHERE snapshot_id = ?",
            (snapshot_id,),
        )
    return cursor.rowcount > 0
