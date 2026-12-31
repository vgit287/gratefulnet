"""Local configuration for GratefulNet. Standard library only.

Precedence: process environment > .env > config.json > defaults.
Never commit .env or config.json.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent


def load_dotenv(path: Path) -> None:
    """Read simple KEY=VALUE lines as data; never execute the file."""
    if not path.is_file():
        return
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ValueError(f"{path.name}:{number}: expected KEY=VALUE")
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError(f"{path.name}:{number}: invalid variable name")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if value and key not in os.environ:
            os.environ[key] = value


load_dotenv(BASE_DIR / ".env")


def load_config() -> dict[str, Any]:
    selected = os.environ.get("GRATEFULNET_CONFIG", "").strip()
    path = Path(selected).expanduser() if selected else BASE_DIR / "config.json"
    if selected and not path.is_absolute():
        path = BASE_DIR / path
    if not selected and not path.exists():
        path = BASE_DIR / "config.example.json"
    with path.open(encoding="utf-8") as f:
        config = json.load(f)
    if not isinstance(config, dict):
        raise ValueError("Configuration must be a JSON object")
    defaults: dict[str, Any] = {
        "display_name": "GratefulNet",
        "host_name": "",
        "host_hardware": "",
        "external_volume": "",
        "vm_process": "",
        "remote_ssh_target": "",
        "devices": {},
    }
    defaults.update({k: v for k, v in config.items() if not k.startswith("_")})
    if not isinstance(defaults["devices"], dict):
        raise ValueError("'devices' must map Tailscale short hostnames to device settings")
    defaults["devices"] = {
        str(k).strip().lower(): dict(v) for k, v in defaults["devices"].items()
    }
    for env, key in (
        ("GRATEFULNET_DISPLAY_NAME", "display_name"),
        ("GRATEFULNET_HOST_NAME", "host_name"),
        ("GRATEFULNET_HOST_HARDWARE", "host_hardware"),
        ("GRATEFULNET_EXTERNAL_VOLUME", "external_volume"),
        ("GRATEFULNET_VM_PROCESS", "vm_process"),
        ("GRATEFULNET_REMOTE_SSH_TARGET", "remote_ssh_target"),
    ):
        if env in os.environ:
            defaults[key] = os.environ[env]
    passive = os.environ.get("GRATEFULNET_PASSIVE_ONLY_HOSTS", "")
    for host in passive.split(","):
        host = host.strip().lower()
        if host:
            defaults["devices"].setdefault(host, {})["passive_only"] = True
    return defaults


CONFIG = load_config()
