#!/usr/bin/env python3
"""
GratefulNet Tailscale Homelab Dashboard — Server (stdlib-only)

Serves static/ and read-only JSON APIs:
  GET  /api/snapshot
  GET  /api/status      (alias of /api/snapshot)
  GET  /api/traffic
  GET  /api/activity
  POST /api/speedtest   (streams NDJSON progress events for Local Models speed test)
  GET  /api/llm-health  (latest 12-hour LLM health + ZDR probe result)
  GET  /api/llm-probe   (on-demand probe run state)
  POST /api/llm-probe   (start an on-demand LLM health + ZDR test; debounced)

Usage:
  python3 server.py --preview
  python3 server.py --host tailscale --port 8787
"""

from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import collector
import llm_probe

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"

PREVIEW_MODE = False
REFRESH_SECONDS = 15
_WRITE_LOCK = threading.Lock()


def refresh_snapshots() -> None:
    with _WRITE_LOCK:
        collector.write_all(preview=PREVIEW_MODE)


def refresh_loop() -> None:
    while True:
        time.sleep(REFRESH_SECONDS)
        try:
            refresh_snapshots()
        except Exception as exc:  # keep serving the last good snapshot
            sys.stderr.write(f"[server] refresh failed: {exc}\n")


def load_json_or_generate(filename: str) -> bytes:
    path = DATA_DIR / filename
    if not path.exists():
        refresh_snapshots()
    return path.read_bytes()


def resolve_bind_host(requested: str) -> str:
    """Bind to the Tailscale IPv4 address unless an explicit address is given.

    'tailscale' (default) auto-detects via the tailscale CLI, then falls back to
    127.0.0.1. Never binds 0.0.0.0, so the dashboard is not exposed on LAN/public
    interfaces.
    """
    if requested and requested not in ("tailscale", "auto"):
        if requested in ("0.0.0.0", "::", "*"):
            raise SystemExit("Refusing to bind all interfaces; use the Tailscale address or 127.0.0.1")
        return requested
    ip = collector.tailscale_ipv4()
    if ip:
        return ip
    sys.stderr.write("[server] Tailscale IPv4 not available; binding 127.0.0.1\n")
    return "127.0.0.1"


def stream_simulated_speedtest(handler: BaseHTTPRequestHandler, model_id: str) -> None:
    targets = {
        "mistral-5-nano-95b": {"tok_s": 38.4, "load_s": 1.65},
        "gemma-4-e2b": {"tok_s": 114.6, "load_s": 0.55},
        "qwen3-14b": {"tok_s": 54.2, "load_s": 1.05},
    }
    cfg = targets.get(model_id, {"tok_s": 46.0, "load_s": 1.1})
    rng = random.Random(int(time.time() * 100) % 10000)

    def send_event(obj: dict[str, Any]) -> None:
        line = (json.dumps(obj) + "\n").encode("utf-8")
        handler.wfile.write(line)
        handler.wfile.flush()

    load_steps = 8
    step_dt = cfg["load_s"] / load_steps
    t0 = time.monotonic()
    for i in range(1, load_steps + 1):
        time.sleep(min(step_dt, 0.16))
        send_event({
            "phase": "loading",
            "progress": round(i / load_steps, 3),
            "load_s": round(time.monotonic() - t0, 2),
        })
    actual_load = round(cfg["load_s"] + rng.uniform(-0.08, 0.08), 2)

    decode_steps = 18
    for i in range(1, decode_steps + 1):
        time.sleep(0.11)
        ramp = min(1.0, 0.62 + (i / decode_steps) * 0.42)
        tok = round(cfg["tok_s"] * ramp + rng.uniform(-1.8, 1.8), 1)
        send_event({
            "phase": "decoding",
            "progress": round(i / decode_steps, 3),
            "tok_s": max(8.0, tok),
            "load_s": actual_load,
        })

    final_tok = round(cfg["tok_s"] + rng.uniform(-0.9, 0.9), 1)
    send_event({
        "phase": "done",
        "tok_s": final_tok,
        "load_s": actual_load,
        "memory_released": True,
        "simulated": True,
    })


_EVENT_LOCK = threading.Lock()


def _send_event(handler: BaseHTTPRequestHandler, obj: dict[str, Any]) -> None:
    with _EVENT_LOCK:
        handler.wfile.write((json.dumps(obj) + "\n").encode("utf-8"))
        handler.wfile.flush()


