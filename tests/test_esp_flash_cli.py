"""Offline tests for ESP USB Serial/JTAG flash CLI routing."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PY_DIR not in sys.path:
    sys.path.insert(0, PY_DIR)

from omni_cli.cli import build_parser  # noqa: E402
from omni_cli.commands import flash  # noqa: E402
from omni_cli.util import resolve_uid  # noqa: E402


CHANNEL = {
    "uid": "esp-usb-jtag:com23",
    "kind": "esp-usb-serial-jtag",
    "port": "COM23",
    "chip": "esp32s3",
    "capabilities": ["flash.program", "flash.erase", "flash.verify", "flash.readback", "reset"],
}


class StubClient:
    def __init__(self, channels=None, post_result=None):
        self.port = 1234
        self.calls = []
        self._channels = channels if channels is not None else [CHANNEL]
        self._post = post_result if post_result is not None else {"success": True}

    def get(self, path):
        self.calls.append(("GET", path, None))
        if path == "/api/esp/channels":
            return {"channels": self._channels}
        if path == "/api/probes":
            return {"probes": [dict(CHANNEL, is_esp=True)]}
        return {"probes": []}

    def post(self, path, payload=None):
        self.calls.append(("POST", path, payload))
        return self._post


def _args(**kwargs):
    base = dict(uid=None, port="COM23", chip="esp32s3", flash_offset="0x0",
                flash_mode=None, flash_freq=None, flash_size=None, json_=False,
                quiet=False, file="firmware.bin")
    base.update(kwargs)
    return SimpleNamespace(**base)


class EspFlashCliTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="omni-esp-cli-")
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "app.bin"
        self.file.write_bytes(b"\xE9" + b"\x00" * 31)
        p = mock.patch.object(flash, "backend_pid", return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_parser_accepts_esp_options_without_uid(self):
        args = build_parser().parse_args([
            "flash", "program", "--port", "COM23", "--chip", "esp32s3",
            "--flash-offset", "0x0", str(self.file),
        ])
        self.assertEqual(args.port, "COM23")
        self.assertEqual(args.chip, "esp32s3")
        self.assertEqual(args.flash_offset, "0x0")

    def test_program_routes_to_esp_endpoint_with_payload(self):
        client = StubClient(post_result={"success": True, "bytes_written": 32, "duration_ms": 1})
        args = _args(file=str(self.file), no_verify=False, no_reset=False, erase="sector",
                     base_address=None)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash._program(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[0][:2], ("GET", "/api/esp/channels"))
        method, path, payload = client.calls[1]
        self.assertEqual(method, "POST")
        self.assertEqual(path, "/api/esp/esp-usb-jtag:com23/flash/program")
        self.assertEqual(payload["file_path"], os.path.abspath(self.file))
        self.assertEqual(payload["base_address"], 0)
        self.assertEqual(payload["chip"], "esp32s3")
        self.assertFalse(payload["no_verify"] if "no_verify" in payload else False)

    def test_verify_uses_flash_offset(self):
        client = StubClient(post_result={"success": True, "bytes_verified": 32})
        args = _args(file=str(self.file), flash_offset="0x1000", base_address=None)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash._verify(client, args)
        self.assertEqual(rc, 0)
        payload = client.calls[1][2]
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com23/flash/verify")
        self.assertEqual(payload["base_address"], 0x1000)

    def test_erase_range_and_chip(self):
        client = StubClient(post_result={"success": True, "bytes_erased": 4096})
        args = _args(type="range", addr="0x10000", size="4096", chip=None)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash._erase(client, args)
        self.assertEqual(rc, 0)
        payload = client.calls[1][2]
        self.assertEqual(payload["type"], "range")
        self.assertEqual(payload["address"], 0x10000)
        self.assertEqual(payload["size"], 4096)

    def test_read_and_reset_routes(self):
        out = Path(self.temp.name) / "readback.bin"
        client = StubClient(post_result={
            "success": True, "bytes_read": 16, "base_address": 0,
            "duration_ms": 1, "output_path": str(out),
        })
        args = _args(addr="0x0", size="16", out=str(out), type="range")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash._read(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com23/flash/read")
        self.assertEqual(client.calls[1][2]["output_path"], os.path.abspath(out))

        client = StubClient(post_result={"success": True})
        args = _args(type="hw", no_run=False)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash._reset(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com23/reset")
        self.assertTrue(client.calls[1][2]["run"])

    def test_no_channel_reports_error_without_post(self):
        client = StubClient(channels=[])
        args = _args(file=str(self.file), no_verify=False, no_reset=False, erase="sector",
                     base_address=None)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = flash._program(client, args)
        self.assertEqual(rc, 1)
        self.assertIn("未发现匹配的 ESP", buf.getvalue())
        self.assertEqual(len(client.calls), 1)

    def test_compare_rejects_esp_channel(self):
        client = StubClient()
        args = _args(file=str(self.file), max_diffs=20, fail_fast=False, base_address=None)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = flash._compare(client, args)
        self.assertEqual(rc, 1)
        self.assertIn("ESP 通道不支持", buf.getvalue())
        self.assertEqual(client.calls, [])

    def test_arm_auto_uid_ignores_esp_channel(self):
        client = StubClient()
        args = SimpleNamespace(uid=None)
        self.assertIsNone(resolve_uid(client, args))


if __name__ == "__main__":
    unittest.main()
