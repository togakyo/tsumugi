import io
import os
import plistlib
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from helpers import TsumugiTestCase


class LaunchdTest(TsumugiTestCase):
    def setUp(self) -> None:
        super().setUp()
        old_home = os.environ.get("HOME")
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old_home) if old_home is not None else os.environ.pop("HOME", None))
        os.environ["HOME"] = str(self.tmp / "userhome")
        self.plist_path = self.tmp / "userhome" / "Library" / "LaunchAgents" / "io.github.togakyo.tsumugi.plist"

    def run_cli(self, *args: str) -> tuple[int, str]:
        from tsumugi.cli import main

        with redirect_stdout(io.StringIO()) as out, patch.object(sys, "platform", "darwin"):
            code = main(["launchd", *args])
        return code, out.getvalue()

    def test_install_writes_a_launch_agent(self) -> None:
        code, out = self.run_cli("install")
        self.assertEqual(code, 0)
        plist = plistlib.loads(self.plist_path.read_bytes())
        self.assertEqual(plist["Label"], "io.github.togakyo.tsumugi")
        self.assertEqual(plist["ProgramArguments"], [sys.executable, "-m", "tsumugi", "daemon"])
        self.assertTrue(plist["RunAtLoad"])
        self.assertEqual(plist["KeepAlive"], {"SuccessfulExit": False})
        self.assertEqual(plist["ThrottleInterval"], 30)
        self.assertEqual(plist["EnvironmentVariables"]["TSUMUGI_HOME"], os.environ["TSUMUGI_HOME"])
        self.assertTrue(Path(plist["EnvironmentVariables"]["PYTHONPATH"], "tsumugi", "__init__.py").is_file())
        self.assertEqual(plist["StandardErrorPath"], plist["StandardOutPath"])
        self.assertIn("launchctl bootstrap", out)

        # 同じ内容なら何度実行してもよい。違う内容は --force なしでは上書きしない
        self.assertEqual(self.run_cli("install")[0], 0)
        self.plist_path.write_bytes(b"<plist>mine</plist>")
        code, out = self.run_cli("install")
        self.assertEqual(code, 1)
        self.assertEqual(self.plist_path.read_bytes(), b"<plist>mine</plist>")
        self.assertEqual(self.run_cli("install", "--force")[0], 0)
        self.assertEqual(plistlib.loads(self.plist_path.read_bytes())["Label"], "io.github.togakyo.tsumugi")

    def test_print_does_not_write(self) -> None:
        code, out = self.run_cli("print")
        self.assertEqual(code, 0)
        self.assertEqual(plistlib.loads(out.encode("utf-8"))["Label"], "io.github.togakyo.tsumugi")
        self.assertFalse(self.plist_path.exists())

    def test_install_refused_outside_macos(self) -> None:
        from tsumugi.cli import main

        with redirect_stdout(io.StringIO()), patch.object(sys, "platform", "linux"):
            self.assertEqual(main(["launchd", "install"]), 1)
        self.assertFalse(self.plist_path.exists())

    def test_systemd_points_to_launchd_on_macos(self) -> None:
        from tsumugi.cli import main

        with redirect_stdout(io.StringIO()) as out, patch.object(sys, "platform", "darwin"):
            self.assertEqual(main(["systemd", "install"]), 1)
        self.assertIn("tsumugi launchd install", out.getvalue())
