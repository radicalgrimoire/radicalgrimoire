import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys
import tempfile

import yaml


SOURCE = Path(__file__).resolve().parent


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


def setup(root):
    for path in (
        "etc/systemd/system", "etc/nginx/sites-available", "etc/nginx/sites-enabled",
        "etc/lore/secrets", "datadrive", "opt", "bin", "controller", "templates",
    ):
        (root / path).mkdir(parents=True, exist_ok=True)
    secret = root / "etc/lore/secrets/entra-client-secret"
    secret.write_text("test-only-secret")
    secret.chmod(0o640)
    replacements = {
        "/opt/lore": str(root / "opt/lore"),
        "/datadrive": str(root / "datadrive"),
        "/etc/systemd/system": str(root / "etc/systemd/system"),
        "/etc/nginx": str(root / "etc/nginx"),
        "/etc/lore": str(root / "etc/lore"),
    }

    def replace_paths(text):
        for old, new in replacements.items():
            text = text.replace(old, new)
        return text

    uid = os.getuid()
    user = pwd.getpwuid(uid).pw_name
    group = subprocess.check_output(["id", "-gn"], text=True).strip()
    playbook = replace_paths((SOURCE / "install.yml").read_text())
    playbook = playbook.replace("become: true", "become: false")
    playbook = playbook.replace(
        "bridge_secret.stat.uid | default(-1) == 0",
        f"bridge_secret.stat.uid | default(-1) == {uid}",
    )
    playbook = playbook.replace(
        "bridge_secret.stat.gr_name | default('') == 'lore'",
        f"bridge_secret.stat.gr_name | default('') == '{group}'",
    )
    playbook = playbook.replace("owner: root", f"owner: {user}").replace(
        "owner: lore", f"owner: {user}"
    )
    playbook = playbook.replace("group: root", f"group: {group}").replace(
        "group: lore", f"group: {group}"
    )
    (root / "install.yml").write_text(playbook)
    for template in (SOURCE / "templates").iterdir():
        (root / "templates" / template.name).write_text(replace_paths(template.read_text()))
    (root / "inventory").write_text("[bridge]\nlocalhost ansible_connection=local\n")
    variables = {
        "bridge_binary_dir": str(root / "controller"),
        "bridge_server_ip": "192.0.2.10",
        "bridge_listen_ip": "192.0.2.10",
        "bridge_rebac_allow": "192.0.2.10/32",
        "bridge_admin_allow": "192.0.2.20/32",
        "bridge_tenant_id": "11111111-1111-1111-1111-111111111111",
        "bridge_client_id": "22222222-2222-2222-2222-222222222222",
        "bridge_admin_email": "admin@example.com",
    }
    (root / "vars.json").write_text(json.dumps(variables))
    executable(root / "bin/findmnt", "#!/bin/sh\nexit 0\n")
    executable(root / "bin/systemctl", "#!/bin/sh\necho inactive\n")
    executable(root / "bin/nginx", "#!/bin/sh\nexit ${FAIL_NGINX:-0}\n")
    executable(
        root / "bin/runuser",
        '#!/bin/sh\nwhile [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"\n',
    )
    executable(root / "controller/lore-auth-server", "#!/bin/sh\nexit 0\n")
    executable(root / "controller/lore-authctl", f"""#!/bin/sh
case "$*" in
  *init-db*) printf initialized > "{root}/datadrive/lore/auth/data/lore-auth.sqlite3";;
  *"key generate"*) printf key > "{root}/datadrive/lore/auth/keys/lore-entra-01";;
  *) exit 1;;
esac
""")


def run(root, *extra, fail_nginx=False):
    env = os.environ.copy()
    env["PATH"] = str(root / "bin") + ":" + env["PATH"]
    env["ANSIBLE_LOCAL_TEMP"] = str(root / "ansible-local")
    env["ANSIBLE_REMOTE_TEMP"] = str(root / "ansible-remote")
    if fail_nginx:
        env["FAIL_NGINX"] = "1"
    command = [
        sys.executable, "-c", "from ansible.cli.playbook import main; main()",
        "-i", str(root / "inventory"), str(root / "install.yml"),
        "-e", "@" + str(root / "vars.json"), *extra,
    ]
    return subprocess.run(command, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def expect(condition, message, result):
    if not condition:
        raise AssertionError(message + "\n" + result.stdout)


def test_install_and_existing_state():
    with tempfile.TemporaryDirectory(prefix="lore-bridge-test-") as directory:
        root = Path(directory)
        setup(root)
        result = run(root)
        expect(result.returncode == 0, "new installation failed", result)
        database = root / "datadrive/lore/auth/data/lore-auth.sqlite3"
        assert database.read_text() == "initialized"
        assert (root / "datadrive/lore/auth/keys/lore-entra-01").read_text() == "key"
        assert (root / "etc/nginx/sites-enabled/lore-auth").is_symlink()
        assert not list((root / "opt/lore/certs").glob(".lore-auth-setup.*"))
        assert stat.S_IMODE((root / "opt/lore/certs/lore-server.key").stat().st_mode) == 0o640
        config_text = (root / "opt/lore/config/lore-auth.yaml").read_text()
        config = yaml.safe_load(config_text)
        assert config["admin"]["admin_emails"] == ["admin@example.com"]
        assert config["security"]["rebac_allowed_peer_cidrs"] == ["127.0.0.1/32", "::1/128"]
        assert "test-only-secret" not in config_text
        site = (root / "etc/nginx/sites-available/lore-auth").read_text()
        assert "allow 192.0.2.20/32;" in site and "allow 192.0.2.10/32;" in site
        assert "grpc_ssl_verify on;" in site
        result = run(root)
        expect(result.returncode != 0 and "already exists" in result.stdout, "existing state was not rejected", result)
        assert database.read_text() == "initialized"


def test_nginx_failure():
    with tempfile.TemporaryDirectory(prefix="lore-bridge-test-") as directory:
        root = Path(directory)
        setup(root)
        result = run(root, fail_nginx=True)
        expect(result.returncode != 0 and "Installation failed" in result.stdout, "nginx failure not reported", result)
        assert not (root / "etc/nginx/sites-available/lore-auth").exists()
        assert not (root / "etc/nginx/sites-enabled/lore-auth").is_symlink()
        assert not (root / "datadrive/lore/auth/data/lore-auth.sqlite3").exists()


def test_invalid_cidrs():
    with tempfile.TemporaryDirectory(prefix="lore-bridge-test-") as directory:
        root = Path(directory)
        setup(root)
        for cidr in ("0.0.0.0/0", "192.0.2.0/255.255.255.0"):
            result = run(root, "-e", f"bridge_admin_allow={cidr}")
            expect(result.returncode != 0, f"invalid CIDR {cidr} was not rejected", result)
            assert not (root / "datadrive/lore/auth").exists()


if __name__ == "__main__":
    if os.geteuid() == 0:
        raise SystemExit("Run these isolated tests as an unprivileged user, not root.")
    test_install_and_existing_state()
    test_nginx_failure()
    test_invalid_cidrs()
    print("Ansible installation tests passed")