def _backend_for(model_id: str) -> dict[str, str]:
    known = collector.MODEL_BACKENDS.get(model_id)
    if known:
        return dict(known)
    return {"engine": "Magnitude", "backend_id": model_id}


def stream_live_speedtest(handler: BaseHTTPRequestHandler, model_id: str) -> None:
    """Live 3-phase decode benchmark against Magnitude or Ollama on localhost."""
    backend = _backend_for(model_id)
    prompt = "Count from 1 to 40 separated by commas, no extra text."
    t0 = time.monotonic()
    _send_event(handler, {"phase": "loading", "progress": 0.15, "load_s": 0.0, "simulated": False})

    stop = threading.Event()

    def heartbeat() -> None:
        progress = 0.15
        while not stop.wait(0.6):
            progress = min(0.85, progress + 0.06)
            try:
                _send_event(handler, {
                    "phase": "loading",
                    "progress": round(progress, 3),
                    "load_s": round(time.monotonic() - t0, 2),
                    "simulated": False,
                })
            except OSError:
                return

    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()

    magnitude_lock = None
    try:
        if backend["engine"] != "Ollama":
            lock = llm_probe.magnitude_inference_lock()
            lock.__enter__()
            magnitude_lock = lock
            # Exclude time spent waiting for the health probe from the benchmark itself.
            t0 = time.monotonic()
        if backend["engine"] == "Ollama":
            url = f"{collector.OLLAMA_URL}/api/generate"
            body = json.dumps({
                "model": backend["backend_id"],
                "prompt": prompt,
                "stream": True,
                "keep_alive": 0,
                "options": {"num_predict": 64},
            }).encode("utf-8")
        else:
            url = collector.MAGNITUDE_CHAT_URL
            effort = llm_probe.magnitude_reasoning_effort(backend["backend_id"], llm_probe.family_of(model_id))
            body = json.dumps({
                "model": backend["backend_id"],
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 256 if effort == "low" else 64,
                "stream": True,
                "stream_options": {"include_usage": True},
                "reasoning_effort": effort,
            }).encode("utf-8")

        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        first_token_at: float | None = None
        token_events = 0
        final: dict[str, Any] = {}
        usage_tokens = 0
        timings: dict[str, Any] = {}

        # Cold loads of the 33 GB Mistral model have exceeded 180 seconds.
        timeout = 180.0 if backend["engine"] == "Ollama" else 600.0
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if backend["engine"] == "Ollama":
                for raw in resp:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        continue
                    piece = chunk.get("response") or ""
                    if piece and first_token_at is None:
                        first_token_at = time.monotonic()
                        stop.set()
                        _send_event(handler, {
                            "phase": "decoding",
                            "progress": 0.2,
                            "tok_s": 0.0,
                            "load_s": round(first_token_at - t0, 2),
                            "simulated": False,
                        })
                    if piece:
                        token_events += 1
                        elapsed_dec = max(0.05, time.monotonic() - (first_token_at or t0))
                        _send_event(handler, {
                            "phase": "decoding",
                            "progress": round(min(0.95, 0.2 + token_events / 80.0), 3),
                            "tok_s": round(token_events / elapsed_dec, 1),
                            "load_s": round((first_token_at or time.monotonic()) - t0, 2),
                            "simulated": False,
                        })
                    if chunk.get("done"):
                        final = chunk
            else:
                for raw in resp:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    if line.startswith("data:"):
                        line = line[5:].strip()
                    if line == "[DONE]":
                        break
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(chunk, dict):
                        if chunk.get("error"):
                            raise ValueError(llm_probe.api_error_text(chunk, "Magnitude stream error"))
                        final = chunk
                        if isinstance(chunk.get("timings"), dict):
                            timings = chunk["timings"]
                        usage = chunk.get("usage") or {}
                        if isinstance(usage, dict) and usage.get("completion_tokens"):
                            usage_tokens = int(usage["completion_tokens"])
                        choices = chunk.get("choices") or []
                        piece = ""
                        if choices and isinstance(choices[0], dict):
                            delta = choices[0].get("delta") or {}
                            piece = (delta.get("content") or choices[0].get("text")
                                     or delta.get("reasoning_content") or delta.get("reasoning") or "")
                        if piece and first_token_at is None:
                            first_token_at = time.monotonic()
                            stop.set()
                        if piece:
                            token_events += 1
                            elapsed_dec = max(0.05, time.monotonic() - (first_token_at or t0))
                            _send_event(handler, {
                                "phase": "decoding",
                                "progress": round(min(0.95, 0.2 + token_events / 80.0), 3),
                                "tok_s": round(token_events / elapsed_dec, 1),
                                "load_s": round((first_token_at or time.monotonic()) - t0, 2),
                                "simulated": False,
                            })

        stop.set()
        elapsed = max(0.05, time.monotonic() - t0)
        if backend["engine"] == "Ollama":
            eval_count = int(final.get("eval_count") or token_events or 0)
            eval_ns = final.get("eval_duration")
            load_ns = final.get("load_duration")
            tok_s = round(eval_count / (eval_ns / 1e9), 1) if eval_ns else round(eval_count / max(0.05, elapsed), 1)
            load_s = round(load_ns / 1e9, 2) if load_ns else round(((first_token_at or time.monotonic()) - t0), 2)
        else:
            eval_count = usage_tokens or token_events
            decode_elapsed = max(0.05, time.monotonic() - (first_token_at or t0))
            tok_s = round(eval_count / decode_elapsed, 1) if eval_count else 0.0
            reported_rate = llm_probe.magnitude_decode_rate({"timings": timings})
            if reported_rate is not None:
                tok_s = reported_rate
            load_s = round(((first_token_at or time.monotonic()) - t0), 2)

        stop.set()
        if backend["engine"] != "Ollama" and not eval_count:
            raise ValueError("Magnitude returned no generated tokens")
        _send_event(handler, {
            "phase": "done",
            "tok_s": tok_s,
            "load_s": load_s,
            "memory_released": True,
            "simulated": False,
            "tokens": eval_count,
        })
    except (urllib.error.URLError, TimeoutError, ValueError, OSError, json.JSONDecodeError, http.client.HTTPException) as exc:
        stop.set()
        detail = exc.__class__.__name__
        if isinstance(exc, urllib.error.HTTPError):
            parsed = None
            try:
                parsed = json.loads(exc.read().decode("utf-8", errors="replace"))
            except (ValueError, OSError):
                pass
            detail = f"HTTP {exc.code}: " + llm_probe.api_error_text(parsed, str(exc.reason))
        elif isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
            detail = "timed out waiting for the model"
        elif str(exc):
            detail += f": {str(exc)[:200]}"
        try:
            _send_event(handler, {
                "phase": "done",
                "tok_s": 0.0,
                "load_s": round(time.monotonic() - t0, 2),
                "memory_released": False,
                "simulated": False,
                "error": f"Live speed test failed: {detail}",
            })
        except OSError:
            pass  # The browser already disconnected.
    finally:
        stop.set()
        if magnitude_lock is not None:
            magnitude_lock.__exit__(None, None, None)


