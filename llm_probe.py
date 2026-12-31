#!/usr/bin/env python3
"""
GratefulNet — 12-hour LLM Health + Zero Data Retention (ZDR) probe (stdlib-only)

Runs on the dashboard host every 12 hours (launchd StartInterval 43200)
and on demand from the dashboard ("Test Now" -> POST /api/llm-probe).

What it checks
  Local brains (Magnitude 127.0.0.1:10100, Ollama 127.0.0.1:11434):
    - Gemma and Mistral are always reported (missing -> status "down").
    - Every other installed Ollama / Magnitude model is auto-discovered.
    - Real deterministic inference: "Reply with only the word OK."
    - ZDR: LOCAL_ONLY only if the endpoint is verifiably loopback.
  Cloud brains (Claude, OpenAI, Grok):
    - Only probed when a key/runtime is configured on THIS host; otherwise
      status "not_configured" (never a fake pass).
    - ZDR is green only when account/org-level ZDR is confirmed in
      zdr_policy.json (or an env flag). Request-level flags alone -> amber
      "ZDR Partial / Check Org".
    - Direct xAI Grok probes verify ZDR live from the x-zero-data-retention
      response header; the live header overrides any manual confirmation.
  OpenRouter credit:
    - GET /api/v1/credits (+ /api/v1/key), traffic light by thresholds.

Writes llm-health.json atomically (default: data/llm-health.json), keeping the
last 14 runs (7 days). Never prints, logs or stores API keys.
Does not contact devices listed on your tailnet.
"""

from __future__ import annotations

import argparse
import fcntl
import math
import re
import ipaddress
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import settings  # noqa: F401  (loads local .env before reading configuration)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT = BASE_DIR / "data" / "llm-health.json"
POLICY_PATH = BASE_DIR / "zdr_policy.json"

MAGNITUDE_URL = os.environ.get("MAGNITUDE_URL", "http://127.0.0.1:10100").rstrip("/")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OPENROUTER_BASE = "https://openrouter.ai/api/v1"

INTERVAL_HOURS = 12
HISTORY_RUNS = 14
PROMPT = "Reply with only the word OK."
SLOW_SECONDS = float(os.environ.get("LLM_PROBE_SLOW_SECONDS", "60"))
LOCAL_TIMEOUT = float(os.environ.get("LLM_PROBE_LOCAL_TIMEOUT", "180"))
CLOUD_TIMEOUT = float(os.environ.get("LLM_PROBE_CLOUD_TIMEOUT", "60"))

# Known local models (from the dashboard's model map in collector.py).
KNOWN_LOCAL = [
    {
        "id": "gemma-4-e2b",
        "name": "Gemma 4 E2B",
        "family": "gemma",
        "runtime": "Magnitude",
        "backend_id": "hf:google/gemma-4-E2B-it-qat-q4_0-gguf/gemma-4-E2B_q4_0-it.gguf",
        "match": "gemma",
    },
    {
        "id": "mistral-5-nano-95b",
        "name": "Mistral 5 Nano 95B",
        "family": "mistral",
        "runtime": "Magnitude",
        "backend_id": "hf:magnitudedev/NemoChonk-Nano-95B-A7B-Preview-GGUF/IQ2_XXS/NemoChonk-Nano-95B-A7B-Preview-IQ2_XXS.gguf",
        "match": "mistral",
    },
    {
        "id": "qwen3-14b",
        "name": "Qwen3 14B",
        "family": "qwen",
        "runtime": "Ollama",
        "backend_id": "qwen3:14b-q4_K_M",
        "match": "qwen3:14b",
    },
]
REQUIRED_FAMILIES = ("gemma", "mistral")

