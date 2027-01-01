"""Etap 3 regression tests for run scripts, .env.example, and README documentation (#23, #25, #26, #27)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest


def _find_bash() -> str | None:
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.exists():
        return str(git_bash)
    return shutil.which("bash")


def test_run_scripts_line_endings_and_bash_syntax():
    """#27: run_app.sh must use LF and pass bash -n; run_app.bat must use CRLF."""
    sh_raw = Path("run_app.sh").read_bytes()
    assert b"\n" in sh_raw
    assert b"\r\n" not in sh_raw, "run_app.sh must use LF (\\n) line endings only"

    bat_raw = Path("run_app.bat").read_bytes()
    assert b"\r\n" in bat_raw, "run_app.bat must use CRLF (\\r\\n) line endings"
    assert b"\n" not in bat_raw.replace(b"\r\n", b""), "run_app.bat has bare LF without CR"

    bash_bin = _find_bash()
    if bash_bin is None:
        pytest.skip("bash not available for syntax check")
    proc = subprocess.run([bash_bin, "-n", "run_app.sh"], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, f"bash -n run_app.sh failed:\n{proc.stderr}"


def test_run_scripts_cd_to_repo_root_before_venv_and_uvicorn():
    """#25: Both run_app.sh and run_app.bat must cd to the script directory before creating .venv or running Uvicorn."""
    sh_txt = Path("run_app.sh").read_text(encoding="utf-8")
    cd_sh = 'cd "$(dirname -- "$0")"'
    assert cd_sh in sh_txt
    assert sh_txt.index(cd_sh) < sh_txt.index("-d \".venv\"")
    assert sh_txt.index(cd_sh) < sh_txt.index("backend.main:app")

    bat_txt = Path("run_app.bat").read_text(encoding="utf-8")
    cd_bat = 'cd /d "%~dp0"'
    assert cd_bat in bat_txt
    assert bat_txt.index(cd_bat) < bat_txt.index(".venv\\Scripts\\activate.bat")
    assert bat_txt.index(cd_bat) < bat_txt.index("backend.main:app")


def test_run_scripts_unified_bind_host_precedence():
    """#25: Both scripts must resolve host in BIND_HOST -> HOST -> 127.0.0.1 order."""
    sh_txt = Path("run_app.sh").read_text(encoding="utf-8")
    assert 'BIND_HOST="${BIND_HOST:-${HOST:-127.0.0.1}}"' in sh_txt
    assert 'BIND_HOST="${HOST:-${BIND_HOST:-127.0.0.1}}"' not in sh_txt

    bash_bin = _find_bash()
    if bash_bin is not None:
        match = re.search(r'^BIND_HOST=.*$', sh_txt, flags=re.MULTILINE)
        assert match is not None
        assign_line = match.group(0)
        probe = (
            f"BIND_HOST=10.1.1.1 HOST=10.2.2.2; {assign_line}; printf '%s\\n' \"$BIND_HOST\"; "
            f"unset BIND_HOST; HOST=10.2.2.2; {assign_line}; printf '%s\\n' \"$BIND_HOST\"; "
            f"unset BIND_HOST HOST; {assign_line}; printf '%s\\n' \"$BIND_HOST\""
        )
        proc = subprocess.run([bash_bin, "-c", probe], capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip().splitlines() == ["10.1.1.1", "10.2.2.2", "127.0.0.1"]

    bat_txt = Path("run_app.bat").read_text(encoding="utf-8")
    assert re.search(
        r'if\s+not\s+defined\s+BIND_HOST\s*\(\s*if\s+defined\s+HOST\s*\(\s*set\s+"BIND_HOST=%HOST%"\s*\)\s*else\s*\(\s*set\s+"BIND_HOST=127\.0\.0\.1"\s*\)\s*\)',
        bat_txt,
        flags=re.IGNORECASE,
    ), "run_app.bat must resolve BIND_HOST -> HOST -> 127.0.0.1"


def test_no_unconditional_docs_banner_in_scripts_or_readme():
    """#26: Remove stale /docs URL hints from run scripts and README unless explicitly noting ENABLE_DOCS=true opt-in."""
    sh_txt = Path("run_app.sh").read_text(encoding="utf-8")
    bat_txt = Path("run_app.bat").read_text(encoding="utf-8")
    assert "/docs" not in sh_txt
    assert "/docs" not in bat_txt

    readme_txt = Path("README.md").read_text(encoding="utf-8")
    assert "http://localhost:8080/docs" not in readme_txt
    assert "ENABLE_DOCS=false" in readme_txt
    assert "ENABLE_DOCS=true" in readme_txt


def test_readme_docker_run_lxc_nesting_and_proxy_bridge_docs():
    """#23: README documents safe docker run, Proxmox LXC nesting=1, and Docker bridge proxy IP configuration."""
    readme_txt = Path("README.md").read_text(encoding="utf-8")

    # Safe docker run with localhost binding and persistent volume
    assert "docker run -d --name sep_exam_app -p 127.0.0.1:8080:8080 -v ./data:/app/data sep-exam-app:latest" in readme_txt
    assert "-p 8080:8080" not in readme_txt

    # Proxmox LXC Option 5B requires nesting=1 for systemd sandboxing
    assert "--features nesting=1" in readme_txt
    assert "ProtectSystem=strict" in readme_txt
    assert "PrivateTmp=true" in readme_txt

    # Docker bridge TRUSTED_PROXY_IPS / FORWARDED_ALLOW_IPS guidance
    assert "TRUSTED_PROXY_IPS" in readme_txt
    assert "FORWARDED_ALLOW_IPS" in readme_txt
    assert "172.17.0.1" in readme_txt


def test_readme_env_table_test_count_and_auth_gated_api():
    """#23: README removes stale 89 test count, documents .env security variables, and marks /api/questions auth-gated."""
    readme_txt = Path("README.md").read_text(encoding="utf-8")

    assert "89 testów" not in readme_txt

    for env_key in (
        "REQUIRE_SESSION_SECRET",
        "SESSION_SECRET_FILE",
        "SESSION_TTL_SECONDS",
        "RATE_LIMIT_ENABLED",
        "ENABLE_DOCS",
        "ALLOW_ALL_GOOGLE_ACCOUNTS",
        "AUTH_REQUIRED",
    ):
        assert env_key in readme_txt, f"README.md missing documented .env variable {env_key}"

    # Verify /api/questions is documented as requiring session auth under AUTH_REQUIRED=true
    questions_row = next(
        (line for line in readme_txt.splitlines() if "`/api/questions`" in line and "| `GET` |" in line),
        "",
    )
    assert questions_row, "Missing /api/questions row in README REST API table"
    assert "AUTH_REQUIRED=true" in questions_row and "401" in questions_row


def test_env_example_documents_session_ttl_and_rate_limit_consistently():
    """#23: .env.example documents SESSION_TTL_SECONDS=86400 and RATE_LIMIT_ENABLED=true alongside secret options."""
    env_txt = Path(".env.example").read_text(encoding="utf-8")
    for expected in (
        "SESSION_SECRET=",
        "SESSION_SECRET_FILE=",
        "REQUIRE_SESSION_SECRET=false",
        "SESSION_TTL_SECONDS=86400",
        "RATE_LIMIT_ENABLED=true",
        "ENABLE_DOCS=false",
        "ALLOW_ALL_GOOGLE_ACCOUNTS=true",
        "TRUSTED_PROXY_IPS=127.0.0.1,::1",
        "FORWARDED_ALLOW_IPS=127.0.0.1",
    ):
        assert expected in env_txt, f".env.example missing {expected}"


def test_run_scripts_upgrade_pip_and_setuptools_before_requirements():
    """run_app.sh and run_app.bat must upgrade pip>=26.2 and setuptools>=84.1.0 before installing requirements.txt."""
    upgrade_cmd = 'python -m pip install --quiet --upgrade "pip>=26.2" "setuptools>=84.1.0"'
    req_cmd = "python -m pip install --quiet --require-hashes -r requirements.txt"

    sh_txt = Path("run_app.sh").read_text(encoding="utf-8")
    assert upgrade_cmd in sh_txt
    assert req_cmd in sh_txt
    assert sh_txt.index(upgrade_cmd) < sh_txt.index(req_cmd)

    bat_txt = Path("run_app.bat").read_text(encoding="utf-8")
    assert upgrade_cmd in bat_txt
    assert req_cmd in bat_txt
    assert bat_txt.index(upgrade_cmd) < bat_txt.index(req_cmd)
