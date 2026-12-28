"""Offline tests for the standalone ``omni esp`` command domain."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

PY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PY_DIR not in sys.path:
    sys.path.insert(0, PY_DIR)

from omni_cli import runtime  # noqa: E402
from omni_cli.cli import build_parser  # noqa: E402
from omni_cli.domains.esp import commands as esp_cmd  # noqa: E402

CHANNEL = {
    "uid": "esp-usb-jtag:com23",
    "kind": "esp-usb-serial-jtag",
    "port": "COM23",
    "chip": "esp32s3",
    "capabilities": ["flash.program", "flash.erase", "flash.verify", "flash.readback", "reset"],
    "display_name": "ESP32-S3 USB Serial/JTAG (COM23)",
}


class StubClient:
    def __init__(self, channels=None, post_result=None, get_result=None):
        self.port = 1234
        self.calls = []
        self._channels = channels if channels is not None else [CHANNEL]
        self._post = post_result if post_result is not None else {"success": True}
        self._get = get_result or {}

    def get(self, path):
        self.calls.append(("GET", path, None))
        if path == "/api/esp/channels":
            return {"channels": self._channels}
        if path in self._get:
            return self._get[path]
        if path.endswith("/info"):
            return {
                "success": True, "port": "COM23", "chip": "esp32s3",
                "chip_type": "ESP32-S3 (QFN56) (revision v0.2)",
                "features": "Wi-Fi, BLE, Embedded PSRAM 8MB (AP_3v3)",
                "crystal": "40MHz", "usb_mode": "USB-Serial/JTAG", "mac": "aa:bb:cc:dd:ee:ff",
                "flash_manufacturer": "XMC", "flash_device": "XM25QH128C",
                "flash_size": "16MB", "duration_ms": 1234,
            }
        raise AssertionError(f"unexpected GET {path}")

    def post(self, path, payload=None):
        self.calls.append(("POST", path, payload))
        return self._post


def parse(argv):
    return build_parser().parse_args(argv)


class EspCliTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="omni-esp-cli-")
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "app.bin"
        self.file.write_bytes(b"\xE9" + b"\x00" * 31)

    def test_parser_new_commands_and_domain_routing(self):
        args = parse(["esp", "list"])
        self.assertEqual(runtime.service_for(args), "esp")
        args = parse(["esp", "flash", "program", "--port", "COM23", "--offset", "0x1000",
                      "--erase", "chip", "--no-verify", "--no-reset", "--chip", "esp32s3",
                      "--flash-mode", "dio", "--flash-freq", "40m", "--flash-size", "16MB",
                      str(self.file)])
        self.assertEqual(args.offset, "0x1000")
        self.assertEqual(args.erase, "chip")
        self.assertTrue(args.no_verify and args.no_reset)
        self.assertEqual(args.domain_service, "esp")
        self.assertEqual(runtime.service_for(args), "esp")
        args = parse(["esp", "flash", "program", "--flash-offset", "0x2000", str(self.file)])
        self.assertEqual(args.offset, "0x2000")
        args = parse(["esp", "info", "esp-usb-jtag:com23"])
        self.assertEqual(args.uid_pos, "esp-usb-jtag:com23")
        args = parse(["esp", "reset", "--no-run"])
        self.assertTrue(args.no_run)

    def test_unified_flash_accepts_esp_options(self):
        parser = build_parser()
        for argv, check in (
            (["flash", "program", "--port", "COM23", str(self.file)], lambda a: a.port == "COM23"),
            (["flash", "program", "--chip", "esp32s3", str(self.file)], lambda a: a.chip == "esp32s3"),
            (["flash", "verify", "--flash-offset", "0x0", str(self.file)], lambda a: a.offset == "0x0"),
            (["flash", "reset", "--port", "COM23"], lambda a: a.port == "COM23"),
        ):
            with self.subTest(argv=argv):
                args = parser.parse_args(argv)
                self.assertTrue(check(args))

    def test_program_routes_to_esp_service_with_payload(self):
        client = StubClient(post_result={"success": True, "bytes_written": 32, "duration_ms": 12})
        args = parse(["esp", "flash", "program", "--port", "com23", "--offset", "0x1000",
                      "--chip", "esp32s3", "--flash-mode", "dio", "--flash-freq", "40m",
                      "--flash-size", "16MB", str(self.file)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._program(client, args)
        self.assertEqual(rc, 0)
        self.assertIn("烧录成功", out.getvalue())
        self.assertEqual(client.calls[0][:2], ("GET", "/api/esp/channels"))
        method, path, payload = client.calls[1]
        self.assertEqual(method, "POST")
        self.assertEqual(path, "/api/esp/esp-usb-jtag:com23/flash/program")
        self.assertEqual(payload["file_path"], os.path.abspath(self.file))
        self.assertEqual(payload["base_address"], 0x1000)
        self.assertEqual(payload["verify"], True)
        self.assertEqual(payload["reset"], True)
        self.assertEqual(payload["erase"], "sector")
        self.assertEqual(payload["chip"], "esp32s3")
        self.assertEqual(payload["flash_mode"], "dio")
        self.assertEqual(payload["flash_freq"], "40m")
        self.assertEqual(payload["flash_size"], "16MB")

    def test_program_json_and_invalid_offset_and_missing_file(self):
        client = StubClient(post_result={"success": True, "bytes_written": 32, "duration_ms": 1})
        args = parse(["esp", "flash", "program", "--json", str(self.file)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._program(client, args)
        self.assertEqual(rc, 0)
        self.assertIn("bytes_written", out.getvalue())

        client.calls.clear()
        args = parse(["esp", "flash", "program", "--offset", "bad", str(self.file)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._program(client, args)
        self.assertEqual(rc, 2)
        self.assertEqual([c for c in client.calls if c[0] == "POST"], [])

        client.calls.clear()
        args = parse(["esp", "flash", "program", str(Path(self.temp.name) / "missing.bin")])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._program(client, args)
        self.assertEqual(rc, 1)
        self.assertEqual([c for c in client.calls if c[0] == "POST"], [])

    def test_channel_selection_uid_port_and_errors(self):
        client = StubClient(post_result={"success": True})
        args = parse(["esp", "reset", "--uid", "esp-usb-jtag:com23"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._reset(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com23/reset")

        other = dict(CHANNEL, uid="esp-usb-jtag:com24", port="COM24")
        client = StubClient(channels=[CHANNEL, other])
        args = parse(["esp", "reset", "--port", "COM24"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._reset(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com24/reset")

        client = StubClient(channels=[CHANNEL, other])
        args = parse(["esp", "reset"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = esp_cmd._reset(client, args)
        self.assertEqual(rc, 1)
        self.assertIn("多个 ESP 通道", buf.getvalue())
        self.assertEqual(len(client.calls), 1)

        client = StubClient(channels=[])
        args = parse(["esp", "reset"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = esp_cmd._reset(client, args)
        self.assertEqual(rc, 1)
        self.assertIn("未发现 ESP", buf.getvalue())
        self.assertEqual(len(client.calls), 1)

    def test_list_and_info(self):
        client = StubClient()
        args = parse(["esp", "list"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._list(client, args)
        self.assertEqual(rc, 0)
        self.assertIn("COM23", out.getvalue())
        self.assertIn("ESP32-S3", out.getvalue())
        args = parse(["esp", "list", "--json"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._list(client, args)
        self.assertEqual(rc, 0)
        self.assertIn('"channels"', out.getvalue())

        client = StubClient()
        args = parse(["esp", "info", "esp-usb-jtag:com23"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._info(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[1][:2], ("GET", "/api/esp/esp-usb-jtag:com23/info"))
        self.assertIn("aa:bb:cc:dd:ee:ff", out.getvalue())
        args = parse(["esp", "info", "--port", "COM23", "--json"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._info(client, args)
        self.assertEqual(rc, 0)
        self.assertIn('"success": true', out.getvalue())

    def test_verify_erase_read_reset_routes(self):
        client = StubClient(post_result={"success": True, "bytes_verified": 32, "duration_ms": 2})
        args = parse(["esp", "flash", "verify", "--port", "COM23", "--offset", "0x2000",
                      "--chip", "esp32s3", str(self.file)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._verify(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com23/flash/verify")
        self.assertEqual(client.calls[1][2]["base_address"], 0x2000)
        self.assertEqual(client.calls[1][2]["chip"], "esp32s3")

        client = StubClient(post_result={"success": True, "bytes_erased": 4096, "duration_ms": 3})
        args = parse(["esp", "flash", "erase", "--type", "range", "--addr", "0x10000",
                      "--size", "4096", "--flash-size", "16MB"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._erase(client, args)
        self.assertEqual(rc, 0)
        payload = client.calls[1][2]
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com23/flash/erase")
        self.assertEqual(payload["type"], "range")
        self.assertEqual(payload["address"], 0x10000)
        self.assertEqual(payload["size"], 4096)
        self.assertEqual(payload["flash_size"], "16MB")

        out_file = Path(self.temp.name) / "readback.bin"
        client = StubClient(post_result={
            "success": True, "bytes_read": 16, "base_address": 0,
            "duration_ms": 4, "output_path": str(out_file),
            "base64_data": "AAAA",
        })
        args = parse(["esp", "flash", "read", "--port", "COM23",
                      "--addr", "0x0", "--size", "16", "--out", str(out_file)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._read(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com23/flash/read")
        payload = client.calls[1][2]
        self.assertEqual(payload["address"], 0)
        self.assertEqual(payload["size"], 16)
        self.assertEqual(payload["output_path"], os.path.abspath(out_file))
        self.assertNotIn("base64_data", payload)

        args = parse(["esp", "flash", "read", "--port", "COM23", "--addr", "0x0",
                      "--size", "16", "--out", str(out_file), "--json"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._read(client, args)
        self.assertEqual(rc, 0)
        self.assertIn('"data_encoding": "file"', out.getvalue())
        self.assertNotIn("base64_data", out.getvalue())

        client = StubClient(post_result={"success": True})
        args = parse(["esp", "reset", "--no-run"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._reset(client, args)
        self.assertEqual(rc, 0)
        self.assertEqual(client.calls[1][1], "/api/esp/esp-usb-jtag:com23/reset")
        self.assertFalse(client.calls[1][2]["run"])

    def test_read_requires_out_and_invalid_numbers(self):
        parser = build_parser()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parser.parse_args(["esp", "flash", "read", "--addr", "0", "--size", "16"])
        client = StubClient()
        args = parse(["esp", "flash", "read", "--addr", "bad", "--size", "16",
                      "--out", str(Path(self.temp.name) / "x.bin")])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._read(client, args)
        self.assertEqual(rc, 2)
        args = parse(["esp", "flash", "erase", "--type", "range", "--addr", "0", "--size", "bad"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = esp_cmd._erase(client, args)
        self.assertEqual(rc, 2)

    def test_quiet_suppresses_human_success_output(self):
        cases = [
            (["esp", "list", "--quiet"], esp_cmd._list, {"channels": [CHANNEL]}),
            (["esp", "info", "--quiet", "esp-usb-jtag:com23"], esp_cmd._info,
             {"success": True, "port": "COM23", "chip": "esp32s3"}),
            (["esp", "flash", "program", "--quiet", str(self.file)], esp_cmd._program,
             {"success": True, "bytes_written": 32, "duration_ms": 1}),
            (["esp", "flash", "verify", "--quiet", str(self.file)], esp_cmd._verify,
             {"success": True, "bytes_verified": 32, "duration_ms": 1}),
            (["esp", "flash", "erase", "--quiet"], esp_cmd._erase,
             {"success": True, "bytes_erased": 4096, "duration_ms": 1}),
            (["esp", "flash", "read", "--quiet", "--addr", "0", "--size", "16",
              "--out", str(Path(self.temp.name) / "out.bin")], esp_cmd._read,
             {"success": True, "bytes_read": 16, "base_address": 0,
              "duration_ms": 1, "output_path": str(Path(self.temp.name) / "out.bin")}),
            (["esp", "reset", "--quiet"], esp_cmd._reset, {"success": True}),
        ]
        for argv, handler, post_result in cases:
            with self.subTest(argv=argv):
                client = StubClient(post_result=post_result)
                args = parse(argv)
                out = io.StringIO()
                err = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = handler(client, args)
                self.assertEqual(rc, 0)
                self.assertEqual(out.getvalue(), "")
                self.assertEqual(err.getvalue(), "")

    def test_quiet_suppresses_error_text(self):
        client = StubClient(channels=[])
        args = parse(["esp", "reset", "--quiet"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._reset(client, args)
        self.assertEqual(rc, 1)
        self.assertEqual(out.getvalue(), "")

        client = StubClient()
        args = parse(["esp", "flash", "program", "--quiet", "--offset", "bad", str(self.file)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._program(client, args)
        self.assertEqual(rc, 2)
        self.assertEqual(out.getvalue(), "")

        args = parse(["esp", "flash", "program", "--quiet",
                      str(Path(self.temp.name) / "missing.bin")])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = esp_cmd._program(client, args)
        self.assertEqual(rc, 1)
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
