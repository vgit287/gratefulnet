#!/usr/bin/env python3
"""
GratefulNet Tailscale Homelab Dashboard — Collector (stdlib-only)

Live mode (on the computer running Tailscale):
  python3 collector.py
  python3 collector.py --loop 10

Preview mode (for local UI review on any machine):
  python3 collector.py --preview

Writes atomic JSON snapshots into data/:
  - data/snapshot.json
  - data/traffic_history.json
  - data/activity.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from settings import CONFIG

# Passive-only hosts — displayed using this Mac's local `tailscale status --json` output.
# NEVER ping, SSH into, send HTTP requests to, check ports on, or collect remote
# metrics from these hosts. Do not open any connection to them.
DEVICE_CONFIG = CONFIG["devices"]
PASSIVE_ONLY_HOSTS = {name for name, opts in DEVICE_CONFIG.items() if opts.get("passive_only")}
HOST_LABEL = str(CONFIG.get("host_name") or "Dashboard Host")
EXTERNAL_VOLUME = str(CONFIG.get("external_volume") or "")
_PASSIVE_ONLY_ADDRESSES: set[str] = set()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

REMOTE_SSH_TARGET = str(CONFIG.get("remote_ssh_target") or "")
MAGNITUDE_URL = os.environ.get("MAGNITUDE_URL", "http://127.0.0.1:10100").rstrip("/")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")


def is_passive_only(name: str | None, dns_name: str | None = None) -> bool:
    for candidate in (name or "", dns_name or ""):
        low = urllib.parse.unquote(str(candidate)).strip().lower().rstrip(".")
        short = low.split(".")[0] if low else ""
        if short in PASSIVE_ONLY_HOSTS or any(host in low for host in PASSIVE_ONLY_HOSTS):
            return True
        if any(address in low for address in _PASSIVE_ONLY_ADDRESSES):
            return True
    return False


def _remember_passive_addresses(ts_data: dict[str, Any]) -> None:
    """Record passive-only device addresses from local Tailscale status, purely to block probes."""
    peers = [ts_data.get("Self"), *(ts_data.get("Peer") or {}).values()]
    found = set()
    for peer in peers:
        if isinstance(peer, dict) and is_passive_only(str(peer.get("HostName") or ""), str(peer.get("DNSName") or "")):
            for address in peer.get("TailscaleIPs") or []:
                if isinstance(address, str) and address:
                    found.add(address.lower())
    # Keep previously known addresses blocked as well, so a partial snapshot cannot unblock them.
    _PASSIVE_ONLY_ADDRESSES.update(found)


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    text = json.dumps(payload, indent=2)


    tmp_path.write_text(text + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


def run_cmd(args: list[str], timeout: float = 5.0) -> tuple[int, str]:
    # Safety guard: block any command targeting a passive-only host before executing it.
    if any(is_passive_only(str(arg)) for arg in args):
        return 1, ""
    try:
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


class _PassiveOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never follow an HTTP redirect to a passive-only host.
        if is_passive_only(newurl):
            raise urllib.error.URLError("Refusing to contact passive-only host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_HTTP_OPENER = urllib.request.build_opener(_PassiveOnlyRedirectHandler())


def http_json(url: str, timeout: float = 2.0) -> Any | None:
    # Safety guard: no HTTP probes to passive-only hosts.
    if is_passive_only(url):
        return None
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with _HTTP_OPENER.open(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    return None


def fmt_bytes_human(num_bytes: float) -> str:
    if num_bytes >= 1024**4:
        return f"{num_bytes / (1024**4):.1f} TB"
    if num_bytes >= 1024**3:
        return f"{num_bytes / (1024**3):.0f} GB"
    if num_bytes >= 1024**2:
        return f"{num_bytes / (1024**2):.0f} MB"
    return f"{num_bytes / 1024:.0f} KB"


TAILSCALE_CANDIDATES = [
    "/usr/local/bin/tailscale",
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
    "/opt/homebrew/bin/tailscale",
]

MAGNITUDE_MODELS_URL = f"{MAGNITUDE_URL}/inference/v1/models"
MAGNITUDE_CHAT_URL = f"{MAGNITUDE_URL}/inference/v1/chat/completions"

# Dashboard model id -> real backend model id.
MODEL_BACKENDS = {
    "mistral-5-nano-95b": {
        "engine": "Magnitude",
        "backend_id": "hf:magnitudedev/NemoChonk-Nano-95B-A7B-Preview-GGUF/IQ2_XXS/NemoChonk-Nano-95B-A7B-Preview-IQ2_XXS.gguf",
    },
    "gemma-4-e2b": {
        "engine": "Magnitude",
        "backend_id": "hf:google/gemma-4-E2B-it-qat-q4_0-gguf/gemma-4-E2B_q4_0-it.gguf",
    },
    "qwen3-14b": {
        "engine": "Ollama",
        "backend_id": "qwen3:14b-q4_K_M",
    },
}

_TAILSCALE_BIN: str | None = None


def find_tailscale_bin() -> str | None:
    """Return a working tailscale CLI path (PATH, shim, or Mac App Store bundle)."""
    global _TAILSCALE_BIN
    if _TAILSCALE_BIN and os.path.exists(_TAILSCALE_BIN):
        return _TAILSCALE_BIN
    candidates: list[str] = []
    which = shutil.which("tailscale")
    if which:
        candidates.append(which)
    candidates.extend(TAILSCALE_CANDIDATES)
    seen: set[str] = set()
    for cand in candidates:
        if not cand or cand in seen or not os.path.exists(cand):
            continue
        seen.add(cand)
        rc, out = run_cmd([cand, "version"], timeout=4.0)
        if rc == 0 and out:
            _TAILSCALE_BIN = cand
            return cand
    return None


def tailscale_version() -> str:
    binary = find_tailscale_bin()
    if not binary:
        return "unknown"
    rc, out = run_cmd([binary, "version"], timeout=4.0)
    if rc == 0 and out:
        return out.splitlines()[0].strip()
    return "unknown"


def tailscale_status() -> dict[str, Any] | None:
    binary = find_tailscale_bin()
    if not binary:
        return None
    rc, raw = run_cmd([binary, "status", "--json"], timeout=6.0)
    if rc != 0 or not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if isinstance(data, dict):
        _remember_passive_addresses(data)
        return data
    return None


def tailscale_ipv4() -> str | None:
    binary = find_tailscale_bin()
    if binary:
        rc, out = run_cmd([binary, "ip", "-4"], timeout=4.0)
        if rc == 0 and out:
            ip = out.splitlines()[0].strip()
            if ip.startswith("100."):
                return ip
    return None


def _parse_top_cpu(out: str) -> float | None:
    last = None
    for line in out.splitlines():
        if "CPU usage:" in line:
            last = line
    if not last:
        return None
    try:
        parts = last.split("CPU usage:")[1].split(",")
        user = float(parts[0].strip().split("%")[0])
        sys_p = float(parts[1].strip().split("%")[0])
        return round(user + sys_p, 1)
    except (ValueError, IndexError):
        return None


def _ram_pct_from_vm_stat() -> float | None:
    rc, mem = run_cmd(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout=2.0)
    rc2, vm = run_cmd(["/usr/bin/vm_stat"], timeout=2.0)
    if rc != 0 or rc2 != 0 or not mem or not vm:
        return None
    try:
        total = float(mem.strip())
    except ValueError:
        return None
    page_size = 16384
    pages: dict[str, int] = {}
    for line in vm.splitlines():
        if "page size of" in line:
            try:
                page_size = int(line.split("page size of")[1].split("bytes")[0].strip())
            except (ValueError, IndexError):
                pass
            continue
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        digits = "".join(ch for ch in val if ch.isdigit())
        if digits:
            pages[key.strip().strip('"')] = int(digits)
    active = pages.get("Pages active", 0)
    wired = pages.get("Pages wired down", 0)
    compressed = pages.get("Pages occupied by compressor", 0)
    used = (active + wired + compressed) * page_size
    if total <= 0:
        return None
    return round(min(100.0, (used / total) * 100.0), 1)


def _uptime_str() -> str:
    rc, out = run_cmd(["/usr/sbin/sysctl", "-n", "kern.boottime"], timeout=2.0)
    boot = None
    if rc == 0 and "sec =" in out:
        try:
            boot = int(out.split("sec =")[1].split(",")[0].strip())
        except (ValueError, IndexError):
            boot = None
    if boot is None:
        rc, up = run_cmd(["/usr/bin/uptime"], timeout=2.0)
        if rc == 0 and "up " in up:
            return up.split("up ", 1)[1].split(",")[0].strip()
        return "—"
    secs = max(0, int(time.time() - boot))
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def _disk_stats(path: str) -> tuple[str, int] | None:
    try:
        du = shutil.disk_usage(path)
    except OSError:
        return None
    if du.total <= 0:
        return None
    used_pct = round((du.used / du.total) * 100)
    return fmt_bytes_human(du.free) + " free", used_pct


def get_local_macos_stats() -> dict[str, Any]:
    cpu_pct = 0.0
    ram_pct = 0.0
    uptime_str = "—"
    root_free = "—"
    root_used_pct = 0
    external_free = "—"
    external_used_pct = 0
    external_present = False

    if platform.system() == "Darwin":
        # First top sample is an average since boot; the second is the recent interval.
        rc, out = run_cmd(["/usr/bin/top", "-l", "2", "-n", "0", "-s", "1"], timeout=8.0)
        parsed = _parse_top_cpu(out) if rc == 0 else None
        if parsed is None:
            rc, out = run_cmd(["/usr/bin/top", "-l", "1", "-n", "0"], timeout=4.0)
            parsed = _parse_top_cpu(out) if rc == 0 else None
        if parsed is not None:
            cpu_pct = parsed
        ram = _ram_pct_from_vm_stat()
        if ram is not None:
            ram_pct = ram
        uptime_str = _uptime_str()

    data_vol = "/System/Volumes/Data"
    root = _disk_stats(data_vol) if Path(data_vol).exists() else _disk_stats("/")
    if root:
        root_free, root_used_pct = root

    external = Path(EXTERNAL_VOLUME).expanduser() if EXTERNAL_VOLUME else None
    if external is not None and external.exists():
        external_present = True
        m = _disk_stats(str(external))
        if m:
            external_free, external_used_pct = m

    return {
        "cpu_pct": cpu_pct,
        "ram_pct": ram_pct,
        "uptime": uptime_str,
        "root_free": root_free,
        "root_used_pct": root_used_pct,
        "external_free": external_free,
        "external_used_pct": external_used_pct,
        "external_present": external_present,
    }


def probe_remote_vm() -> dict[str, Any] | None:
    """Optional remote metrics helper; disabled unless explicitly configured."""
    if not REMOTE_SSH_TARGET or REMOTE_SSH_TARGET.startswith("-"):
        return None
    # Active probes must explicitly skip PASSIVE_ONLY_HOSTS.
    if is_passive_only(REMOTE_SSH_TARGET):
        return None
    cmd = [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=3",
        "-o", "StrictHostKeyChecking=accept-new",
        REMOTE_SSH_TARGET,
        (
            "python3 -c 'import json,shutil,subprocess; "
            'du=shutil.disk_usage("/"); '
            'up=subprocess.check_output(["uptime"],text=True).strip(); '
            'print(json.dumps({"disk_free":du.free,"disk_total":du.total,"uptime":up}))'
            "'"
        ),
    ]
    rc, out = run_cmd(cmd, timeout=5.0)
    if rc != 0 or not out:
        return None
    try:
        return json.loads(out.splitlines()[-1])
    except ValueError:
        return None


def probe_local_models() -> list[dict[str, Any]]:
    models = [
        {
            "id": "mistral-5-nano-95b",
            "name": "Mistral 5 Nano 95B",
            "engine": "Magnitude",
            "quant": "IQ2_XXS",
            "size": "33.1 GB",
            "endpoint": MAGNITUDE_CHAT_URL,
            "model_key": MODEL_BACKENDS["mistral-5-nano-95b"]["backend_id"],
            "status": "standby",
            "target_tok_s": 42.0,
            "load_s": 0.0,
        },
        {
            "id": "gemma-4-e2b",
            "name": "Gemma 4 E2B",
            "engine": "Magnitude",
            "quant": "Q4_0",
            "size": "4.3 GB",
            "endpoint": MAGNITUDE_CHAT_URL,
            "model_key": MODEL_BACKENDS["gemma-4-e2b"]["backend_id"],
            "status": "standby",
            "target_tok_s": 87.0,
            "load_s": 0.0,
        },
        {
            "id": "qwen3-14b",
            "name": "Qwen3 14B",
            "engine": "Ollama",
            "quant": "Q4_K_M",
            "size": "9.0 GB",
            "endpoint": f"{OLLAMA_URL}/api/generate",
            "model_key": MODEL_BACKENDS["qwen3-14b"]["backend_id"],
            "status": "standby",
            "target_tok_s": 54.2,
            "load_s": 0.0,
        },
    ]

    mag = http_json(MAGNITUDE_MODELS_URL, timeout=2.5)
    mag_ids: set[str] = set()
    if isinstance(mag, dict):
        for item in mag.get("data") or []:
            if isinstance(item, dict) and item.get("id"):
                mag_ids.add(str(item["id"]))

    oll = http_json(f"{OLLAMA_URL}/api/tags", timeout=2.5)
    oll_by_name: dict[str, dict[str, Any]] = {}
    if isinstance(oll, dict):
        for item in oll.get("models") or []:
            if isinstance(item, dict):
                name = str(item.get("name") or item.get("model") or "")
                if name:
                    oll_by_name[name] = item

    loaded_ollama: set[str] = set()
    ps = http_json(f"{OLLAMA_URL}/api/ps", timeout=2.0)
    if isinstance(ps, dict):
        for item in ps.get("models") or []:
            if isinstance(item, dict):
                loaded_ollama.add(str(item.get("name") or item.get("model") or ""))

    for m in models:
        if m["engine"] == "Magnitude":
            if mag is None:
                m["status"] = "standby"
            elif m["model_key"] in mag_ids:
                m["status"] = "ready"
            else:
                m["status"] = "missing"
        elif m["engine"] == "Ollama":
            if oll is None:
                m["status"] = "standby"
            elif m["model_key"] in oll_by_name or any(k.startswith("qwen3:14b") for k in oll_by_name):
                # Prefer the exact installed tag when the short name differs.
                if m["model_key"] not in oll_by_name:
                    for k in oll_by_name:
                        if k.startswith("qwen3:14b"):
                            m["model_key"] = k
                            break
                info = oll_by_name.get(m["model_key"]) or {}
                size = info.get("size")
                if isinstance(size, (int, float)) and size > 0:
                    m["size"] = fmt_bytes_human(float(size))
                details = info.get("details") or {}
                if details.get("quantization_level"):
                    m["quant"] = details["quantization_level"]
                m["status"] = "loaded" if m["model_key"] in loaded_ollama else "ready"
            else:
                m["status"] = "missing"
    return models


def make_sparkline(seed: int, base: float, amp: float, points: int = 24, lo: float = 4.0, hi: float = 96.0) -> list[float]:
    rng = random.Random(seed)
    vals: list[float] = []
    cur = base
    for i in range(points):
        wave = math.sin(i * 0.45 + seed) * (amp * 0.55)
        jitter = rng.uniform(-amp * 0.45, amp * 0.45)
        cur = max(lo, min(hi, base + wave + jitter))
        vals.append(round(cur, 1))
    return vals


def build_preview_datasets() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Load fictional devices; preview mode never contacts Tailscale or model APIs."""
    now = datetime.now(timezone.utc)
    iso_now = now.isoformat().replace("+00:00", "Z")
    data = json.loads((BASE_DIR / "samples" / "devices.json").read_text(encoding="utf-8"))
    snapshot, traffic, activity = data["snapshot"], data["traffic"], data["activity"]
    for part in (snapshot, traffic, activity):
        part["generated_at"] = iso_now
    for event in activity["events"]:
        minutes = event.pop("minutes_ago", None)
        if minutes is not None:
            event["time"] = (now - timedelta(minutes=minutes)).strftime("%H:%M:%S")
    return snapshot, traffic, activity