# ---------------------------------------------------------------- LLM probe (on-demand)

LLM_PROBE_SCRIPT = BASE_DIR / "llm_probe.py"
LLM_HEALTH_PATH = DATA_DIR / "llm-health.json"
LLM_PROBE_MIN_GAP_SECONDS = 60
_LLM_PROBE_LOCK = threading.Lock()
_LLM_PROBE_STATE: dict[str, Any] = {"running": False, "started_at": None, "finished_at": None, "error": None, "last_start_mono": None}


def _run_llm_probe_background() -> None:
    import subprocess
    err = None
    try:
        proc = subprocess.run(
            [sys.executable, str(LLM_PROBE_SCRIPT), "--output", str(LLM_HEALTH_PATH), "--trigger", "manual", "--quiet"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3600, check=False,
        )
        if proc.returncode != 0:
            err = f"probe exited {proc.returncode}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        err = f"probe failed: {exc.__class__.__name__}"
    try:
        refresh_snapshots()
    except Exception as exc:
        err = err or f"snapshot refresh failed: {exc.__class__.__name__}"
    with _LLM_PROBE_LOCK:
        _LLM_PROBE_STATE.update({"running": False, "finished_at": time.time(), "error": err})


def start_llm_probe() -> tuple[int, dict[str, Any]]:
    """Start one probe run; concurrent or too-frequent requests are refused (debounced)."""
    with _LLM_PROBE_LOCK:
        if _LLM_PROBE_STATE["running"]:
            return 409, {"started": False, "running": True, "reason": "A test is already running"}
        last = _LLM_PROBE_STATE["last_start_mono"]
        if last is not None and time.monotonic() - last < LLM_PROBE_MIN_GAP_SECONDS:
            wait = int(LLM_PROBE_MIN_GAP_SECONDS - (time.monotonic() - last)) + 1
            return 429, {"started": False, "running": False, "reason": f"Please wait {wait}s before testing again"}
        _LLM_PROBE_STATE.update({"running": True, "started_at": time.time(), "error": None, "last_start_mono": time.monotonic()})
    if PREVIEW_MODE:
        def finish_preview() -> None:
            time.sleep(1.5)
            with _LLM_PROBE_LOCK:
                _LLM_PROBE_STATE.update({"running": False, "finished_at": time.time(), "error": None})
        threading.Thread(target=finish_preview, daemon=True).start()
        return 202, {"started": True, "running": True, "simulated": True}
    threading.Thread(target=_run_llm_probe_background, daemon=True).start()
    return 202, {"started": True, "running": True, "simulated": False}


def llm_probe_status() -> dict[str, Any]:
    with _LLM_PROBE_LOCK:
        st = dict(_LLM_PROBE_STATE)
    st.pop("last_start_mono", None)
    return st


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "GratefulNet/4.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"[server] {self.address_string()} - {fmt % args}\n")

    def _send_bytes(self, body: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]

        if path in ("/api/snapshot", "/api/status"):
            self._send_bytes(load_json_or_generate("snapshot.json"), "application/json; charset=utf-8")
            return
        if path == "/api/traffic":
            self._send_bytes(load_json_or_generate("traffic_history.json"), "application/json; charset=utf-8")
            return
        if path == "/api/activity":
            self._send_bytes(load_json_or_generate("activity.json"), "application/json; charset=utf-8")
            return
        if path == "/api/llm-probe":
            self._send_bytes(json.dumps(llm_probe_status()).encode("utf-8"), "application/json; charset=utf-8")
            return
        if path == "/api/llm-health":
            try:
                body = LLM_HEALTH_PATH.read_bytes()
            except OSError:
                body = json.dumps(collector.load_llm_health(preview=PREVIEW_MODE)).encode("utf-8")
            self._send_bytes(body, "application/json; charset=utf-8")
            return

        if path == "/" or path == "":
            rel = "index.html"
        else:
            rel = path.lstrip("/")

        target = (STATIC_DIR / rel).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._send_bytes(b"Not Found", "text/plain; charset=utf-8", HTTPStatus.NOT_FOUND)
            return

        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._send_bytes(target.read_bytes(), ctype)

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/llm-probe":
            length = int(self.headers.get("Content-Length") or "0")
            if length > 0:
                self.rfile.read(min(length, 8192))
            code, payload = start_llm_probe()
            self._send_bytes(json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8", code)
            return
        if path != "/api/speedtest":
            self._send_bytes(b"Not Found", "text/plain; charset=utf-8", HTTPStatus.NOT_FOUND)
            return

        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(min(length, 8192)) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            payload = {}

        model_id = str(payload.get("model_id") or "mistral-5-nano-95b")
        demo = bool(payload.get("demo", False))

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        if PREVIEW_MODE or demo:
            stream_simulated_speedtest(self, model_id)
        else:
            stream_live_speedtest(self, model_id)


def main() -> int:
    global PREVIEW_MODE
    parser = argparse.ArgumentParser(description="GratefulNet Tailscale Dashboard Server")
    parser.add_argument("--host", default=os.environ.get("GRATEFULNET_HOST", "tailscale"), help="Bind address, or 'tailscale' to auto-detect the Tailscale IPv4 (falls back to 127.0.0.1)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("GRATEFULNET_PORT", "8787")), help="Bind port (default: 8787)")
    parser.add_argument("--preview", action="store_true", help="Serve preview snapshots and simulated speed tests")
    parser.add_argument("--refresh", type=int, default=int(os.environ.get("GRATEFULNET_REFRESH_SECONDS", "15")), help="Seconds between live snapshot refreshes")
    args = parser.parse_args()

    global REFRESH_SECONDS
    PREVIEW_MODE = args.preview
    REFRESH_SECONDS = max(5, args.refresh)
    host = "127.0.0.1" if PREVIEW_MODE and args.host == "tailscale" else resolve_bind_host(args.host)

    refresh_snapshots()
    if not PREVIEW_MODE:
        threading.Thread(target=refresh_loop, daemon=True).start()

    httpd = ThreadingHTTPServer((host, args.port), DashboardHandler)
    print(f"GratefulNet dashboard listening on http://{host}:{args.port} (mode={'preview' if PREVIEW_MODE else 'live'})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
