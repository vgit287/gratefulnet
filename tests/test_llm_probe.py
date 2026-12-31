"""Unit tests for llm_probe.py, collector llm_health and server /api/llm-probe.

All model servers are local mocks; no real cloud API is called and no key is used.
Run:  python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import llm_probe  # noqa: E402

GEMMA = "hf:google/gemma-4-E2B-it-qat-q4_0-gguf/gemma-4-E2B_q4_0-it.gguf"
MISTRAL = "hf:magnitudedev/NemoChonk-Nano-95B-A7B-Preview-GGUF/IQ2_XXS/NemoChonk-Nano-95B-A7B-Preview-IQ2_XXS.gguf"


class MockState:
    mag_models = [GEMMA, MISTRAL]
    mag_reply = {GEMMA: "OK", MISTRAL: "OK"}
    mag_error = set()
    oll_models = ["qwen3:14b-q4_K_M", "llama3.2:3b"]
    oll_reply = "OK"
    requests: list = []


def make_handler():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/inference/v1/models":
                return self._json(200, {"data": [{"id": m} for m in MockState.mag_models]})
            if self.path == "/api/tags":
                return self._json(200, {"models": [{"name": m} for m in MockState.oll_models]})
            self._json(404, {"error": "nope"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            MockState.requests.append((self.path, body))
            if self.path == "/inference/v1/chat/completions":
                model = body.get("model")
                if model in MockState.mag_error:
                    return self._json(500, {"error": {"message": "llama runner crashed"}})
                if model not in MockState.mag_models:
                    return self._json(404, {"error": {"message": "model not found"}})
                return self._json(200, {"choices": [{"message": {"content": MockState.mag_reply.get(model, "OK")}}],
                                        "usage": {"completion_tokens": 2}})
            if self.path == "/api/generate":
                return self._json(200, {"response": MockState.oll_reply, "eval_count": 3, "eval_duration": 100_000_000, "done": True})
            self._json(404, {"error": "nope"})
    return H


CLOUD_ENV = ["XAI_API_BASE_URL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY", "OPENROUTER_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN",
             "CLAUDE_ZDR_CONFIRMED", "OPENAI_ZDR_CONFIRMED", "GROK_ZDR_CONFIRMED", "OPENROUTER_ZDR_CONFIRMED"]


class ProbeTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler())
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "llm-health.json"
        self.base_lock_patch = mock.patch.object(llm_probe, "MAGNITUDE_LOCK_PATH", Path(self.tmp.name) / "base-magnitude.lock")
        self.base_lock_patch.start()
        self.addCleanup(self.base_lock_patch.stop)
        self.saved_env = {k: os.environ.get(k) for k in CLOUD_ENV}
        for k in CLOUD_ENV:
            os.environ.pop(k, None)
        self.saved = (llm_probe.MAGNITUDE_URL, llm_probe.OLLAMA_URL, llm_probe.openrouter_key)
        llm_probe.MAGNITUDE_URL = f"http://127.0.0.1:{self.port}"
        llm_probe.OLLAMA_URL = f"http://127.0.0.1:{self.port}"
        llm_probe.openrouter_key = lambda: ""  # never touch the real key file
        MockState.mag_models = [GEMMA, MISTRAL]
        MockState.mag_reply = {GEMMA: "OK", MISTRAL: "OK"}
        MockState.mag_error = set()
        MockState.oll_models = ["qwen3:14b-q4_K_M", "llama3.2:3b"]
        MockState.oll_reply = "OK"
        MockState.requests = []

    def tearDown(self):
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        llm_probe.MAGNITUDE_URL, llm_probe.OLLAMA_URL, llm_probe.openrouter_key = self.saved
        self.tmp.cleanup()

    def by_id(self, result):
        return {m["id"]: m for m in result["models"]}


class TestLocalProbe(ProbeTestBase):
    def test_healthy_gemma_mistral_and_discovery(self):
        res = llm_probe.run_probe(self.out)
        m = self.by_id(res)
        for mid in ("gemma-4-e2b", "mistral-5-nano-95b", "qwen3-14b"):
            self.assertEqual(m[mid]["status"], "healthy", m[mid])
            self.assertIsInstance(m[mid]["latency_ms"], int)
            self.assertTrue(m[mid]["checked_at"].endswith("Z"))
        self.assertEqual(m["qwen3-14b"]["tokens_per_sec"], 30.0)
        self.assertIn("ollama-llama3.2-3b", m, "auto-discovered Ollama model missing")
        self.assertEqual(m["gemma-4-e2b"]["family"], "gemma")
        self.assertEqual(m["mistral-5-nano-95b"]["family"], "mistral")
        # deterministic request options
        gen = [b for p, b in MockState.requests if p == "/api/generate"][0]
        self.assertEqual(gen["options"]["temperature"], 0)
        self.assertFalse(gen["stream"])
        self.assertTrue(self.out.exists())
        self.assertFalse(list(self.out.parent.glob("*.tmp")))

    def test_local_zdr_loopback_verified(self):
        m = self.by_id(llm_probe.run_probe(self.out))
        for mid in ("gemma-4-e2b", "mistral-5-nano-95b", "qwen3-14b"):
            z = m[mid]["zdr"]
            self.assertTrue(z["verified"])
            self.assertEqual(z["mode"], "LOCAL_ONLY")
            self.assertEqual(z["label"], "ZDR Verified")

    def test_missing_mistral_reported_down(self):
        MockState.mag_models = [GEMMA]
        m = self.by_id(llm_probe.run_probe(self.out))
        self.assertEqual(m["gemma-4-e2b"]["status"], "healthy")
        self.assertEqual(m["mistral-5-nano-95b"]["status"], "down")
        self.assertIn("missing", m["mistral-5-nano-95b"]["error"])

    def test_gemma_found_in_ollama_when_not_in_magnitude(self):
        MockState.mag_models = [MISTRAL]
        MockState.oll_models = ["qwen3:14b-q4_K_M", "gemma3:12b"]
        m = self.by_id(llm_probe.run_probe(self.out))
        self.assertEqual(m["gemma-4-e2b"]["runtime"], "Ollama")
        self.assertEqual(m["gemma-4-e2b"]["status"], "healthy")

    def test_error_model_down(self):
        MockState.mag_error = {MISTRAL}
        m = self.by_id(llm_probe.run_probe(self.out))
        self.assertEqual(m["mistral-5-nano-95b"]["status"], "down")
        self.assertIn("crashed", m["mistral-5-nano-95b"]["error"])

    def test_unexpected_output_degraded(self):
        MockState.oll_reply = "Sure, here you go: OK"
        m = self.by_id(llm_probe.run_probe(self.out))
        self.assertEqual(m["qwen3-14b"]["status"], "degraded")

    def test_runtime_unreachable_down(self):
        llm_probe.OLLAMA_URL = "http://127.0.0.1:9"
        llm_probe.MAGNITUDE_URL = "http://127.0.0.1:9"
        m = self.by_id(llm_probe.run_probe(self.out))
        for mid in ("gemma-4-e2b", "mistral-5-nano-95b", "qwen3-14b"):
            self.assertEqual(m[mid]["status"], "down")
            self.assertIn("unreachable", m[mid]["error"])

    def test_history_rolls_and_streak(self):
        for _ in range(16):
            res = llm_probe.run_probe(self.out)
        self.assertEqual(len(res["history"]), 14)
        self.assertEqual(self.by_id(res)["gemma-4-e2b"]["pass_streak"], 14)
        self.assertEqual(self.by_id(res)["gemma-4-e2b"]["uptime_pct"], 100.0)


class TestZdr(ProbeTestBase):
    def test_loopback_detection(self):
        self.assertTrue(llm_probe.loopback_check("http://127.0.0.1:11434/api/generate")[0])
        self.assertTrue(llm_probe.loopback_check("http://[::1]:10100/")[0])
        self.assertTrue(llm_probe.loopback_check("http://localhost:10100/")[0])
        self.assertFalse(llm_probe.loopback_check("http://198.51.100.20:11434/")[0])
        self.assertFalse(llm_probe.loopback_check("https://api.openai.com/v1")[0])
        self.assertFalse(llm_probe.loopback_check("http://198.51.100.21:11434")[0])

    def test_non_local_endpoint_fails_zdr(self):
        llm_probe.MAGNITUDE_URL = "http://203.0.113.5:10100"
        z = llm_probe.local_zdr("http://203.0.113.5:10100/inference/v1/chat/completions", "Magnitude", GEMMA)
        self.assertFalse(z["verified"])
        self.assertEqual(z["mode"], "FAILED")
        self.assertEqual(z["label"], "ZDR Unverified")

    def test_ollama_cloud_tag_not_verified(self):
        z = llm_probe.local_zdr("http://127.0.0.1:11434/api/generate", "Ollama", "gpt-oss:120b-cloud")
        self.assertFalse(z["verified"])

    def test_cloud_not_configured(self):
        m = self.by_id(llm_probe.run_probe(self.out))
        for cid in ("claude", "openai", "grok"):
            self.assertEqual(m[cid]["status"], "not_configured")
            self.assertFalse(m[cid]["zdr"]["verified"])
            self.assertEqual(m[cid]["group"], "cloud")

    def test_cloud_request_flag_only_is_partial(self):
        os.environ["OPENAI_API_KEY"] = "test-not-a-real-key"
        m = self.by_id(llm_probe.run_probe(self.out, allow_cloud=False))
        z = m["openai"]["zdr"]
        self.assertFalse(z["verified"])
        self.assertEqual(z["state"], "partial")
        self.assertEqual(z["label"], "ZDR Partial / Check Org")
        self.assertEqual(m["openai"]["status"], "skipped")

    def test_cloud_account_confirmed_verified(self):
        os.environ["OPENAI_API_KEY"] = "test-not-a-real-key"
        os.environ["OPENAI_ZDR_CONFIRMED"] = "true"
        m = self.by_id(llm_probe.run_probe(self.out, allow_cloud=False))
        self.assertTrue(m["openai"]["zdr"]["verified"])
        self.assertEqual(m["openai"]["zdr"]["mode"], "API_ZDR")

    def test_claude_via_openrouter_partial_without_policy(self):
        llm_probe.openrouter_key = lambda: "test-not-a-real-key"
        m = self.by_id(llm_probe.run_probe(self.out, allow_cloud=False))
        self.assertEqual(m["claude"]["route"], "openrouter")
        self.assertEqual(m["claude"]["zdr"]["state"], "partial")
        self.assertEqual(m["grok"]["zdr"]["state"], "partial")

    def test_no_secret_written(self):
        os.environ["OPENAI_API_KEY"] = "fake-test-secret-value-123"
        llm_probe.run_probe(self.out, allow_cloud=False)
        self.assertNotIn("fake-test-secret-value-123", self.out.read_text())


class TestOpenRouterCredit(ProbeTestBase):
    def _with_credits(self, credits, usage, key_limit=None, error=False):
        def fake(url, **kw):
            if error:
                return 401, {"error": {"message": "bad key"}}, "HTTP 401"
            if url.endswith("/credits"):
                return 200, {"data": {"total_credits": credits, "total_usage": usage}}, None
            return 200, {"data": {"limit_remaining": key_limit}}, None
        return fake

    def test_not_configured(self):
        c = llm_probe.check_openrouter_credit()
        self.assertEqual(c["status"], "not_configured")
        self.assertIsNone(c["remaining_usd"])

    def test_traffic_lights(self):
        llm_probe.openrouter_key = lambda: "test-not-a-real-key"
        saved = llm_probe.http_json
        try:
            for credits, usage, expect in ((100, 50, "healthy"), (20, 10, "healthy"), (20, 14, "degraded"),
                                           (20, 18, "degraded"), (20, 18.5, "down"), (20, 20, "down")):
                llm_probe.http_json = self._with_credits(credits, usage)
                self.assertEqual(llm_probe.check_openrouter_credit()["status"], expect, (credits, usage))
            llm_probe.http_json = self._with_credits(100, 10, key_limit=1.0)
            self.assertEqual(llm_probe.check_openrouter_credit()["status"], "down")
            llm_probe.http_json = self._with_credits(0, 0, error=True)
            c = llm_probe.check_openrouter_credit()
            self.assertEqual(c["status"], "down")
            os.environ["OPENROUTER_GREEN_THRESHOLD"] = "50"
            llm_probe.http_json = self._with_credits(100, 60)
            self.assertEqual(llm_probe.check_openrouter_credit()["status"], "degraded")
        finally:
            llm_probe.http_json = saved
            os.environ.pop("OPENROUTER_GREEN_THRESHOLD", None)


class TestCollectorAndServer(ProbeTestBase):
    def test_collector_includes_llm_health(self):
        import collector
        saved_paths, saved_data = collector.LLM_HEALTH_PATHS, collector.DATA_DIR
        try:
            collector.LLM_HEALTH_PATHS = [self.out]
            fb = collector.load_llm_health(preview=False)
            self.assertEqual(fb["source"], "fallback-discovery")
            ids = {m["id"] for m in fb["models"]}
            self.assertTrue({"gemma-4-e2b", "mistral-5-nano-95b", "claude", "openai", "grok"} <= ids)
            llm_probe.run_probe(self.out)
            h = collector.load_llm_health(preview=False)
            self.assertEqual(h["source"], "llm-health.json")
            collector.DATA_DIR = Path(self.tmp.name)
            collector.write_all(preview=True)
            snap = json.loads((Path(self.tmp.name) / "snapshot.json").read_text())
            self.assertIn("llm_health", snap)
            self.assertEqual(len([m for m in snap["llm_health"]["models"] if m["group"] == "cloud"]), 3)
        finally:
            collector.LLM_HEALTH_PATHS, collector.DATA_DIR = saved_paths, saved_data

    def test_server_endpoints_and_debounce(self):
        import subprocess
        import collector
        work = Path(self.tmp.name) / "srv"
        work.mkdir()
        for f in ("server.py", "collector.py", "llm_probe.py", "settings.py", "config.example.json"):
            (work / f).write_bytes((HERE / f).read_bytes())
        (work / "static").mkdir()
        for f in (HERE / "static").iterdir():
            (work / "static" / f.name).write_bytes(f.read_bytes())
        (work / "samples").mkdir()
        (work / "samples" / "devices.json").write_bytes((HERE / "samples" / "devices.json").read_bytes())
        port = 18787
        env = dict(os.environ)
        proc = subprocess.Popen([sys.executable, "server.py", "--preview", "--port", str(port)], cwd=work, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(50):
                try:
                    urllib.request.urlopen(base + "/api/status", timeout=1).read()
                    break
                except Exception:
                    time.sleep(0.1)
            snap = json.loads(urllib.request.urlopen(base + "/api/status", timeout=5).read())
            self.assertIn("llm_health", snap)
            html = urllib.request.urlopen(base + "/", timeout=5).read().decode()
            self.assertIn("llmSection", html)

            def post():
                req = urllib.request.Request(base + "/api/llm-probe", data=b"{}", method="POST")
                try:
                    r = urllib.request.urlopen(req, timeout=5)
                    return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())
            code1, b1 = post()
            code2, b2 = post()
            self.assertEqual(code1, 202, b1)
            self.assertEqual(code2, 409, b2)
            time.sleep(2.0)
            code3, b3 = post()
            self.assertEqual(code3, 429, b3)
            st = json.loads(urllib.request.urlopen(base + "/api/llm-probe", timeout=5).read())
            self.assertFalse(st["running"])
        finally:
            proc.terminate()
            proc.wait(timeout=5)


class TestDirectXaiZdr(ProbeTestBase):
    def setUp(self):
        super().setUp()
        self.received = []
        self.reply_headers = []
        self.reply_status = 200
        outer = self

        class XaiHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                outer.received.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
                data = json.dumps({"choices": [{"message": {"content": "OK"}}],
                                   "usage": {"completion_tokens": 1}}).encode()
                self.send_response(outer.reply_status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for name, value in outer.reply_headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

        self.xai = ThreadingHTTPServer(("127.0.0.1", 0), XaiHandler)
        threading.Thread(target=self.xai.serve_forever, daemon=True).start()
        os.environ["XAI_API_KEY"] = "test-xai-not-a-real-key"
        os.environ["XAI_API_BASE_URL"] = f"http://127.0.0.1:{self.xai.server_address[1]}/v1"
        self.grok = next(f for f in llm_probe.CLOUD_FAMILIES if f["family"] == "grok")

    def tearDown(self):
        self.xai.shutdown()
        self.xai.server_close()
        super().tearDown()

    def test_direct_xai_true_header_verified(self):
        self.reply_headers = [("X-Zero-Data-Retention", "true")]
        llm_probe.openrouter_key = lambda: "test-openrouter-not-a-real-key"
        res = llm_probe.probe_cloud(self.grok, {}, allow_cloud=True)
        self.assertEqual(res["status"], "healthy", res)
        self.assertEqual(res["route"], "xai")
        z = res["zdr"]
        self.assertIs(z["verified"], True)
        self.assertEqual(z["mode"], "API_ZDR")
        self.assertEqual(z["state"], "verified")
        self.assertEqual(z["label"], "ZDR Verified")
        self.assertIn({"ok": True, "text": "x-zero-data-retention header confirmed live"}, z["checks"])
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[0]["path"], "/v1/chat/completions")
        self.assertEqual(self.received[0]["auth"], "Bearer test-xai-not-a-real-key")
        self.assertNotIn("test-xai-not-a-real-key", json.dumps(res))

    def test_direct_xai_missing_header_unverified(self):
        # A previous manual confirmation must not override the live response.
        policy = {"grok": {"account_zdr_confirmed": True}}
        res = llm_probe.probe_cloud(self.grok, policy, allow_cloud=True)
        self.assertEqual(res["status"], "healthy", res)
        z = res["zdr"]
        self.assertIs(z["verified"], False)
        self.assertEqual(z["mode"], "UNVERIFIED")
        self.assertEqual(z["state"], "unverified")
        self.assertEqual(z["label"], "ZDR Unverified")
        self.assertTrue(any(not c["ok"] and "x-zero-data-retention was not returned by xAI" in c["text"]
                            and "xAI Console → Team Settings" in c["text"] for c in z["checks"]), z)

    def test_direct_xai_header_values(self):
        for value in ("true", "TRUE", "1", "enabled", "yes"):
            with self.subTest(value=value):
                self.reply_headers = [("x-ZeRo-DaTa-ReTeNtIoN", value)]
                self.assertTrue(llm_probe.probe_cloud(self.grok, {}, True)["zdr"]["verified"])
        for value in ("false", "0", "disabled", "no", ""):
            with self.subTest(value=value):
                self.reply_headers = [("x-zero-data-retention", value)]
                z = llm_probe.probe_cloud(self.grok, {}, True)["zdr"]
                self.assertFalse(z["verified"])
                self.assertEqual(z["label"], "ZDR Unverified")

    def test_direct_xai_error_response_headers(self):
        self.reply_status = 429
        self.reply_headers = [("X-ZERO-DATA-RETENTION", "true")]
        res = llm_probe.probe_cloud(self.grok, {}, True)
        self.assertEqual(res["status"], "down")
        self.assertTrue(res["zdr"]["verified"])
        self.reply_headers = []
        res = llm_probe.probe_cloud(self.grok, {}, True)
        self.assertEqual(res["status"], "down")
        self.assertFalse(res["zdr"]["verified"])

    def test_direct_xai_default_endpoint_and_skipped(self):
        os.environ.pop("XAI_API_BASE_URL")
        with mock.patch.object(llm_probe, "http_json", return_value=(None, None, "offline")) as fake:
            res = llm_probe.probe_cloud(self.grok, {}, True)
            self.assertEqual(fake.call_args.args[0], "https://api.x.ai/v1/chat/completions")
            self.assertFalse(res["zdr"]["verified"])
        res = llm_probe.probe_cloud(self.grok, {"grok": {"account_zdr_confirmed": True}}, False)
        self.assertEqual(res["status"], "skipped")
        self.assertFalse(res["zdr"]["verified"])

    def test_grok_falls_back_to_openrouter(self):
        os.environ.pop("XAI_API_KEY")
        llm_probe.openrouter_key = lambda: "test-openrouter-not-a-real-key"
        payload = {"choices": [{"message": {"content": "OK"}}]}
        with mock.patch.object(llm_probe, "http_json", return_value=(200, payload, None)) as fake:
            res = llm_probe.probe_cloud(self.grok, {}, True)
        self.assertEqual(fake.call_args.args[0], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(res["route"], "openrouter")
        self.assertFalse(res["zdr"]["verified"])
        self.assertEqual(res["zdr"]["state"], "partial")
        self.assertEqual(self.received, [])

    def test_insecure_xai_base_url_does_not_send_key(self):
        os.environ["XAI_API_BASE_URL"] = "http://example.com/v1"
        with mock.patch.object(llm_probe, "http_json") as fake:
            res = llm_probe.probe_cloud(self.grok, {}, True)
        fake.assert_not_called()
        self.assertEqual(res["status"], "down")
        self.assertFalse(res["zdr"]["verified"])


if __name__ == "__main__":
    unittest.main()


class TestMistralAndSpeedTest(ProbeTestBase):
    def setUp(self):
        super().setUp()
        self.lock_patch = mock.patch.object(llm_probe, "MAGNITUDE_LOCK_PATH", Path(self.tmp.name) / "magnitude.lock")
        self.lock_patch.start()
        self.addCleanup(self.lock_patch.stop)
        _, runtimes = llm_probe.discover_local()
        self.runtimes = runtimes

    def target(self, mid):
        return dict(next(t for t in llm_probe.discover_local()[0] if t["id"] == mid))

    def probe(self, mid, elapsed=1.0, payload=None, error=None):
        if payload is None:
            payload = {
                "choices": [{"message": {"content": "OK", "reasoning_content": "I should respond OK."}}],
                "usage": {"completion_tokens": 17},
                "timings": {"prompt_ms": 400, "predicted_ms": 500, "predicted_n": 17,
                            "predicted_per_second": 32.4},
            }
        with mock.patch.object(llm_probe, "http_json", return_value=(200 if not error else None, payload, error)) as http, \
             mock.patch.object(llm_probe.time, "monotonic", side_effect=[0.0, 0.0, elapsed]):
            # The lock reads monotonic only when contended.
            result = llm_probe.probe_local(self.target(mid), self.runtimes)
        return result, http

    def test_mistral_probe_uses_low_reasoning(self):
        original = llm_probe.http_json
        calls = []

        def strict(url, **kw):
            body = kw.get("body") or {}
            if body.get("model") == MISTRAL:
                calls.append((body, kw.get("timeout")))
                if body.get("reasoning_effort") not in ("low", "high", "max"):
                    return 400, {"error": {"message": "reasoning cannot be disabled for this model; supported values: low, high, max"}}, "HTTP 400"
            return original(url, **kw)

        with mock.patch.object(llm_probe, "http_json", side_effect=strict):
            result = self.by_id(llm_probe.run_probe(self.out, allow_cloud=False))
        self.assertEqual(result["mistral-5-nano-95b"]["status"], "healthy", result["mistral-5-nano-95b"])
        self.assertEqual(result["mistral-5-nano-95b"]["response"], "OK")
        self.assertTrue(result["mistral-5-nano-95b"]["zdr"]["verified"])
        self.assertEqual(calls[0][0]["reasoning_effort"], "low")
        self.assertGreaterEqual(calls[0][0]["max_tokens"], 128)
        self.assertGreaterEqual(calls[0][1], 600)
        gemma = [b for p, b in MockState.requests if b.get("model") == GEMMA][0]
        self.assertEqual(gemma["reasoning_effort"], "none")

    def test_cold_load_does_not_degrade_fast_inference(self):
        for mid in ("gemma-4-e2b", "mistral-5-nano-95b"):
            with self.subTest(model=mid):
                result, _ = self.probe(mid, elapsed=130.0)
                self.assertEqual(result["status"], "healthy", result)
                self.assertEqual(result["latency_ms"], 130000)
                self.assertEqual(result["inference_ms"], 900)
                self.assertEqual(result["load_ms"], 129100)
                self.assertEqual(result["tokens_per_sec"], 32.4)

    def test_slow_inference_still_degraded(self):
        payload = {"choices": [{"message": {"content": "OK"}}],
                   "timings": {"prompt_ms": 1000, "predicted_ms": 65000}}
        result, _ = self.probe("gemma-4-e2b", elapsed=140.0, payload=payload)
        self.assertEqual(result["status"], "degraded")
        self.assertIn("Slow response", result["error"])
        no_timings = {"choices": [{"message": {"content": "OK"}}]}
        result, _ = self.probe("gemma-4-e2b", elapsed=140.0, payload=no_timings)
        self.assertEqual(result["status"], "degraded")

    def test_reasoning_responses_classify_final_content(self):
        for content in ("OK", "<think>Need to reply.</think>OK", "[THINK]Need to reply.[/THINK] OK",
                        [{"type": "thinking", "thinking": "Need to reply."}, {"type": "text", "text": "OK"}]):
            with self.subTest(content=content):
                payload = {"choices": [{"message": {"content": content, "reasoning_content": "thinking"}}]}
                result, _ = self.probe("mistral-5-nano-95b", payload=payload)
                self.assertEqual((result["status"], result["response"]), ("healthy", "OK"))
        payload = {"choices": [{"message": {"content": "", "reasoning_content": "OK"}, "finish_reason": "length"}]}
        result, _ = self.probe("mistral-5-nano-95b", payload=payload)
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(llm_probe.classify("<think>unfinished OK", 1)[0], "degraded")
        self.assertEqual(llm_probe.classify("not OK", 1)[0], "degraded")

    def speed(self, mid="mistral-5-nano-95b", fail=None):
        import io
        import server
        events = []
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "Counting"}}]},
            {"choices": [{"delta": {"content": "1, 2, 3"}}]},
            {"choices": [], "usage": {"completion_tokens": 8},
             "timings": {"prompt_ms": 100, "predicted_ms": 200, "predicted_per_second": 35.0}},
        ]
        captured = {}

        def urlopen(req, timeout=None):
            captured["body"] = json.loads(req.data)
            captured["timeout"] = timeout
            if fail == "timeout":
                raise TimeoutError("timed out")
            if fail == "http":
                body = io.BytesIO(json.dumps({"error": {"message": "reasoning cannot be disabled for this model"}}).encode())
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, body)
            if mid == "qwen3-14b":
                return io.BytesIO(json.dumps({"response": "1", "done": True, "eval_count": 4, "eval_duration": 200000000}).encode() + b"\n")
            return io.BytesIO(("".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n").encode())

        with mock.patch.object(server.urllib.request, "urlopen", side_effect=urlopen), \
             mock.patch.object(server, "_send_event", side_effect=lambda h, e: events.append(e)):
            server.stream_live_speedtest(object(), mid)
        return captured, events

    def test_mistral_speed_test_low_reasoning_and_long_timeout(self):
        captured, events = self.speed()
        self.assertEqual(captured["body"]["reasoning_effort"], "low")
        self.assertGreaterEqual(captured["body"]["max_tokens"], 128)
        self.assertGreaterEqual(captured["timeout"], 600)
        final = events[-1]
        self.assertEqual(final["phase"], "done")
        self.assertNotIn("error", final)
        self.assertEqual(final["tok_s"], 35.0)
        self.assertEqual(final["tokens"], 8)
        self.assertTrue(any(e["phase"] == "decoding" for e in events))

    def test_other_models_keep_speed_test_settings(self):
        captured, events = self.speed("gemma-4-e2b")
        self.assertEqual(captured["body"]["reasoning_effort"], "none")
        self.assertNotIn("error", events[-1])
        captured, events = self.speed("qwen3-14b")
        self.assertNotIn("reasoning_effort", captured["body"])
        self.assertEqual(events[-1]["tok_s"], 20.0)

    def test_speed_test_reports_errors_and_releases_lock(self):
        import fcntl
        for failure, expected in (("http", "HTTP 400: reasoning cannot be disabled"), ("timeout", "timed out")):
            with self.subTest(failure=failure):
                _, events = self.speed(fail=failure)
                self.assertIn(expected, events[-1]["error"])
                with open(llm_probe.MAGNITUDE_LOCK_PATH, "a") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def test_speed_test_waits_for_magnitude_probe(self):
        done = threading.Event()
        output = []

        def run():
            output.append(self.speed())
            done.set()

        with llm_probe.magnitude_inference_lock():
            worker = threading.Thread(target=run)
            worker.start()
            self.assertFalse(done.wait(0.3))
        worker.join(timeout=5)
        self.assertTrue(done.is_set())
        self.assertNotIn("error", output[0][1][-1])