def _dns_short(dns_name: str) -> str:
    return (dns_name or "").strip().lower().rstrip(".").split(".")[0]


def _slug(text: str) -> str:
    out = []
    for ch in (text or "").lower():
        if ch.isalnum():
            out.append(ch)
        elif ch in "-_ ." or ch == "'":
            out.append("-")
    slug = "".join(out).strip("-")
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug or "node"


def _fmt_key_expiry(value: Any) -> str:
    if not value:
        return "Never (node key expiry disabled)"
    text = str(value)
    if text.startswith("0001-"):
        return "Never (node key expiry disabled)"
    return text.replace("T", " ").replace("Z", " UTC")


def _route_of(peer: dict[str, Any], is_self: bool) -> tuple[str, str]:
    if is_self:
        return "direct", "Direct"
    if not bool(peer.get("Online", False)):
        return "offline", "Offline"
    if peer.get("CurAddr"):
        return "direct", "Direct"
    return "relay", "Relay"


def _device_options(short: str, host_name: str = "") -> dict[str, Any]:
    if short in DEVICE_CONFIG:
        return DEVICE_CONFIG[short]
    return DEVICE_CONFIG.get((host_name or "").strip().lower(), {})


def _apply_device_options(base: tuple[str, str, str, str], opts: dict[str, Any]) -> tuple[str, str, str, str]:
    category, label, illustration, name = base
    return (
        str(opts.get("category") or category),
        str(opts.get("category_label") or label),
        str(opts.get("illustration") or illustration),
        str(opts.get("display_name") or name),
    )


