#!/usr/bin/env python3
"""Render macOS launchd templates for the current user and checkout."""
from __future__ import annotations

import argparse
import plistlib
import pwd
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def render(template: Path, output: Path, user: str, python: str) -> None:
    home = pwd.getpwnam(user).pw_dir
    values = {"__USER__": user, "__HOME__": home, "__APP_DIR__": str(BASE_DIR), "__PYTHON__": python}

    def fill(value):
        if isinstance(value, str):
            for key, replacement in values.items():
                value = value.replace(key, replacement)
            return value
        if isinstance(value, list):
            return [fill(v) for v in value]
        if isinstance(value, dict):
            return {k: fill(v) for k, v in value.items()}
        return value

    with template.open("rb") as f:
        data = plistlib.load(f)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as f:
        plistlib.dump(fill(data), f)


def main() -> None:
    import getpass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("agent", "daemon"), default="agent")
    parser.add_argument("--user", default=None, help="macOS user that will run the service")
    parser.add_argument("--output-dir", type=Path, default=BASE_DIR / "data" / "launchd")
    parser.add_argument("--python", default=None, help="Python interpreter (3.9 or newer)")
    args = parser.parse_args()
    user = args.user or getpass.getuser()
    if user == "root":
        parser.error("specify a non-root account with --user")
    python = args.python or sys.executable
    suffix = ".agent.plist" if args.mode == "agent" else ".plist"
    home = Path(pwd.getpwnam(user).pw_dir)
    outdir = home / "Library" / "LaunchAgents" if args.mode == "agent" and args.output_dir == BASE_DIR / "data" / "launchd" else args.output_dir
    for service in ("dashboard", "llm-probe"):
        label = "local.gratefulnet." + service
        template = BASE_DIR / "launchd" / (label + suffix + ".template")
        output = outdir / (label + ".plist")
        if args.mode == "agent" and output.exists():
            parser.error(f"{output} already exists; move it aside before rendering again")
    for service in ("dashboard", "llm-probe"):
        label = "local.gratefulnet." + service
        template = BASE_DIR / "launchd" / (label + suffix + ".template")
        output = outdir / (label + ".plist")
        render(template, output, user, python)
        print(output)
    if args.mode == "agent":
        (home / "Library" / "Logs").mkdir(parents=True, exist_ok=True)
        (BASE_DIR / "data").mkdir(exist_ok=True)


if __name__ == "__main__":
    main()
