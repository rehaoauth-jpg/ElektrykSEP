"""Etap 3 Docker & Compose configuration and hardening tests (#19, #20, #23, #27)."""

import json
import re
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parent.parent


def _read_text(rel_path: str) -> str:
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


def test_docker_compose_forwards_etap3_env_vars_and_hardening():
    """#19: docker-compose.yml must forward session/rate-limit env vars and keep runtime hardening."""
    compose_data = yaml.safe_load(_read_text("docker-compose.yml"))
    app_svc = compose_data["services"]["app"]
    env_entries = app_svc.get("environment") or []

    for expected in (
        "REQUIRE_SESSION_SECRET=${REQUIRE_SESSION_SECRET:-false}",
        "SESSION_SECRET_FILE=${SESSION_SECRET_FILE:-}",
        "SESSION_TTL_SECONDS=${SESSION_TTL_SECONDS:-86400}",
        "RATE_LIMIT_ENABLED=${RATE_LIMIT_ENABLED:-true}",
        "AUTH_REQUIRED=${AUTH_REQUIRED:-true}",
        "ENABLE_DOCS=${ENABLE_DOCS:-false}",
        "PYTHONDONTWRITEBYTECODE=1",
    ):
        assert expected in env_entries, f"Missing {expected} in docker-compose.yml environment"

    assert app_svc.get("read_only") is True
    assert "ALL" in (app_svc.get("cap_drop") or [])
    assert "no-new-privileges:true" in (app_svc.get("security_opt") or [])
    assert app_svc.get("mem_limit") == "512m"
    assert app_svc.get("pids_limit") == 64
    tmpfs_entries = app_svc.get("tmpfs") or []
    assert any(
        entry.startswith("/tmp:") and "noexec" in entry and "nosuid" in entry and "nodev" in entry
        for entry in tmpfs_entries
    )
    assert "${BIND_HOST:-127.0.0.1}:8080:8080" in (app_svc.get("ports") or [])


def test_docker_compose_documents_bridge_proxy_subnet_with_safe_defaults():
    """#23: docker-compose.yml must document bridge gateway/subnet proxy setup while keeping safe defaults."""
    compose_txt = _read_text("docker-compose.yml")
    compose_data = yaml.safe_load(compose_txt)
    env_entries = compose_data["services"]["app"].get("environment") or []

    assert "TRUSTED_PROXY_IPS=${TRUSTED_PROXY_IPS:-127.0.0.1,::1}" in env_entries
    assert "FORWARDED_ALLOW_IPS=${FORWARDED_ALLOW_IPS:-127.0.0.1}" in env_entries

    comment_lines = [ln for ln in compose_txt.splitlines() if ln.lstrip().startswith("#")]
    comment_blob = "\n".join(comment_lines)
    assert "TRUSTED_PROXY_IPS" in comment_blob
    assert "FORWARDED_ALLOW_IPS" in comment_blob
    assert "bridge" in comment_blob.lower()
    assert "172." in comment_blob


def test_dockerignore_uses_recursive_patterns_for_runtime_db_cache_and_secrets():
    """#20: .dockerignore must exclude nested runtime DBs, caches, secrets, and backups recursively."""
    lines = [
        ln.strip()
        for ln in _read_text(".dockerignore").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]

    required_patterns = (
        "**/*.db",
        "**/*.db-wal",
        "**/*.db-shm",
        "**/*.sqlite*",
        "**/__pycache__/",
        "**/*.py[cod]",
        "**/.session_secret",
        "data/backups/",
    )
    for pattern in required_patterns:
        assert pattern in lines, f".dockerignore missing recursive pattern '{pattern}'"

    for bare_pattern in ("*.db", "*.db-wal", "*.db-shm", "*.sqlite*", "__pycache__/", "*.py[cod]"):
        assert bare_pattern not in lines, f"Non-recursive pattern '{bare_pattern}' should be recursive"

    # Verify nested runtime files would be matched while seed/app files are not
    nested_runtime_paths = (
        "data/progress.db",
        "data/progress.db-wal",
        "data/progress.db-shm",
        "data/archive.sqlite3",
        "data/.session_secret",
        "backend/__pycache__/main.cpython-312.pyc",
        "data/backups/progress-2026.db",
    )
    for path in nested_runtime_paths:
        assert any(
            (
                (pat == "data/backups/" and path.startswith("data/backups/"))
                or (pat == "**/__pycache__/" and "/__pycache__/" in f"/{path}")
                or (pat == "**/.session_secret" and path.endswith("/.session_secret"))
                or (pat == "**/*.db" and path.endswith(".db"))
                or (pat == "**/*.db-wal" and path.endswith(".db-wal"))
                or (pat == "**/*.db-shm" and path.endswith(".db-shm"))
                or (pat == "**/*.sqlite*" and ".sqlite" in Path(path).name)
                or (pat == "**/*.py[cod]" and re.search(r"\.py[cod]$", path) is not None)
            )
            for pat in lines
        ), f"Expected {path} to be excluded by .dockerignore"

    assert not any(
        pat in ("data/questions.json", "backend/main.py", "static/app.js", "data/")
        for pat in lines
    )