def _classify(short: str, os_name: str, tags: list[Any]) -> tuple[str, str, str, str]:
    os_l = (os_name or "").lower()
    name = short.replace("-", " ").title()
    if "virtual" in short or "vm" in short or "tag:vm" in [str(t).lower() for t in tags]:
        base = ("vms", "Virtual Machines", "macos-vm", name)
    elif os_l in ("ios", "android") or "iphone" in short or "ipad" in short:
        base = ("mobile", "Mobile", "iphone", name)
    elif os_l == "linux":
        base = ("infrastructure", "Infrastructure", "cloud-box", name)
    else:
        base = ("computers", "Computers", "mac-desktop", name)
    return _apply_device_options(base, _device_options(short))


def _passive_category(peer: dict[str, Any], short: str, os_name: str) -> tuple[str, str, str, str]:
    host = str(peer.get("HostName") or "").strip()
    base = _classify(short, os_name, [])
    if (os_name or "").lower() == "macos" and short not in DEVICE_CONFIG:
        base = ("computers", "Computers", "laptop", base[3])
    return _apply_device_options(base, _device_options(short, host))


def _display_name(short: str, host_name: str) -> str:
    configured = _device_options(short, host_name).get("display_name")
    if configured:
        return str(configured)
    cleaned = (host_name or "").strip()
    if cleaned and cleaned.lower() != short:
        return cleaned
    return short.replace("-", " ").title()


