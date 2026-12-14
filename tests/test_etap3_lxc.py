"""Etap 3 LXC deployment & update hardening tests (#21, #22, #24, #27)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

import pytest

LXC_DIR = Path("deploy/proxmox-lxc")
UPDATE_SH = LXC_DIR / "update.sh"
SERVICE_FILE = LXC_DIR / "elektryk-sep.service"
CT_SCRIPT = LXC_DIR / "ct-elektryk-sep.sh"


def _find_working_bash() -> Optional[str]:
    candidates: List[str] = []
    which_bash = shutil.which("bash")
    if which_bash and "system32" not in which_bash.lower():
        candidates.append(which_bash)
    if os.name == "nt":
        for git_bash in (
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
        ):
            if Path(git_bash).exists():
                candidates.append(git_bash)
    for candidate in candidates:
        try:
            probe = subprocess.run(
                [candidate, "-c", "exit 0"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=5,
            )
            if probe.returncode == 0:
                return candidate
        except OSError:
            continue
    return None


def test_etap3_lxc_files_strict_lf_and_bash_syntax():
    """Verify edited LXC files use strict LF line endings and pass bash -n."""
    for path in (UPDATE_SH, SERVICE_FILE, CT_SCRIPT):
        raw = path.read_bytes()
        assert b"\r\n" not in raw, f"{path} must use LF line endings (no CRLF)"
        assert b"\r" not in raw, f"{path} must not contain CR bytes"

    bash_exe = _find_working_bash()
    if bash_exe is None:
        pytest.skip("No working bash binary found on host for syntax validation")

    for script in (UPDATE_SH, CT_SCRIPT):
        res = subprocess.run(
            [bash_exe, "-n", str(script)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        assert res.returncode == 0, f"bash -n failed for {script}: {res.stderr}"


def test_etap3_21_update_sh_stops_service_before_backup_with_trap_and_verifies_perms():
    """#21: update.sh must stop active service before sqlite3 backup, trap cleanup, and verify 0600 root:root."""
    txt = UPDATE_SH.read_text(encoding="utf-8")

    # Trap must be registered and handle permissions + service restart
    assert "cleanup_on_exit()" in txt
    assert "trap cleanup_on_exit EXIT" in txt
    assert 'apply_permissions || true' in txt
    assert 'systemctl start "$SERVICE_NAME" || true' in txt

    # Service must be checked/stopped strictly before sqlite3 backup
    trap_pos = txt.index("trap cleanup_on_exit EXIT")
    stop_pos = txt.index('systemctl stop "$SERVICE_NAME"')
    backup_pos = txt.index('sqlite3 "$DB_FILE" ".backup')
    assert trap_pos < stop_pos < backup_pos

    assert 'systemctl is-active --quiet "$SERVICE_NAME"' in txt

    # Backup permissions (0600 root:root) and data/ ownership restoration
    assert 'chown root:root "$BACKUP_FILE"' in txt
    assert 'chmod 0600 "$BACKUP_FILE"' in txt
    assert '0:0 600' in txt
    assert txt.index("apply_permissions", backup_pos) > backup_pos


