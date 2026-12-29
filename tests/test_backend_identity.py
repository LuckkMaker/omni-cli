"""Backend identity and version-aware discovery tests (offline, mock HTTP only)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PY_DIR = Path(__file__).resolve().parents[1]
if str(PY_DIR) not in sys.path:
    sys.path.insert(0, str(PY_DIR))

from omni_cli import autoinstall, client, runtime, settings  # noqa: E402


class _HealthServer:
    def __init__(self, payload: dict):
        self.payload = payload
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/api/health":
                    self.send_response(404)
                    self.end_headers()
                    return
                body = json.dumps(outer.payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()


class BackendIdentityTest(unittest.TestCase):
    def test_health_rejects_wrong_service_and_selects_highest_version(self):
        with _HealthServer({"status": "ok", "service": "bus", "version": "9.9.9"}) as bus, \
             _HealthServer({"status": "ok", "service": "link", "version": "1.0.0"}) as link_old, \
             _HealthServer({"status": "ok", "service": "link", "version": "2.0.0"}) as link_new:
            self.assertIsNone(client.health_info(bus.port, service="link"))
            self.assertIsNone(client.health_info(bus.port, service="link") and None)
            self.assertTrue(client.reachable(link_new.port, service="link"))
            self.assertFalse(client.reachable(bus.port, service="link"))
            chosen, info = client.select_healthy(
                [bus.port, link_old.port, link_new.port], service="link"
            )
            self.assertEqual(chosen, link_new.port)
            self.assertEqual(info["version"], "2.0.0")

    def test_runtime_rejects_foreign_service_and_ignores_its_registry(self):
        with _HealthServer({"status": "ok", "service": "bus", "version": "9.9.9"}) as bus, \
             _HealthServer({"status": "ok", "service": "link", "version": "2.0.0"}) as link:
            with tempfile.TemporaryDirectory() as tmp:
                registry = Path(tmp) / "backend.json"
                registry.write_text(json.dumps({
                    "service": "link", "port": bus.port, "pid": 1,
                    "version": "9.9.9", "protocol": 1,
                }), encoding="utf-8")
                with mock.patch.dict(os.environ, {"OMNI_STATE_DIR": tmp}):
                    # D42: a globally registered backend belongs to another owner;
                    # candidate_ports no longer auto-attaches to backend.json.
                    self.assertNotIn(bus.port, settings.candidate_ports("link"))
                registry.write_text(json.dumps({
                    "service": "bus", "port": bus.port, "pid": 1,
                    "version": "9.9.9", "protocol": 1,
                }), encoding="utf-8")
                with mock.patch.dict(os.environ, {"OMNI_STATE_DIR": tmp}):
                    self.assertNotIn(bus.port, settings.candidate_ports("link"))
                    args = SimpleNamespace(backend_port=None, managed=False, timeout=2)
                    c, cleanup, hung = runtime._resolve(args, "link")
                    self.assertIsNone(c)
                    self.assertEqual(hung, [])
                registry.write_text(json.dumps({
                    "service": "link", "port": link.port, "pid": 2,
                    "version": "2.0.0", "protocol": 2,
                }), encoding="utf-8")
                with mock.patch.dict(os.environ, {"OMNI_STATE_DIR": tmp}):
                    args = SimpleNamespace(backend_port=None, managed=False, timeout=2)
                    c, cleanup, hung = runtime._resolve(args, "link")
                    self.assertIsNone(c)
                with mock.patch.dict(os.environ, {"OMNI_STATE_DIR": tmp,
                                                 "OMNI_BACKEND_PORT": str(link.port)}):
                    args = SimpleNamespace(backend_port=None, managed=False, timeout=2)
                    c, cleanup, hung = runtime._resolve(args, "link")
                    self.assertIsNotNone(c)
                    self.assertEqual(c.port, link.port)

    def _make_backend(self, root: Path, service: str, version: str, manifest_service: str | None = None):
        exe_name = autoinstall._settings().service(service).exe_name + (
            ".exe" if os.name == "nt" else ""
        )
        backend_dir = root / "resources" / "python"
        backend_dir.mkdir(parents=True, exist_ok=True)
        (backend_dir / exe_name).write_bytes(b"fake")
        (backend_dir / autoinstall.MANIFEST_FILENAME).write_text(
            "[backend]\r\n"
            f"service={manifest_service or service}\r\n"
            f"version={version}\r\n"
            "protocol=1\r\n"
            "sha256=abc\r\n",
            encoding="utf-8",
        )
        return backend_dir / exe_name

    def test_installed_exe_selects_highest_version_not_first_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = self._make_backend(root / "old", "bus", "0.6.0")
            new = self._make_backend(root / "new", "bus", "0.7.1")
            wrong = self._make_backend(root / "wrong", "bus", "99.0.0", manifest_service="link")
            homes = [root / "old", root / "new", root / "wrong"]
            with mock.patch.object(autoinstall, "candidate_homes", return_value=[str(h) for h in homes]):
                with mock.patch.dict(os.environ, {"OMNI_BUS_HOME": ""}):
                    self.assertEqual(autoinstall.find_installed_exe("bus"), str(new))
                    self.assertEqual(autoinstall.find_installed_backend("bus"), str(new.parent))
                with mock.patch.dict(os.environ, {"OMNI_BUS_HOME": str(root / "old")}):
                    self.assertEqual(autoinstall.find_installed_exe("bus"), str(old))
            with mock.patch.object(autoinstall, "candidate_homes", return_value=[str(root / "wrong")]):
                with mock.patch.dict(os.environ, {"OMNI_BUS_HOME": ""}):
                    self.assertIsNone(autoinstall.find_installed_exe("bus"))


if __name__ == "__main__":
    unittest.main()