def _load_history() -> dict[str, Any]:
    path = DATA_DIR / "history_live.json"
    if not path.exists():
        return {"cpu": [], "ram": [], "peers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"cpu": [], "ram": [], "peers": {}}
    if not isinstance(data, dict):
        return {"cpu": [], "ram": [], "peers": {}}
    data.setdefault("cpu", [])
    data.setdefault("ram", [])
    data.setdefault("peers", {})
    return data


def _push_hist(series: list[Any], value: float, limit: int = 24) -> list[float]:
    vals = [float(v) for v in series if isinstance(v, (int, float))]
    vals.append(round(float(value), 2))
    return vals[-limit:]


def _spark_from_hist(series: list[Any], fallback: float) -> list[float]:
    vals = [float(v) for v in series if isinstance(v, (int, float))]
    if not vals:
        vals = [fallback]
    while len(vals) < 8:
        vals.insert(0, vals[0])
    # Scale into the 4..96 sparkline band used by the UI, preserving shape.
    lo = min(vals)
    hi = max(vals)
    if hi - lo < 1e-6:
        return [round(max(4.0, min(96.0, 18.0 + fallback * 0.4)), 1) for _ in vals]
    out = []
    for v in vals:
        out.append(round(8.0 + ((v - lo) / (hi - lo)) * 80.0, 1))
    return out


def _human_rate(bps: float) -> str:
    if bps >= 1024 * 1024:
        return f"{bps / (1024 * 1024):.2f} MB/s"
    if bps >= 1024:
        return f"{bps / 1024:.0f} KB/s"
    return f"{bps:.0f} B/s"


def _process_running(needle: str) -> bool:
    rc, out = run_cmd(["/bin/ps", "-axo", "command"], timeout=3.0)
    if rc != 0:
        return False
    return any(needle in line for line in out.splitlines())


def _visible_peers(ts_data: dict[str, Any] | None) -> list[tuple[dict[str, Any], bool]]:
    if not ts_data:
        return []
    rows: list[tuple[dict[str, Any], bool]] = []
    _remember_passive_addresses(ts_data)
    self_peer = ts_data.get("Self")
    if isinstance(self_peer, dict):
        rows.append((self_peer, True))
    for peer in (ts_data.get("Peer") or {}).values():
        if not isinstance(peer, dict):
            continue
        # Passive-only hosts are included here for display only.
        rows.append((peer, False))
    return rows


def collect_live() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Live collection from Tailscale, local host metrics, and local model APIs."""
    now = datetime.now(timezone.utc)
    iso_now = now.isoformat().replace("+00:00", "Z")
    local = get_local_macos_stats()
    models = probe_local_models()
    ts_data = tailscale_status()
    ts_ver = tailscale_version()
    history = _load_history()
    history["cpu"] = _push_hist(history.get("cpu") or [], float(local["cpu_pct"] or 0))
    history["ram"] = _push_hist(history.get("ram") or [], float(local["ram_pct"] or 0))

    devices: list[dict[str, Any]] = []
    traffic_nodes: list[dict[str, Any]] = []
    streams: list[dict[str, Any]] = []
    positions = ["top-left", "bottom-left", "top-right", "bottom-right"]
    icon_for = {"mac-mini": "mini", "macos-vm": "vm", "mac-desktop": "desktop", "laptop": "laptop", "iphone": "cloud", "cloud-box": "cloud"}

    peers = _visible_peers(ts_data)
    # Stable order: this Mac first, then name.
    def sort_key(item: tuple[dict[str, Any], bool]) -> tuple[int, str]:
        peer, is_self = item
        short = _dns_short(str(peer.get("DNSName") or ""))
        return (0 if is_self else 1, short)

    peers.sort(key=sort_key)

    prev_peers = history.get("peers") if isinstance(history.get("peers"), dict) else {}
    next_peers: dict[str, Any] = {}
    now_ts = time.time()

    for peer, is_self in peers:
        dns = str(peer.get("DNSName") or "").rstrip(".")
        short = _dns_short(dns) or _slug(str(peer.get("HostName") or "node"))
        # All device data below comes from local Tailscale status for passive-only hosts.
        # Do not add ping, SSH, HTTP, port checks, or remote metrics for these hosts.
        passive_only = is_passive_only(short, dns) or is_passive_only(str(peer.get("HostName") or ""), dns)
        host_name = str(peer.get("HostName") or short)
        os_name = str(peer.get("OS") or "")
        tags = peer.get("Tags") or []
        category, category_label, illustration, _ = _classify(short, os_name, tags if isinstance(tags, list) else [])
        status, status_label = _route_of(peer, is_self)
        online = True if is_self else bool(peer.get("Online", False))
        ips = [ip for ip in (peer.get("TailscaleIPs") or []) if isinstance(ip, str) and ":" not in ip]
        ip = ips[0] if ips else ""
        relay = str(peer.get("Relay") or "")
        route_detail = "This Mac" if is_self else ("Direct" if status == "direct" else (f"Relay via DERP {relay}" if relay else status_label))

        rx = int(peer.get("RxBytes") or 0)
        tx = int(peer.get("TxBytes") or 0)
        prev = prev_peers.get(short) if isinstance(prev_peers.get(short), dict) else None
        rx_rate = 0.0
        tx_rate = 0.0
        rx_hist: list[Any] = []
        tx_hist: list[Any] = []
        if prev:
            dt = max(0.5, now_ts - float(prev.get("t") or now_ts))
            rx_rate = max(0.0, (rx - int(prev.get("rx") or rx)) / dt)
            tx_rate = max(0.0, (tx - int(prev.get("tx") or tx)) / dt)
            rx_hist = list(prev.get("rx_hist") or [])
            tx_hist = list(prev.get("tx_hist") or [])
        rx_hist = _push_hist(rx_hist, rx_rate, 36)
        tx_hist = _push_hist(tx_hist, tx_rate, 36)
        next_peers[short] = {"t": now_ts, "rx": rx, "tx": tx, "rx_hist": rx_hist, "tx_hist": tx_hist}

        bars: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        metrics: dict[str, Any] = {"cpu_pct": None, "ram_pct": None}
        services: list[dict[str, Any]] = []
        subtitle = f"{os_name or 'Tailscale node'}"
        hardware = os_name or "Unknown"
        featured = bool(is_self or _device_options(short, host_name).get("featured", False))

        if passive_only:
            # Strictly passive: use only the local `tailscale status --json` peer record.
            rows.append({"label": "Route", "value": route_detail})
            if online:
                rows.append({"label": "Last seen", "value": "Online now"})
            else:
                last_seen = str(peer.get("LastSeen") or "")
                if last_seen and not last_seen.startswith("0001-"):
                    rows.append({"label": "Last seen", "value": last_seen.replace("T", " ").replace("Z", " UTC")})
                else:
                    rows.append({"label": "Last seen", "value": "Offline"})
            rows.append({"label": "Monitoring", "value": "Passive Tailscale status only"})
            category, category_label, illustration, _ = _passive_category(peer, short, os_name)
        elif is_self:
            hardware = str(CONFIG.get("host_hardware") or f"{platform.system()} ({platform.machine()})")
            subtitle = hardware
            metrics = {
                "cpu_pct": local["cpu_pct"],
                "ram_pct": local["ram_pct"],
                "cpu_history": _spark_from_hist(history["cpu"], float(local["cpu_pct"] or 0)),
                "ram_history": _spark_from_hist(history["ram"], float(local["ram_pct"] or 0)),
            }
            bars.append({"label": "Internal SSD", "value": local["root_free"], "pct": local["root_used_pct"], "tone": "amber" if local["root_used_pct"] >= 85 else "mint"})
            if local.get("external_present"):
                bars.append({"label": EXTERNAL_VOLUME, "value": local["external_free"], "pct": local["external_used_pct"], "tone": "mint"})
            mag_ok = any(m["engine"] == "Magnitude" and m["status"] in ("ready", "loaded") for m in models)
            oll_ok = any(m["engine"] == "Ollama" and m["status"] in ("ready", "loaded") for m in models)
            rows.append({"label": "Inference", "value": " · ".join([n for n, ok in (("Magnitude", mag_ok), ("Ollama", oll_ok)) if ok]) or "Unavailable"})
            rows.append({"label": "Uptime", "value": local["uptime"]})
            services = [
                {"name": "Magnitude Inference", "port": ":10100", "state": "running" if mag_ok else "standby"},
                {"name": "Ollama API", "port": ":11434", "state": "running" if oll_ok else "standby"},
                {"name": "GratefulNet Dashboard", "port": ":8787", "state": "running"},
            ]
        else:
            rows.append({"label": "Route", "value": route_detail + (f" · {relay}" if relay and status == "relay" and "DERP" not in route_detail else "")})
            last_seen = str(peer.get("LastSeen") or "")
            if online:
                rows.append({"label": "Last seen", "value": "Online now"})
            elif last_seen and not last_seen.startswith("0001-"):
                rows.append({"label": "Last seen", "value": last_seen.replace("T", " ").replace("Z", " UTC")})
            else:
                rows.append({"label": "Last seen", "value": "Offline"})
            services = [{"name": "Tailscale", "port": "mesh", "state": "online" if online else "offline"}]

        display_name = _display_name(short, host_name)
        if is_self and CONFIG.get("host_name"):
            display_name = HOST_LABEL
        devices.append({
            "id": short,
            "name": display_name,
            "hostname": short,
            "magic_dns": dns or short,
            "ip": ip,
            "category": category,
            "category_label": category_label,
            "illustration": illustration,
            "subtitle": subtitle,
            "status": status,
            "status_label": status_label,
            "online": online,
            "latency_ms": "—",
            "passive_only": passive_only,
            "is_self": is_self,
            "derp": relay,
            "featured": featured,
            "metrics": metrics,
            "bars": bars,
            "rows": rows,
            "details": {
                "os": os_name or "Unknown",
                "hardware": hardware,
                "route": route_detail,
                "tailscale_version": ts_ver if is_self else "—",
                "key_expiry": _fmt_key_expiry(peer.get("KeyExpiry")),
                "services": services,
            },
        })

        if len(traffic_nodes) < 4:
            traffic_nodes.append({
                "id": short,
                "label": display_name,
                "icon": icon_for.get(illustration, "cloud"),
                "pos": positions[len(traffic_nodes)],
                "active": online,
            })
        streams.append({
            "id": short,
            "name": display_name,
            "route": "Direct" if status == "direct" else ("Relay" if status == "relay" else "Offline"),
            "rate_label": _human_rate(tx_rate + rx_rate),
            "sent_total": fmt_bytes_human(tx) if tx else "0 KB",
            "recv_total": fmt_bytes_human(rx) if rx else "0 KB",
            "sent": _spark_from_hist(tx_hist, tx_rate),
            "recv": _spark_from_hist(rx_hist, rx_rate),
        })

    history["peers"] = next_peers
    try:
        atomic_write_json(DATA_DIR / "history_live.json", history)
    except RuntimeError:
        pass

    # Passive-only devices remain visible; their records contain only local Tailscale status data.
    online_n = sum(1 for d in devices if d["online"])
    snapshot = {
        "mode": "live",
        "tailnet_name": str(CONFIG.get("display_name") or "GratefulNet"),
        "subtitle": "Homelab",
        "generated_at": iso_now,
        "summary": {
            "online": online_n,
            "total": len(devices),
            "direct": sum(1 for d in devices if d["status"] == "direct"),
            "relay": sum(1 for d in devices if d["status"] == "relay"),
        },
        "devices": devices,
        "local_models": {
            "host": HOST_LABEL,
            "simulated": False,
            "models": models,
        },
        "agents": _live_agents(models, local),
    }
    traffic = {
        "generated_at": iso_now,
        "mode": "live",
        "hub": {"label": str(CONFIG.get("display_name") or "GratefulNet"), "online": online_n, "total": len(devices)},
        "nodes": traffic_nodes,
        "streams": streams,
    }
    activity = {
        "generated_at": iso_now,
        "mode": "live",
        "events": _live_activity(devices, models, local, ts_data is not None),
    }
    return snapshot, traffic, activity


def _live_agents(models: list[dict[str, Any]], local: dict[str, Any]) -> list[dict[str, Any]]:
    mag_running = _process_running("magnitude serve") or any(m["engine"] == "Magnitude" and m["status"] != "standby" for m in models)
    oll_running = _process_running("ollama serve") or any(m["engine"] == "Ollama" and m["status"] != "standby" for m in models)
    agents = [
        {
            "id": "magnitude",
            "name": "Magnitude",
            "host": HOST_LABEL,
            "endpoint": "127.0.0.1:10100",
            "status": "running" if mag_running else "idle",
            "status_label": "Running" if mag_running else "Idle",
            "detail": "Local inference API · read-only health/models probe",
            "uptime": "—",
        },
        {
            "id": "ollama",
            "name": "Ollama",
            "host": HOST_LABEL,
            "endpoint": "127.0.0.1:11434",
            "status": "running" if oll_running else "idle",
            "status_label": "Running" if oll_running else "Idle",
            "detail": "Local model API · read-only tags probe",
            "uptime": "—",
        },
        {
            "id": "gratefulnet-dashboard",
            "name": "GratefulNet Dashboard",
            "host": HOST_LABEL,
            "endpoint": "Tailscale :8787",
            "status": "running",
            "status_label": "Running",
            "detail": "Serves this dashboard on the Tailscale address only",
            "uptime": "—",
        },
    ]
    vm_process = str(CONFIG.get("vm_process") or "")
    if vm_process:
        vm_running = _process_running(vm_process)
        agents.insert(0, {
            "id": "local-vm",
            "name": "Local VM",
            "host": HOST_LABEL,
            "endpoint": "local process",
            "status": "running" if vm_running else "idle",
            "status_label": "Running" if vm_running else "Idle",
            "detail": "Guest process observed locally · not contacted",
            "uptime": local.get("uptime") or "—",
        })
    return agents



def _live_activity(devices: list[dict[str, Any]], models: list[dict[str, Any]], local: dict[str, Any], ts_ok: bool) -> list[dict[str, Any]]:
    stamp = datetime.now().strftime("%H:%M:%S")
    events = []
    events.append({
        "time": stamp,
        "severity": "ok" if ts_ok else "warn",
        "source": "Tailscale Mesh",
        "host": HOST_LABEL,
        "message": (
            f"{sum(1 for d in devices if d['online'])} of {len(devices)} visible devices online"
            if ts_ok else "Tailscale status unavailable"
        ),
    })
    events.append({
        "time": stamp,
        "severity": "warn" if int(local.get("root_used_pct") or 0) >= 85 else "ok",
        "source": "Storage Watch",
        "host": HOST_LABEL,
        "message": (f"Internal SSD {local.get('root_free')} ({local.get('root_used_pct')}% used)"
+ (f" · {EXTERNAL_VOLUME} {local.get('external_free')}" if EXTERNAL_VOLUME else "")),
    })
    events.append({
        "time": stamp,
        "severity": "ok",
        "source": "Host Metrics",
        "host": HOST_LABEL,
        "message": f"CPU {local.get('cpu_pct')}% · RAM {local.get('ram_pct')}% · uptime {local.get('uptime')}",
    })
    for m in models:
        events.append({
            "time": stamp,
            "severity": "ok" if m.get("status") in ("ready", "loaded") else "warn",
            "source": m.get("engine") or "Models",
            "host": HOST_LABEL,
            "message": f"{m.get('name')} · {m.get('quant')} · {m.get('size')} · {m.get('status')}",
        })
    for d in devices:
        if d.get("is_self"):
            continue
        events.append({
            "time": stamp,
            "severity": "ok" if d.get("online") else "warn",
            "source": "Tailscale Mesh",
            "host": d.get("name"),
            "message": f"{d.get('status_label')} · {d.get('ip') or 'no IPv4'} · {d.get('details', {}).get('os') or ''}".strip(),
        })
    return events


# ---------------------------------------------------------------- LLM health (12-hour probe)

LLM_HEALTH_PATHS = [DATA_DIR / "llm-health.json", BASE_DIR / "llm-health.json"]


def _llm_preview_health() -> dict[str, Any]:
    """Sample LLM health used only by --preview (clearly marked simulated)."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    checked = iso_z(now - timedelta(hours=2))
    nxt = iso_z(now + timedelta(hours=10))

    def local_zdr(ep: str, runtime: str) -> dict[str, Any]:
        checks = [{"ok": True, "text": f"Loopback endpoint ({ep})"},
                  {"ok": True, "text": f"{runtime} inference stays on this Mac (no external API egress)"}]
        if runtime == "Ollama":
            checks.append({"ok": True, "text": "Local Ollama model tag (not an Ollama ':cloud' model)"})
        checks.append({"ok": True, "text": "Probe refuses HTTP redirects"})
        return {"verified": True, "mode": "LOCAL_ONLY", "state": "verified", "label": "ZDR Verified",
                "summary": "100% local · Zero external egress", "checks": checks}

    def cloud_zdr(flags: list[str]) -> dict[str, Any]:
        checks = [{"ok": True, "text": f} for f in flags] or [{"ok": False, "text": "No request-level non-retention flag available/sent"}]
        checks.append({"ok": False, "text": "Account/org-level ZDR not confirmed (no zdr_policy.json entry or env flag)"})
        if flags:
            return {"verified": False, "mode": "UNVERIFIED", "state": "partial", "label": "ZDR Partial / Check Org",
                    "summary": "Request-level controls only · org ZDR unconfirmed", "checks": checks}
        return {"verified": False, "mode": "UNVERIFIED", "state": "unverified", "label": "ZDR Unverified",
                "summary": "No ZDR controls verified", "checks": checks}

    orflags = ['OpenRouter request sets provider.data_collection = "deny"',
               "OpenRouter request sets provider.zdr = true (routes only to ZDR endpoints)"]
    rows = [
        ("gemma-4-e2b", "Gemma 4 E2B", "gemma", "Magnitude", "http://127.0.0.1:10100/inference/v1/chat/completions", "local", "healthy", 1840, 112.4, local_zdr("127.0.0.1", "Magnitude")),
        ("mistral-5-nano-95b", "Mistral 5 Nano 95B", "mistral", "Magnitude", "http://127.0.0.1:10100/inference/v1/chat/completions", "local", "healthy", 3920, 37.8, local_zdr("127.0.0.1", "Magnitude")),
        ("qwen3-14b", "Qwen3 14B", "qwen", "Ollama", "http://127.0.0.1:11434/api/generate", "local", "healthy", 2260, 53.6, local_zdr("127.0.0.1", "Ollama")),
        ("claude", "Claude", "claude", "OpenRouter", "https://openrouter.ai/api/v1/chat/completions", "cloud", "healthy", 1310, 48.0, cloud_zdr(orflags)),
        ("openai", "OpenAI", "openai", "OpenAI API", "https://api.openai.com/v1/chat/completions", "cloud", "healthy", 980, 61.2, cloud_zdr(["OpenAI request sets store = false (not stored in dashboard/logs)"])),
        ("grok", "Grok", "grok", "OpenRouter", "https://openrouter.ai/api/v1/chat/completions", "cloud", "degraded", 2140, 55.0, cloud_zdr(orflags)),
    ]
    models = []
    for (i, n, f, rt, ep, g, st, lat, tps, z) in rows:
        models.append({"id": i, "name": n, "family": f, "runtime": rt, "endpoint": ep, "group": g, "status": st,
                       "latency_ms": lat, "tokens_per_sec": tps, "response": "OK" if st == "healthy" else "OK!",
                       "error": None if st == "healthy" else "Unexpected output: 'Sure, OK'",
                       "pass_streak": 12 if st == "healthy" else 0, "uptime_pct": 100.0 if st == "healthy" else 85.7,
                       "checked_at": checked, "next_check_at": nxt, "zdr": z})
    return {
        "schema": 1, "source": "preview", "simulated": True, "interval_hours": 12,
        "checked_at": checked, "next_check_at": nxt, "models": models,
        "openrouter_credit": {"status": "healthy", "label": "Plenty of credit", "remaining_usd": 42.18,
                              "total_credits_usd": 120.0, "total_usage_usd": 77.82, "key_limit_remaining_usd": None,
                              "thresholds": {"green": 10.0, "amber": 2.0}, "checked_at": checked, "error": None},
        "history": [],
    }


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_llm_health(preview: bool = False) -> dict[str, Any]:
    """Read the 12-hour probe output; fall back to a live discovery (no inference) if it has not run yet."""
    if preview:
        return _llm_preview_health()
    for path in LLM_HEALTH_PATHS:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("models"), list):
            data["source"] = "llm-health.json"
            data["simulated"] = False
            try:
                checked = datetime.fromisoformat(str(data.get("checked_at")).replace("Z", "+00:00"))
                age_h = (datetime.now(timezone.utc) - checked).total_seconds() / 3600
                data["stale"] = age_h > 26
            except ValueError:
                data["stale"] = False
            return data

    # Fallback: the probe has not run yet. Discover models without running inference.
    models: list[dict[str, Any]] = []
    mag = http_json(MAGNITUDE_MODELS_URL, timeout=2.5)
    oll = http_json(f"{OLLAMA_URL}/api/tags", timeout=2.5)
    mag_ids = [str(i.get("id")) for i in (mag.get("data") or []) if isinstance(i, dict)] if isinstance(mag, dict) else []
    oll_names = [str(i.get("name") or i.get("model")) for i in (oll.get("models") or []) if isinstance(i, dict)] if isinstance(oll, dict) else []

    def lz(endpoint: str, runtime: str) -> dict[str, Any]:
        from urllib.parse import urlparse
        import ipaddress
        host = (urlparse(endpoint).hostname or "").lower()
        try:
            ok = ipaddress.ip_address(host).is_loopback or host == "localhost"
        except ValueError:
            ok = host == "localhost"
        checks = [{"ok": ok, "text": f"{'Loopback' if ok else 'Non-loopback'} endpoint ({host})"}]
        return {"verified": ok, "mode": "LOCAL_ONLY" if ok else "FAILED", "state": "verified" if ok else "failed",
                "label": "ZDR Verified" if ok else "ZDR Unverified",
                "summary": "100% local · Zero external egress" if ok else "Not verified local-only", "checks": checks}

    for mid, name, fam, runtime, endpoint, keys in (
        ("gemma-4-e2b", "Gemma 4 E2B", "gemma", "Magnitude", MAGNITUDE_CHAT_URL, mag_ids),
        ("mistral-5-nano-95b", "Mistral 5 Nano 95B", "mistral", "Magnitude", MAGNITUDE_CHAT_URL, mag_ids),
        ("qwen3-14b", "Qwen3 14B", "qwen", "Ollama", f"{OLLAMA_URL}/api/generate", oll_names),
    ):
        present = any(fam in k.lower() or (fam == "mistral" and "nemochonk" in k.lower()) or k == MODEL_BACKENDS[mid]["backend_id"] for k in keys)
        models.append({"id": mid, "name": name, "family": fam, "runtime": runtime, "endpoint": endpoint, "group": "local",
                       "status": "untested" if present else "down", "latency_ms": None, "tokens_per_sec": None,
                       "error": None if present else f"{name} not found (missing or {runtime} unreachable)",
                       "zdr": lz(endpoint, runtime)})
    known = {MODEL_BACKENDS["qwen3-14b"]["backend_id"]}
    for n in oll_names:
        if n in known or n.startswith("qwen3:14b"):
            continue
        ep = f"{OLLAMA_URL}/api/generate"
        models.append({"id": "ollama-" + n.replace(":", "-"), "name": n, "family": "other", "runtime": "Ollama",
                       "endpoint": ep, "group": "local", "status": "untested", "latency_ms": None,
                       "tokens_per_sec": None, "error": None, "zdr": lz(ep, "Ollama")})
    for cid, cname in (("claude", "Claude"), ("openai", "OpenAI"), ("grok", "Grok")):
        models.append({"id": cid, "name": cname, "family": cid, "runtime": "API", "endpoint": "", "group": "cloud",
                       "status": "untested", "latency_ms": None, "tokens_per_sec": None,
                       "error": "12-hour probe has not run yet", "zdr": {"verified": False, "mode": "UNVERIFIED",
                       "state": "unverified", "label": "ZDR Unverified", "summary": "Not checked yet", "checks": []}})
    return {"schema": 1, "source": "fallback-discovery", "simulated": False, "interval_hours": 12,
            "checked_at": None, "next_check_at": None, "models": models,
            "openrouter_credit": {"status": "untested", "label": "Not checked yet", "remaining_usd": None,
                                  "total_credits_usd": None, "total_usage_usd": None,
                                  "thresholds": {"green": 10.0, "amber": 2.0}, "checked_at": None, "error": None},
            "history": []}


def write_all(preview: bool) -> None:
    if preview:
        snapshot, traffic, activity = build_preview_datasets()
    else:
        snapshot, traffic, activity = collect_live()
    snapshot["llm_health"] = load_llm_health(preview=preview)
    atomic_write_json(DATA_DIR / "snapshot.json", snapshot)
    atomic_write_json(DATA_DIR / "traffic_history.json", traffic)
    atomic_write_json(DATA_DIR / "activity.json", activity)


def main() -> int:
    parser = argparse.ArgumentParser(description="GratefulNet Tailscale Dashboard Collector")
    parser.add_argument("--preview", action="store_true", help="Generate realistic GratefulNet preview snapshots")
    parser.add_argument("--loop", type=int, default=0, help="Run continuously every N seconds")
    args = parser.parse_args()

    if args.loop > 0:
        while True:
            write_all(preview=args.preview)
            time.sleep(args.loop)
    else:
        write_all(preview=args.preview)
        print(f"Wrote snapshots to {DATA_DIR} (mode={'preview' if args.preview else 'live'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
