"""Phase 1 unified CLI routing tests (offline, no backend process)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

PY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PY_DIR not in sys.path:
    sys.path.insert(0, PY_DIR)

from omni_cli.cli import build_parser  # noqa: E402
from omni_cli.core import channels as channel_mod  # noqa: E402
from omni_cli.domains.link import flash as flash_cmd  # noqa: E402
from omni_cli.domains.link import debug as debug_cmd  # noqa: E402
from omni_cli.domains.link import probe as probe_cmd  # noqa: E402

ESP_CHANNEL = {
    "uid": "esp-usb-jtag:com15",
    "kind": "esp-usb-serial-jtag",
    "port": "COM15",
    "chip": "esp32s3",
    "vendor": "Espressif",
    "product": "USB 串行设备 (COM15)",
    "display_name": "ESP32-S3 USB Serial/JTAG (COM15)",
    "serial": "D8:3B:DA:A0:5B:68",
    "state": "connected",
    "is_esp": True,
    "capabilities": ["flash.program", "flash.erase", "flash.verify", "flash.readback",
                     "reset", "serial-console"],
}
ARM_PROBE = {
    "uid": "arm-daplink-1",
    "vendor": "Geehy",
    "product": "CMSIS-DAP WinUSB",
    "serial": "ABC",
    "state": "connected",
    "target": {},
}


class StubClient:
    def __init__(self, get_map=None, post_result=None, delete_result=None):
        self.port = 1234
        self.calls = []
        self.get_map = get_map or {}
        self.post_result = post_result if post_result is not None else {"success": True}
        self.delete_result = delete_result if delete_result is not None else {"success": True}

    def get(self, path):
        self.calls.append(("GET", path, None))
        base = path.split("?", 1)[0]
        if base == "/api/probes":
            return self.get_map.get(base, {"probes": []})
        if base == "/api/esp/channels":
            return self.get_map.get(base, {"channels": []})
        if base in self.get_map:
            return self.get_map[base]
        raise AssertionError(f"unexpected GET {path}")

    def post(self, path, payload=None):
        self.calls.append(("POST", path, payload))
        return dict(self.post_result)

    def delete(self, path):
        self.calls.append(("DELETE", path, None))
        return dict(self.delete_result)


def parse(argv):
    return build_parser().parse_args(argv)


class UnifiedChannelTest(unittest.TestCase):
    def setUp(self):
        self.link = StubClient({"/api/probes": {"probes": [ARM_PROBE]}})
        self.esp = StubClient({"/api/esp/channels": {"channels": [ESP_CHANNEL]}})
        self.clients = {"link": self.link, "esp": self.esp}

    def test_select_channel_by_uid_port_and_ambiguity(self):
        with self.assertRaises(channel_mod.SelectionError):
            channel_mod.select_channel(self.clients)
        choice = channel_mod.select_channel(self.clients, uid="esp-usb-jtag:com15")
        self.assertEqual(choice["backend"], "esp")
        self.assertEqual(choice["uid"], "esp-usb-jtag:com15")
        choice = channel_mod.select_channel(self.clients, port="com15")
        self.assertEqual(choice["backend"], "esp")
        choice = channel_mod.select_channel({"link": self.link})
        self.assertEqual(choice["backend"], "link")
        self.assertIsNone(choice["uid"])

    def test_collect_channels_normalizes_esp_and_skips_link_esp(self):
        link = StubClient({"/api/probes": {"probes": [ARM_PROBE, dict(ESP_CHANNEL, uid="esp-old")]}})
        esp = StubClient({"/api/esp/channels": {"channels": [ESP_CHANNEL]}})
        channels, errors = channel_mod.collect_channels({"link": link, "esp": esp})
        self.assertEqual(errors, [])
        self.assertEqual([c["uid"] for c in channels], ["arm-daplink-1", "esp-usb-jtag:com15"])
        esp_entry = channels[1]
        self.assertEqual(esp_entry["product"], ESP_CHANNEL["display_name"])
        self.assertEqual(esp_entry["serial"], ESP_CHANNEL["serial"])
        self.assertEqual(esp_entry["backend"], "esp")

    def test_service_errors_are_reported_without_hiding_other_channels(self):
        class Broken:
            def get(self, path):
                raise RuntimeError("boom")

        channels, errors = channel_mod.collect_channels(
            {"link": Broken(), "esp": self.esp})
        self.assertEqual([c["uid"] for c in channels], ["esp-usb-jtag:com15"])
        self.assertEqual(errors[0][0], "link")


class UnifiedFlashTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="omni-unified-")
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "app.bin"
        self.file.write_bytes(b"\xE9" + b"\x00" * 31)
        self.link = StubClient({"/api/probes": {"probes": [ARM_PROBE]}})
        self.esp = StubClient({"/api/esp/channels": {"channels": [ESP_CHANNEL]}})
        self.clients = {"link": self.link, "esp": self.esp}

    def _esp_args(self, argv):
        args = parse(argv)
        args._clients = self.clients
        return args

    def test_program_routes_to_esp_with_mapped_payload(self):
        self.esp.post_result = {"success": True, "bytes_written": 32, "duration_ms": 12}
        args = self._esp_args([
            "flash", "program", "--uid", "esp-usb-jtag:com15",
            "--offset", "0x1000", "--chip", "esp32s3", "--flash-mode", "dio",
            "--flash-freq", "40m", "--flash-size", "16MB", str(self.file)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = flash_cmd._program(self.link, args)
        self.assertEqual(rc, 0)
        self.assertIn("烧录成功", out.getvalue())
        method, path, payload = self.esp.calls[-1]
        self.assertEqual((method, path), ("POST", "/api/esp/esp-usb-jtag:com15/flash/program"))
        self.assertEqual(payload["file_path"], os.path.abspath(self.file))
        self.assertEqual(payload["base_address"], 0x1000)
        self.assertEqual(payload["verify"], True)
        self.assertEqual(payload["reset"], True)
        self.assertEqual(payload["erase"], "sector")
        self.assertEqual(payload["chip"], "esp32s3")
        self.assertEqual(payload["flash_mode"], "dio")
        self.assertEqual(payload["flash_freq"], "40m")
        self.assertEqual(payload["flash_size"], "16MB")

    def test_verify_erase_read_reset_route_to_esp(self):
        self.esp.post_result = {"success": True, "bytes_verified": 32, "duration_ms": 2}
        args = self._esp_args([
            "flash", "verify", "--uid", "esp-usb-jtag:com15",
            "--flash-offset", "0x2000", str(self.file)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash_cmd._verify(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.esp.calls[-1]
        self.assertEqual(path, "/api/esp/esp-usb-jtag:com15/flash/verify")
        self.assertEqual(payload["base_address"], 0x2000)

        self.esp.post_result = {"success": True, "bytes_erased": 4096, "duration_ms": 3}
        args = self._esp_args([
            "flash", "erase", "--uid", "esp-usb-jtag:com15",
            "--type", "range", "--addr", "0x10000", "--size", "4096"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash_cmd._erase(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.esp.calls[-1]
        self.assertEqual(path, "/api/esp/esp-usb-jtag:com15/flash/erase")
        self.assertEqual(payload["type"], "range")
        self.assertEqual(payload["address"], 0x10000)
        self.assertEqual(payload["size"], 4096)

        out_file = Path(self.temp.name) / "readback.bin"
        self.esp.post_result = {
            "success": True, "bytes_read": 16, "base_address": 0,
            "duration_ms": 4, "output_path": str(out_file),
        }
        args = self._esp_args([
            "flash", "read", "--uid", "esp-usb-jtag:com15", "--addr", "0x0",
            "--size", "16", "--out", str(out_file)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash_cmd._read(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.esp.calls[-1]
        self.assertEqual(path, "/api/esp/esp-usb-jtag:com15/flash/read")
        self.assertEqual(payload["address"], 0)
        self.assertEqual(payload["size"], 16)
        self.assertEqual(payload["output_path"], os.path.abspath(out_file))

        self.esp.post_result = {"success": True, "duration_ms": 5}
        args = self._esp_args(["flash", "reset", "--uid", "esp-usb-jtag:com15", "--no-run"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = flash_cmd._reset(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.esp.calls[-1]
        self.assertEqual(path, "/api/esp/esp-usb-jtag:com15/reset")
        self.assertEqual(payload, {"run": False, "transport": "cdc"})

    def test_program_transport_jtag_is_forwarded(self):
        self.esp.post_result = {"success": True, "bytes_written": 32, "duration_ms": 1,
                                "transport": "jtag"}
        args = self._esp_args([
            "flash", "program", "--uid", "esp-usb-jtag:com15",
            "--transport", "jtag", str(self.file)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash_cmd._program(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.esp.calls[-1]
        self.assertEqual(path, "/api/esp/esp-usb-jtag:com15/flash/program")
        self.assertEqual(payload["transport"], "jtag")

    def test_reset_transport_jtag_is_forwarded(self):
        self.esp.post_result = {"success": True, "duration_ms": 1}
        args = self._esp_args([
            "flash", "reset", "--uid", "esp-usb-jtag:com15", "--transport", "jtag"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash_cmd._reset(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.esp.calls[-1]
        self.assertEqual(path, "/api/esp/esp-usb-jtag:com15/reset")
        self.assertEqual(payload["transport"], "jtag")

    def test_program_arm_path_unchanged(self):
        self.link.post_result = {"success": True, "bytes_written": 32, "duration_ms": 1}
        args = self._esp_args(["flash", "program", "--uid", "arm-daplink-1", str(self.file)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash_cmd._program(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.link.calls[-1]
        self.assertEqual(path, "/api/probes/arm-daplink-1/flash/program")
        self.assertEqual(payload["base_address"], None)
        self.assertEqual([c for c in self.esp.calls if c[0] == "POST"], [])

    def test_ambiguous_target_without_uid_is_rejected(self):
        args = self._esp_args(["flash", "program", str(self.file)])
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = flash_cmd._program(self.link, args)
        self.assertEqual(rc, 1)
        self.assertIn("--uid", err.getvalue())
        self.assertEqual([c for c in self.link.calls if c[0] == "POST"], [])
        self.assertEqual([c for c in self.esp.calls if c[0] == "POST"], [])

    def test_direct_handler_call_without_clients_keeps_link_behaviour(self):
        self.link.post_result = {"success": True, "bytes_written": 32, "duration_ms": 1}
        args = parse(["flash", "program", "--uid", "arm-daplink-1", str(self.file)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = flash_cmd._program(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.link.calls[-1]
        self.assertEqual(path, "/api/probes/arm-daplink-1/flash/program")

    def test_esp_program_invalid_offset_and_missing_file(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = flash_cmd._program(self.link, self._esp_args([
                "flash", "program", "--uid", "esp-usb-jtag:com15",
                "--offset", "bad", str(self.file)]))
        self.assertEqual(rc, 2)
        self.assertIn("--offset", err.getvalue())

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = flash_cmd._program(self.link, self._esp_args([
                "flash", "program", "--uid", "esp-usb-jtag:com15",
                str(Path(self.temp.name) / "missing.bin")]))
        self.assertEqual(rc, 1)

    def test_esp_read_requires_address_and_size(self):
        args = self._esp_args(["flash", "read", "--uid", "esp-usb-jtag:com15", "--addr", "0"])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = flash_cmd._read(self.link, args)
        self.assertEqual(rc, 2)
        self.assertIn("--addr", err.getvalue())


class UnifiedProbeListTest(unittest.TestCase):
    def test_probe_list_merges_arm_and_esp(self):
        link = StubClient({"/api/probes": {"probes": [ARM_PROBE]}})
        esp = StubClient({"/api/esp/channels": {"channels": [ESP_CHANNEL]}})
        args = parse(["probe", "list", "--json"])
        args._clients = {"link": link, "esp": esp}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = probe_cmd._list(link, args)
        self.assertEqual(rc, 0)
        data = json.loads(out.getvalue())
        uids = [p["uid"] for p in data["probes"]]
        self.assertEqual(uids, ["arm-daplink-1", "esp-usb-jtag:com15"])
        esp_entry = data["probes"][1]
        self.assertEqual(esp_entry["backend"], "esp")
        self.assertEqual(esp_entry["port"], "COM15")

    def test_probe_list_esp_only_and_human_table(self):
        esp = StubClient({"/api/esp/channels": {"channels": [ESP_CHANNEL]}})
        args = parse(["probe", "list"])
        args._clients = {"esp": esp}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = probe_cmd._list(esp, args)
        self.assertEqual(rc, 0)
        self.assertIn("esp-usb-jtag:com15", out.getvalue())
        self.assertIn("ESP32-S3 USB Serial/JTAG", out.getvalue())

    def test_esp_command_group_is_removed(self):
        parser = build_parser()
        help_text = parser.format_help()
        self.assertNotIn("\n  esp ", help_text)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                parser.parse_args(["esp", "list"])
        self.assertEqual(ctx.exception.code, 2)


class UnifiedDebugTest(unittest.TestCase):
    def setUp(self):
        self.link = StubClient({"/api/probes": {"probes": [ARM_PROBE]}})
        self.esp = StubClient({"/api/esp/channels": {"channels": [ESP_CHANNEL]}})
        self.clients = {"link": self.link, "esp": self.esp}

    def _args(self, argv, esp_get=None, esp_post=None):
        self.esp.get_map["/api/esp/channels"] = {"channels": [ESP_CHANNEL]}
        if esp_get:
            self.esp.get_map.update(esp_get)
        if esp_post is not None:
            self.esp.post_result = esp_post
        args = parse(argv)
        args._clients = self.clients
        return args

    def test_status_routes_to_esp(self):
        self.esp.get_map["/api/esp/esp-usb-jtag:com15/debug/status"] = {
            "success": True, "state": "halted", "halted": True, "pc": 0x40374B24,
        }
        args = self._args(["debug", "status", "--uid", "esp-usb-jtag:com15", "--json"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._status(self.link, args)
        self.assertEqual(rc, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["state"], "halted")
        self.assertEqual(data["pc"], 0x40374B24)

    def test_status_human_exposes_debugcause(self):
        self.esp.get_map["/api/esp/esp-usb-jtag:com15/debug/status"] = {
            "success": True, "connected": True, "state": "halted", "halted": True,
            "pc": 0x40374B24, "debugcause": 0x20, "debug_reason": "debug-request",
        }
        args = self._args(["debug", "status", "--uid", "esp-usb-jtag:com15"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._status(self.link, args)
        self.assertEqual(rc, 0)
        self.assertIn("debugcause: 0x00000020 (debug-request)", out.getvalue())

    def test_run_human_notes_recovered(self):
        self.esp.post_result = {
            "success": True, "state": "running", "halted": False,
            "recovered": True, "recovery_reason": "stale-debugcause-di",
            "recovery_action": "session_reset_run",
        }
        args = self._args(["debug", "run", "--uid", "esp-usb-jtag:com15"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._run(self.link, args)
        self.assertEqual(rc, 0)
        self.assertIn("已自动恢复陈旧调试状态并继续运行", out.getvalue())

    def test_stop_routes_to_esp_and_supports_run(self):
        uid = "esp-usb-jtag:com15"
        args = self._args(["debug", "stop", "--uid", uid, "--json"])
        self.esp.delete_result = {"success": True, "stopped": True, "uid": uid}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._stop(self.link, args)
        self.assertEqual(rc, 0)
        self.assertEqual(self.esp.calls[-1],
                         ("DELETE", f"/api/esp/{uid}/debug/session", None))
        self.assertTrue(json.loads(out.getvalue())["stopped"])

        args = self._args(["debug", "stop", "--uid", uid, "--run", "--json"])
        self.esp.post_result = {"success": True, "state": "running", "halted": False}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._stop(self.link, args)
        self.assertEqual(rc, 0)
        calls = [c for c in self.esp.calls if c[1].endswith(("/debug/run", "/debug/session"))][-2:]
        self.assertEqual(calls[0][:2], ("POST", f"/api/esp/{uid}/debug/run"))
        self.assertEqual(calls[1][:2], ("DELETE", f"/api/esp/{uid}/debug/session"))
        data = json.loads(out.getvalue())
        self.assertEqual(data["run"]["state"], "running")
        self.assertTrue(data["stopped"])

    def test_halt_run_reset_route_to_esp(self):
        self.esp.post_result = {"success": True, "state": "halted", "halted": True,
                                "pc": 0x40374B24}
        args = self._args(["debug", "halt", "--uid", "esp-usb-jtag:com15"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._halt(self.link, args)
        self.assertEqual(rc, 0)
        self.assertIn("已暂停", out.getvalue())
        post_calls = [c for c in self.esp.calls if c[0] == "POST"]
        self.assertEqual(post_calls[-1][:2], ("POST", "/api/esp/esp-usb-jtag:com15/debug/halt"))

        self.esp.post_result = {"success": True, "state": "running", "halted": False}
        args = self._args(["debug", "run", "--uid", "esp-usb-jtag:com15"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = debug_cmd._run(self.link, args)
        self.assertEqual(rc, 0)
        post_calls = [c for c in self.esp.calls if c[0] == "POST"]
        self.assertEqual(post_calls[-1][:2], ("POST", "/api/esp/esp-usb-jtag:com15/debug/run"))

        self.esp.post_result = {"success": True, "state": "halted", "halted": True,
                                "pc": 0x40374B24}
        args = self._args(["debug", "reset", "--uid", "esp-usb-jtag:com15", "--mode", "halt"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = debug_cmd._reset(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = [c for c in self.esp.calls if c[0] == "POST"][-1]
        self.assertEqual((method, path), ("POST", "/api/esp/esp-usb-jtag:com15/debug/reset"))
        self.assertEqual(payload, {"mode": "halt"})

    def test_regs_and_mem_read_write_route_to_esp(self):
        self.esp.get_map["/api/esp/esp-usb-jtag:com15/debug/regs"] = {
            "success": True,
            "registers": [
                {"name": "pc", "value": 0x40374B24, "group": "Xtensa", "description": ""},
                {"name": "ps", "value": 0x60025, "group": "Xtensa", "description": ""},
            ],
        }
        args = self._args(["debug", "regs", "--uid", "esp-usb-jtag:com15", "--filter", "pc"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._regs(self.link, args)
        self.assertEqual(rc, 0)
        self.assertIn("0x40374B24", out.getvalue())
        self.assertNotIn("0x00060025", out.getvalue())

        self.esp.get_map["/api/esp/esp-usb-jtag:com15/debug/mem"] = {
            "success": True, "address": 0x3FC91AE8, "length": 4,
            "width": 8, "data_hex": "26020000",
        }
        args = self._args(["debug", "mem", "read", "--uid", "esp-usb-jtag:com15",
                           "--addr", "0x3FC91AE8", "--size", "4"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._mem_read(self.link, args)
        self.assertEqual(rc, 0)
        self.assertIn("0x3FC91AE8", out.getvalue())
        self.assertIn("26 02 00 00", out.getvalue())
        get_calls = [c for c in self.esp.calls if c[0] == "GET" and "/debug/mem" in c[1]]
        self.assertIn("address=", get_calls[-1][1])
        self.assertIn("size=4", get_calls[-1][1])

        self.esp.post_result = {"success": True, "address": 0x3FC91AE8,
                                "width": 32, "written": 2}
        args = self._args(["debug", "mem", "write", "--uid", "esp-usb-jtag:com15",
                           "--addr", "0x3FC91AE8", "--width", "32",
                           "--data", "0x1234", "0x5678", "--json"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._mem_write(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = [c for c in self.esp.calls if c[0] == "POST"][-1]
        self.assertEqual((method, path), ("POST", "/api/esp/esp-usb-jtag:com15/debug/mem"))
        self.assertEqual(payload, {"address": 0x3FC91AE8, "width": 32, "data": [0x1234, 0x5678]})
        self.assertEqual(json.loads(out.getvalue())["written"], 2)

    def test_mem_write_rejects_arm_target(self):
        self.link.get_map["/api/probes"] = {"probes": [ARM_PROBE]}
        args = parse(["debug", "mem", "write", "--uid", "arm-daplink-1",
                      "--addr", "0x20000000", "--data", "1"])
        args._clients = {"link": self.link}
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = debug_cmd._mem_write(self.link, args)
        self.assertEqual(rc, 2)
        self.assertIn("ESP USB-JTAG", err.getvalue())
        self.assertEqual([c for c in self.link.calls if c[0] == "POST"], [])

    def test_step_and_bp_route_to_esp(self):
        self.esp.post_result = {"success": True, "state": "halted", "halted": True,
                                "pc": 0x40374B51}
        args = self._args(["debug", "step", "--uid", "esp-usb-jtag:com15", "--json"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._step(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.esp.calls[-1]
        self.assertEqual((method, path), ("POST", "/api/esp/esp-usb-jtag:com15/debug/step"))
        self.assertEqual(payload, {"mode": "into"})

        args = self._args(["debug", "bp", "add", "--uid", "esp-usb-jtag:com15",
                           "--address", "0x40374B3F", "--json"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = debug_cmd._bp_add(self.link, args)
        self.assertEqual(rc, 0)
        method, path, payload = self.esp.calls[-1]
        self.assertEqual((method, path), ("POST", "/api/esp/esp-usb-jtag:com15/debug/bp"))
        self.assertEqual(payload, {"address": 0x40374B3F, "length": 2, "hardware": True})

        self.esp.get_map["/api/esp/esp-usb-jtag:com15/debug/bp"] = {
            "success": True,
            "breakpoints": [{"address": 0x40374B3F, "length": 2, "hardware": True}],
        }
        args = self._args(["debug", "bp", "list", "--uid", "esp-usb-jtag:com15"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = debug_cmd._bp_list(self.link, args)
        self.assertEqual(rc, 0)
        self.assertIn("0x40374B3F", out.getvalue())

        args = self._args(["debug", "bp", "del", "--uid", "esp-usb-jtag:com15",
                           "--address", "0x40374B3F"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = debug_cmd._bp_del(self.link, args)
        self.assertEqual(rc, 0)
        self.assertEqual(self.esp.calls[-1][:2],
                         ("DELETE", "/api/esp/esp-usb-jtag:com15/debug/bp?address=1077365567"))

        args = self._args(["debug", "bp", "clear", "--uid", "esp-usb-jtag:com15"])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = debug_cmd._bp_clear(self.link, args)
        self.assertEqual(rc, 0)
        self.assertEqual(self.esp.calls[-1][:2],
                         ("DELETE", "/api/esp/esp-usb-jtag:com15/debug/bp"))


if __name__ == "__main__":
    unittest.main()
