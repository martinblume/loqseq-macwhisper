#!/usr/bin/env python3
"""Install or remove the current user's MacWhisper Logseq LaunchAgent."""

from __future__ import annotations

import argparse
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path


LABEL = "com.local.macwhisper-logseq-importer"
ROOT = Path(__file__).resolve().parent
PROGRAM = ROOT / "macwhisper_logseq_importer.py"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG_DIR = Path.home() / "Library" / "Logs"
DOMAIN = f"gui/{os.getuid()}"


def launchctl(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["/bin/launchctl", *args], check=check, text=True, capture_output=True)


def build_plist(export_dir: Path, graph_dir: Path, python_executable: str = sys.executable) -> dict:
    export_path = export_dir.expanduser().resolve()
    graph_path = graph_dir.expanduser().resolve()
    return {
        "Label": LABEL,
        "ProgramArguments": [
            python_executable,
            str(PROGRAM),
            "--export-dir",
            str(export_path),
            "--graph-dir",
            str(graph_path),
        ],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "StartInterval": 30,
        "StandardOutPath": str(LOG_DIR / "MacWhisperLogseqImporter.log"),
        "StandardErrorPath": str(LOG_DIR / "MacWhisperLogseqImporter.err"),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
    }


def install(export_dir: Path, graph_dir: Path) -> None:
    if not PROGRAM.is_file():
        raise FileNotFoundError(PROGRAM)
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    plist = build_plist(export_dir, graph_dir)
    fd, temp_name = tempfile.mkstemp(prefix=f".{LABEL}-", suffix=".plist", dir=PLIST_PATH.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            plistlib.dump(plist, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o644)
        os.replace(temp_name, PLIST_PATH)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

    launchctl("bootout", DOMAIN, str(PLIST_PATH), check=False)
    launchctl("bootstrap", DOMAIN, str(PLIST_PATH))
    print(f"Installed and loaded {PLIST_PATH}")
    print(f"Log: {LOG_DIR / 'MacWhisperLogseqImporter.log'}")
    print(f"Errors: {LOG_DIR / 'MacWhisperLogseqImporter.err'}")


def uninstall() -> None:
    launchctl("bootout", DOMAIN, str(PLIST_PATH), check=False)
    if PLIST_PATH.exists():
        PLIST_PATH.unlink()
    print(f"Uninstalled {LABEL}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true", help="unload and remove the LaunchAgent")
    parser.add_argument(
        "--export-dir", type=Path,
        default=Path.home() / "Documents" / "mac-whisper-transcripts",
        help="MacWhisper export folder (default: ~/Documents/mac-whisper-transcripts)",
    )
    parser.add_argument(
        "--graph-dir", type=Path,
        default=Path.home() / "Documents" / "logseq",
        help="Logseq graph folder containing pages/ and journals/ (default: ~/Documents/logseq)",
    )
    args = parser.parse_args()
    try:
        uninstall() if args.uninstall else install(args.export_dir, args.graph_dir)
        return 0
    except Exception as error:
        print(f"LaunchAgent setup failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