CLOUD_FAMILIES = [
    {"id": "claude", "name": "Claude", "family": "claude"},
    {"id": "openai", "name": "OpenAI", "family": "openai"},
    {"id": "grok", "name": "Grok", "family": "grok"},
]
OPENROUTER_DEFAULT_MODELS = {
    "claude": "anthropic/claude-sonnet-5",
    "openai": "openai/gpt-5.1",
    "grok": "x-ai/grok-4.7",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def family_of(text: str) -> str:
    low = (text or "").lower()
    for fam in ("gemma", "mistral", "ministral", "nemochonk", "qwen", "llama", "deepseek", "phi", "claude", "gpt", "grok"):
        if fam in low:
            return {"ministral": "mistral", "nemochonk": "mistral"}.get(fam, fam)
    return "other"


# ---------------------------------------------------------------- HTTP helpers

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: a loopback service must not bounce us off-host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


_OPENER = urllib.request.build_opener(NoRedirect)


def capture_zdr_header(response_headers: Any, captured: dict[str, str]) -> None:
    """Capture only the ZDR header, normalizing its name case-insensitively."""
    if response_headers is None:
        return
    for name, value in response_headers.items():
        key = str(name).lower()
        if key == "x-zero-data-retention":
            v = str(value)
            if key in captured and captured[key].strip().lower() != v.strip().lower():
                captured[key] = "conflicting"
            elif key not in captured:
                captured[key] = v


def http_json(url: str, *, method: str = "GET", body: dict[str, Any] | None = None,
              headers: dict[str, str] | None = None, timeout: float = 5.0,
              response_headers: dict[str, str] | None = None) -> tuple[int | None, Any, str | None]:
    """Return (status, parsed_json_or_text, error). Never raises."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Accept": "application/json"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            if response_headers is not None:
                capture_zdr_header(resp.headers, response_headers)
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw), None
            except ValueError:
                return resp.status, raw, None
    except urllib.error.HTTPError as exc:
        if response_headers is not None:
            capture_zdr_header(exc.headers, response_headers)
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        parsed: Any = raw
        try:
            parsed = json.loads(raw)
        except ValueError:
            pass
        return exc.code, parsed, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError, socket.timeout) as exc:
        reason = getattr(exc, "reason", exc)
        return None, None, f"{exc.__class__.__name__}: {reason}"[:200]
    return None, None, "unknown error"


def api_error_text(payload: Any, fallback: str | None) -> str:
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:200]
        if isinstance(err, str):
            return err[:200]
    return fallback or "error"


# ---------------------------------------------------------------- ZDR: local

def loopback_check(url: str) -> tuple[bool, str]:
    """True only if the URL host is a loopback literal or 'localhost' resolving only to loopback."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False, "Unparseable endpoint"
    if not host:
        return False, "Endpoint has no host"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback:
            return True, f"Loopback endpoint ({host})"
        return False, f"Non-loopback endpoint ({host})"
    except ValueError:
        pass
    if host != "localhost" and not host.endswith(".localhost"):
        return False, f"Non-loopback host ({host})"
    try:
        infos = socket.getaddrinfo(host, None)
        addrs = {info[4][0] for info in infos}
    except OSError:
        return False, f"Could not resolve {host}"
    if addrs and all(ipaddress.ip_address(a.split("%")[0]).is_loopback for a in addrs):
        return True, f"Loopback endpoint ({host} -> {', '.join(sorted(addrs))})"
    return False, f"{host} resolves outside loopback ({', '.join(sorted(addrs))})"


def local_zdr(endpoint: str, runtime: str, model_name: str) -> dict[str, Any]:
    ok, detail = loopback_check(endpoint)
    checks: list[dict[str, Any]] = [{"ok": ok, "text": detail}]
    low = (model_name or "").lower()
    cloud_model = ":cloud" in low or low.endswith("-cloud")
    if ok:
        checks.append({"ok": True, "text": f"{runtime} inference stays on this Mac (no external API egress)"})
    if runtime == "Ollama":
        if cloud_model:
            checks.append({"ok": False, "text": "Ollama cloud model tag: inference may run off-device"})
        else:
            checks.append({"ok": True, "text": "Local Ollama model tag (not an Ollama ':cloud' model)"})
    checks.append({"ok": True, "text": "Probe refuses HTTP redirects"})
    if ok and not cloud_model:
        return {"verified": True, "mode": "LOCAL_ONLY", "state": "verified", "label": "ZDR Verified",
                "summary": "100% local · Zero external egress", "checks": checks}
    failed = not ok
    return {"verified": False, "mode": "FAILED" if failed else "UNVERIFIED",
            "state": "failed" if failed else "unverified",
            "label": "ZDR Unverified", "summary": "Not verified local-only", "checks": checks}


# ---------------------------------------------------------------- ZDR: cloud

def load_policy() -> dict[str, Any]:
    try:
        data = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def account_zdr_confirmed(family: str, route: str, policy: dict[str, Any]) -> tuple[bool, str]:
    """Account/org-level ZDR counts as confirmed only when recorded in zdr_policy.json or an env flag."""
    env_names = [f"{family.upper()}_ZDR_CONFIRMED"]
    if route == "openrouter":
        env_names.append("OPENROUTER_ZDR_CONFIRMED")
    for name in env_names:
        if os.environ.get(name, "").strip().lower() in ("1", "true", "yes"):
            return True, f"Account-level ZDR confirmed via {name}"
    entry = policy.get(family) if isinstance(policy.get(family), dict) else {}
    if entry.get("account_zdr_confirmed") is True:
        note = str(entry.get("note") or "").strip()
        return True, "Account-level ZDR confirmed in zdr_policy.json" + (f" ({note})" if note else "")
    if route == "openrouter":
        orp = policy.get("openrouter") if isinstance(policy.get("openrouter"), dict) else {}
        if orp.get("account_zdr_confirmed") is True:
            return True, "OpenRouter account ZDR confirmed in zdr_policy.json"
    return False, "Account/org-level ZDR not confirmed (no zdr_policy.json entry or env flag)"


def cloud_zdr(family: str, route: str, request_flags: list[str], policy: dict[str, Any], configured: bool) -> dict[str, Any]:
    checks: list[dict[str, Any]] = [{"ok": True, "text": flag} for flag in request_flags]
    if not request_flags:
        checks.append({"ok": False, "text": "No request-level non-retention flag available/sent"})
    confirmed, note = account_zdr_confirmed(family, route, policy)
    checks.append({"ok": confirmed, "text": note})
    if not configured:
        return {"verified": False, "mode": "UNVERIFIED", "state": "unverified", "label": "ZDR Unverified",
                "summary": "Not configured on this host · ZDR not checked", "checks": checks}
    if confirmed:
        return {"verified": True, "mode": "API_ZDR", "state": "verified", "label": "ZDR Verified",
                "summary": "Account-level ZDR confirmed", "checks": checks}
    if request_flags:
        return {"verified": False, "mode": "UNVERIFIED", "state": "partial", "label": "ZDR Partial / Check Org",
                "summary": "Request-level controls only · org ZDR unconfirmed", "checks": checks}
    return {"verified": False, "mode": "UNVERIFIED", "state": "unverified", "label": "ZDR Unverified",
            "summary": "No ZDR controls verified", "checks": checks}


def xai_zdr(response_headers: dict[str, Any], skipped: bool = False) -> dict[str, Any]:
    """Live xAI response header is authoritative for direct Grok probes."""
    captured: dict[str, str] = {}
    capture_zdr_header(response_headers, captured)
    present = "x-zero-data-retention" in captured
    value = captured.get("x-zero-data-retention", "").strip().lower()
    if not skipped and present and value in ("true", "1", "enabled", "yes"):
        return {"verified": True, "mode": "API_ZDR", "state": "verified", "label": "ZDR Verified",
                "summary": "Live xAI response confirms zero data retention",
                "checks": [{"ok": True, "text": "x-zero-data-retention header confirmed live"}]}
    if skipped:
        detail = "x-zero-data-retention was not returned by xAI because cloud probing was skipped"
    elif present:
        detail = "An enabled x-zero-data-retention header was not returned by xAI; xAI did not confirm zero data retention"
    else:
        detail = "x-zero-data-retention was not returned by xAI"
    return {"verified": False, "mode": "UNVERIFIED", "state": "unverified", "label": "ZDR Unverified",
            "summary": "Live xAI ZDR not verified",
            "checks": [{"ok": False, "text": detail + " (enable Team ZDR in xAI Console → Team Settings)"}]}


def xai_endpoint() -> tuple[str, str | None]:
    base = (os.environ.get("XAI_API_BASE_URL", "").strip() or "https://api.x.ai/v1").rstrip("/")
    try:
        parsed = urlparse(base)
        host = parsed.hostname
        parsed.port  # validate port
    except ValueError:
        return "", "Invalid XAI_API_BASE_URL"
    if not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return "", "Invalid XAI_API_BASE_URL"
    if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback_check(base)[0]):
        return "", "XAI_API_BASE_URL must use HTTPS (HTTP is allowed only for loopback testing)"
    if parsed.path.endswith("/chat/completions"):
        return base, None
    if not parsed.path:
        return base + "/v1/chat/completions", None
    return base + "/chat/completions", None


