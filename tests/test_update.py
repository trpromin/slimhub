"""Обновление из лаунчера и параметры установки: подпись, архив, версии, запоминание параметров."""
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from slimhub import __version__, updatectl as up  # noqa: E402


def archive(path: Path, version: str, inside: str | None = None, extra: tarfile.TarInfo | None = None):
    with tarfile.open(path, "w:gz") as tar:
        for name, text in (("slimhub/__init__.py", f'__version__ = "{inside or version}"\n'), ("install.sh", "true\n")):
            data = text.encode()
            info = tarfile.TarInfo(f"slimhub-{version}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        if extra:
            tar.addfile(extra)


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)


class TestVersion(unittest.TestCase):
    def test_only_plain_versions(self):
        self.assertEqual(up.parse("0.10.2"), (0, 10, 2))
        for bad in ("v1.0.0", "1.0", "1.0.0-rc1", "1.0.0\n", "../1.0.0", "01.0.0", "", None, 3):
            with self.assertRaises(up.UpdateError, msg=repr(bad)):
                up.parse(bad)

    def test_changelog_mentions_current_version(self):
        self.assertIn(f"## {__version__}", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))


class TestArchive(Temp):
    def test_good(self):
        archive(self.tmp / "a.tgz", "1.2.3")
        root = up.unpack(self.tmp / "a.tgz", self.tmp / "work", "1.2.3")
        self.assertEqual(up.version_in(root), "1.2.3")

    def test_old_archive_under_new_number(self):
        archive(self.tmp / "a.tgz", "1.2.3", inside="1.0.0")
        with self.assertRaises(up.UpdateError) as e:
            up.unpack(self.tmp / "a.tgz", self.tmp / "work", "1.2.3")
        self.assertEqual(e.exception.code, "version_mismatch")

    def test_links_and_escapes_refused(self):
        link = tarfile.TarInfo("slimhub-1.2.3/x")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc"
        for extra in (link, tarfile.TarInfo("slimhub-1.2.3/../evil"), tarfile.TarInfo("/etc/evil"), tarfile.TarInfo("other/x")):
            archive(self.tmp / "a.tgz", "1.2.3", extra=extra)
            with self.assertRaises(up.UpdateError, msg=extra.name) as e:
                up.unpack(self.tmp / "a.tgz", self.tmp / "work", "1.2.3")
            self.assertEqual(e.exception.code, "bad_archive")
        self.assertFalse((self.tmp / "evil").exists())


@unittest.skipUnless(shutil.which("ssh-keygen"), "нужен ssh-keygen")
class TestSignature(Temp):
    def setUp(self):
        super().setUp()
        self.signers = self.tmp / "allowed_signers"
        patch = mock.patch.object(up, "SIGNERS", self.signers)
        patch.start()
        self.addCleanup(patch.stop)

    def key(self, name):
        path = self.tmp / name
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)], check=True)
        return path

    def sign(self, key, file, namespace=up.NAMESPACE):
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", namespace, str(file)],
                       check=True, capture_output=True)
        return Path(str(file) + ".sig")

    def trust(self, key):
        self.signers.write_text(f"{up.IDENTITY} {Path(str(key) + '.pub').read_text()}")

    def code(self, file, sig):
        try:
            up.verify(file, sig)
        except up.UpdateError as e:
            return e.code
        return "ok"

    def test_signature(self):
        good, other = self.key("good"), self.key("other")
        file = self.tmp / "release.tgz"
        file.write_bytes(b"release")
        sig = self.sign(good, file)
        self.signers.write_text("# ключа нет\n")
        self.assertEqual(self.code(file, sig), "no_key")
        self.trust(other)
        self.assertEqual(self.code(file, sig), "signature")
        self.trust(good)
        self.assertEqual(self.code(file, sig), "ok")
        file.write_bytes(b"changed")
        self.assertEqual(self.code(file, sig), "signature")
        sig.unlink()
        file.write_bytes(b"release")
        self.assertEqual(self.code(file, self.sign(good, file, "git")), "signature")


class TestApply(Temp):
    """Порядок действий службы: что остаётся после удачи и неудачи. Сеть, подпись и install.sh подменены."""

    def run_apply(self, install_ok=(True,), launcher="restarted"):
        state = self.tmp / "state"
        state.mkdir()
        (self.tmp / "opt" / "slimhub").mkdir(parents=True)
        (self.tmp / "opt" / "slimhub" / "__init__.py").write_text('__version__ = "1.0.0"\n')

        def download(version, name):
            archive(state / f"{name}.tar.gz", version)
            (state / f"{name}.tar.gz.sig").write_text(version)
            return state / f"{name}.tar.gz"

        results = list(install_ok)
        with mock.patch.multiple(up, STATE=state, PREFIX=self.tmp / "opt", download=download,
                                 tv_user=lambda: "tv", restart_launcher=lambda user: launcher,
                                 run_installer=lambda root, log: results.pop(0)):
            up.apply("1.1.0", back=False)
            previous = up.previous_version() if (state / "previous.tar.gz").exists() else None
            return up.read_status(), previous

    def test_success_keeps_previous(self):
        status, previous = self.run_apply()
        self.assertEqual((status["state"], status["restart"], previous), ("done", False, "1.0.0"))

    def test_playing_postpones_restart(self):
        self.assertTrue(self.run_apply(launcher="later")[0]["restart"])

    def test_failed_install_restores(self):
        status, previous = self.run_apply(install_ok=(False, True))
        self.assertEqual((status["state"], status["code"], previous), ("failed", "restored", None))


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("bash"), "нужен Linux")
class TestSavedOptions(Temp):
    def sh(self, script, **env):
        head = f'set -euo pipefail\n. "{ROOT}/system/install-options.sh"\n'
        return subprocess.run(["bash", "-c", head + script], check=True, capture_output=True, text=True,
                              env={**os.environ, "SLIMHUB_OPTIONS_OWNER": str(os.getuid()), **env}).stdout

    def test_round_trip(self):
        names = ("AUTOLOGIN SWAY_CONFIG DOCKER_GROUP FIREFOX POLKIT HEALTH_LOG COCKPIT VPN CINEMA MUSIC RUNTIPI CEC DDC "
                 "WIFI BLUETOOTH RAID SMART BACKUP SHARES FILES STORAGE OSK VOICE RAPL DMI").split()
        init = "".join(f"{n}=1\n" for n in names) + "SOFTWARE_RENDER=0 SOFTWARE_CURSOR=auto FREE_DNS_PORT=auto NOTIFY_URL=\n"
        file = self.tmp / "etc" / "install.args"
        out = self.sh(init + f'VPN=0 RUNTIPI=0 NOTIFY_URL="https://ntfy.sh/a b" USER_NAME=tv\ncollect_options\n'
                      f'write_saved_options "{file}"\nread_saved_options "{file}"\nprintf "%s|" "${{SAVED_IN[@]}}"')
        self.assertEqual(out, "--user|tv|--no-vpn|--no-runtipi|--notify-url|https://ntfy.sh/a b|")
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_foreign_or_linked_file_ignored(self):
        real = self.tmp / "args"
        real.write_text("--no-vpn\n")
        (self.tmp / "link").symlink_to(real)
        count = 'echo ${#SAVED_IN[@]}'
        self.assertEqual(self.sh(f'read_saved_options "{self.tmp}/link"; {count}'), "0\n")
        self.assertEqual(self.sh(f'read_saved_options "{real}"; {count}', SLIMHUB_OPTIONS_OWNER="12345"), "0\n")


if __name__ == "__main__":
    unittest.main()