def test_etap3_22_update_sh_branch_dash_rejection_systemctl_cat_and_unit_sync():
    """#22: update.sh rejects leading-dash BRANCH, uses systemctl cat, and syncs unit + daemon-reload."""
    txt = UPDATE_SH.read_text(encoding="utf-8")

    # Leading-dash BRANCH rejection
    assert '[[ "$BRANCH" == -* ]]' in txt

    # systemctl cat instead of list-unit-files
    assert 'systemctl cat "${SERVICE_NAME}.service" >/dev/null 2>&1' in txt
    assert "systemctl list-unit-files" not in txt

    # Sync /etc/systemd/system/${SERVICE_NAME}.service and daemon-reload before restart
    unit_dst_line = 'UNIT_DST="/etc/systemd/system/${SERVICE_NAME}.service"'
    assert unit_dst_line in txt
    sync_pos = txt.index(unit_dst_line)
    reload_pos = txt.index("systemctl daemon-reload", sync_pos)
    restart_pos = txt.index('systemctl restart "$SERVICE_NAME"', reload_pos)
    assert sync_pos < reload_pos < restart_pos
    assert 'chown root:root "$UNIT_DST"' in txt
    assert 'chmod 0644 "$UNIT_DST"' in txt

    bash_exe = _find_working_bash()
    if bash_exe is None:
        pytest.skip("No working bash binary found on host for behavioral check")

    # Extract validate_inputs and verify leading-dash BRANCH is rejected at runtime
    fn_block = txt.split("validate_inputs() {", 1)[1].split("\n}\n", 1)[0]
    script_bad = (
        "set -euo pipefail\n"
        'APP_DIR="/opt/elektryk-sep"\n'
        'BRANCH="-malicious"\n'
        'SERVICE_NAME="elektryk-sep"\n'
        'APP_USER="elektryk"\n'
        'MAX_BACKUPS="5"\n'
        "validate_inputs() {\n" + fn_block + "\n}\nvalidate_inputs\n"
    )
    res_bad = subprocess.run(
        [bash_exe, "-c", script_bad],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert res_bad.returncode != 0, "validate_inputs must reject BRANCH starting with '-'"

    script_ok = script_bad.replace('BRANCH="-malicious"', 'BRANCH="release/2026"')
    res_ok = subprocess.run(
        [bash_exe, "-c", script_ok],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert res_ok.returncode == 0, f"validate_inputs rejected valid branch: {res_ok.stderr}"


def test_etap3_27_elektryk_sep_service_quotes_execstart_vars():
    """#27: elektryk-sep.service must cleanly quote BIND_HOST and FORWARDED_ALLOW_IPS in ExecStart."""
    svc_txt = SERVICE_FILE.read_text(encoding="utf-8")
    exec_lines = [ln for ln in svc_txt.splitlines() if ln.startswith("ExecStart=")]
    assert len(exec_lines) == 1
    exec_line = exec_lines[0]

    assert '--host "${BIND_HOST}"' in exec_line
    assert "--port 8080" in exec_line
    assert '--forwarded-allow-ips "${FORWARDED_ALLOW_IPS}"' in exec_line


def test_etap3_24_ct_elektryk_sep_no_dev_tty_existence_check_and_eof_safe_read():
    """#24: ct-elektryk-sep.sh must test opening /dev/tty instead of -e/-r and guard read against EOF."""
    txt = CT_SCRIPT.read_text(encoding="utf-8")

    assert "[ -e /dev/tty ]" not in txt
    assert "[ -r /dev/tty ]" not in txt
    assert "(: </dev/tty) 2>/dev/null" in txt

    wizard_block = txt.split("run_text_wizard() {", 1)[1].split("\n}\n", 1)[0]
    read_lines = [ln.strip() for ln in wizard_block.splitlines() if "read -r" in ln]
    assert len(read_lines) >= 10
    for line in read_lines:
        assert "||" in line, f"read call in run_text_wizard must guard against EOF under set -e: {line}"

    bash_exe = _find_working_bash()
    if bash_exe is None:
        pytest.skip("No working bash binary found on host for behavioral check")

    # Behavioral check: run_text_wizard survives EOF on empty stdin and partial stdin under set -euo pipefail
    harness = (
        "set -euo pipefail\n"
        'CTID="100"\n'
        'CT_HOSTNAME="elektryk-sep"\n'
        'CT_CORES="1"\n'
        'CT_RAM="512"\n'
        'CT_DISK="4"\n'
        'CT_STORAGE="local-lvm"\n'
        'CT_TEMPLATE_STORAGE="local"\n'
        'CT_BRIDGE="vmbr0"\n'
        'CT_IP="dhcp"\n'
        'CT_GATEWAY=""\n'
        'CT_VLAN=""\n'
        "run_text_wizard() {\n"
        + re.sub(r"\(: </dev/tty\) 2>/dev/null", "false", wizard_block)
        + "\n}\n"
        "run_text_wizard\n"
        'echo "RESULT:${CTID}:${CT_HOSTNAME}:${CT_CORES}"\n'
    )

    res_empty = subprocess.run(
        [bash_exe, "-c", harness],
        input=b"",
        capture_output=True,
        timeout=10,
    )
    assert res_empty.returncode == 0, f"run_text_wizard failed on EOF: {res_empty.stderr.decode('utf-8', 'replace')}"
    assert b"RESULT:100:elektryk-sep:1" in res_empty.stdout

    res_partial = subprocess.run(
        [bash_exe, "-c", harness],
        input=b"n\n150\nmy-sep-ct\n",
        capture_output=True,
        timeout=10,
    )
    assert res_partial.returncode == 0, f"run_text_wizard failed on partial EOF: {res_partial.stderr.decode('utf-8', 'replace')}"
    assert b"RESULT:150:my-sep-ct:1" in res_partial.stdout