# ---------------------------------------------------------------- result helpers

def base_result(id_: str, name: str, family: str, runtime: str, endpoint: str, group: str) -> dict[str, Any]:
    return {
        "id": id_, "name": name, "family": family, "runtime": runtime, "endpoint": endpoint, "group": group,
        "status": "down", "latency_ms": None, "tokens_per_sec": None, "response": None, "error": None,
        "zdr": None,
    }


MAGNITUDE_TIMEOUT = float(os.environ.get("LLM_PROBE_LOCAL_TIMEOUT", "600"))
MAGNITUDE_LOCK_PATH = BASE_DIR / "data" / "magnitude-inference.lock"
MAGNITUDE_LOCK_WAIT = 1200.0


@contextmanager
def magnitude_inference_lock():
    """Serialize dashboard probes and speed tests: Magnitude swaps between large models."""
    MAGNITUDE_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(MAGNITUDE_LOCK_PATH, "a") as lock:
        deadline = time.monotonic() + MAGNITUDE_LOCK_WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Timed out waiting for another Magnitude test to finish")
                time.sleep(0.2)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def magnitude_reasoning_effort(model_id: str, family: str = "") -> str:
    # Mistral (NemoChonk) cannot disable reasoning; its minimum is "low".
    if family == "mistral" or family_of(model_id) == "mistral":
        return "low"
    return "none"


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def magnitude_inference_seconds(payload: Any) -> float | None:
    """Server-reported prompt + decode time, excluding model loading."""
    timings = payload.get("timings") if isinstance(payload, dict) else None
    if not isinstance(timings, dict):
        return None
    prompt, predicted = timings.get("prompt_ms"), timings.get("predicted_ms")
    if _number(prompt) and _number(predicted) and prompt >= 0 and predicted >= 0:
        return (prompt + predicted) / 1000.0
    return None


