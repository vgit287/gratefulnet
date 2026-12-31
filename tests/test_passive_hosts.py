"""Tests for passive-only Tailscale device display. All probes are mocked."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.error
from contextlib import ExitStack
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import collector as c

TEST_CONFIG = {
    "example-laptop": {"display_name": "Example Laptop", "category": "computers", "category_label": "Computers",
                       "illustration": "laptop", "passive_only": True},
    "example-phone": {"display_name": "Example Phone", "category": "mobile", "category_label": "Mobile",
                      "illustration": "iphone", "passive_only": True},
}


def peer(host, short, ip, os_name, online=True, cur=""):
    return {
        "HostName": host,
        "DNSName": short + ".example-tailnet.example.",
        "TailscaleIPs": [ip, "2001:db8::" + ip.split(".")[-1]],
        "OS": os_name,
        "Online": online,
        "CurAddr": cur,
        "Relay": "lhr",
        "LastSeen": "2026-12-24T23:40:50Z",
    }


STATUS = {
    "Self": peer("Example Server", "example-server", "192.0.2.11", "macOS"),
    "Peer": {
        "a": peer("Example Laptop", "example-laptop", "192.0.2.12", "macOS", True, "198.51.100.1:41641"),
        "b": peer("localhost", "example-phone", "192.0.2.13", "iOS", False),
        "c": peer("example-vm", "example-vm", "192.0.2.14", "macOS"),
    },
}


class PassiveOnlyTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(mock.patch.object(c, "DATA_DIR", Path(tmp)))
        self.stack.enter_context(mock.patch.object(c, "_PASSIVE_ONLY_ADDRESSES", set()))
        self.stack.enter_context(mock.patch.object(c, "find_tailscale_bin", return_value="/fake/tailscale"))
        self.stack.enter_context(mock.patch.object(c.platform, "system", return_value="Linux"))
        self.stack.enter_context(mock.patch.object(c, "DEVICE_CONFIG", TEST_CONFIG))
        self.stack.enter_context(mock.patch.object(c, "PASSIVE_ONLY_HOSTS", set(TEST_CONFIG)))
        self.commands = []
        self.urls = []

        def fake_run(args, **kwargs):
            self.commands.append(list(args))
            out = ""
            if args == ["/fake/tailscale", "status", "--json"]:
                out = json.dumps(STATUS)
            elif args == ["/fake/tailscale", "version"]:
                out = "1.0.0"
            return CompletedProcess(args, 0, stdout=out, stderr="")

        def fake_http(req, **kwargs):
            self.urls.append(req.full_url)
            raise urllib.error.URLError("mock offline")

        self.run = self.stack.enter_context(mock.patch.object(c.subprocess, "run", side_effect=fake_run))
        self.http = self.stack.enter_context(mock.patch.object(c._HTTP_OPENER, "open", side_effect=fake_http))

    def test_identifies_passive_only_hosts(self):
        self.assertEqual(c.PASSIVE_ONLY_HOSTS, {"example-laptop", "example-phone"})
        self.assertTrue(c.is_passive_only("example-laptop", None))
        self.assertTrue(c.is_passive_only("localhost", "example-phone.example-tailnet.example."))
        self.assertTrue(c.is_passive_only("EXAMPLE-LAPTOP.example-tailnet.example."))
        self.assertFalse(c.is_passive_only("example-server", "example-server.example-tailnet.example"))
        self.assertFalse(c.is_passive_only(None, None))

    def test_passive_devices_are_displayed_and_written(self):
        self.stack.enter_context(mock.patch.object(c, "load_llm_health", return_value={}))
        c.write_all(preview=False)
        snap = json.loads((c.DATA_DIR / "snapshot.json").read_text())
        devices = {d["id"]: d for d in snap["devices"]}
        self.assertEqual(set(devices), {"example-server", "example-laptop", "example-phone", "example-vm"})
        v, p = devices["example-laptop"], devices["example-phone"]
        self.assertEqual((v["category"], v["status"], v["online"]), ("computers", "direct", True))
        self.assertEqual((v["name"], v["hostname"], v["illustration"]), ("Example Laptop", "example-laptop", "laptop"))
        self.assertEqual((p["name"], p["hostname"], p["category"], p["status"], p["online"]),
                         ("Example Phone", "example-phone", "mobile", "offline", False))
        self.assertEqual(p["magic_dns"], "example-phone.example-tailnet.example")
        self.assertEqual(p["ip"], "192.0.2.13")
        self.assertEqual(p["details"]["os"], "iOS")
        for d in (v, p):
            self.assertTrue(d["passive_only"])
            self.assertEqual(d["metrics"], {"cpu_pct": None, "ram_pct": None})
        self.assertIn({"label": "Last seen", "value": "2026-12-24 23:40:50 UTC"}, p["rows"])
        traffic = json.loads((c.DATA_DIR / "traffic_history.json").read_text())
        self.assertIn("Example Phone", [n["label"] for n in traffic["nodes"]])
        self.assertIn("Example Phone", [n["name"] for n in traffic["streams"]])
        self.assertIn(("Example Laptop", "laptop"), [(n["label"], n["icon"]) for n in traffic["nodes"]])

        allowed = {
            ("/fake/tailscale", "status", "--json"),
            ("/fake/tailscale", "version"),
            ("/bin/ps", "-axo", "command"),
        }
        for cmd in self.commands:
            self.assertIn(tuple(cmd), allowed)
        for url in self.urls:
            self.assertTrue(url.startswith("http://127.0.0.1:"), url)

    def test_active_probes_are_blocked(self):
        c.tailscale_status()
        self.commands.clear()
        targets = [
            "example-laptop", "EXAMPLE-LAPTOP.example-tailnet.example", "example-phone", "example-phone.example-tailnet.example.",
            "192.0.2.12", "192.0.2.13", "[2001:db8::13]",
        ]
        for target in targets:
            with self.subTest(target=target):
                for args in (
                    ["/fake/tailscale", "ping", target],
                    ["ping", target],
                    ["ssh", "user@" + target],
                    ["nc", "-z", target, "22"],
                ):
                    self.assertEqual(c.run_cmd(args), (1, ""))
                self.assertIsNone(c.http_json("http://" + target + ":8080/metrics"))
                with mock.patch.object(c, "REMOTE_SSH_TARGET", "user@" + target):
                    self.assertIsNone(c.probe_remote_vm())
                handler = c._PassiveOnlyRedirectHandler()
                with self.assertRaises(urllib.error.URLError):
                    handler.redirect_request(None, None, 302, "Found", {}, "http://" + target + "/")
        self.assertEqual(self.commands, [])
        self.assertEqual(self.urls, [])

        # Remote SSH is disabled by default.
        with mock.patch.object(c, "REMOTE_SSH_TARGET", ""):
            self.assertIsNone(c.probe_remote_vm())
        self.assertEqual(self.commands, [])

        # Other hosts and local loopback endpoints are still allowed.
        with mock.patch.object(c, "REMOTE_SSH_TARGET", "user@example-vm.example-tailnet.example"):
            c.probe_remote_vm()
        self.assertEqual(self.commands[-1][0], "ssh")
        c.http_json("http://127.0.0.1:11434/api/tags")
        self.assertEqual(self.urls, ["http://127.0.0.1:11434/api/tags"])


if __name__ == "__main__":
    unittest.main()
