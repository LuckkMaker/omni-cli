"""CLI-managed backend bundle store tests (offline, fake executables only)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

PY_DIR = Path(__file__).resolve().parents[1]
if str(PY_DIR) not in sys.path:
    sys.path.insert(0, str(PY_DIR))

from omni_cli import cli  # noqa: E402
from omni_cli.core import backend_bundles, client, settings  # noqa: E402


def _artifact(service: str) -> str:
    return settings.service(service).exe_name + (".exe" if os.name == "nt" else "")


def _make_bundle(
    root: Path,
    *,
    service: str = "link",
    version: str = "1.0.0",
    protocol: int = 2,
    content: bytes = b"fake-backend",
    artifact: str | None = None,
    built_at: str = "2026-12-28T00:00:00+00:00",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    name = artifact or _artifact(service)
    (root / name).write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    (root / backend_bundles.MANIFEST_FILENAME).write_text(
        "[backend]\r\n"
        "schema=1\r\n"
        f"service={service}\r\n"
        f"version={version}\r\n"
        f"protocol={protocol}\r\n"
        "commit=test-commit\r\n"
        f"artifact={name}\r\n"
        f"sha256={digest}\r\n"
        f"built_at={built_at}\r\n",
        encoding="utf-8",
    )
    return root


def _run_cli(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        rc = cli.main(argv)
    return rc, out.getvalue()


class BackendBundleStoreTest(unittest.TestCase):
    def _env(self, home: Path) -> dict[str, str]:
        return {
            "OMNI_BACKEND_HOME": str(home),
            "OMNI_BACKEND_EXE": "",
            "OMNI_BACKEND_DIR": "",
            "OMNI_BACKEND_SERVER": "",
        }

    def test_install_directory_is_idempotent_and_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = _make_bundle(root / "source", version="1.0.1")
            home = root / "store"
            with mock.patch.dict(os.environ, self._env(home)):
                first = backend_bundles.install_bundle(source)
                second = backend_bundles.install_bundle(source)
                self.assertEqual(first.path, second.path)
                self.assertEqual(Path(first.path), home.resolve() / "link" / "1.0.1")
                self.assertEqual(first.service, "link")
                self.assertEqual(first.protocol, 2)
                bundles, issues = backend_bundles.scan_installed(verify=True)
                self.assertEqual(issues, [])
                self.assertEqual([b.path for b in bundles], [first.path])
                self.assertTrue(Path(first.executable).is_file())

    def test_same_version_different_hash_requires_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            with mock.patch.dict(os.environ, self._env(home)):
                first = backend_bundles.install_bundle(
                    _make_bundle(root / "a", version="1.0.0", content=b"first")
                )
                changed = _make_bundle(root / "b", version="1.0.0", content=b"second")
                with self.assertRaisesRegex(backend_bundles.BundleError, "内容不同"):
                    backend_bundles.install_bundle(changed)
                self.assertEqual(
                    backend_bundles.resolve_bundle("link").sha256, first.sha256
                )
                repaired = backend_bundles.install_bundle(changed, force=True)
                self.assertNotEqual(repaired.sha256, first.sha256)
                self.assertEqual(
                    Path(repaired.executable).read_bytes(), b"second"
                )

    def test_same_version_newer_build_refreshes_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            with mock.patch.dict(os.environ, self._env(home)):
                first = backend_bundles.install_bundle(
                    _make_bundle(
                        root / "a", version="1.0.0", content=b"first",
                        built_at="2026-12-28T00:00:00+00:00",
                    )
                )
                rebuilt = _make_bundle(
                    root / "b", version="1.0.0", content=b"second",
                    built_at="2026-12-29T00:00:00+00:00",
                )
                refreshed = backend_bundles.install_bundle(rebuilt)
                self.assertEqual(refreshed.path, first.path)
                self.assertNotEqual(refreshed.sha256, first.sha256)
                self.assertEqual(Path(refreshed.executable).read_bytes(), b"second")

    def test_same_version_older_build_still_requires_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            with mock.patch.dict(os.environ, self._env(home)):
                newer = backend_bundles.install_bundle(
                    _make_bundle(
                        root / "a", version="1.0.0", content=b"newer",
                        built_at="2026-12-29T00:00:00+00:00",
                    )
                )
                older = _make_bundle(
                    root / "b", version="1.0.0", content=b"older",
                    built_at="2026-12-28T00:00:00+00:00",
                )
                with self.assertRaisesRegex(backend_bundles.BundleError, "内容不同"):
                    backend_bundles.install_bundle(older)
                self.assertEqual(
                    backend_bundles.resolve_bundle("link").sha256, newer.sha256
                )

    def test_resolve_highest_and_filter_protocol_and_min_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            with mock.patch.dict(os.environ, self._env(home)):
                backend_bundles.install_bundle(
                    _make_bundle(root / "old", version="0.9.0", protocol=1)
                )
                backend_bundles.install_bundle(
                    _make_bundle(root / "mid", version="1.0.1", protocol=2)
                )
                newest = backend_bundles.install_bundle(
                    _make_bundle(root / "new", version="1.2.0", protocol=2)
                )
                self.assertEqual(backend_bundles.resolve_bundle("link").version, "1.2.0")
                self.assertEqual(
                    backend_bundles.resolve_bundle("link", protocol=1).version, "0.9.0"
                )
                self.assertEqual(
                    backend_bundles.resolve_bundle(
                        "link", protocol=2, min_version="1.1.0"
                    ).path,
                    newest.path,
                )
                self.assertIsNone(
                    backend_bundles.resolve_bundle(
                        "link", protocol=1, min_version="1.0.0"
                    )
                )

    def test_hash_mismatch_never_enters_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            source = _make_bundle(root / "source", version="3.0.0")
            (source / _artifact("link")).write_bytes(b"tampered")
            with mock.patch.dict(os.environ, self._env(home)):
                with self.assertRaisesRegex(backend_bundles.BundleError, "SHA-256"):
                    backend_bundles.install_bundle(source)
                self.assertFalse((home / "link" / "3.0.0").exists())

    def test_installed_verify_reports_corruption_without_hiding_other_bundles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            with mock.patch.dict(os.environ, self._env(home)):
                good = backend_bundles.install_bundle(
                    _make_bundle(root / "good", version="1.0.0")
                )
                bad = backend_bundles.install_bundle(
                    _make_bundle(root / "bad", version="1.1.0")
                )
                Path(bad.executable).write_bytes(b"corrupted")
                bundles, issues = backend_bundles.scan_installed(verify=True)
                self.assertEqual([b.path for b in bundles], [good.path])
                self.assertEqual(len(issues), 1)
                self.assertIn("SHA-256", issues[0])

    def test_zip_install_and_path_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            source = _make_bundle(root / "source", version="2.0.0", protocol=2)
            archive = root / "bundle.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                for item in source.iterdir():
                    zf.write(item, f"release/{item.name}")
            with mock.patch.dict(os.environ, self._env(home)):
                installed = backend_bundles.install_bundle(archive)
                self.assertEqual(installed.version, "2.0.0")

                malicious = root / "malicious.zip"
                with zipfile.ZipFile(malicious, "w") as zf:
                    zf.writestr("../escaped.txt", "no")
                with self.assertRaisesRegex(backend_bundles.BundleError, "越界"):
                    backend_bundles.install_bundle(malicious)
                self.assertFalse((home / "escaped.txt").exists())
                self.assertFalse((root / "escaped.txt").exists())

    def test_zip_install_extracts_directly_into_store_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            source = _make_bundle(root / "source", version="2.0.1", protocol=2)
            (source / "packs").mkdir()
            (source / "packs" / "vendor.pack").write_bytes(b"pack")
            (source / "user-devices.xml").write_text("<devices/>", encoding="utf-8")
            archive = root / "bundle.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                for item in source.rglob("*"):
                    if item.is_file():
                        zf.write(item, f"release/{item.relative_to(source).as_posix()}")
            with mock.patch.dict(os.environ, self._env(home)):
                # zip 来源不能再经过“解压到系统临时目录 + copytree 到 store”的旧路径。
                with mock.patch.object(
                    backend_bundles.shutil,
                    "copytree",
                    side_effect=AssertionError("zip install must not copy an extracted tree"),
                ):
                    installed = backend_bundles.install_bundle(archive)
                installed_root = Path(installed.path)
                self.assertEqual(installed_root, home.resolve() / "link" / "2.0.1")
                self.assertTrue((installed_root / _artifact("link")).is_file())
                self.assertFalse((installed_root / "packs").exists())
                self.assertFalse((installed_root / "user-devices.xml").exists())
                self.assertEqual(
                    [p.name for p in home.iterdir() if p.name.startswith(".install-")],
                    [],
                )

    def test_cli_installs_multiple_bundle_paths_in_one_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            link = _make_bundle(root / "link", service="link", version="1.0.2", protocol=2)
            bus = _make_bundle(root / "bus", service="bus", version="0.7.2", protocol=1)
            with mock.patch.dict(os.environ, self._env(home)):
                rc, out = _run_cli(
                    ["backend", "install", str(link), str(bus), "--json"]
                )
                self.assertEqual(rc, 0)
                payload = json.loads(out)
                self.assertEqual(
                    [bundle["service"] for bundle in payload["bundles"]],
                    ["link", "bus"],
                )
                self.assertEqual(payload["store"], str(home.resolve()))
                self.assertTrue((home / "link" / "1.0.2").is_dir())
                self.assertTrue((home / "bus" / "0.7.2").is_dir())

    def test_cli_install_prints_target_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            source = _make_bundle(root / "source", version="1.0.1", protocol=2)
            target = str(home.resolve() / "link" / "1.0.1")
            with mock.patch.dict(os.environ, self._env(home)):
                rc, out = _run_cli(["backend", "install", str(source)])
                self.assertEqual(rc, 0)
                self.assertIn(f"到 {target}…", out)
                self.assertIn(f"安装目录: {target}", out)
                self.assertIn("可执行文件:", out)

    def test_offline_bundle_set_refreshes_newer_same_version_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            with mock.patch.dict(os.environ, self._env(home)):
                backend_bundles.install_bundle(
                    _make_bundle(
                        root / "old", service="bus", version="0.7.1",
                        protocol=1, content=b"bus-old",
                        built_at="2026-12-29T00:00:00+00:00",
                    )
                )
                set_root = root / "offline"
                zips = set_root / "bundles"
                zips.mkdir(parents=True)
                entries = []
                for service, version, protocol, content in (
                    ("link", "1.1.0", 2, b"link-new"),
                    ("bus", "0.7.1", 1, b"bus-new"),
                ):
                    src = _make_bundle(
                        root / f"src-{service}", service=service, version=version,
                        protocol=protocol, content=content,
                        built_at="2026-12-30T00:00:00+00:00",
                    )
                    archive = zips / f"omni-{service}-backend-{version}-win-x64.zip"
                    with zipfile.ZipFile(archive, "w") as zf:
                        for item in src.iterdir():
                            zf.write(
                                item,
                                f"omni-{service}-backend-{version}/{item.name}",
                            )
                    entries.append({
                        "service": service,
                        "version": version,
                        "file": f"bundles/{archive.name}",
                        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                    })
                (set_root / "offline-backend-manifest.json").write_text(
                    json.dumps({
                        "schema": 1,
                        "kind": "backend-bundle-set",
                        "bundles": entries,
                    }),
                    encoding="utf-8",
                )
                installed = backend_bundles.install_bundle_set(set_root)
                self.assertEqual([b.service for b in installed], ["link", "bus"])
                self.assertEqual(Path(installed[1].executable).read_bytes(), b"bus-new")

    def test_link_runtime_data_is_not_copied_into_store_but_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            data_dir = root / "user-data"
            source = _make_bundle(root / "source", version="1.0.1", protocol=2)
            (source / "packs").mkdir()
            (source / "packs" / "vendor.pack").write_bytes(b"pack")
            (source / "packs" / "installed_packs.json").write_text("[]", encoding="utf-8")
            (source / "flm").mkdir()
            (source / "flm" / "custom.flm").write_bytes(b"flm")
            (source / "user-devices.xml").write_text("<devices/>", encoding="utf-8")
            (source / ".omnilink_migrated").write_text("1", encoding="utf-8")
            env = dict(self._env(home), OMNI_DATA_DIR=str(data_dir))
            with mock.patch.dict(os.environ, env):
                bundle = backend_bundles.install_bundle(source)
                installed = Path(bundle.path)
                self.assertFalse((installed / "packs").exists())
                self.assertFalse((installed / "flm").exists())
                self.assertFalse((installed / "user-devices.xml").exists())
                self.assertFalse((installed / ".omnilink_migrated").exists())
                self.assertEqual((data_dir / "packs" / "vendor.pack").read_bytes(), b"pack")
                self.assertEqual((data_dir / "flm" / "custom.flm").read_bytes(), b"flm")
                self.assertEqual(
                    (data_dir / "user-devices.xml").read_text(encoding="utf-8"),
                    "<devices/>",
                )

    def test_unknown_service_and_bad_manifest_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            wrong = _make_bundle(
                root / "wrong", service="not-a-service", artifact="not-a-service.exe"
            )
            with mock.patch.dict(os.environ, self._env(home)):
                with self.assertRaisesRegex(backend_bundles.BundleError, "不在已知服务"):
                    backend_bundles.install_bundle(wrong)
                valid = _make_bundle(root / "valid")
                manifest = valid / backend_bundles.MANIFEST_FILENAME
                manifest.write_text("[backend]\nservice=link\nversion=../bad\n",
                                    encoding="utf-8")
                with self.assertRaises(backend_bundles.BundleError):
                    backend_bundles.install_bundle(valid)
                self.assertFalse((home / "link").exists())

    def test_cli_install_installed_resolve_and_uninstall_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            source = _make_bundle(root / "source", version="1.0.1", protocol=2)
            with mock.patch.dict(os.environ, self._env(home)):
                rc, out = _run_cli(["backend", "install", str(source), "--json"])
                self.assertEqual(rc, 0)
                installed = json.loads(out)
                self.assertEqual(installed["bundle"]["version"], "1.0.1")

                rc, out = _run_cli(["backend", "installed", "link", "--json"])
                self.assertEqual(rc, 0)
                listed = json.loads(out)
                self.assertEqual(listed["bundles"][0]["service"], "link")
                self.assertEqual(listed["issues"], [])

                rc, out = _run_cli(
                    ["backend", "resolve", "link", "--protocol", "2", "--json"]
                )
                self.assertEqual(rc, 0)
                resolved = json.loads(out)
                for key in (
                    "service", "version", "protocol", "sha256", "commit",
                    "bundlePath", "manifest", "executable", "store",
                ):
                    self.assertIn(key, resolved)
                self.assertEqual(Path(resolved["executable"]).name, _artifact("link"))

                with mock.patch.object(
                    cli.backend_cmd.bclient, "select_healthy", return_value=(None, None)
                ):
                    rc, out = _run_cli(
                        ["backend", "uninstall", "link", "1.0.1", "--json"]
                    )
                self.assertEqual(rc, 0)
                self.assertTrue(json.loads(out)["removed"])
                self.assertFalse((home / "link" / "1.0.1").exists())

    def test_uninstall_refuses_running_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            with mock.patch.dict(os.environ, self._env(home)):
                backend_bundles.install_bundle(_make_bundle(root / "source", version="1.0.0"))
                with mock.patch.object(
                    cli.backend_cmd.bclient,
                    "select_healthy",
                    return_value=(54321, {"service": "link"}),
                ):
                    rc, _out = _run_cli(
                        ["backend", "uninstall", "link", "1.0.0"]
                    )
                self.assertEqual(rc, 1)
                self.assertTrue((home / "link" / "1.0.0").is_dir())


class BackendCommandResolutionTest(unittest.TestCase):
    def test_link_backend_gets_a_user_data_dir_not_the_bundle_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "OMNI_STATE_DIR": tmp,
                "OMNI_DATA_DIR": "",
                "OMNI_BACKEND_HOME": str(Path(tmp) / "bundles"),
            }
            with mock.patch.dict(os.environ, env):
                os.environ.pop("OMNI_DATA_DIR", None)
                process_env = client._backend_process_env("link")
                self.assertEqual(process_env["OMNI_DATA_DIR"], str(Path(tmp) / "data"))
                with mock.patch.dict(os.environ, {"OMNI_DATA_DIR": ""}):
                    self.assertEqual(
                        client._backend_process_env("link")["OMNI_DATA_DIR"],
                        str(Path(tmp) / "data"),
                    )
                explicit = str(Path(tmp) / "custom-data")
                with mock.patch.dict(os.environ, {"OMNI_DATA_DIR": explicit}):
                    self.assertEqual(
                        client._backend_process_env("link")["OMNI_DATA_DIR"], explicit
                    )

    def test_frozen_cli_uses_only_managed_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            env = {
                "OMNI_BACKEND_HOME": str(home),
                "OMNI_BACKEND_EXE": "",
                "OMNI_BACKEND_DIR": "",
                "OMNI_BACKEND_SERVER": "",
            }
            with mock.patch.dict(os.environ, env):
                managed = backend_bundles.install_bundle(
                    _make_bundle(root / "source", version="1.0.1", protocol=2)
                )
                legacy = root / "legacy" / _artifact("link")
                legacy.parent.mkdir()
                legacy.write_bytes(b"legacy")
                with mock.patch.object(client.sys, "frozen", True, create=True):
                    command = client._backend_command("link")
                self.assertEqual(command[0], managed.executable)
                self.assertEqual(command[1:], ["--port", "0"])

                backend_bundles.remove_bundle("link", "1.0.1")
                with mock.patch.object(client.sys, "frozen", True, create=True), \
                     mock.patch.object(client.settings, "backend_server_py",
                                       return_value=str(root / "missing-server.py")):
                    with self.assertRaises(client.ApiError) as error:
                        client._backend_command("link")
                self.assertIn("omni backend install", str(error.exception))
                self.assertIn("不会使用桌面应用自带的后端", str(error.exception))

    def test_source_dev_and_explicit_override_keep_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "store"
            env = {
                "OMNI_BACKEND_HOME": str(home),
                "OMNI_BACKEND_EXE": "",
                "OMNI_BACKEND_DIR": "",
                "OMNI_BACKEND_SERVER": "",
            }
            with mock.patch.dict(os.environ, env):
                backend_bundles.install_bundle(_make_bundle(root / "source", version="1.0.1"))
                server = root / "server.py"
                server.write_text("# fake\n", encoding="utf-8")
                with mock.patch.object(client.sys, "frozen", False, create=True), \
                     mock.patch.object(client.settings, "backend_server_py",
                                       return_value=str(server)):
                    command = client._backend_command("link")
                self.assertEqual(command[0], sys.executable)
                self.assertEqual(command[1], str(server))

                explicit = root / "explicit-backend.exe"
                explicit.write_bytes(b"explicit")
                with mock.patch.dict(os.environ, {"OMNI_BACKEND_EXE": str(explicit)}):
                    self.assertEqual(
                        client._backend_command("link"), [str(explicit), "--port", "0"]
                    )


if __name__ == "__main__":
    unittest.main()