def magnitude_decode_rate(payload: Any) -> float | None:
    timings = payload.get("timings") if isinstance(payload, dict) else None
    if not isinstance(timings, dict):
        return None
    rate = timings.get("predicted_per_second")
    if _number(rate) and rate > 0:
        return round(float(rate), 1)
    count, ms = timings.get("predicted_n"), timings.get("predicted_ms")
    if _number(count) and _number(ms) and count > 0 and ms > 0:
        return round(count / (ms / 1000.0), 1)
    return None


def content_text(content: Any) -> str:
    if isinstance(content, list):
        return "".join(
            p if isinstance(p, str) else str(p.get("text") or "")
            for p in content
            if isinstance(p, str) or (isinstance(p, dict) and p.get("type") in ("text", "output_text"))
        )
    return str(content or "")


def classify(text: str, latency_s: float) -> tuple[str, str | None]:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^(?:\s*(?:<think>.*?</think>|\[THINK\].*?\[/THINK\]))+", "", cleaned, flags=re.S).strip()
    if not cleaned:
        return "degraded", "Empty response"
    norm = cleaned.strip(" .!\"'`*\n\t").lower()
    if norm == "ok":
        status, err = "healthy", None
    else:
        status, err = "degraded", f"Unexpected output: {cleaned[:60]!r}"
    if latency_s > SLOW_SECONDS:
        return "degraded", (err + "; " if err else "") + f"Slow response ({latency_s:.1f}s > {SLOW_SECONDS:.0f}s)"
    return status, err


# ---------------------------------------------------------------- local probes

def discover_local() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    _, mag, mag_err = http_json(f"{MAGNITUDE_URL}/inference/v1/models", timeout=3.0)
    mag_ids: list[str] = []
    if isinstance(mag, dict):
        mag_ids = [str(i.get("id")) for i in (mag.get("data") or []) if isinstance(i, dict) and i.get("id")]
    _, oll, oll_err = http_json(f"{OLLAMA_URL}/api/tags", timeout=3.0)
    oll_names: list[str] = []
    if isinstance(oll, dict):
        oll_names = [str(i.get("name") or i.get("model")) for i in (oll.get("models") or [])
                     if isinstance(i, dict) and (i.get("name") or i.get("model"))]
    runtimes = {
        "magnitude": {"url": MAGNITUDE_URL, "reachable": isinstance(mag, dict), "models": mag_ids,
                      "error": None if isinstance(mag, dict) else (mag_err or "unreachable")},
        "ollama": {"url": OLLAMA_URL, "reachable": isinstance(oll, dict), "models": oll_names,
                   "error": None if isinstance(oll, dict) else (oll_err or "unreachable")},
    }

    def is_family(text: str, fam: str) -> bool:
        low = text.lower()
        return fam in low or (fam == "mistral" and ("nemochonk" in low or "ministral" in low))

    targets: list[dict[str, Any]] = []
    used_mag: set[str] = set()
    used_oll: set[str] = set()
    for known in KNOWN_LOCAL:
        t = dict(known)
        found = None
        if known["runtime"] == "Magnitude":
            if known["backend_id"] in mag_ids:
                found = known["backend_id"]
            else:
                found = next((m for m in mag_ids if is_family(m, known["match"])), None)
            if found:
                used_mag.add(found)
            # Magnitude may list only some models; if it is reachable, still try the known id.
            # Magnitude may list only loaded models, so try the known id whenever Magnitude answers.
            t["installed"] = bool(found)
            t["try_anyway"] = isinstance(mag, dict)
        else:
            if known["backend_id"] in oll_names:
                found = known["backend_id"]
            else:
                found = next((n for n in oll_names if n.startswith(known["match"])), None)
            if found:
                used_oll.add(found)
            t["installed"] = bool(found)
            t["try_anyway"] = False
        t["backend_id"] = found or known["backend_id"]
        targets.append(t)

    # Gemma / Mistral must be reported; if not in their usual runtime, look in the other one.
    for fam in REQUIRED_FAMILIES:
        t = next(t for t in targets if t["family"] == fam)
        if t["installed"]:
            continue
        alt = next((n for n in oll_names if is_family(n, fam) and n not in used_oll), None)
        if alt:
            t.update({"runtime": "Ollama", "backend_id": alt, "installed": True})
            used_oll.add(alt)
            continue
        alt = next((m for m in mag_ids if is_family(m, fam) and m not in used_mag), None)
        if alt:
            t.update({"runtime": "Magnitude", "backend_id": alt, "installed": True})
            used_mag.add(alt)

    for n in oll_names:
        if n in used_oll:
            continue
        targets.append({"id": "ollama-" + n.replace(":", "-").replace("/", "-"), "name": n, "family": family_of(n),
                        "runtime": "Ollama", "backend_id": n, "installed": True})
    for mid in mag_ids:
        if mid in used_mag:
            continue
        short = mid.split("/")[-1] if "/" in mid else mid
        targets.append({"id": "magnitude-" + short.replace(":", "-").replace("/", "-"), "name": short,
                        "family": family_of(mid), "runtime": "Magnitude", "backend_id": mid, "installed": True})
    return targets, runtimes


