import os
from pathlib import Path
import pwd
import grp
import shutil
import subprocess
import tempfile
import tomllib
import unittest


SCRIPT = Path(__file__).with_name("lore-server.sh")


class LoreServerScriptTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="lore-server-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / "lore"
        self.mount = self.root / "mount"
        self.store = self.mount / "lore" / "store"
        self.unit = self.root / "systemd"
        self.build = self.root / "build"
        self.backup = self.root / "backup"
        self.mock = self.root / "mock"
        self.record = self.root / "systemctl-calls"
        for directory in (self.prefix / "bin", self.prefix / "certs", self.mount,
                          self.unit, self.build, self.mock):
            directory.mkdir(parents=True)
        for name in ("lore", "loreserver"):
            self.executable(self.build / name, f"#!/bin/sh\n# new {name}\n")
        (self.prefix / "certs" / "lore-server.crt").write_text("certificate")
        (self.prefix / "certs" / "lore-server.key").write_text("key")
        self.executable(self.mock / "id", '#!/bin/sh\n[ "$1" = -u ] && { echo 0; exit; }\nexec /usr/bin/id "$@"\n')
        self.executable(self.mock / "findmnt", "#!/bin/sh\nexit 0\n")
        self.executable(self.mock / "curl", "#!/bin/sh\nexit 0\n")
        self.executable(self.mock / "chown", "#!/bin/sh\nexit 0\n")
        self.executable(self.mock / "runuser", '#!/bin/bash\nwhile [[ $1 != -- ]]; do shift; done\nshift\nexec "$@"\n')
        self.executable(
            self.mock / "install",
            '#!/bin/bash\nargs=()\nwhile (($#)); do\n'
            '  case "$1" in -o|-g) shift 2 ;; *) args+=("$1"); shift ;; esac\n'
            'done\nexec /usr/bin/install "${args[@]}"\n',
        )
        self.executable(
            self.mock / "systemctl",
            '#!/bin/bash\nprintf "%s\\n" "$*" >> "$TEST_RECORD"\n'
            'if [[ $1 == show ]]; then\n'
            '  if [[ $2 == "$ACTIVE_SERVICE" ]]; then echo active; else echo inactive; fi\n'
            'elif [[ $1 == is-active ]]; then exit 0; else exit 1; fi\n',
        )
        self.env = os.environ.copy()
        self.env["PATH"] = str(self.mock) + os.pathsep + self.env["PATH"]
        self.env["TEST_RECORD"] = str(self.record)
        self.env["ACTIVE_SERVICE"] = ""
        self.user = pwd.getpwuid(os.getuid()).pw_name
        self.group = grp.getgrgid(os.getgid()).gr_name

    def executable(self, path, text):
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def run_script(self, mode, *args, ok=True, env=None):
        result = subprocess.run(
            ["bash", str(SCRIPT), mode, "--build-dir", str(self.build),
             "--prefix", str(self.prefix), "--mount-point", str(self.mount),
             "--data-root", str(self.store), "--unit-dir", str(self.unit),
             "--user", self.user, "--group", self.group, *map(str, args)],
            text=True, capture_output=True, env=env or self.env, check=False,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def install(self, ok=True):
        return self.run_script("install", "--server-host", "192.0.2.10", ok=ok)

    def make_backup(self):
        for directory in ("store", "auth", "config", "certs", "secrets", "bin", "systemd", "nginx"):
            (self.backup / directory).mkdir(parents=True)
        for name in ("lore", "loreserver"):
            (self.backup / "bin" / name).write_bytes((self.prefix / "bin" / name).read_bytes())
        for name in ("loreserver.service", "lore-auth.service"):
            (self.backup / "systemd" / name).write_text("unit")
        (self.backup / "nginx" / "lore-auth").write_text("site")

    def test_install_writes_plaintext_configuration_without_starting_services(self):
        self.install()
        config = tomllib.loads((self.prefix / "config" / "lore-server" / "production.toml").read_text())
        unit = (self.unit / "loreserver.service").read_text()
        self.assertEqual(config["environment"]["endpoint"]["auth_url"], "https://192.0.2.10:8081")
        self.assertEqual(config["server"]["auth"]["jwt_audience"], ["lore-service", "192.0.2.10"])
        self.assertEqual(config["immutable_store"]["local"]["path"], str(self.store))
        self.assertEqual(config["mutable_store"]["local"]["path"], str(self.store))
        self.assertEqual(config["server"]["http"]["host"], "127.0.0.1")
        self.assertNotIn("certificate", config["server"]["grpc"])
        self.assertIn(f"ConditionPathIsMountPoint={self.mount}", unit)
        self.assertIn(f"ExecStart={self.prefix}/bin/loreserver --config {self.prefix}/config/lore-server --env production", unit)
        self.assertTrue(self.store.is_dir())
        calls = self.record.read_text().splitlines()
        self.assertTrue(all(call.startswith(("show ", "is-active ")) for call in calls))
        if shutil.which("systemd-analyze"):
            result = subprocess.run(
                ["systemd-analyze", "verify", str(self.unit / "loreserver.service")],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_install_refuses_existing_target_before_writes(self):
        (self.prefix / "bin" / "lore").write_text("existing")
        self.install(ok=False)
        self.assertEqual((self.prefix / "bin" / "lore").read_text(), "existing")
        self.assertFalse(self.store.exists())

    def test_update_changes_only_binaries_and_requires_matching_backup(self):
        self.install()
        self.make_backup()
        config = self.prefix / "config" / "lore-server" / "production.toml"
        unit = self.unit / "loreserver.service"
        original_config, original_unit = config.read_bytes(), unit.read_bytes()
        (self.store / "data").write_text("preserve")
        for name in ("lore", "loreserver"):
            self.executable(self.build / name, f"#!/bin/sh\n# updated {name}\n")
        self.run_script("update", "--backup-dir", self.backup)
        self.assertEqual((self.prefix / "bin" / "lore").read_bytes(), (self.build / "lore").read_bytes())
        self.assertEqual((self.prefix / "bin" / "loreserver").read_bytes(), (self.build / "loreserver").read_bytes())
        self.assertEqual(config.read_bytes(), original_config)
        self.assertEqual(unit.read_bytes(), original_unit)
        self.assertEqual((self.store / "data").read_text(), "preserve")
        self.run_script("update", "--backup-dir", self.backup, ok=False)

    def test_update_refuses_active_bridge_and_incomplete_backup(self):
        self.install()
        self.make_backup()
        old = (self.prefix / "bin" / "lore").read_bytes()
        env = self.env.copy()
        env["ACTIVE_SERVICE"] = "lore-auth.service"
        self.run_script("update", "--backup-dir", self.backup, env=env, ok=False)
        (self.backup / "systemd" / "lore-auth.service").unlink()
        self.run_script("update", "--backup-dir", self.backup, ok=False)
        self.assertEqual((self.prefix / "bin" / "lore").read_bytes(), old)

    def test_update_refuses_running_server(self):
        self.install()
        self.make_backup()
        env = self.env.copy()
        env["ACTIVE_SERVICE"] = "loreserver.service"
        self.run_script("update", "--backup-dir", self.backup, env=env, ok=False)
        self.assertEqual((self.prefix / "bin" / "lore").read_bytes(), (self.backup / "bin" / "lore").read_bytes())

    def test_invalid_host_and_unmounted_storage_do_not_install(self):
        self.run_script("install", "--server-host", "192.0.2.999", ok=False)
        self.executable(self.mock / "findmnt", "#!/bin/sh\nexit 1\n")
        self.install(ok=False)
        self.assertFalse(self.store.exists())
        self.assertFalse((self.prefix / "bin" / "lore").exists())

    def test_store_symlink_escape_is_rejected(self):
        (self.mount / "lore").symlink_to(self.root, target_is_directory=True)
        self.install(ok=False)
        self.assertFalse((self.prefix / "bin" / "lore").exists())

    def test_build_uses_requested_clean_revision(self):
        source = self.root / "source"
        source.mkdir()
        subprocess.run(["git", "init", "-q", str(source)], check=True)
        subprocess.run(["git", "-C", str(source), "config", "user.name", "Test"], check=True)
        subprocess.run(["git", "-C", str(source), "config", "user.email", "test@example.invalid"], check=True)
        (source / "Cargo.toml").write_text("[workspace]\n")
        subprocess.run(["git", "-C", str(source), "add", "Cargo.toml"], check=True)
        subprocess.run(["git", "-C", str(source), "commit", "-qm", "test"], check=True)
        revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
        self.executable(
            self.mock / "cargo",
            '#!/bin/bash\nprintf "%s\\n" "$PWD" "$@" > "$TEST_RECORD"\n'
            'while [[ $1 != --target-dir ]]; do shift; done\n'
            'mkdir -p "$2/release"\nprintf lore > "$2/release/lore"\nprintf server > "$2/release/loreserver"\n',
        )
        env = self.env.copy()
        (self.mock / "id").unlink()
        result = subprocess.run(
            ["bash", str(SCRIPT), "build", "--source-dir", str(source), "--revision", revision],
            text=True, capture_output=True, env=env, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(source), self.record.read_text().splitlines())
        (source / "Cargo.toml").write_text("changed")
        result = subprocess.run(
            ["bash", str(SCRIPT), "build", "--source-dir", str(source), "--revision", revision],
            text=True, capture_output=True, env=env, check=False,
        )
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
