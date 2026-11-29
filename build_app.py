#!/usr/bin/env python3
"""Build a native desktop bundle for the current operating system."""

from __future__ import annotations

import importlib.util
import platform
import subprocess
import sys
import tempfile
import tkinter
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def main() -> int:
    if importlib.util.find_spec("PyInstaller") is None:
        print(
            "PyInstaller is required. Install build dependencies with:\n"
            "  python3 -m pip install -r requirements-build.txt",
            file=sys.stderr,
        )
        return 1

    system = platform.system()
    if system not in {"Darwin", "Windows", "Linux"}:
        print(f"Unsupported desktop platform: {system}", file=sys.stderr)
        return 1
    if system == "Darwin" and (tkinter.TclVersion < 8.6 or tkinter.TkVersion < 8.6):
        print(
            "The macOS system Tcl/Tk 8.5 runtime is deprecated. "
            "Use a Python distribution bundled with Tcl/Tk 8.6 or newer "
            "(for example, Python 3.14 from python.org) to build DeviceGlance.",
            file=sys.stderr,
        )
        return 1

    with tempfile.TemporaryDirectory(prefix="deviceglance-build-") as build_directory:
        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--windowed",
            "--name",
            "DeviceGlance",
            "--distpath",
            str(ROOT / "dist"),
            "--workpath",
            build_directory,
            "--specpath",
            build_directory,
            str(ROOT / "DeviceGlance.py"),
        ]
        if system in {"Windows", "Linux"}:
            command.insert(4, "--onefile")
        subprocess.run(command, cwd=ROOT, check=True)

    output_name = "DeviceGlance.app" if system == "Darwin" else "DeviceGlance.exe" if system == "Windows" else "DeviceGlance"
    output = ROOT / "dist" / output_name
    print(f"\nBuilt desktop app for {system}: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