def probe_local(target: dict[str, Any], runtimes: dict[str, Any]) -> dict[str, Any]:
    runtime = target["runtime"]
    endpoint = f"{OLLAMA_URL}/api/generate" if runtime == "Ollama" else f"{MAGNITUDE_URL}/inference/v1/chat/completions"
    res = base_result(target["id"], target["name"], target["family"], runtime, endpoint, "local")
    res["backend_id"] = target["backend_id"]
    res["zdr"] = local_zdr(endpoint, runtime, target["backend_id"])
    rt = runtimes["ollama" if runtime == "Ollama" else "magnitude"]

    if not rt["reachable"]:
        res["status"] = "down"
        res["error"] = f"{runtime} unreachable at {rt['url']} ({rt['error']})"
        return res
    if not target.get("installed") and target.get("try_anyway"):
        target = dict(target, installed=True)  # Magnitude answered but did not list it: try the known id once
    if not target.get("installed"):
        res["status"] = "down"
        res["missing"] = True
        res["error"] = f"{target['name']} not found in {runtime} model list (missing)"
        return res

    if runtime == "Ollama":
        body: dict[str, Any] = {"model": target["backend_id"], "prompt": PROMPT, "stream": False, "keep_alive": "5m",
                                "options": {"temperature": 0, "num_predict": 16, "seed": 0}}
        if target["family"] == "qwen":
            body["think"] = False
        elif target["family"] == "mistral":
            body["think"] = "low"
            body["options"]["num_predict"] = 256
    else:
        effort = magnitude_reasoning_effort(target["backend_id"], target["family"])
        body = {"model": target["backend_id"], "messages": [{"role": "user", "content": PROMPT}],
                "temperature": 0, "max_tokens": 256 if effort == "low" else 16, "stream": False,
                "reasoning_effort": effort}
    try:
        with (nullcontext() if runtime == "Ollama" else magnitude_inference_lock()):
            t0 = time.monotonic()
            timeout = LOCAL_TIMEOUT if runtime == "Ollama" else MAGNITUDE_TIMEOUT
            _, payload, err = http_json(endpoint, method="POST", body=body, timeout=timeout)
            elapsed = time.monotonic() - t0
    except TimeoutError as exc:
        res["status"] = "down"
        res["error"] = str(exc)
        return res
    res["latency_ms"] = round(elapsed * 1000)
    if err or not isinstance(payload, dict):
        res["status"] = "down"
        res["error"] = api_error_text(payload, err) if err else "Unparseable response"
        if "not found" in str(res["error"]).lower():
            res["missing"] = True
            res["error"] = f"{target['name']} missing: {res['error']}"
        return res

    classification_s = elapsed
    if runtime == "Ollama":
        text = str(payload.get("response") or "") or str(payload.get("thinking") or "")
        ec, ed = payload.get("eval_count"), payload.get("eval_duration")
        if isinstance(ec, (int, float)) and isinstance(ed, (int, float)) and ed > 0:
            res["tokens_per_sec"] = round(ec / (ed / 1e9), 1)
    else:
        text = ""
        choices = payload.get("choices") or []
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            text = content_text(msg.get("content")) or content_text(choices[0].get("text"))
        usage = payload.get("usage") or {}
        ct = usage.get("completion_tokens") if isinstance(usage, dict) else None
        if isinstance(ct, (int, float)) and ct > 0 and elapsed > 0:
            res["tokens_per_sec"] = round(ct / elapsed, 1)
        decode_rate = magnitude_decode_rate(payload)
        if decode_rate is not None:
            res["tokens_per_sec"] = decode_rate
        inference = magnitude_inference_seconds(payload)
        if inference is not None and inference <= elapsed:
            # Every 12-hour probe starts after Magnitude's idle unload, and switching
            # between Gemma and Mistral replaces the resident model.
            res["inference_ms"] = round(inference * 1000)
            res["load_ms"] = round(max(0.0, elapsed - inference) * 1000)
            classification_s = inference
    res["response"] = text.strip()[:80]
    res["status"], res["error"] = classify(text, classification_s)
    if res["status"] == "healthy":
        res["response"] = "OK"
    return res


