"""USB DFU CLI command tests (stubbed HTTP, no hardware)."""

from __future__ import annotations

import argparse
import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from omni_cli import cli  # noqa: E402
from omni_cli.commands import usb as usb_cmd  # noqa: E402


class StubClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def get(self, path):
        self.calls.append(("get", path, None))
        return self.responses.get(path, {"success": True})

    def post(self, path, payload):
        self.calls.append(("post", path, payload))
        return self.responses.get(path, {"success": True})


def args(**kw):
    base = dict(json_=False, quiet=False, id="dfu", vid=None, pid=None, path=None,
                interface=None, timeout_ms=1000, address=None, file=None,
                no_erase=False, length=0, out=None)
    base.update(kw)
    return argparse.Namespace(**base)


def run(handler, client, ns):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = handler(client, ns)
    return code, out.getvalue(), err.getvalue()


class DfuCliTests(unittest.TestCase):
    def test_list_and_filter(self):
        devices = {"success": True, "devices": [
            {"vid": "0xC251", "pid": "0x0018", "interfaceNumber": 0, "protocol": 2,
             "speed": "full", "path": r"\\?\usb#vid_c251&pid_0018#test"},
            {"vid": "0xC251", "pid": "0x001A", "interfaceNumber": 0, "protocol": 1,
             "speed": "full", "path": r"\\?\usb#vid_c251&pid_001a#test"},
        ]}
        client = StubClient({"/api/usb/dfu/devices": devices})
        code, out, _ = run(usb_cmd._dfu_list, client, args(pid="0x001A"))
        self.assertEqual(code, 0)
        self.assertIn("0x001A", out)
        self.assertNotIn("0x0018", out)
        code, out, _ = run(usb_cmd._dfu_list, client, args(json_=True))
        self.assertEqual(json.loads(out)["devices"][0]["pid"], "0x0018")

    def test_open_parser_interface_default_and_payload(self):
        parsed = cli.build_parser().parse_args(["usb", "dfu", "open", "--id", "dfu",
                                                "--pid", "0x0018"])
        self.assertIsNone(parsed.interface)
        client = StubClient({"/api/usb/dfu/open": {
            "success": True, "id": "dfu",
            "device": {"vid": "0xC251", "pid": "0x0018", "interface": 0,
                       "protocol": 2, "transferSize": 1024, "bcdDfuVersion": "0x011A",
                       "layout": "@Internal Flash /0x08020000/01*128Kg"},
        }})
        code, out, _ = run(usb_cmd._dfu_open, client, args(pid="0x0018"))
        self.assertEqual(code, 0)
        self.assertIn("0xC251:0x0018", out)
        payload = client.calls[0][2]
        self.assertEqual((payload["interface"], payload["timeout_ms"]), (None, 1000))
        self.assertEqual(payload["pid"], 0x0018)

    def test_status_connected_and_missing(self):
        connected = {"/api/usb/dfu/status?id=dfu": {
            "success": True, "connected": True, "id": "dfu",
            "info": {"vid": "0xC251", "pid": "0x0018", "interface": 0, "protocol": 2},
            "status": {"status": 0, "statusName": "OK", "state": 2,
                       "stateName": "dfuIDLE", "pollTimeout": 0},
        }}
        code, out, _ = run(usb_cmd._dfu_status, StubClient(connected), args())
        self.assertEqual(code, 0)
        self.assertIn("dfuIDLE", out)
        code, out, _ = run(usb_cmd._dfu_status, StubClient({}), args())
        self.assertEqual(code, 1)
        self.assertIn("未打开", out)

    def test_detach_download_upload_leave(self):
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                src = Path("app.bin")
                src.write_bytes(b"\x01\x02\x03\x04")
                client = StubClient({
                    "/api/usb/dfu/detach": {"success": True},
                    "/api/usb/dfu/download": {"success": True, "bytes": 4,
                                              "address": "0x08020000"},
                    "/api/usb/dfu/upload": {"success": True,
                                            "dataB64": base64.b64encode(b"\xAA\xBB").decode("ascii"),
                                            "address": "0x08020000"},
                    "/api/usb/dfu/leave": {"success": True,
                                           "status": {"stateName": "dfuIDLE"}},
                })
                code, out, _ = run(usb_cmd._dfu_detach, client, args(timeout_ms=255))
                self.assertEqual(code, 0)
                self.assertEqual(client.calls[-1][2], {"id": "dfu", "timeout_ms": 255})
                code, out, _ = run(usb_cmd._dfu_download, client,
                                   args(address="0x08020000", file=str(src)))
                self.assertEqual(code, 0)
                payload = client.calls[-1][2]
                self.assertEqual(payload["address"], 0x08020000)
                self.assertTrue(payload["erase"])
                self.assertEqual(base64.b64decode(payload["dataB64"]), b"\x01\x02\x03\x04")
                code, out, _ = run(usb_cmd._dfu_upload, client,
                                   args(address="0x08020000", length=2, out="rb.bin"))
                self.assertEqual(code, 0)
                self.assertEqual(Path("rb.bin").read_bytes(), b"\xAA\xBB")
                code, out, _ = run(usb_cmd._dfu_upload, client,
                                   args(address="0x08020000", length=2))
                self.assertEqual(code, 0)
                self.assertIn("AA BB", out)
                code, out, _ = run(usb_cmd._dfu_leave, client, args())
                self.assertEqual(code, 0)
                self.assertIn("dfuIDLE", out)
            finally:
                os.chdir(old_cwd)

    def test_error_hint(self):
        client = StubClient({"/api/usb/dfu/devices": {
            "success": False, "code": "dfu_not_found", "error": "missing"}})
        code, out, err = run(usb_cmd._dfu_list, client, args())
        self.assertEqual(code, 1)
        self.assertIn("DFU", err)
        self.assertIn("WinUSB", err)


if __name__ == "__main__":
    unittest.main()