def test_dockerfile_configurable_port_and_root_owned_code_vs_appuser_data():
    """#27: Dockerfile must support ${PORT:-8080} and keep code/seed root-owned vs appuser /app/data."""
    df_txt = _read_text("Dockerfile")

    # Configurable ${PORT:-8080} across EXPOSE, HEALTHCHECK, and CMD
    assert "EXPOSE ${PORT:-8080}" in df_txt
    assert re.search(r"HEALTHCHECK\b[\s\S]*\$\{PORT:-8080\}/api/health", df_txt)

    cmd_lines = [line for line in df_txt.splitlines() if line.startswith("CMD ")]
    assert len(cmd_lines) == 1
    cmd_json = json.loads(cmd_lines[0][4:])
    assert isinstance(cmd_json, list) and cmd_json[:2] == ["sh", "-c"]
    cmd_str = cmd_json[2]
    assert "exec uvicorn backend.main:app" in cmd_str
    assert '--port "${PORT:-8080}"' in cmd_str
    assert "--proxy-headers" in cmd_str
    assert '--forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}"' in cmd_str
    assert "--forwarded-allow-ips=*" not in cmd_str

    # Code, static assets, and seed must be root-owned (0755/0644), only /app/data owned by appuser (0750)
    runner_stage = df_txt.split("AS runner", 1)[1]
    copy_lines = [
        ln.strip()
        for ln in runner_stage.splitlines()
        if ln.strip().startswith("COPY ") and "--from=" not in ln
    ]
    assert copy_lines, "Expected COPY instructions in runner stage"
    for copy_ln in copy_lines:
        assert "--chown=appuser:appuser" not in copy_ln, f"Code/assets must not be appuser-owned: {copy_ln}"
        assert "--chown=root:root" in copy_ln, f"Expected explicit --chown=root:root on {copy_ln}"

    assert "chown -R appuser:appuser /app/data" not in df_txt
    assert "chown -R root:root /app/backend /app/static /app/data /app/requirements.txt" in df_txt
    assert "0755" in df_txt and "0644" in df_txt
    assert "chown appuser:appuser /app/data" in df_txt
    assert "chmod 0750 /app/data" in df_txt
    assert "chown root:root /app/data/questions.json" in df_txt
    assert "chmod 0644 /app/data/questions.json" in df_txt

    # Ensure permission hardening happens before switching to USER appuser
    user_idx = df_txt.index("USER appuser")
    assert df_txt.index("chmod 0750 /app/data") < user_idx


def test_dockerfile_upgrades_pip_and_setuptools_before_requirements():
    """Dockerfile builder stage must upgrade pip>=26.2 and setuptools>=84.1.0 before requirements.txt."""
    df_txt = _read_text("Dockerfile")
    upgrade_cmd = 'RUN pip install --no-cache-dir --upgrade "pip>=26.2" "setuptools>=84.1.0" && \\'
    req_cmd = "pip install --no-cache-dir --require-hashes -r requirements.txt"
    assert upgrade_cmd in df_txt
    assert req_cmd in df_txt
    assert df_txt.index(upgrade_cmd) < df_txt.index(req_cmd)