# ---------------------------------------------------------------- cloud probes

def env_set(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def openrouter_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    return key


def openrouter_key_available() -> bool:
    return bool(openrouter_key())


def openrouter_model(family: str) -> str:
    override = os.environ.get(f"LLM_PROBE_{family.upper()}_MODEL", "").strip()
    if override:
        return override
    alias = {"claude": "claude", "openai": "gpt", "grok": "grok"}[family]
    aliases_file = os.environ.get("OPENROUTER_ALIASES_FILE", "").strip()
    for path in ([Path(aliases_file).expanduser()] if aliases_file else []):
        try:
            aliases = json.loads(path.read_text())
            if isinstance(aliases, dict) and aliases.get(alias):
                return str(aliases[alias])
        except (OSError, ValueError):
            pass
    return OPENROUTER_DEFAULT_MODELS[family]


def extract_chat_text(payload: Any) -> str:
    if isinstance(payload, dict):
        choices = payload.get("choices") or []
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = msg.get("content")
            if isinstance(content, list):
                return "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
            return str(content or choices[0].get("text") or "")
    return ""


def probe_cloud(fam: dict[str, str], policy: dict[str, Any], allow_cloud: bool) -> dict[str, Any]:
    family = fam["family"]
    res = base_result(fam["id"], fam["name"], family, "API", "", "cloud")
    route = None
    if family == "claude" and env_set("ANTHROPIC_API_KEY"):
        route = "anthropic"
    elif family == "openai" and env_set("OPENAI_API_KEY"):
        route = "openai"
    elif family == "grok" and env_set("XAI_API_KEY"):
        route = "xai"
    elif openrouter_key_available():
        route = "openrouter"

    request_flags: list[str] = []
    if route == "openrouter":
        request_flags = ['OpenRouter request sets provider.data_collection = "deny"',
                         "OpenRouter request sets provider.zdr = true (routes only to ZDR endpoints)"]
    elif route == "openai":
        request_flags = ["OpenAI request sets store = false (not stored in dashboard/logs)"]

    if route is None:
        res["status"] = "not_configured"
        if family == "claude":
            extra = " (a Claude subscription/OAuth token is present but is not used for health probes)" if env_set("CLAUDE_CODE_OAUTH_TOKEN") else ""
            res["error"] = "No ANTHROPIC_API_KEY or OpenRouter key on this host" + extra
        elif family == "openai":
            res["error"] = "No OPENAI_API_KEY or OpenRouter key on this host"
        else:
            res["error"] = "No XAI_API_KEY or OpenRouter key on this host"
        res["zdr"] = cloud_zdr(family, "", [], policy, configured=False)
        return res

    direct_defaults = {"anthropic": "claude-sonnet-5", "openai": "gpt-5.1", "xai": "grok-4"}
    model = openrouter_model(family) if route == "openrouter" else (
        os.environ.get(f"LLM_PROBE_{family.upper()}_MODEL", "").strip() or direct_defaults[route])
    res["model"] = model
    res["route"] = route
    res["runtime"] = {"openrouter": "OpenRouter", "anthropic": "Anthropic API", "openai": "OpenAI API", "xai": "xAI API"}[route]
    res["zdr"] = cloud_zdr(family, route, request_flags, policy, configured=True)

    if route == "anthropic":
        endpoint = "https://api.anthropic.com/v1/messages"
        body: dict[str, Any] = {"model": model, "max_tokens": 16, "temperature": 0,
                                "messages": [{"role": "user", "content": PROMPT}]}
        headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(), "anthropic-version": "2023-06-01"}
    elif route == "openai":
        endpoint = "https://api.openai.com/v1/chat/completions"
        body = {"model": model, "messages": [{"role": "user", "content": PROMPT}], "max_completion_tokens": 16, "store": False}
        headers = {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"].strip()}
    elif route == "xai":
        endpoint, xai_url_error = xai_endpoint()
        body = {"model": model, "messages": [{"role": "user", "content": PROMPT}], "max_tokens": 16, "temperature": 0}
        headers = {"Authorization": "Bearer " + os.environ["XAI_API_KEY"].strip()}
    else:
        endpoint = f"{OPENROUTER_BASE}/chat/completions"
        body = {"model": model, "messages": [{"role": "user", "content": PROMPT}], "max_tokens": 16, "temperature": 0,
                "provider": {"data_collection": "deny", "zdr": True}}
        headers = {"Authorization": "Bearer " + openrouter_key(), "HTTP-Referer": "https://gratefulnet.example",
                   "X-Title": "GratefulNet LLM Probe"}
    res["endpoint"] = endpoint

    if route == "xai":
        res["zdr"] = xai_zdr({}, skipped=not allow_cloud)
        if not allow_cloud:
            res["status"] = "skipped"
            res["error"] = "Cloud probing disabled (--no-cloud)"
            return res
        if xai_url_error:
            res["status"] = "down"
            res["error"] = xai_url_error
            return res

    if not allow_cloud:
        res["status"] = "skipped"
        res["error"] = "Cloud probing disabled (--no-cloud)"
        return res

    t0 = time.monotonic()
    if route == "xai":
        received_headers: dict[str, str] = {}
        status, payload, err = http_json(endpoint, method="POST", body=body, headers=headers,
                                         timeout=CLOUD_TIMEOUT, response_headers=received_headers)
        res["zdr"] = xai_zdr(received_headers)
    else:
        status, payload, err = http_json(endpoint, method="POST", body=body, headers=headers, timeout=CLOUD_TIMEOUT)
    elapsed = time.monotonic() - t0
    res["latency_ms"] = round(elapsed * 1000)
    if err or not isinstance(payload, dict):
        res["status"] = "down"
        res["error"] = api_error_text(payload, err)
        if route == "openrouter" and status in (404, 503):
            res["zdr"]["checks"].append({"ok": False, "text": "Request failed; if no ZDR endpoint exists for this model, OpenRouter refuses provider.zdr requests"})
        return res
    if route == "anthropic":
        text = "".join(str(p.get("text", "")) for p in (payload.get("content") or []) if isinstance(p, dict))
        out_tokens = (payload.get("usage") or {}).get("output_tokens")
    else:
        text = extract_chat_text(payload)
        out_tokens = (payload.get("usage") or {}).get("completion_tokens")
        if route == "openrouter" and payload.get("provider"):
            res["provider"] = str(payload.get("provider"))
    if isinstance(out_tokens, (int, float)) and out_tokens > 0 and elapsed > 0:
        res["tokens_per_sec"] = round(out_tokens / elapsed, 1)
    res["response"] = text.strip()[:80]
    res["status"], res["error"] = classify(text, elapsed)
    return res


# ---------------------------------------------------------------- OpenRouter credit

def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def check_openrouter_credit() -> dict[str, Any]:
    green = _float_env("OPENROUTER_GREEN_THRESHOLD", 10.0)
    amber = _float_env("OPENROUTER_AMBER_THRESHOLD", 2.0)
    out: dict[str, Any] = {
        "status": "not_configured", "label": "Not configured", "remaining_usd": None,
        "total_credits_usd": None, "total_usage_usd": None, "key_limit_remaining_usd": None,
        "thresholds": {"green": green, "amber": amber}, "checked_at": iso(utc_now()), "error": None,
    }
    if not openrouter_key_available():
        out["error"] = "OPENROUTER_API_KEY not set on this host"
        return out
    headers = {"Authorization": "Bearer " + openrouter_key()}
    _, payload, err = http_json(f"{OPENROUTER_BASE}/credits", headers=headers, timeout=20)
    if err or not isinstance(payload, dict):
        out.update({"status": "down", "label": "Out / critically low", "error": "Credits API error: " + api_error_text(payload, err)})
        return out
    data = payload.get("data", payload)
    tc = data.get("total_credits") if isinstance(data, dict) else None
    tu = data.get("total_usage") if isinstance(data, dict) else None
    if not (isinstance(tc, (int, float)) and isinstance(tu, (int, float))):
        out.update({"status": "down", "label": "Out / critically low", "error": "Credits API returned no totals"})
        return out
    remaining = float(tc) - float(tu)
    out["total_credits_usd"] = round(float(tc), 4)
    out["total_usage_usd"] = round(float(tu), 4)
    out["remaining_usd"] = round(remaining, 4)

    _, kp, kerr = http_json(f"{OPENROUTER_BASE}/key", headers=headers, timeout=20)
    if not kerr and isinstance(kp, dict):
        kd = kp.get("data", kp)
        lr = kd.get("limit_remaining") if isinstance(kd, dict) else None
        if isinstance(lr, (int, float)):
            out["key_limit_remaining_usd"] = round(float(lr), 4)
            remaining = min(remaining, float(lr))
            out["effective_remaining_usd"] = round(remaining, 4)

    if remaining >= green:
        out["status"], out["label"] = "healthy", "Plenty of credit"
    elif remaining >= amber:
        out["status"], out["label"] = "degraded", "Ending soon"
    else:
        out["status"], out["label"] = "down", "Out / critically low"
    return out


# ---------------------------------------------------------------- orchestration

def read_previous(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def run_probe(output: Path, *, allow_cloud: bool = True, trigger: str = "scheduled") -> dict[str, Any]:
    lock_path = output.with_name(output.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        started = utc_now()
        policy = load_policy()
        targets, runtimes = discover_local()
        models = [probe_local(t, runtimes) for t in targets]
        for fam in CLOUD_FAMILIES:
            models.append(probe_cloud(fam, policy, allow_cloud))
        credit = check_openrouter_credit()
        finished = utc_now()

        previous = read_previous(output)
        history = previous.get("history") if isinstance(previous.get("history"), list) else []
        history = list(history)
        history.append({
            "checked_at": iso(finished),
            "trigger": trigger,
            "statuses": {m["id"]: m["status"] for m in models},
            "zdr": {m["id"]: (m.get("zdr") or {}).get("state") for m in models},
            "openrouter": credit["status"],
        })
        history = history[-HISTORY_RUNS:]

        for m in models:
            streak = 0
            for h in reversed(history):
                if (h.get("statuses") or {}).get(m["id"]) == "healthy":
                    streak += 1
                else:
                    break
            seen = [h for h in history if m["id"] in (h.get("statuses") or {})]
            passed = [h for h in seen if h["statuses"][m["id"]] == "healthy"]
            m["pass_streak"] = streak
            m["uptime_pct"] = round(100.0 * len(passed) / len(seen), 1) if seen else None
            m["checked_at"] = iso(finished)
            m["next_check_at"] = iso(finished + timedelta(hours=INTERVAL_HOURS))

        counts: dict[str, int] = {}
        for m in models:
            counts[m["status"]] = counts.get(m["status"], 0) + 1
        result = {
            "schema": 1,
            "interval_hours": INTERVAL_HOURS,
            "trigger": trigger,
            "started_at": iso(started),
            "checked_at": iso(finished),
            "next_check_at": iso(finished + timedelta(hours=INTERVAL_HOURS)),
            "host": socket.gethostname(),
            "runtimes": runtimes,
            "summary": counts,
            "models": models,
            "openrouter_credit": credit,
            "history": history,
        }
        atomic_write(output, result)
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description="GratefulNet 12-hour LLM health + ZDR probe")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help=f"Output JSON (default {DEFAULT_OUTPUT})")
    parser.add_argument("--no-cloud", action="store_true", help="Skip cloud LLM inference calls")
    parser.add_argument("--trigger", default="scheduled", choices=["scheduled", "manual", "startup"])
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    result = run_probe(args.output, allow_cloud=not args.no_cloud, trigger=args.trigger)
    if not args.quiet:
        for m in result["models"]:
            z = m.get("zdr") or {}
            print(f"{m['name']:<28} {m['runtime']:<14} {m['status']:<15} {z.get('label', '')}"
                  + (f"  ({m['error']})" if m.get("error") else ""))
        c = result["openrouter_credit"]
        rem = c.get("remaining_usd")
        print(f"{'OpenRouter credit':<28} {c['status']:<15} " + (f"${rem:.2f} remaining" if isinstance(rem, (int, float)) else (c.get("error") or "")))
        print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
