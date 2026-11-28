import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import install


class InstallerTests(unittest.TestCase):
    def test_templates_are_private_and_existing_files_are_preserved(self):
        with tempfile.TemporaryDirectory() as scratch:
            home = Path(scratch)
            root = Path(__file__).resolve().parents[1]
            install.configure(root, home)
            directory = home / ".config/web-search-plus-cli"
            credentials = directory / "providers.env"
            self.assertEqual(stat.S_IMODE(credentials.stat().st_mode), 0o600)
            self.assertEqual(credentials.read_bytes(), (root / ".env.example").read_bytes())
            credentials.write_text("keep-existing\n")
            (directory / "config.toml").write_text("count = 2\n")
            install.configure(root, home)
            self.assertEqual(credentials.read_text(), "keep-existing\n")
            self.assertEqual((directory / "config.toml").read_text(), "count = 2\n")

    def test_installer_runs_both_installers_and_keeps_telemetry_disabled(self):
        with tempfile.TemporaryDirectory() as scratch:
            home = Path(scratch)
            root = Path(__file__).resolve().parents[1]
            with (
                patch.object(install.Path, "home", return_value=home),
                patch.object(install, "uv_executable", return_value="/tool/uv"),
                patch.object(install, "run") as run,
                patch.dict(os.environ, {"npm_config_package": "outer-installer"}),
            ):
                install.install(root)
            self.assertEqual(run.call_args_list[0].args[0][:3], ["/tool/uv", "tool", "install"])
            skill_install = run.call_args_list[1]
            self.assertIn("--reinstall-package", run.call_args_list[0].args[0])
            self.assertEqual(skill_install.args[0][:7],
                             ["npx", "--yes", "--package", "skills@1.9.1", "--", "skills", "add"])
            self.assertNotIn("npm_config_package", skill_install.kwargs["env"])
            self.assertIn(str(root / "skills/web-search-plus"), skill_install.args[0])
            self.assertEqual(skill_install.kwargs["env"]["DISABLE_TELEMETRY"], "1")
            self.assertEqual(skill_install.kwargs["env"]["PATH"], os.environ["PATH"])
            self.assertTrue((home / ".config/web-search-plus-cli/providers.env").exists())

    def test_installer_bootstraps_uv_if_missing(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch)
            with (
                patch.object(install.shutil, "which", return_value=None),
                patch.object(install.venv, "create") as create,
                patch.object(install, "run") as run,
            ):
                actual = install.uv_executable(path)
            create.assert_called_once_with(path / "bootstrap", with_pip=True)
            self.assertEqual(actual, str(path / "bootstrap/bin/uv"))
            self.assertEqual(run.call_args.args[0][-1], "uv==0.13.4")

    def test_venv_bootstrap_reports_missing_pip_support(self):
        with (
            patch.object(install.shutil, "which", return_value=None),
            patch.object(install.venv, "create", side_effect=subprocess.CalledProcessError(1, [])),
            self.assertRaisesRegex(OSError, "ensurepip"),
        ):
            install.uv_executable(Path("/unused"))


    def test_installer_uses_current_uv_and_skips_an_old_uv(self):
        for version, expected in [
            ("uv 0.13.4 (fixture)", "/tool/uv"),
            ("uv 0.10.9 (fixture)", "/unused/bootstrap/bin/uv"),
        ]:
            with (
                self.subTest(version=version),
                patch.object(install.shutil, "which", return_value="/tool/uv"),
                patch.object(install.subprocess, "run") as subprocess_run,
                patch.object(install.venv, "create"),
            ):
                subprocess_run.return_value = subprocess.CompletedProcess([], 0, stdout=version)
                self.assertEqual(install.uv_executable(Path("/unused")), expected)
