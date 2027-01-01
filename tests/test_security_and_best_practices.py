"""
Security, CSP, anti-XSS, server-side validation, scope isolation, and
SQLite storage optimization tests.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from backend import auth, database
from backend.main import CSP_POLICY, SlidingWindowRateLimiter, app, load_questions_data, reset_rate_limiter
from tests._exam_helpers import issue_exam_record

client = TestClient(app, base_url="https://testserver")


def _with_csrf(c: TestClient) -> TestClient:
    c.get("/api/auth/me")
    csrf_tok = c.cookies.get(auth.CSRF_COOKIE_NAME)
    assert csrf_tok
    c.headers[auth.CSRF_HEADER_NAME] = csrf_tok
    return c


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point PROGRESS_DB_PATH to an isolated temporary SQLite file with explicit guest opt-in."""
    db_path = tmp_path / "sec_test_progress.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    database.init_db()
    return db_path


# ============================================================================
# 1. CORS & HTTP Security Headers
# ============================================================================

def test_cors_does_not_allow_wildcard_with_credentials():
    """CORS must not return Access-Control-Allow-Origin: * with Allow-Credentials: true."""
    evil_origin = "https://evil.example.com"

    # Preflight OPTIONS request
    preflight = client.options(
        "/api/session",
        headers={
            "Origin": evil_origin,
            "Access-Control-Request-Method": "GET",
        },
    )
    allow_origin = preflight.headers.get("access-control-allow-origin")
    allow_creds = preflight.headers.get("access-control-allow-credentials")
    assert allow_origin != "*", "CORS wildcard '*' must not be enabled"
    assert allow_origin != evil_origin, "Untrusted origin must not be reflected"
    assert allow_creds != "true", "Allow-Credentials must not be true by default"

    # Standard GET with foreign Origin
    get_resp = client.get("/api/health", headers={"Origin": evil_origin})
    assert get_resp.status_code == 200
    assert get_resp.headers.get("access-control-allow-origin") is None
    assert get_resp.headers.get("access-control-allow-credentials") is None


def test_security_headers_and_strict_csp_on_root():
    """Verify strict CSP, Permissions-Policy, and removal of deprecated X-XSS-Protection."""
    resp = client.get("/")
    assert resp.status_code == 200

    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert resp.headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
    assert "X-XSS-Protection" not in resp.headers

    csp = resp.headers.get("Content-Security-Policy", "")
    assert csp, "Missing Content-Security-Policy header on /"
    assert "default-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "'unsafe-eval'" not in csp

    # Check script-src directive is strictly 'self' (no external CDNs or 'unsafe-inline')
    script_src_match = re.search(r"script-src\s+([^;]+)", csp)
    assert script_src_match, f"Missing script-src directive in CSP: {csp}"
    script_src = script_src_match.group(1).strip()
    assert script_src == "'self'", f"script-src must be strictly 'self': {script_src}"
    assert "cdn.tailwindcss.com" not in csp

    # Check style-src directive does not permit 'unsafe-inline'
    style_src_match = re.search(r"style-src\s+([^;]+)", csp)
    assert style_src_match, f"Missing style-src directive in CSP: {csp}"
    style_src = style_src_match.group(1).strip()
    assert "'self'" in style_src
    assert "'unsafe-inline'" not in style_src, f"style-src must not allow 'unsafe-inline': {style_src}"

    # Check img-src allows Google avatars
    img_src_match = re.search(r"img-src\s+([^;]+)", csp)
    assert img_src_match, f"Missing img-src directive in CSP: {csp}"
    assert "https://lh3.googleusercontent.com" in img_src_match.group(1)

    # OpenAPI docs routes must be disabled (404) by default in production
    for docs_path in ("/docs", "/redoc", "/openapi.json"):
        docs_resp = client.get(docs_path)
        assert docs_resp.status_code == 404, f"Expected 404 for {docs_path} by default, got {docs_resp.status_code}"
        assert "Content-Security-Policy" in docs_resp.headers


# ============================================================================
# 2. Frontend Static Hardening (Zero Inline JS/Handlers & Local Vendor)
# ============================================================================

def test_no_inline_scripts_or_event_handlers_in_index_html():
    """Ensure static/index.html has zero inline/external <script> tags, zero <style>/style=, and zero on*= attributes."""
    html_path = Path("static/index.html")
    assert html_path.exists()
    html = html_path.read_text(encoding="utf-8")

    # Every <script ...> tag must have a local /static/ src attribute (zero inline or external CDN scripts)
    script_tags = re.findall(r"<script\b[^>]*>", html, flags=re.IGNORECASE)
    assert len(script_tags) >= 2
    for tag in script_tags:
        src_match = re.search(r'\bsrc\s*=\s*["\']([^"\']+)["\']', tag, flags=re.IGNORECASE)
        assert src_match, (
            f"Found inline <script> without src attribute in index.html: {tag}"
        )
        src_val = src_match.group(1)
        assert src_val.startswith("/static/"), (
            f"External or non-local script src forbidden in index.html: {src_val}"
        )

    # No inline event handlers (onclick=, oninput=, onchange=, etc.)
    inline_handlers = re.findall(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE)
    assert inline_handlers == [], f"Found inline event handlers in index.html: {inline_handlers}"

    # No inline <style> blocks or inline style="..." attributes
    assert not re.search(r"<style\b", html, flags=re.IGNORECASE), "Found inline <style> in index.html"
    inline_styles = re.findall(r"\bstyle\s*=", html, flags=re.IGNORECASE)
    assert inline_styles == [], f"Found inline style= attributes in index.html: {inline_styles}"

    # No unpinned external CDNs or removed runtime Tailwind CDN config
    assert "unpkg.com/lucide" not in html
    assert "cdn.tailwindcss.com" not in html
    assert "/static/tailwind-config.js" not in html
    assert "/static/vendor/lucide.min.js" in html
    assert "/static/css/tailwind.css" in html


def test_no_dangerous_patterns_in_static_js_modules():
    """Ensure custom JS modules avoid inline event handlers, inline style attrs, eval, and new Function."""
    js_files = [Path("static/app.js")]
    js_files.extend(sorted(Path("static/js").rglob("*.js")))
    assert len(js_files) >= 10

    forbidden_patterns = [
        (r"\bon(?:click|input|change|submit|keydown|keyup|error|load)\s*=", "inline HTML event handler"),
        (r"\bstyle\s*=\s*[\"'`]", "inline HTML style= attribute"),
        (r"setAttribute\s*\(\s*['\"]style['\"]", "setAttribute('style', ...)"),
        (r"\.cssText\b", "cssText assignment"),
        (r"<style\b", "inline <style> tag"),
        (r"\beval\s*\(", "eval() call"),
        (r"\bnew\s+Function\s*\(", "new Function() call"),
        (r"\bdocument\.write\s*\(", "document.write() call"),
    ]

    for js_file in js_files:
        content = js_file.read_text(encoding="utf-8")
        for pattern, label in forbidden_patterns:
            matches = re.findall(pattern, content, flags=re.IGNORECASE)
            assert not matches, f"Found {label} in {js_file}: {matches}"


def test_local_lucide_and_compiled_tailwind_css_served():
    """Verify local Lucide and compiled static/css/tailwind.css exist, serve 200, and contain utilities/tokens."""
    lucide_path = Path("static/vendor/lucide.min.js")
    assert lucide_path.exists(), "Missing local static/vendor/lucide.min.js"
    assert lucide_path.stat().st_size > 10_000

    resp_lucide = client.get("/static/vendor/lucide.min.js")
    assert resp_lucide.status_code == 200
    assert "createIcons" in resp_lucide.text

    tw_css_path = Path("static/css/tailwind.css")
    assert tw_css_path.exists(), "Missing compiled static/css/tailwind.css"
    assert tw_css_path.stat().st_size > 10_000
    assert not Path("static/tailwind-config.js").exists(), "Obsolete CDN runtime tailwind-config.js should be removed"

    resp_tw = client.get("/static/css/tailwind.css")
    assert resp_tw.status_code == 200
    css_text = resp_tw.text
    for expected_selector in (
        "bg-slate-50",
        "dark\\:bg-slate-950",
        "w-0",
        "backdrop-blur",
        "bg-brand-600",
        "text-brand-500",
        "bg-electric-amber",
        "text-electric-cyan",
    ):
        assert expected_selector in css_text, f"Compiled tailwind.css missing expected selector: {expected_selector}"


# ============================================================================
# 3. Server-Side Validation & Anti-Spoofing
# ============================================================================

def test_learn_answer_ignores_spoofed_is_correct_and_category(isolated_db: Path):
    """Server must compute is_correct and category from questions.json, ignoring client claims."""
    questions = load_questions_data()
    target_q = questions[0]
    qid = target_q["id"]
    real_cat = target_q["category"]
    correct_id = str(target_q["correct_option_id"])
    wrong_id = next(str(o["id"]) for o in target_q["options"] if str(o["id"]) != correct_id)

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        resp = c.post(
            "/api/session/learn-answer",
            json={
                "questionId": qid,
                "selectedOption": wrong_id,
                "isCorrect": True,  # Spoofed by malicious client
                "category": "Sfałszowana Kategoria",  # Spoofed by malicious client
            },
        )
        assert resp.status_code == 200
        state = resp.json()

        # Server must mark it WRONG and record under real category
        ans_entry = state["learn_state"]["answeredMap"][str(qid)]
        assert ans_entry["isCorrect"] is False
        assert ans_entry["selectedOption"] == wrong_id
        assert state["stats"]["totalAnswered"] == 1
        assert state["stats"]["totalCorrect"] == 0
        assert real_cat in state["stats"]["categories"]
        assert "Sfałszowana Kategoria" not in state["stats"]["categories"]
        assert str(qid) in state["mistakes"]


def test_complete_exam_ignores_spoofed_correct_option_id(isolated_db: Path):
    """Server must prioritize authoritative questions.json fields over client-supplied question dicts."""
    questions = load_questions_data()
    real_q = questions[0]
    qid = str(real_q["id"])
    real_correct = str(real_q["correct_option_id"])
    wrong_opt = next(str(o["id"]) for o in real_q["options"] if str(o["id"]) != real_correct)

    # Malicious client alters correct_option_id in payload to match their wrong answer
    spoofed_q = dict(real_q)
    spoofed_q["correct_option_id"] = wrong_opt
    spoofed_q["category"] = "Fake Category"

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        issue_exam_record(c, "spoof-exam-1", [qid])
        resp = c.post(
            "/api/session/exams/complete",
            json={
                "examId": "spoof-exam-1",
                "scope": "ALL",
                "questions": [spoofed_q],
                "userAnswers": {qid: wrong_opt},
                "durationSeconds": 1200,
                "remainingSeconds": 1100,
            },
        )
        assert resp.status_code == 200
        state = resp.json()

        entry = state["exam_history"][0]
        assert entry["score"] == 0
        assert entry["total"] == 1
        assert entry["percent"] == 0
        assert entry["passed"] is False
        assert entry["questions"][0]["correct_option_id"] == real_correct
        assert entry["questions"][0]["category"] == real_q["category"]
        assert qid in state["mistakes"]


def test_active_exam_rejects_oversized_payload_and_invalid_fields(isolated_db: Path):
    """PUT /api/session/active-exam must reject >256KB with 413 and invalid fields with 422."""
    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        # 1) > 256 KB payload -> 413
        oversized_payload = {
            "active_exam": {
                "examId": "huge-exam",
                "scope": "ALL",
                "questions": [{"id": 1, "padding": "X" * (260 * 1024)}],
                "currentIndex": 0,
                "userAnswers": {},
                "flagged": [],
                "durationSeconds": 1200,
                "remainingSeconds": 1200,
            }
        }
        r_413 = c.put("/api/session/active-exam", json=oversized_payload)
        assert r_413.status_code == 413

        # 2) Invalid scope -> 422
        r_bad_scope = c.put(
            "/api/session/active-exam",
            json={"examId": "bad-scope", "scope": "SUPER_ADMIN", "questions": [{"id": "1"}]},
        )
        assert r_bad_scope.status_code == 422

        # 3) Negative currentIndex -> 422
        r_bad_idx = c.put(
            "/api/session/active-exam",
            json={"examId": "bad-idx", "scope": "E", "questions": [{"id": "1"}], "currentIndex": -3},
        )
        assert r_bad_idx.status_code == 422

        # 4) Non-positive durationSeconds -> 422
        r_bad_dur = c.put(
            "/api/session/active-exam",
            json={"examId": "bad-dur", "scope": "E", "questions": [{"id": "1"}], "durationSeconds": 0},
        )
        assert r_bad_dur.status_code == 422


# ============================================================================
# 4. Exam Scope D Isolation
# ============================================================================

def test_exam_scope_d_never_includes_scope_e_questions(isolated_db: Path):
    """GET /api/exam?scope=D&count=50 must strictly exclude E-only questions."""
    for _ in range(3):
        resp = client.get("/api/exam?scope=D&count=50")
        assert resp.status_code == 200
        exam = resp.json()
        assert exam["scope"] == "D"
        assert exam["total"] == 50
        assert len(exam["questions"]) == 50
        for q in exam["questions"]:
            scope = (q.get("scope") or "").upper()
            assert scope in {"D", "ALL"}, f"Scope E question {q.get('id')} leaked into Scope D exam!"
            assert scope != "E"


# ============================================================================
# 5. Compact SQLite Storage & Full Hydration
# ============================================================================

def test_exam_history_stored_compactly_with_question_ids_and_hydrated_in_api(isolated_db: Path):
    """SQLite stores compact questionIds, while API responses return hydrated full questions."""
    questions = load_questions_data()[:3]
    answers = {str(q["id"]): str(q["correct_option_id"]) for q in questions}

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        issue_exam_record(c, "compact-check-1", [q["id"] for q in questions])
        comp_resp = c.post(
            "/api/session/exams/complete",
            json={
                "examId": "compact-check-1",
                "scope": "ALL",
                "questions": questions,
                "userAnswers": answers,
                "durationSeconds": 1200,
                "remainingSeconds": 900,
            },
        )
        assert comp_resp.status_code == 200
        comp_data = comp_resp.json()

        # API response must contain full hydrated questions
        assert len(comp_data["exam_history"]) == 1
        api_entry = comp_data["exam_history"][0]
        assert len(api_entry["questions"]) == 3
        assert all("question" in q and "options" in q and "correct_option_id" in q for q in api_entry["questions"])

        # Inspect raw SQLite storage directly
        conn = sqlite3.connect(str(isolated_db))
        try:
            row = conn.execute(
                "SELECT exam_history FROM session_state WHERE session_id = 'default'"
            ).fetchone()
            assert row is not None
            raw_history = json.loads(row[0])
        finally:
            conn.close()

        assert len(raw_history) == 1
        db_entry = raw_history[0]
        assert db_entry["id"] == "compact-check-1"
        assert db_entry["questionIds"] == [str(q["id"]) for q in questions]
        assert "questions" not in db_entry, "Full questions array should not be duplicated in SQLite exam_history"

        # Subsequent GET /api/session must also hydrate questions back
        get_data = c.get("/api/session").json()
        hydrated_q = get_data["exam_history"][0]["questions"]
        assert len(hydrated_q) == 3
        assert [str(q["id"]) for q in hydrated_q] == [str(q["id"]) for q in questions]
        assert all("explanation" in q for q in hydrated_q)


# ============================================================================
# 6. Live Server Security & Static Assets Check (http://localhost:8080)
# ============================================================================

def test_live_server_security_headers_and_vendor():
    """Verify updated security headers and local vendor assets on live server if running."""
    try:
        with httpx.Client(base_url="http://localhost:8080", timeout=3.0) as live:
            r_root = live.get("/")
            assert r_root.status_code == 200
            assert "Content-Security-Policy" in r_root.headers
            assert "Permissions-Policy" in r_root.headers
            assert "X-XSS-Protection" not in r_root.headers

            r_lucide = live.get("/static/vendor/lucide.min.js")
            assert r_lucide.status_code == 200
            assert "createIcons" in r_lucide.text
    except httpx.ConnectError:
        pytest.skip("Live server at http://localhost:8080 is not reachable")


# ============================================================================
# 7. Proxmox LXC Privilege-Boundary & Auto-Update Hardening
# ============================================================================

def _non_comment_lines(text: str) -> List[str]:
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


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


def test_lxc_scripts_never_chown_app_dir_to_app_user():
    """Ensure LXC install/update scripts keep code root-owned and grant APP_USER write access only to data/."""
    lxc_dir = Path("deploy/proxmox-lxc")
    for script_name in ("install.sh", "update.sh", "ct-elektryk-sep.sh"):
        script_txt = (lxc_dir / script_name).read_text(encoding="utf-8")
        for line in _non_comment_lines(script_txt):
            if "chown" not in line:
                continue
            if "APP_USER" in line or "elektryk" in line:
                assert "/data" in line, (
                    f"{script_name} must never chown non-data paths to APP_USER: {line}"
                )
                assert not re.search(r'["\']?\$\{?APP_DIR\}?["\']?(?:\s|$)', line), (
                    f"{script_name} must never chown entire APP_DIR to APP_USER: {line}"
                )
                for protected in (".git", ".venv", "deploy", "backups"):
                    assert protected not in line, (
                        f"{script_name} must not grant APP_USER ownership on {protected}: {line}"
                    )
                if "questions.json" in line:
                    assert '! -name "questions.json"' in line, (
                        f"{script_name} must exclude questions.json from APP_USER chown: {line}"
                    )

    for script_name in ("install.sh", "update.sh"):
        txt = (lxc_dir / script_name).read_text(encoding="utf-8")
        assert '-path "${APP_DIR}/data" -prune -o -exec chown -h root:root' in txt
        assert 'chown -R root:root "${APP_DIR}/data/backups"' in txt
        assert 'chmod 0700 "${APP_DIR}/data/backups"' in txt
        assert 'chown root:root "${APP_DIR}/data/questions.json"' in txt
        assert 'chmod 0644 "${APP_DIR}/data/questions.json"' in txt
        assert 'chmod 0600 "${APP_DIR}/.env"' in txt


def test_lxc_update_script_verifies_root_ownership_and_parent_permissions():
    """Ensure update.sh aborts if APP_DIR, .git, update.sh, or parent dirs are non-root or writable."""
    update_txt = Path("deploy/proxmox-lxc/update.sh").read_text(encoding="utf-8")

    assert "set -euo pipefail" in update_txt
    assert "umask 022" in update_txt
    assert '[ "$(id -u)" -ne 0 ]' in update_txt
    assert "verify_parent_dirs" in update_txt
    assert "verify_root_owned_path" in update_txt
    assert "verify_subtree_root_owned" in update_txt
    assert "verify_app_tree_integrity" in update_txt

    for required_target in (
        'verify_parent_dirs "$APP_DIR"',
        'verify_root_owned_path "$APP_DIR" "APP_DIR"',
        'verify_root_owned_path "${APP_DIR}/.git" "APP_DIR/.git"',
        'verify_root_owned_path "${APP_DIR}/deploy" "APP_DIR/deploy"',
        'verify_root_owned_path "${APP_DIR}/deploy/proxmox-lxc/update.sh" "update.sh"',
        'verify_subtree_root_owned "${APP_DIR}/.git"',
        'verify_subtree_root_owned "${APP_DIR}/deploy"',
    ):
        assert required_target in update_txt, f"update.sh missing integrity check: {required_target}"

    # Root UID and group/world write bitmask checks + symlink rejection
    assert "stat -c '%u'" in update_txt
    assert "stat -c '%a'" in update_txt
    assert "8#$mode & 8#022" in update_txt
    assert '[ -L "$target" ]' in update_txt
    assert "-perm /022" in update_txt

    # Integrity verification must occur strictly before any git fetch/pull or pip execution
    integrity_pos = update_txt.index("verify_app_tree_integrity\n")
    fetch_pos = update_txt.index("git_cmd fetch")
    pull_pos = update_txt.index("git_cmd pull --ff-only")
    assert integrity_pos < fetch_pos < pull_pos

    # Git safe.directory must never use wildcard '*' and hooks must be disabled
    assert "safe.directory='*'" not in update_txt
    assert 'safe.directory="*"' not in update_txt
    assert "core.hooksPath=/dev/null" in update_txt
    assert "pip check" in update_txt


def test_lxc_installer_does_not_auto_enable_update_timer():
    """Ensure LXC installers do not automatically install, enable, or start the 15-min root timer."""
    lxc_dir = Path("deploy/proxmox-lxc")
    install_txt = (lxc_dir / "install.sh").read_text(encoding="utf-8")
    ct_txt = (lxc_dir / "ct-elektryk-sep.sh").read_text(encoding="utf-8")
    timer_txt = (lxc_dir / "elektryk-sep-update.timer").read_text(encoding="utf-8")
    upd_svc_txt = (lxc_dir / "elektryk-sep-update.service").read_text(encoding="utf-8")
    readme_txt = Path("README.md").read_text(encoding="utf-8")

    # Never enable/start timer or update service in install.sh
    for line in _non_comment_lines(install_txt):
        if re.search(r"\bsystemctl\s+(?:enable|start|restart)\b", line):
            assert "update.timer" not in line and "update.service" not in line, (
                f"install.sh must not enable or start update timer/service: {line}"
            )
        if re.search(r"/etc/systemd/system/.*-update\.(?:timer|service)", line):
            assert line.startswith("rm -f "), (
                f"install.sh must not install auto-update unit files: {line}"
            )

    assert 'systemctl disable --now "${SERVICE_NAME}-update.timer"' in install_txt
    assert "--auto-update)" in install_txt
    assert "exit 1" in install_txt.split("--auto-update)")[1].split(";;")[0]

    # ct-elektryk-sep.sh must not default ENABLE_AUTO_UPDATE=true or pass --auto-update
    assert 'ENABLE_AUTO_UPDATE="${ENABLE_AUTO_UPDATE:-true}"' not in ct_txt
    assert 'ENABLE_AUTO_UPDATE="true"' not in ct_txt
    assert "--auto-update" not in ct_txt

    # Optional units and README must clearly document disabled-by-default manual opt-in posture
    assert "DOMYŚLNIE WYŁĄCZONY" in timer_txt
    assert "DOMYŚLNIE WYŁĄCZONA" in upd_svc_txt
    assert "nie jest instalowany ani włączany domyślnie" in readme_txt


def test_lxc_shell_scripts_valid_syntax_and_lf():
    """Verify LF line endings across deploy/proxmox-lxc/* and bash -n syntax if bash is available."""
    lxc_dir = Path("deploy/proxmox-lxc")
    for fpath in sorted(lxc_dir.iterdir()):
        assert b"\r\n" not in fpath.read_bytes(), f"{fpath} must use LF line endings"

    bash_exe = _find_working_bash()
    if bash_exe is None:
        pytest.skip("No working bash binary found on host for syntax validation")

    for script_name in ("ct-elektryk-sep.sh", "install.sh", "update.sh"):
        res = subprocess.run(
            [bash_exe, "-n", str(lxc_dir / script_name)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        assert res.returncode == 0, f"bash -n failed for {script_name}: {res.stderr}"

    help_res = subprocess.run(
        [bash_exe, str(lxc_dir / "install.sh"), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert help_res.returncode == 0
    assert "WYŁĄCZONY" in help_res.stdout

    auto_res = subprocess.run(
        [bash_exe, str(lxc_dir / "install.sh"), "--auto-update"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert auto_res.returncode != 0, "install.sh --auto-update must refuse unsafe auto-updates"

    ct_help = subprocess.run(
        [bash_exe, str(lxc_dir / "ct-elektryk-sep.sh"), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert ct_help.returncode == 0
    assert "ENABLE_AUTO_UPDATE" not in ct_help.stdout


# ============================================================================
# 8. Proxy Header Spoofing Protection & Exposed Origin Port Hardening
# ============================================================================

@pytest.fixture
def oauth_proxy_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolated DB and clean OAuth/proxy env vars for header-spoofing regression tests."""
    db_path = tmp_path / "proxy_sec.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret-xyz")
    monkeypatch.setenv("SESSION_SECRET", "unit-test-super-secret-key-at-least-32-bytes")
    for var in (
        "GOOGLE_REDIRECT_URI",
        "APP_BASE_URL",
        "TRUST_PROXY_HEADERS",
        "TRUSTED_PROXY_IPS",
        "TRUSTED_HOSTS",
        "FORCE_HTTPS_COOKIES",
    ):
        monkeypatch.delenv(var, raising=False)
    database.init_db()
    return db_path


def _make_request(
    *,
    scheme: str = "http",
    host: str = "127.0.0.1:8080",
    client_ip: str = "198.51.100.10",
    extra_headers: Optional[Dict[str, str]] = None,
) -> Request:
    headers: List[Tuple[bytes, bytes]] = [(b"host", host.encode("latin-1"))]
    for k, v in (extra_headers or {}).items():
        headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": scheme,
        "path": "/api/auth/google/login",
        "raw_path": b"/api/auth/google/login",
        "query_string": b"",
        "headers": headers,
        "client": (client_ip, 51234),
        "server": ("127.0.0.1", 8080),
    }
    return Request(scope)


def test_spoofed_forwarded_headers_ignored_by_default(oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch):
    """X-Forwarded-Host and X-Forwarded-Proto must be ignored when TRUST_PROXY_HEADERS is unset or false."""
    for setting in (None, "false"):
        if setting is None:
            monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
        else:
            monkeypatch.setenv("TRUST_PROXY_HEADERS", setting)

        with TestClient(app) as c:
            resp = c.get(
                "/api/auth/google/login",
                headers={
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-Host": "evil.attacker.com",
                },
                follow_redirects=False,
            )
            assert resp.status_code == 302
            qs = parse_qs(urlparse(resp.headers["location"]).query)
            assert qs["redirect_uri"] == ["http://testserver/api/auth/google/callback"]
            # Spoofed proto is ignored, so the request is plain http on a non-local host: cookie stays Secure by default.
            assert "Secure" in resp.headers.get("set-cookie", "")

        req = _make_request(
            client_ip="127.0.0.1",
            extra_headers={
                "x-forwarded-proto": "https",
                "x-forwarded-host": "evil.attacker.com",
            },
        )
        assert auth.is_https_request(req) is False
        assert auth.get_redirect_uri(req) == "http://127.0.0.1:8080/api/auth/google/callback"


def test_app_base_url_and_google_redirect_uri_force_https_and_override_spoofed_headers(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """APP_BASE_URL and GOOGLE_REDIRECT_URI must force Secure cookies and override spoofed headers."""
    monkeypatch.setenv("APP_BASE_URL", "https://sep.example.pl/")
    with TestClient(app, base_url="https://testserver") as c:
        resp = c.get(
            "/api/auth/google/login",
            headers={
                "Host": "evil.host.local",
                "X-Forwarded-Proto": "http",
                "X-Forwarded-Host": "evil.attacker.com",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 302
        qs = parse_qs(urlparse(resp.headers["location"]).query)
        assert qs["redirect_uri"] == ["https://sep.example.pl/api/auth/google/callback"]
        assert "Secure" in resp.headers.get("set-cookie", "")

    # GOOGLE_REDIRECT_URI takes highest precedence
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://auth.example.pl/api/auth/google/callback")
    with TestClient(app, base_url="https://testserver") as c:
        resp2 = c.get(
            "/api/auth/google/login",
            headers={"X-Forwarded-Proto": "http", "X-Forwarded-Host": "evil.attacker.com"},
            follow_redirects=False,
        )
        assert resp2.status_code == 302
        qs2 = parse_qs(urlparse(resp2.headers["location"]).query)
        assert qs2["redirect_uri"] == ["https://auth.example.pl/api/auth/google/callback"]
        assert "Secure" in resp2.headers.get("set-cookie", "")

    # FORCE_HTTPS_COOKIES forces Secure=True even over plain http without https APP_BASE_URL
    monkeypatch.delenv("GOOGLE_REDIRECT_URI", raising=False)
    monkeypatch.delenv("APP_BASE_URL", raising=False)
    monkeypatch.setenv("FORCE_HTTPS_COOKIES", "true")
    req_http = _make_request(extra_headers={"x-forwarded-proto": "http"})
    assert auth.is_https_request(req_http) is True

    # Invalid APP_BASE_URL fails safely with 400 (not 500)
    monkeypatch.setenv("APP_BASE_URL", "javascript:alert(1)")
    with TestClient(app, base_url="https://testserver") as c:
        bad_resp = c.get("/api/auth/google/login", follow_redirects=False)
        assert bad_resp.status_code == 400


def test_trusted_proxy_headers_enforce_proxy_ip_and_trusted_hosts(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """TRUST_PROXY_HEADERS=true must enforce both TRUSTED_PROXY_IPS and explicit TRUSTED_HOSTS."""
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("TRUSTED_HOSTS", "sep.example.pl")

    # 1) Untrusted client IP spoofing forwarded headers must have X-Forwarded-* ignored
    untrusted_req = _make_request(
        host="sep.example.pl",
        client_ip="203.0.113.99",
        extra_headers={
            "x-forwarded-proto": "https",
            "x-forwarded-host": "sep.example.pl",
        },
    )
    assert auth.is_https_request(untrusted_req) is False
    assert auth.get_redirect_uri(untrusted_req) == "http://sep.example.pl/api/auth/google/callback"

    # 2) Trusted proxy IP (default 127.0.0.1 / ::1 / IPv4-mapped) + TRUSTED_HOSTS match succeeds
    for proxy_ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        trusted_req = _make_request(
            host="127.0.0.1:8080",
            client_ip=proxy_ip,
            extra_headers={
                "x-forwarded-proto": "https",
                "x-forwarded-host": "sep.example.pl",
            },
        )
        assert auth.is_https_request(trusted_req) is True
        assert auth.get_redirect_uri(trusted_req) == "https://sep.example.pl/api/auth/google/callback"

    # 3) Untrusted / malformed X-Forwarded-Host or Host fails cleanly with 400
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "testclient")
    with TestClient(app, base_url="https://testserver") as c:
        for bad_fwd_host in (
            "evil.com",
            "sep.example.pl, evil.com",
            "sep.example.pl/path",
            "sep.example.pl@evil.com",
            "https://sep.example.pl",
            "sep.example.pl:99999",
        ):
            r = c.get(
                "/api/auth/google/login",
                headers={"X-Forwarded-Host": bad_fwd_host, "X-Forwarded-Proto": "https"},
                follow_redirects=False,
            )
            assert r.status_code == 400, f"Expected 400 for X-Forwarded-Host={bad_fwd_host!r}, got {r.status_code}"

        # Invalid X-Forwarded-Proto scheme -> 400
        r_bad_proto = c.get(
            "/api/auth/google/login",
            headers={"X-Forwarded-Host": "sep.example.pl", "X-Forwarded-Proto": "javascript"},
            follow_redirects=False,
        )
        assert r_bad_proto.status_code == 400

        # Untrusted Host without X-Forwarded-Host -> 400
        r_bad_host = c.get(
            "/api/auth/google/login",
            headers={"Host": "evil.example.com"},
            follow_redirects=False,
        )
        assert r_bad_host.status_code == 400

    # 4) Empty TRUSTED_HOSTS must NOT trust arbitrary X-Forwarded-Host even from a trusted proxy
    monkeypatch.delenv("TRUSTED_HOSTS", raising=False)
    with TestClient(app, base_url="https://testserver") as c:
        r_no_allowlist = c.get(
            "/api/auth/google/login",
            headers={"X-Forwarded-Host": "evil.example.com", "X-Forwarded-Proto": "https"},
            follow_redirects=False,
        )
        assert r_no_allowlist.status_code == 302
        qs_fallback = parse_qs(urlparse(r_no_allowlist.headers["location"]).query)
        assert qs_fallback["redirect_uri"] == ["https://testserver/api/auth/google/callback"]


def test_docker_and_compose_proxy_and_bind_hardening():
    """Verify Dockerfile removes --forwarded-allow-ips=* and docker-compose.yml binds 127.0.0.1 by default."""
    df_content = Path("Dockerfile").read_text(encoding="utf-8")
    assert "--forwarded-allow-ips=*" not in df_content
    assert '"--forwarded-allow-ips", "*"' not in df_content
    assert "127.0.0.1" in df_content
    cmd_lines = [line for line in df_content.splitlines() if line.startswith("CMD ")]
    assert len(cmd_lines) == 1
    cmd_json = json.loads(cmd_lines[0][4:])
    assert isinstance(cmd_json, list) and "--forwarded-allow-ips" in " ".join(cmd_json)

    compose_content = Path("docker-compose.yml").read_text(encoding="utf-8")
    assert "${BIND_HOST:-127.0.0.1}:8080:8080" in compose_content
    assert not re.search(r'^\s*-\s*["\']?8080:8080["\']?\s*$', compose_content, flags=re.MULTILINE)
    for required_env in (
        "APP_BASE_URL=${APP_BASE_URL:-}",
        "TRUST_PROXY_HEADERS=${TRUST_PROXY_HEADERS:-false}",
        "TRUSTED_PROXY_IPS=${TRUSTED_PROXY_IPS:-127.0.0.1,::1}",
        "TRUSTED_HOSTS=${TRUSTED_HOSTS:-}",
        "FORCE_HTTPS_COOKIES=${FORCE_HTTPS_COOKIES:-false}",
        "FORWARDED_ALLOW_IPS=${FORWARDED_ALLOW_IPS:-127.0.0.1}",
    ):
        assert required_env in compose_content

    env_example = Path(".env.example").read_text(encoding="utf-8")
    for key in (
        "APP_BASE_URL",
        "TRUST_PROXY_HEADERS=false",
        "TRUSTED_PROXY_IPS=127.0.0.1,::1",
        "TRUSTED_HOSTS",
        "FORCE_HTTPS_COOKIES=false",
        "FORWARDED_ALLOW_IPS=127.0.0.1",
        "BIND_HOST=127.0.0.1",
    ):
        assert key in env_example


# ============================================================================
# 9. Fail-Closed Auth & Google Allowlist Defaults
# ============================================================================


def test_auth_required_fails_closed_when_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """When AUTH_REQUIRED is unset/empty/invalid, /api/session* must fail closed (401) even without Google OAuth."""
    db_path = tmp_path / "fail_closed_auth.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    for var in ("AUTH_REQUIRED", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        monkeypatch.delenv(var, raising=False)
    database.init_db()

    for auth_val in (None, "", "invalid-value"):
        if auth_val is None:
            monkeypatch.delenv("AUTH_REQUIRED", raising=False)
        else:
            monkeypatch.setenv("AUTH_REQUIRED", auth_val)
        assert auth.is_auth_required() is True

        with TestClient(app, base_url="https://testserver") as c:
            me = c.get("/api/auth/me")
            assert me.status_code == 200
            assert me.json()["auth_required"] is True
            assert me.json()["authenticated"] is False

            assert c.get("/api/session").status_code == 401
            assert c.put("/api/session/theme", json={"theme": "dark"}).status_code == 401
            assert c.post("/api/session/import", json={}).status_code == 401
            assert c.post("/api/session/learn-answer", json={"questionId": 1, "selectedOption": "A"}).status_code == 401

    # Explicit opt-in AUTH_REQUIRED=false restores local single-user session
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    assert auth.is_auth_required() is False
    with TestClient(app, base_url="https://testserver") as c:
        assert c.get("/api/session").status_code == 200


def test_google_login_allow_all_default_and_allowlist_precedence(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Default ALLOW_ALL_GOOGLE_ACCOUNTS=true permits empty ALLOWED_EMAILS, while non-empty ALLOWED_EMAILS strictly restricts access and ALLOW_ALL_GOOGLE_ACCOUNTS=false locks down empty allowlists."""
    for var in ("ALLOWED_EMAILS", "ADMIN_EMAILS", "ALLOW_ALL_GOOGLE_ACCOUNTS"):
        monkeypatch.delenv(var, raising=False)

    assert auth.is_allow_all_google_accounts() is True
    assert auth.is_email_allowed("random@gmail.com") is True
    assert auth.is_email_allowed("") is False
    assert auth.is_email_allowed(None) is False

    class _MockResp:
        def __init__(self, payload: Dict[str, Any]):
            self.status_code = 200
            self._payload = payload

        def json(self) -> Dict[str, Any]:
            return self._payload

    class _MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, data: Dict[str, Any] = None, **kwargs):
            return _MockResp({"access_token": "tok"})

        async def get(self, url: str, headers: Dict[str, str] = None, **kwargs):
            return _MockResp({
                "sub": "sub-123",
                "email": "random@gmail.com",
                "email_verified": True,
                "name": "Random User",
            })

    monkeypatch.setattr(auth.httpx, "AsyncClient", _MockClient)

    def _run_callback() -> Any:
        with TestClient(app, base_url="https://testserver") as c:
            login_resp = c.get("/api/auth/google/login", follow_redirects=False)
            assert login_resp.status_code == 302
            state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
            cb = c.get(f"/api/auth/google/callback?code=c1&state={state}", follow_redirects=False)
            return cb, c

    # 1) Default (ALLOW_ALL_GOOGLE_ACCOUNTS unset -> True, ALLOWED_EMAILS empty) -> verified Google account allowed
    cb_open, c_open = _run_callback()
    assert cb_open.status_code == 302
    assert cb_open.headers["location"] == "/"
    assert auth.SESSION_COOKIE_NAME in c_open.cookies

    # 2) CRITICAL: Non-empty ALLOWED_EMAILS restricts access even when ALLOW_ALL_GOOGLE_ACCOUNTS is unset (True) or "true"
    for allow_all_val in (None, "true"):
        if allow_all_val is None:
            monkeypatch.delenv("ALLOW_ALL_GOOGLE_ACCOUNTS", raising=False)
        else:
            monkeypatch.setenv("ALLOW_ALL_GOOGLE_ACCOUNTS", allow_all_val)
        monkeypatch.setenv("ALLOWED_EMAILS", "allowed@example.com")
        monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")

        assert auth.is_email_allowed("Allowed@Example.com") is True
        assert auth.is_email_allowed("ADMIN@Example.com") is True
        assert auth.is_email_allowed("random@gmail.com") is False

        cb_restricted, c_restricted = _run_callback()
        assert cb_restricted.status_code == 302
        assert cb_restricted.headers["location"] == "/?auth_error=email_not_allowed"
        assert auth.SESSION_COOKIE_NAME not in c_restricted.cookies

    # 3) Explicit ALLOW_ALL_GOOGLE_ACCOUNTS=false with empty allowlists fails closed (only ADMIN_EMAILS or nobody)
    monkeypatch.delenv("ALLOWED_EMAILS", raising=False)
    monkeypatch.setenv("ALLOW_ALL_GOOGLE_ACCOUNTS", "false")
    assert auth.is_email_allowed("admin@example.com") is True
    assert auth.is_email_allowed("random@gmail.com") is False

    monkeypatch.delenv("ADMIN_EMAILS", raising=False)
    assert auth.is_email_allowed("random@gmail.com") is False
    cb_closed, c_closed = _run_callback()
    assert cb_closed.status_code == 302
    assert cb_closed.headers["location"] == "/?auth_error=email_not_allowed"
    assert auth.SESSION_COOKIE_NAME not in c_closed.cookies


def test_lxc_service_loads_env_file_and_compose_defaults_fail_closed():
    """Verify LXC systemd unit loads .env and Compose/.env.example enforce AUTH_REQUIRED=true with ALLOW_ALL_GOOGLE_ACCOUNTS=true default."""
    svc_path = Path("deploy/proxmox-lxc/elektryk-sep.service")
    raw_bytes = svc_path.read_bytes()
    assert b"\r\n" not in raw_bytes, "elektryk-sep.service must keep LF line endings"
    svc_txt = raw_bytes.decode("utf-8")
    assert "EnvironmentFile=-/opt/elektryk-sep/.env" in svc_txt

    compose_txt = Path("docker-compose.yml").read_text(encoding="utf-8")
    assert "AUTH_REQUIRED=${AUTH_REQUIRED:-true}" in compose_txt
    assert "ALLOW_ALL_GOOGLE_ACCOUNTS=${ALLOW_ALL_GOOGLE_ACCOUNTS:-true}" in compose_txt

    env_txt = Path(".env.example").read_text(encoding="utf-8")
    assert "AUTH_REQUIRED=true" in env_txt
    assert "ALLOW_ALL_GOOGLE_ACCOUNTS=true" in env_txt


# ============================================================================
# 10. Strict Session Payload Validation, Unknown-ID Rejection & 500 Prevention
# ============================================================================


def test_session_input_models_forbid_extra_fields(isolated_db: Path):
    """Input Pydantic models must reject unknown extra keys rather than persisting them."""
    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        assert c.put("/api/session/learn-position", json={"scope": "ALL", "evilExtra": 1}).status_code == 422
        assert c.post(
            "/api/session/learn-answer",
            json={"questionId": "1", "selectedOption": "A", "evilExtra": 1},
        ).status_code == 422
        assert c.post(
            "/api/session/mistakes/batch",
            json={"question_ids": ["1"], "evilExtra": 1},
        ).status_code == 422
        assert c.put(
            "/api/session/active-exam",
            json={"active_exam": {"scope": "ALL", "questions": [{"id": "1"}], "evilExtra": 1}},
        ).status_code == 422
        assert c.post(
            "/api/session/exams/complete",
            json={"scope": "ALL", "questions": [], "userAnswers": {}, "evilExtra": 1},
        ).status_code == 422
        assert c.put("/api/session/theme", json={"theme": "dark", "evilExtra": 1}).status_code == 422
        assert c.post("/api/session/import", json={"theme": "dark", "evilExtra": 1}).status_code == 422
        assert c.post(
            "/api/session/import",
            json={"stats": {"totalAnswered": 1, "evilExtra": 1}},
        ).status_code == 422
        assert c.post(
            "/api/session/import",
            json={"mistakes": {"1": {"count": 1, "evilExtra": 1}}},
        ).status_code == 422
        assert c.post(
            "/api/session/import",
            json={"active_exam": {"scope": "ALL", "evilExtra": 1}},
        ).status_code == 422


def test_unknown_question_ids_and_custom_questions_rejected(isolated_db: Path):
    """Unknown question IDs and customQuestions spoofing must fail with 400 and never mutate DB."""
    real_q = load_questions_data()[0]
    real_qid = str(real_q["id"])
    real_correct = str(real_q["correct_option_id"])

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        r_learn = c.post(
            "/api/session/learn-answer",
            json={
                "questionId": "nonexistent-999",
                "selectedOption": "A",
                "isCorrect": True,
                "category": "Spoofed",
            },
        )
        assert r_learn.status_code == 400

        spoofed_custom_q = {
            "id": "custom-spoof-999",
            "category": "Fake",
            "scope": "ALL",
            "question": "Spoofed?",
            "options": [{"id": "A", "text": "Yes"}],
            "correct_option_id": "A",
        }
        r_comp_custom = c.post(
            "/api/session/exams/complete",
            json={
                "examId": "custom-spoof",
                "scope": "ALL",
                "questions": [spoofed_custom_q],
                "userAnswers": {"custom-spoof-999": "A"},
            },
        )
        assert r_comp_custom.status_code == 400

        r_comp_bad_ans = c.post(
            "/api/session/exams/complete",
            json={
                "examId": "bad-ans-key",
                "scope": "ALL",
                "questions": [real_q],
                "userAnswers": {"nonexistent-999": "A"},
            },
        )
        assert r_comp_bad_ans.status_code == 400

        assert c.post("/api/session/mistakes/batch", json={"question_ids": [real_qid, "nonexistent-999"]}).status_code == 400
        assert c.post("/api/session/mistakes/nonexistent-999").status_code == 400
        assert c.delete("/api/session/mistakes/nonexistent-999").status_code == 400
        assert c.post("/api/session/bookmarks/nonexistent-999/toggle").status_code == 400
        assert c.put(
            "/api/session/active-exam",
            json={"active_exam": {"scope": "ALL", "questions": [{"id": "nonexistent-999"}]}},
        ).status_code == 400

        # Active exam with real question ID projects authoritative server question data
        tampered_q = dict(real_q)
        tampered_q["correct_option_id"] = "TAMPERED"
        tampered_q["extraInjectedField"] = "evil"
        issue_exam_record(c, "active-tamper-1", [real_q["id"]])
        r_active_ok = c.put(
            "/api/session/active-exam",
            json={"active_exam": {"examId": "active-tamper-1", "scope": "ALL", "questions": [tampered_q]}},
        )
        assert r_active_ok.status_code == 200
        stored_q = r_active_ok.json()["active_exam"]["questions"][0]
        # Active exam is stored and returned without the answer key or explanation.
        assert "correct_option_id" not in stored_q
        assert "explanation" not in stored_q
        assert str(stored_q["id"]) == str(real_q["id"])
        assert "extraInjectedField" not in stored_q

        # Session must still have 0 answered/history/mistakes/bookmarks from rejected calls
        sess = c.get("/api/session").json()
        assert sess["stats"]["totalAnswered"] == 0
        assert sess["exam_history"] == []
        assert sess["mistakes"] == {}
        assert sess["bookmarks"] == []

        # Import must also reject unknown question IDs inside active_exam
        assert c.post(
            "/api/session/import",
            json={"active_exam": {"scope": "ALL", "questions": [{"id": "nonexistent-999"}]}},
        ).status_code == 400


def test_oversized_and_overlength_payloads_rejected(isolated_db: Path):
    """Enforce body-size limits (413) and collection max_length bounds (422) across session endpoints."""
    real_q = load_questions_data()[0]

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        # > 256 KB on /exams/complete -> 413
        assert c.post(
            "/api/session/exams/complete",
            json={"scope": "ALL", "questions": [{"id": real_q["id"], "pad": "X" * (260 * 1024)}]},
        ).status_code == 413

        # > 256 KB on /import (e.g. oversized active_exam) -> 413
        assert c.post(
            "/api/session/import",
            json={"active_exam": {"scope": "ALL", "questions": [{"id": real_q["id"], "pad": "X" * (260 * 1024)}]}},
        ).status_code == 413

        # > 64 KB on /mistakes/batch -> 413
        assert c.post(
            "/api/session/mistakes/batch",
            json={"question_ids": ["1" * 1024] * 70},
        ).status_code == 413

        # > 100 questions in /exams/complete -> 422
        assert c.post(
            "/api/session/exams/complete",
            json={"scope": "ALL", "questions": [{"id": real_q["id"]}] * 101},
        ).status_code == 422

        # > 200 question_ids in /mistakes/batch -> 422
        assert c.post(
            "/api/session/mistakes/batch",
            json={"question_ids": [str(real_q["id"])] * 201},
        ).status_code == 422


def test_malformed_types_in_import_return_422_not_500(isolated_db: Path):
    """Non-numeric or malformed stats/mistakes/exam_history/active_exam must fail with 422, never HTTP 500."""
    malformed_payloads = [
        {"stats": {"totalAnswered": "not-an-int"}},
        {"stats": {"totalCorrect": True}},
        {"stats": {"totalAnswered": -1}},
        {"stats": {"categories": {"RCD": {"answered": "bad", "correct": 0}}}},
        {"mistakes": {"1": {"count": "bad"}}},
        {"mistakes": {"1": {"count": 0}}},
        {"mistakes": {"1": "not-a-dict"}},
        {"exam_history": [{"score": "abc"}]},
        {"active_exam": {"scope": "INVALID"}},
        {"active_exam": {"currentIndex": -1}},
        {"active_exam": {"durationSeconds": 0}},
    ]
    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        for payload in malformed_payloads:
            resp = c.post("/api/session/import", json=payload)
            assert resp.status_code == 422, f"Expected 422 for {payload!r}, got {resp.status_code}"


# ============================================================================
# 11. Server-Side Session Revocation (jti) & Live ALLOWED_EMAILS Re-Check
# ============================================================================


def _oauth_login_in_sec_test(
    client_inst: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    *,
    sub: str,
    email: str,
    name: str,
) -> str:
    """Completes mocked Google OAuth login and returns the captured elektryk_session cookie value."""
    class _MockResp:
        def __init__(self, status_code: int, payload: Dict[str, Any]):
            self.status_code = status_code
            self._payload = payload

        def json(self) -> Dict[str, Any]:
            return self._payload

    class _MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, data: Dict[str, Any] = None, **kwargs):
            return _MockResp(200, {"access_token": f"tok-{sub}"})

        async def get(self, url: str, headers: Dict[str, str] = None, **kwargs):
            return _MockResp(
                200,
                {
                    "sub": sub,
                    "email": email,
                    "email_verified": True,
                    "name": name,
                },
            )

    monkeypatch.setattr(auth.httpx, "AsyncClient", _MockClient)
    login_resp = client_inst.get("/api/auth/google/login", follow_redirects=False)
    assert login_resp.status_code == 302
    state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
    cb_resp = client_inst.get(
        f"/api/auth/google/callback?code=code-{sub}&state={state}",
        follow_redirects=False,
    )
    assert cb_resp.status_code == 302
    assert cb_resp.headers["location"] == "/"
    cookie_val = client_inst.cookies.get(auth.SESSION_COOKIE_NAME)
    assert cookie_val
    csrf_tok = client_inst.cookies.get(auth.CSRF_COOKIE_NAME)
    assert csrf_tok
    client_inst.headers[auth.CSRF_HEADER_NAME] = csrf_tok
    return cookie_val


def test_session_cookie_jti_logout_revocation_and_replay_rejected(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Logout must revoke the server-side jti so replaying a captured cookie fails with 401."""
    for var in ("ALLOWED_EMAILS", "ADMIN_EMAILS", "ALLOW_ALL_GOOGLE_ACCOUNTS", "AUTH_REQUIRED", "SESSION_TTL_SECONDS"):
        monkeypatch.delenv(var, raising=False)

    assert auth.DEFAULT_SESSION_TTL_SECONDS == 24 * 3600
    assert auth.get_session_ttl_seconds() == 24 * 3600
    monkeypatch.setenv("SESSION_TTL_SECONDS", "3600")
    assert auth.get_session_ttl_seconds() == 3600

    with TestClient(app, base_url="https://testserver") as c:
        captured_cookie = _oauth_login_in_sec_test(
            c,
            monkeypatch,
            sub="replay-user-1",
            email="replay1@example.com",
            name="Replay User",
        )
        payload = auth.verify_cookie_payload(captured_cookie)
        assert payload is not None
        assert payload["uid"] == "google:replay-user-1"
        jti = payload["jti"]
        assert isinstance(jti, str) and len(jti) >= 20
        jti_hash = auth.hash_session_jti(jti)

        # DB stores only jti_hash (never plaintext jti), unrevoked
        with sqlite3.connect(str(oauth_proxy_env)) as conn:
            row = conn.execute(
                "SELECT jti_hash, user_id, created_at, expires_at, revoked_at FROM auth_sessions WHERE jti_hash = ?",
                (jti_hash,),
            ).fetchone()
            assert row is not None
            assert row[0] == jti_hash and row[0] != jti
            assert row[1] == "google:replay-user-1"
            assert row[3] - row[2] == 3600
            assert row[4] is None

        # Logout revokes jti in SQLite
        logout_resp = c.post("/api/auth/logout")
        assert logout_resp.status_code == 200
        assert logout_resp.json()["authenticated"] is False

        with sqlite3.connect(str(oauth_proxy_env)) as conn:
            revoked_at = conn.execute(
                "SELECT revoked_at FROM auth_sessions WHERE jti_hash = ?",
                (jti_hash,),
            ).fetchone()[0]
            assert revoked_at is not None

    # Replaying the captured cookie from an attacker client MUST fail
    with TestClient(app, base_url="https://testserver") as attacker:
        attacker.cookies.set(auth.SESSION_COOKIE_NAME, captured_cookie)
        assert attacker.get("/api/session").status_code == 401
        assert attacker.post("/api/session/learn-answer", json={"questionId": "1", "selectedOption": "A"}).status_code == 401
        me = attacker.get("/api/auth/me").json()
        assert me["authenticated"] is False
        assert me["user"] is None

        # Validly signed token missing jti or with unknown jti must also fail
        no_jti_cookie = auth.sign_cookie_payload({"uid": "google:replay-user-1"}, ttl_seconds=600)
        attacker.cookies.set(auth.SESSION_COOKIE_NAME, no_jti_cookie)
        assert attacker.get("/api/session").status_code == 401

        unknown_jti_cookie = auth.sign_cookie_payload(
            {"uid": "google:replay-user-1", "jti": "never-created-in-db"},
            ttl_seconds=600,
        )
        attacker.cookies.set(auth.SESSION_COOKIE_NAME, unknown_jti_cookie)
        assert attacker.get("/api/session").status_code == 401


def test_removed_allowed_email_immediately_invalidates_active_session(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Removing a logged-in user's email from ALLOWED_EMAILS must immediately return 401 on active cookies."""
    for var in ("ADMIN_EMAILS", "ALLOW_ALL_GOOGLE_ACCOUNTS", "AUTH_REQUIRED", "SESSION_TTL_SECONDS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ALLOWED_EMAILS", "alice@example.com,bob@example.com")

    with TestClient(app, base_url="https://testserver") as alice_client:
        _oauth_login_in_sec_test(
            alice_client,
            monkeypatch,
            sub="alice-1",
            email="alice@example.com",
            name="Alice",
        )
        assert alice_client.get("/api/session").status_code == 200
        assert alice_client.get("/api/auth/me").json()["authenticated"] is True

        # Admin removes Alice from ALLOWED_EMAILS while leaving ALLOW_ALL_GOOGLE_ACCOUNTS at default (true)
        monkeypatch.setenv("ALLOWED_EMAILS", "bob@example.com")
        assert alice_client.get("/api/session").status_code == 401
        me_revoked = alice_client.get("/api/auth/me").json()
        assert me_revoked["authenticated"] is False
        assert me_revoked["user"] is None

        # When ALLOWED_EMAILS is emptied but ALLOW_ALL_GOOGLE_ACCOUNTS=false, Alice also remains denied
        monkeypatch.delenv("ALLOWED_EMAILS", raising=False)
        monkeypatch.setenv("ALLOW_ALL_GOOGLE_ACCOUNTS", "false")
        assert alice_client.get("/api/session").status_code == 401


def test_expired_auth_sessions_rejected_and_pruned_and_deleted_on_user_removal(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Expired DB sessions are rejected and pruned cleanly; admin user deletion removes auth_sessions rows."""
    for var in ("ALLOWED_EMAILS", "ADMIN_EMAILS", "ALLOW_ALL_GOOGLE_ACCOUNTS", "AUTH_REQUIRED", "SESSION_TTL_SECONDS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")

    with TestClient(app, base_url="https://testserver") as user_client, TestClient(app, base_url="https://testserver") as admin_client:
        user_cookie = _oauth_login_in_sec_test(
            user_client,
            monkeypatch,
            sub="exp-user-1",
            email="expuser@example.com",
            name="Exp User",
        )
        user_jti_hash = auth.hash_session_jti(auth.verify_cookie_payload(user_cookie)["jti"])

        # Seed an already-expired session row directly in DB (cookie exp still valid if someone replayed a stale row)
        expired_token, expired_hash, now_ts, _ = auth.create_session_token("google:exp-user-1", ttl_seconds=600)
        database.create_auth_session(
            jti_hash=expired_hash,
            user_id="google:exp-user-1",
            expires_at=now_ts - 10,
            created_at=now_ts - 100,
        )
        with TestClient(app, base_url="https://testserver") as stale_client:
            stale_client.cookies.set(auth.SESSION_COOKIE_NAME, expired_token)
            assert stale_client.get("/api/session").status_code == 401

        # Expired row was pruned cleanly
        with sqlite3.connect(str(oauth_proxy_env)) as conn:
            assert (
                conn.execute(
                    "SELECT 1 FROM auth_sessions WHERE jti_hash = ?", (expired_hash,)
                ).fetchone()
                is None
            )

        # Admin deletes user -> user's active auth_sessions row must also be deleted
        _oauth_login_in_sec_test(
            admin_client,
            monkeypatch,
            sub="admin-1",
            email="admin@example.com",
            name="Admin",
        )
        del_resp = admin_client.delete("/api/admin/users/google:exp-user-1")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

        with sqlite3.connect(str(oauth_proxy_env)) as conn:
            remaining = conn.execute(
                "SELECT COUNT(*) FROM auth_sessions WHERE user_id = ? OR jti_hash = ?",
                ("google:exp-user-1", user_jti_hash),
            ).fetchone()[0]
            assert remaining == 0
        assert user_client.get("/api/session").status_code == 401


# ============================================================================
# 12. Question Bank Auth Gating & OpenAPI Docs Hardening
# ============================================================================


def test_question_bank_and_exam_endpoints_require_auth_by_default(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Unauthenticated visitors must receive 401 on /api/questions*, /api/exam, /api/categories while /api/demo & /api/health stay 200."""
    for var in ("ALLOWED_EMAILS", "ADMIN_EMAILS", "ALLOW_ALL_GOOGLE_ACCOUNTS", "AUTH_REQUIRED"):
        monkeypatch.delenv(var, raising=False)

    with TestClient(app, base_url="https://testserver") as c:
        for gated_path in (
            "/api/categories",
            "/api/questions",
            "/api/questions/1",
            "/api/questions/non_existent_999",
            "/api/exam",
            "/api/exam?scope=E&count=5",
        ):
            r = c.get(gated_path)
            assert r.status_code == 401, f"Expected 401 for unauthenticated GET {gated_path}, got {r.status_code}"

        # Public landing demo & healthcheck remain accessible without login
        assert c.get("/api/health").status_code == 200
        demo_resp = c.get("/api/demo?count=5")
        assert demo_resp.status_code == 200
        assert demo_resp.json()["total"] == 5

        # Authenticated user gains full access (200) to question bank, categories, and exam generator
        _oauth_login_in_sec_test(
            c,
            monkeypatch,
            sub="qbank-user-1",
            email="qbank@example.com",
            name="QBank User",
        )
        assert c.get("/api/categories").status_code == 200
        assert c.get("/api/questions").status_code == 200
        assert c.get("/api/questions/1").status_code == 200
        assert c.get("/api/exam?scope=E&count=5").status_code == 200


def test_openapi_docs_disabled_by_default_and_enabled_via_env(isolated_db: Path):
    """/docs, /redoc, and /openapi.json must return 404 by default unless ENABLE_DOCS=true."""
    with TestClient(app, base_url="https://testserver") as c:
        for path in ("/docs", "/redoc", "/openapi.json"):
            resp = c.get(path)
            assert resp.status_code == 404, f"Expected 404 on {path} when ENABLE_DOCS is unset, got {resp.status_code}"

    # Verify documented defaults in .env.example & docker-compose.yml
    env_txt = Path(".env.example").read_text(encoding="utf-8")
    assert "ENABLE_DOCS=false" in env_txt
    compose_txt = Path("docker-compose.yml").read_text(encoding="utf-8")
    assert "ENABLE_DOCS=${ENABLE_DOCS:-false}" in compose_txt

    # Verify explicit ENABLE_DOCS=true enables /docs, /redoc, and /openapi.json in a clean app import
    env = os.environ.copy()
    env["ENABLE_DOCS"] = "true"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    script = (
        "from fastapi.testclient import TestClient; "
        "from backend.main import app; "
        "c = TestClient(app); "
        "d = c.get('/docs'); "
        "r = c.get('/redoc'); "
        "o = c.get('/openapi.json'); "
        "assert d.status_code == 200 and 'Content-Security-Policy' not in d.headers; "
        "assert r.status_code == 200; "
        "assert o.status_code == 200 and '/api/health' in o.json().get('paths', {}); "
        "print('DOCS_OK')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert proc.returncode == 0, f"ENABLE_DOCS=true check failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "DOCS_OK" in proc.stdout


# ============================================================================
# 13. Frontend 401 Session Cleanup & Shared-Browser localStorage Isolation
# ============================================================================


def test_frontend_401_cleanup_and_cross_user_localstorage_isolation():
    """Verify handleUnauthorized clears localStorage + memory and User B cannot auto-import User A's cache."""
    storage_js = Path("static/js/storage.js").read_text(encoding="utf-8")
    app_js = Path("static/app.js").read_text(encoding="utf-8")

    # Static contract invariants (also run when node is absent)
    assert "clearSessionStorage" in storage_js and "clearForeignSessionStorage" in storage_js
    assert "getScopedStorageKey" in storage_js
    assert "clearUserClientState" in app_js
    assert "clearSessionStorage" in app_js and "resetInMemorySession" in app_js
    assert "if (!isAuthedUser && !this.authState.auth_required)" in app_js

    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js not installed; skipped live ES module execution")

    # 1) Syntax check modified JS files
    for js_file in ("static/js/storage.js", "static/app.js"):
        chk = subprocess.run([node_bin, "--check", js_file], capture_output=True, text=True, timeout=15)
        assert chk.returncode == 0, f"node --check failed for {js_file}:\n{chk.stderr}"

    # 2) Behavioral ES module verification in Node
    node_script = r"""
import assert from 'node:assert/strict';

const store = new Map();
const localStorageMock = {
  get length() { return store.size; },
  key(i) { return Array.from(store.keys())[i] ?? null; },
  getItem(k) { return store.has(k) ? store.get(k) : null; },
  setItem(k, v) { store.set(String(k), String(v)); },
  removeItem(k) { store.delete(String(k)); },
  clear() { store.clear(); }
};

globalThis.window = {
  localStorage: localStorageMock,
  location: { search: '', pathname: '/', hash: '' },
  history: { replaceState() {} },
  matchMedia: () => ({ matches: false }),
  addEventListener() {}
};
globalThis.document = {
  documentElement: { classList: { add() {}, remove() {}, toggle() { return true; } } },
  getElementById: () => null,
  querySelectorAll: () => [],
  addEventListener() {}
};

const importCalls = [];
let mockSessionPayload = {
  session_id: 'google:userB',
  session_name: 'User B',
  is_empty: true,
  stats: { totalAnswered: 0, totalCorrect: 0, examsAttempted: 0, examsPassed: 0, categories: {} },
  mistakes: {},
  bookmarks: [],
  learn_state: { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: {} },
  active_exam: null,
  exam_history: [],
  theme: null,
  updated_at: '2026-12-10T00:00:00Z'
};

globalThis.fetch = async (url, opts = {}) => {
  if (String(url).startsWith('/api/demo')) {
    return { ok: true, status: 200, json: async () => ({ questions: [] }) };
  }
  if (url === '/api/session') {
    return { ok: true, status: 200, json: async () => mockSessionPayload };
  }
  if (url === '/api/session/import') {
    const body = JSON.parse(opts.body || '{}');
    importCalls.push(body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ...mockSessionPayload,
        is_empty: Boolean(body.stats?.totalAnswered) ? false : mockSessionPayload.is_empty,
        stats: body.stats || mockSessionPayload.stats,
        mistakes: body.mistakes || mockSessionPayload.mistakes,
        bookmarks: body.bookmarks || mockSessionPayload.bookmarks,
        theme: body.theme || mockSessionPayload.theme,
        imported: true
      })
    };
  }
  return { ok: false, status: 503, json: async () => ({}) };
};

const storageMod = await import('./static/js/storage.js');
const { app } = await import('./static/app.js');
assert.equal(globalThis.window.app, undefined);

// 2a) Scoping helpers and offline auth fallback fail-closed
assert.equal(storageMod.getScopedStorageKey(storageMod.KEYS.STATS, 'google:userA'), 'sep_2026_stats::google:userA');
assert.equal(storageMod.getScopedStorageKey(storageMod.KEYS.THEME, 'google:userA'), 'sep_2026_theme');
assert.equal(storageMod.getScopedStorageKey(storageMod.KEYS.STATS, null), 'sep_2026_stats');

const offlineApi = storageMod.createSessionApi({});
const offlineMe = await offlineApi.getAuthMe();
assert.equal(offlineMe.authenticated, false);
assert.equal(offlineMe.auth_required, true);

// 2b) handleUnauthorized() wipes User A's progress from localStorage + memory while preserving theme
app.sessionApi = storageMod.createSessionApi({ onUnauthorized: () => app.handleUnauthorized() });
app.authState = { authenticated: true, auth_required: true, google_enabled: true, user: { id: 'google:userA', email: 'a@example.com' } };
app.sessionState.stats = { totalAnswered: 12, totalCorrect: 9, examsAttempted: 1, examsPassed: 1, categories: {} };
app.sessionState.mistakes = { '1': { count: 2, mastered: false } };
app.sessionState.bookmarks = ['1', '2'];
app.sessionState.theme = 'dark';
app.learnState.answeredMap = { '1': { selectedOption: 'A', isCorrect: true } };
app.examState.questions = [{ id: '1' }];
app.adminState.users = [{ id: 'google:userA', email: 'a@example.com' }];
app.mirrorSessionToLocalCache();
// Also inject legacy unscoped key to verify complete cleanup on 401
localStorageMock.setItem(storageMod.KEYS.STATS, JSON.stringify({ totalAnswered: 99 }));

assert.ok(store.has('sep_2026_stats::google:userA'));
app.handleUnauthorized();
await new Promise(r => setTimeout(r, 10));

assert.equal(app.authState.authenticated, false);
assert.equal(app.authState.auth_required, true);
assert.equal(app.authState.user, null);
assert.equal(app.sessionState.stats.totalAnswered, 0);
assert.deepEqual(app.sessionState.mistakes, {});
assert.deepEqual(app.sessionState.bookmarks, []);
assert.deepEqual(app.learnState.answeredMap, {});
assert.deepEqual(app.examState.questions, []);
assert.deepEqual(app.adminState.users, []);
assert.equal(store.get(storageMod.KEYS.THEME), 'dark');
for (const k of store.keys()) {
  assert.ok(
    k === storageMod.KEYS.THEME,
    `Unexpected leftover progress key after 401 cleanup: ${k}`
  );
}

// 2c) Even if residual User A scoped + unscoped keys exist, User B's initServerSession() NEVER auto-imports them
localStorageMock.setItem(storageMod.KEYS.STATS, JSON.stringify({ totalAnswered: 50, examsAttempted: 3 }));
localStorageMock.setItem(storageMod.KEYS.MISTAKES, JSON.stringify({ '2': { count: 1 } }));
localStorageMock.setItem('sep_2026_stats::google:userA', JSON.stringify({ totalAnswered: 77 }));
localStorageMock.setItem('sep_2026_bookmarks::google:userA', JSON.stringify(['3']));
localStorageMock.setItem(storageMod.KEYS.THEME, 'dark');

importCalls.length = 0;
app.authState = { authenticated: true, auth_required: true, google_enabled: true, user: { id: 'google:userB', email: 'b@example.com' } };
await app.initServerSession();

assert.equal(store.has(storageMod.KEYS.STATS), false);
assert.equal(store.has(storageMod.KEYS.MISTAKES), false);
assert.equal(store.has('sep_2026_stats::google:userA'), false);
assert.equal(store.has('sep_2026_bookmarks::google:userA'), false);
assert.ok(store.has('sep_2026_stats::google:userB'));
assert.equal(app.sessionState.stats.totalAnswered, 0);
assert.deepEqual(app.sessionState.mistakes, {});
assert.deepEqual(app.sessionState.bookmarks, []);
assert.equal(importCalls.length, 1);
assert.deepEqual(importCalls[0], { theme: 'dark' });

// 2d) Explicit guest mode (AUTH_REQUIRED=false) still allows one-time legacy unscoped localStorage migration
storageMod.clearSessionStorage(true);
localStorageMock.setItem(storageMod.KEYS.STATS, JSON.stringify({ totalAnswered: 5, totalCorrect: 4, examsAttempted: 1, examsPassed: 0, categories: {} }));
localStorageMock.setItem(storageMod.KEYS.MISTAKES, JSON.stringify({ '1': { count: 1, mastered: false } }));
importCalls.length = 0;
mockSessionPayload = { ...mockSessionPayload, session_id: 'default', session_name: 'Sesja główna', is_empty: true };
app.authState = { authenticated: false, auth_required: false, google_enabled: false, user: null };
await app.initServerSession();

assert.equal(importCalls.length, 1);
assert.equal(importCalls[0].stats.totalAnswered, 5);
assert.deepEqual(importCalls[0].mistakes, { '1': { count: 1, mastered: false } });
console.log('JS_STORAGE_ISOLATION_OK');
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node isolation test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "JS_STORAGE_ISOLATION_OK" in proc.stdout


# ============================================================================
# 14. CSRF Protection, Fetch Metadata / Origin & Content-Type Enforcement
# ============================================================================


def test_csrf_token_required_and_cookies_issued(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """All mutating /api/auth/logout, /api/session/*, /api/admin/* endpoints must reject missing/mismatched X-CSRF-Token with 403."""
    for var in ("ALLOWED_EMAILS", "ADMIN_EMAILS", "ALLOW_ALL_GOOGLE_ACCOUNTS", "AUTH_REQUIRED"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")

    # 1) Logout enforces CSRF token even without active session cookie (403)
    with TestClient(app, base_url="https://testserver") as c_logout:
        me_resp = c_logout.get("/api/auth/me")
        assert me_resp.status_code == 200
        csrf_hdr = me_resp.headers.get("set-cookie", "")
        assert f"{auth.CSRF_COOKIE_NAME}=" in csrf_hdr
        assert "HttpOnly" not in csrf_hdr.split(auth.CSRF_COOKIE_NAME, 1)[1].split(";", 4)[0] or "samesite=lax" in csrf_hdr.lower()
        csrf_cookie = c_logout.cookies.get(auth.CSRF_COOKIE_NAME)
        assert csrf_cookie

        assert c_logout.post("/api/auth/logout").status_code == 403
        assert c_logout.post("/api/auth/logout", headers={auth.CSRF_HEADER_NAME: "wrong-token"}).status_code == 403
        ok_logout = c_logout.post("/api/auth/logout", headers={auth.CSRF_HEADER_NAME: csrf_cookie})
        assert ok_logout.status_code == 200

    # 2) Authenticated user + Admin mutations require matching X-CSRF-Token (403)
    with TestClient(app, base_url="https://testserver") as user_c, TestClient(app, base_url="https://testserver") as admin_c:
        _oauth_login_in_sec_test(
            user_c, monkeypatch, sub="csrf-u1", email="csrfu1@example.com", name="CSRF User"
        )
        _oauth_login_in_sec_test(
            admin_c, monkeypatch, sub="csrf-adm", email="admin@example.com", name="CSRF Admin"
        )
        valid_user_csrf = user_c.headers[auth.CSRF_HEADER_NAME]
        valid_admin_csrf = admin_c.headers[auth.CSRF_HEADER_NAME]

        # Drop header -> 403 across session mutations
        del user_c.headers[auth.CSRF_HEADER_NAME]
        for method, path, kwargs in (
            ("PUT", "/api/session/learn-position", {"json": {"scope": "E"}}),
            ("POST", "/api/session/learn-answer", {"json": {"questionId": "1", "selectedOption": "A"}}),
            ("POST", "/api/session/mistakes/1", {}),
            ("POST", "/api/session/mistakes/batch", {"json": {"question_ids": ["1"]}}),
            ("DELETE", "/api/session/mistakes/1", {}),
            ("DELETE", "/api/session/mistakes", {}),
            ("POST", "/api/session/bookmarks/1/toggle", {}),
            ("PUT", "/api/session/active-exam", {"json": {"active_exam": None}}),
            ("POST", "/api/session/active-exam", {"json": {"active_exam": None}}),
            ("POST", "/api/session/exams/complete", {"json": {"scope": "ALL", "questions": [], "userAnswers": {}}}),
            ("DELETE", "/api/session/stats", {}),
            ("DELETE", "/api/session/exam-history", {}),
            ("PUT", "/api/session/theme", {"json": {"theme": "dark"}}),
            ("POST", "/api/session/import", {"json": {"theme": "dark"}}),
            ("POST", "/api/auth/logout", {}),
        ):
            r_missing = user_c.request(method, path, **kwargs)
            assert r_missing.status_code == 403, f"Expected 403 missing CSRF for {method} {path}, got {r_missing.status_code}"
            r_mismatch = user_c.request(
                method, path, headers={auth.CSRF_HEADER_NAME: "tampered-" + valid_user_csrf}, **kwargs
            )
            assert r_mismatch.status_code == 403, f"Expected 403 mismatched CSRF for {method} {path}, got {r_mismatch.status_code}"

        # Admin mutations also reject missing/mismatched CSRF with 403
        del admin_c.headers[auth.CSRF_HEADER_NAME]
        assert admin_c.post("/api/admin/users/google:csrf-u1/reset").status_code == 403
        assert admin_c.delete("/api/admin/users/google:csrf-u1").status_code == 403
        assert admin_c.post(
            "/api/admin/users/google:csrf-u1/reset",
            headers={auth.CSRF_HEADER_NAME: "wrong-" + valid_admin_csrf},
        ).status_code == 403

        # Restoring valid CSRF succeeds
        user_c.headers[auth.CSRF_HEADER_NAME] = valid_user_csrf
        assert user_c.put("/api/session/theme", json={"theme": "dark"}).status_code == 200
        assert user_c.post("/api/auth/logout").status_code == 200

    # 3) Explicit guest mode (AUTH_REQUIRED=false) also enforces X-CSRF-Token
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    with TestClient(app, base_url="https://testserver") as guest_c:
        guest_c.get("/api/auth/me")
        guest_csrf = guest_c.cookies.get(auth.CSRF_COOKIE_NAME)
        assert guest_c.put("/api/session/theme", json={"theme": "light"}).status_code == 403
        assert guest_c.put(
            "/api/session/theme",
            json={"theme": "light"},
            headers={auth.CSRF_HEADER_NAME: guest_csrf},
        ).status_code == 200


def test_fetch_metadata_origin_referer_and_content_type_enforced(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Cross-site Fetch Metadata / Origin / Referer must return 403 and non-JSON Content-Type must return 415."""
    for var in ("ALLOWED_EMAILS", "ADMIN_EMAILS", "ALLOW_ALL_GOOGLE_ACCOUNTS", "AUTH_REQUIRED"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")

    with TestClient(app, base_url="https://testserver") as c:
        _oauth_login_in_sec_test(
            c, monkeypatch, sub="sec-csrf-adm", email="admin@example.com", name="Admin"
        )

        # 1) Sec-Fetch-Site blocking (cross-site AND same-site sibling subdomains -> 403)
        for bad_sfs in ("cross-site", "same-site"):
            r_sfs = c.put(
                "/api/session/theme",
                json={"theme": "dark"},
                headers={"Sec-Fetch-Site": bad_sfs},
            )
            assert r_sfs.status_code == 403, f"Sec-Fetch-Site={bad_sfs} should fail with 403"

        assert c.put(
            "/api/session/theme",
            json={"theme": "dark"},
            headers={"Sec-Fetch-Site": "same-origin"},
        ).status_code == 200

        # 2) Cross-origin Origin / null Origin / cross-origin Referer -> 403
        for bad_origin in (
            "https://evil.example.com",
            "http://sub.testserver",
            "http://testserver",
            "http://testserver:8443",
            "null",
        ):
            r_org = c.post(
                "/api/session/learn-answer",
                json={"questionId": "1", "selectedOption": "A"},
                headers={"Origin": bad_origin},
            )
            assert r_org.status_code == 403, f"Origin={bad_origin!r} must be blocked with 403"

        assert c.post(
            "/api/session/mistakes/1",
            headers={"Origin": "https://testserver"},
        ).status_code == 200

        r_bad_ref = c.post(
            "/api/auth/logout",
            headers={"Referer": "https://evil.example.com/csrf.html"},
        )
        assert r_bad_ref.status_code == 403

        # 3) Non-JSON Content-Type rejected with 415 on JSON endpoints & /api/admin/users/{id}/reset
        for bad_ct in ("application/x-www-form-urlencoded", "text/plain", "multipart/form-data"):
            for path, method in (
                ("/api/session/active-exam", "PUT"),
                ("/api/session/active-exam", "POST"),
                ("/api/session/learn-position", "PUT"),
                ("/api/session/learn-answer", "POST"),
                ("/api/session/mistakes/batch", "POST"),
                ("/api/session/exams/complete", "POST"),
                ("/api/session/theme", "PUT"),
                ("/api/session/import", "POST"),
                ("/api/admin/users/google:nonexistent/reset", "POST"),
            ):
                r_ct = c.request(
                    method,
                    path,
                    content=b'{"theme":"dark"}',
                    headers={"Content-Type": bad_ct},
                )
                assert r_ct.status_code == 415, f"Expected 415 for {method} {path} with {bad_ct}, got {r_ct.status_code}"

        # Missing Content-Type on JSON-body endpoint -> 415
        r_no_ct = c.post("/api/session/active-exam", content=b'{"scope":"ALL"}')
        assert r_no_ct.status_code == 415


def test_frontend_replaces_sendbeacon_and_sends_csrf_header():
    """Verify static/app.js replaces sendBeacon with keepalive fetch + X-CSRF-Token, and storage.js injects CSRF headers."""
    app_js = Path("static/app.js").read_text(encoding="utf-8")
    storage_js = Path("static/js/storage.js").read_text(encoding="utf-8")

    assert "sendBeacon" not in app_js
    assert "buildMutationHeaders" in app_js and "keepalive: true" in app_js
    assert "X-CSRF-Token" in storage_js and "elektryk_csrf" in storage_js

    node_bin = shutil.which("node")
    if not node_bin:
        return

    node_script = r"""
import assert from 'node:assert/strict';

globalThis.window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {}, length: 0, key: () => null },
  location: { search: '', pathname: '/', hash: '' }
};
globalThis.document = {
  cookie: 'other=1; elektryk_csrf=csrf-token-xyz-123456; tail=2'
};

const capturedFetches = [];
globalThis.fetch = async (url, opts) => {
  capturedFetches.push({ url, opts });
  return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
};

const { createSessionApi, buildMutationHeaders, getCsrfToken } = await import('./static/js/storage.js');
assert.equal(getCsrfToken(), 'csrf-token-xyz-123456');
assert.deepEqual(buildMutationHeaders(), {
  'Content-Type': 'application/json',
  'X-CSRF-Token': 'csrf-token-xyz-123456'
});

const api = createSessionApi({});
await api.updateTheme('dark');
await api.resetAdminUser('google:u1');
await api.deleteAdminUser('google:u1');
await api.logout();

assert.equal(capturedFetches.length, 4);
for (const req of capturedFetches) {
  assert.equal(req.opts.headers['X-CSRF-Token'], 'csrf-token-xyz-123456');
}
assert.equal(capturedFetches[0].opts.headers['Content-Type'], 'application/json');
assert.equal(capturedFetches[1].opts.headers['Content-Type'], 'application/json');
console.log('JS_CSRF_HEADERS_OK');
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node CSRF check failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "JS_CSRF_HEADERS_OK" in proc.stdout


# ============================================================================
# 15. Rate Limiting, Proxy-Safe IP Extraction & Security Audit Logging
# ============================================================================


def test_rate_limiting_enforced_with_retry_after_and_memory_bounds(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Enforce per-IP rate limits (429 + Retry-After) across route groups with strict max_keys memory bound."""
    for var in ("RATE_LIMIT_ENABLED", "TRUST_PROXY_HEADERS"):
        monkeypatch.delenv(var, raising=False)

    # 1) Memory bound prevents IP-cycling OOM
    bounded = SlidingWindowRateLimiter(max_keys=5)
    for i in range(25):
        allowed, _ = bounded.allow(f"demo:198.51.100.{i}", limit=10, window_seconds=60.0)
        assert allowed is True
        assert len(bounded._buckets) <= 5

    # 2) /api/auth/google/login -> 20/min limit, 21st returns 429 + Retry-After
    with TestClient(app, base_url="https://testserver") as c:
        for i in range(20):
            r = c.get("/api/auth/google/login", follow_redirects=False)
            assert r.status_code == 302, f"Auth request #{i+1} unexpectedly returned {r.status_code}"
        r_blocked = c.get("/api/auth/google/login", follow_redirects=False)
        assert r_blocked.status_code == 429
        assert int(r_blocked.headers.get("retry-after", "0")) >= 1

        # /api/demo has its own 30/min bucket (not yet exhausted), and /api/health stays accessible
        assert c.get("/api/health").status_code == 200
        for i in range(30):
            r_demo = c.get("/api/demo?count=3")
            assert r_demo.status_code == 200, f"Demo request #{i+1} returned {r_demo.status_code}"
        r_demo_blocked = c.get("/api/demo?count=3")
        assert r_demo_blocked.status_code == 429
        assert int(r_demo_blocked.headers.get("retry-after", "0")) >= 1

        # Opting out via RATE_LIMIT_ENABLED=false bypasses throttling
        monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
        assert c.get("/api/demo?count=3").status_code == 200


def test_spoofed_x_forwarded_for_cannot_bypass_rate_limit(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Spoofed X-Forwarded-For / X-Real-IP from untrusted peers must not evade IP rate limits."""
    for var in ("RATE_LIMIT_ENABLED", "TRUST_PROXY_HEADERS", "TRUSTED_PROXY_IPS"):
        monkeypatch.delenv(var, raising=False)

    # 1) Default (TRUST_PROXY_HEADERS=false): rotating X-Forwarded-For still hits 429 on 21st request
    with TestClient(app, base_url="https://testserver") as c:
        for i in range(20):
            r = c.get(
                "/api/auth/google/login",
                headers={
                    "X-Forwarded-For": f"203.0.113.{i + 1}",
                    "X-Real-IP": f"198.51.100.{i + 1}",
                },
                follow_redirects=False,
            )
            assert r.status_code == 302
        r_429 = c.get(
            "/api/auth/google/login",
            headers={"X-Forwarded-For": "203.0.113.250", "X-Real-IP": "198.51.100.250"},
            follow_redirects=False,
        )
        assert r_429.status_code == 429

    # 2) Trusted proxy mode: right-to-left skipping trusted proxies resists leftmost XFF spoofing
    reset_rate_limiter()
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "testclient,127.0.0.1")
    req_spoofed_left = _make_request(
        client_ip="127.0.0.1",
        extra_headers={"x-forwarded-for": "1.2.3.4, 198.51.100.42, 127.0.0.1"},
    )
    assert auth.get_client_ip(req_spoofed_left) == "198.51.100.42"
    req_untrusted_peer = _make_request(
        client_ip="203.0.113.88",
        extra_headers={"x-forwarded-for": "10.0.0.5"},
    )
    assert auth.get_client_ip(req_untrusted_peer) == "203.0.113.88"


def test_security_audit_logging_events_and_no_secret_leakage(
    oauth_proxy_env: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """Structured security audit logs must cover auth/CSRF/admin/rate-limit events without leaking secrets."""
    for var in ("ALLOW_ALL_GOOGLE_ACCOUNTS", "AUTH_REQUIRED", "RATE_LIMIT_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ALLOWED_EMAILS", "student@example.com")
    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.com")

    secret_token_sentinel = "super-secret-access-token-do-not-log"

    def _mock_oauth_flow(
        c: TestClient,
        *,
        sub: str,
        email: str,
        email_verified: bool = True,
        bad_state: bool = False,
    ) -> Any:
        login_resp = c.get("/api/auth/google/login", follow_redirects=False)
        assert login_resp.status_code == 302
        state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
        if bad_state:
            state = "tampered-invalid-state"

        class _MockResp:
            def __init__(self, payload: Dict[str, Any]):
                self.status_code = 200
                self._payload = payload

            def json(self) -> Dict[str, Any]:
                return self._payload

        class _MockClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url: str, data: Dict[str, Any] = None, **kwargs):
                return _MockResp({"access_token": secret_token_sentinel})

            async def get(self, url: str, headers: Dict[str, str] = None, **kwargs):
                return _MockResp(
                    {
                        "sub": sub,
                        "email": email,
                        "email_verified": email_verified,
                        "name": email,
                    }
                )

        monkeypatch.setattr(auth.httpx, "AsyncClient", _MockClient)
        return c.get(
            f"/api/auth/google/callback?code=secret-auth-code-{sub}&state={state}",
            follow_redirects=False,
        )

    with caplog.at_level(logging.INFO, logger="elektryk.security"):
        with TestClient(app, base_url="https://testserver") as anon_c:
            assert anon_c.get("/api/session").status_code == 401
            assert _mock_oauth_flow(anon_c, sub="bad", email="x@example.com", bad_state=True).headers["location"] == "/?auth_error=invalid_state"
            assert _mock_oauth_flow(anon_c, sub="intr", email="intruder@example.com").headers["location"] == "/?auth_error=email_not_allowed"
            assert _mock_oauth_flow(anon_c, sub="unv", email="student@example.com", email_verified=False).headers["location"] == "/?auth_error=email_not_verified"

        with TestClient(app, base_url="https://testserver") as stu_c, TestClient(app, base_url="https://testserver") as adm_c:
            assert _mock_oauth_flow(stu_c, sub="stu1", email="student@example.com").status_code == 302
            stu_c.headers[auth.CSRF_HEADER_NAME] = stu_c.cookies.get(auth.CSRF_COOKIE_NAME)
            assert stu_c.get("/api/admin/users").status_code == 403
            assert stu_c.put(
                "/api/session/theme",
                json={"theme": "dark"},
                headers={auth.CSRF_HEADER_NAME: "wrong-csrf"},
            ).status_code == 403
            assert stu_c.put(
                "/api/session/theme",
                json={"theme": "dark"},
                headers={"Sec-Fetch-Site": "cross-site"},
            ).status_code == 403

            assert _mock_oauth_flow(adm_c, sub="adm1", email="boss@example.com").status_code == 302
            adm_c.headers[auth.CSRF_HEADER_NAME] = adm_c.cookies.get(auth.CSRF_COOKIE_NAME)
            assert adm_c.post("/api/admin/users/google:stu1/reset").status_code == 200
            assert adm_c.delete("/api/admin/users/google:stu1").status_code == 200
            assert adm_c.post("/api/auth/logout").status_code == 200

        with TestClient(app, base_url="https://testserver") as demo_c:
            for _ in range(31):
                demo_c.get("/api/demo?count=3")

    audit_records = [
        json.loads(rec.message)
        for rec in caplog.records
        if rec.name == "elektryk.security"
    ]
    events = {item["event"] for item in audit_records}
    for required_event in (
        "auth_unauthorized",
        "auth_invalid_state",
        "auth_email_not_allowed",
        "auth_unverified_email",
        "auth_login_success",
        "auth_forbidden",
        "admin_user_reset",
        "admin_user_delete",
        "auth_logout",
        "rate_limit_exceeded",
    ):
        assert required_event in events, f"Missing security audit event: {required_event}"

    reset_rec = next(r for r in audit_records if r["event"] == "admin_user_reset" and r["outcome"] == "success")
    assert reset_rec["actor_id"] == "google:adm1"
    assert reset_rec["target_user_id"] == "google:stu1"
    assert reset_rec["client_ip"]

    del_rec = next(r for r in audit_records if r["event"] == "admin_user_delete" and r["outcome"] == "success")
    assert del_rec["actor_id"] == "google:adm1"
    assert del_rec["target_user_id"] == "google:stu1"

    combined_logs = "\n".join(rec.message for rec in caplog.records if rec.name == "elektryk.security")
    for forbidden_secret in (
        "unit-test-super-secret-key",
        "test-client-secret-xyz",
        secret_token_sentinel,
        "secret-auth-code-",
        "elektryk_session=",
        "elektryk_csrf=",
    ):
        assert forbidden_secret not in combined_logs, f"Secret leaked in security log: {forbidden_secret}"


# ============================================================================
# 16. Proxmox LXC Service Sandboxing & Safe pct exec Validation
# ============================================================================


def test_lxc_service_sandboxing_and_localhost_bind_default():
    """Verify elektryk-sep.service enforces systemd sandboxing and binds 127.0.0.1 by default."""
    svc_path = Path("deploy/proxmox-lxc/elektryk-sep.service")
    raw = svc_path.read_bytes()
    assert b"\r\n" not in raw
    svc_txt = raw.decode("utf-8")

    for directive in (
        "User=elektryk",
        "Group=elektryk",
        "Environment=BIND_HOST=127.0.0.1",
        "Environment=FORWARDED_ALLOW_IPS=127.0.0.1",
        "EnvironmentFile=-/opt/elektryk-sep/.env",
        "UMask=0027",
        "NoNewPrivileges=true",
        "PrivateTmp=true",
        "ProtectSystem=strict",
        "ProtectHome=true",
        "ReadWritePaths=/opt/elektryk-sep/data",
        "ProtectKernelTunables=true",
        "ProtectKernelModules=true",
        "ProtectControlGroups=true",
        "RestrictSUIDSGID=true",
        "LockPersonality=true",
        "PrivateDevices=true",
        "CapabilityBoundingSet=",
        "AmbientCapabilities=",
        "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX",
        "SystemCallArchitectures=native",
        "MemoryMax=512M",
        "TasksMax=64",
    ):
        assert directive in svc_txt, f"Missing hardened systemd directive: {directive}"

    assert '--host "${BIND_HOST}"' in svc_txt
    assert '--forwarded-allow-ips "${FORWARDED_ALLOW_IPS}"' in svc_txt
    assert "--host 0.0.0.0" not in svc_txt
    assert svc_txt.index("Environment=BIND_HOST=127.0.0.1") < svc_txt.index("EnvironmentFile=-/opt/elektryk-sep/.env")

    readme_txt = Path("README.md").read_text(encoding="utf-8")
    assert "BIND_HOST=127.0.0.1" in readme_txt
    assert "ProtectSystem=strict" in readme_txt


def test_ct_elektryk_sep_safe_pct_exec_and_param_validation():
    """Verify ct-elektryk-sep.sh validates inputs, avoids double-quoted pct exec bash -c, and keeps LF."""
    lxc_dir = Path("deploy/proxmox-lxc")
    ct_raw = (lxc_dir / "ct-elektryk-sep.sh").read_bytes()
    inst_raw = (lxc_dir / "install.sh").read_bytes()
    assert b"\r\n" not in ct_raw
    assert b"\r\n" not in inst_raw

    ct_txt = ct_raw.decode("utf-8")
    inst_txt = inst_raw.decode("utf-8")

    # Never interpolate variables in double-quoted pct exec bash -c "..."
    ct_exec_code = "\n".join(_non_comment_lines(ct_txt))
    assert not re.search(r'bash\s+-c\s+"', ct_exec_code), "ct-elektryk-sep.sh must never use double-quoted bash -c"
    assert re.search(r"pct\s+exec\s+\"\$CTID\"\s+--.*bash\s+-c\s+'", ct_exec_code, flags=re.DOTALL)
    assert '"$APP_DIR" "$BRANCH" "$REPO_URL"' in ct_txt
    assert 'target_dir="$1"' in ct_txt and 'target_branch="$2"' in ct_txt and 'target_repo="$3"' in ct_txt

    # Explicit parameter validation in both ct-elektryk-sep.sh and install.sh
    for var_name in ("CTID", "APP_DIR", "BRANCH", "REPO_URL", "CT_CORES", "CT_RAM", "CT_DISK"):
        assert var_name in ct_txt
    assert "https://" in ct_txt and "https://" in inst_txt
    assert "$BRANCH" in inst_txt and "REPO_URL" in inst_txt

    bash_exe = _find_working_bash()
    if bash_exe is not None:
        for script_name in ("ct-elektryk-sep.sh", "install.sh", "update.sh"):
            res = subprocess.run(
                [bash_exe, "-n", str(lxc_dir / script_name)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
            )
            assert res.returncode == 0, f"bash -n failed for {script_name}: {res.stderr}"


# ============================================================================
# 17. Dependency Pinning & Docker Compose Runtime Hardening
# ============================================================================


def test_requirements_files_use_exact_pins_and_no_windows_runtime_leaks():
    """All entries in requirements.txt and requirements-dev.txt must use exact '==' pins with clean Linux compatibility."""
    for req_file in ("requirements.txt", "requirements-dev.txt"):
        lines = Path(req_file).read_text(encoding="utf-8").splitlines()
        # Hash-pinned files: package lines start at column 0; indented lines are
        # "--hash=" continuations and "#" lines are comments.
        pkgs = [
            ln.strip().rstrip("\\").strip()
            for ln in lines
            if ln.strip() and not ln[0].isspace() and not ln.startswith("#") and not ln.startswith("-r ")
        ]
        assert len(pkgs) > 0, f"{req_file} must declare pinned packages"
        for pkg_spec in pkgs:
            spec_part = pkg_spec.split(";", 1)[0].strip()
            assert "==" in spec_part, f"Unpinned dependency in {req_file}: {pkg_spec}"
            for bad_op in (">=", "<=", "~=", "!="):
                assert bad_op not in spec_part, f"Broad range '{bad_op}' forbidden in {req_file}: {pkg_spec}"
            assert not re.search(r"(?<![=!<>])[<>](?!=)", spec_part), f"Range op forbidden in {req_file}: {pkg_spec}"

    # Platform markers such as "sys_platform != 'win32'" are allowed (uvloop is Linux/macOS only);
    # what must not appear is a Windows-only package in the runtime pin list.
    runtime_names = {
        re.split(r"[=; ]", ln, maxsplit=1)[0].strip().lower()
        for ln in Path("requirements.txt").read_text(encoding="utf-8").splitlines()
        if ln and not ln[0].isspace() and not ln.startswith("#") and not ln.startswith("-r ")
    }
    for win_pkg in ("colorama", "pywin32", "win32"):
        assert win_pkg not in runtime_names, f"Windows-only dependency '{win_pkg}' must not appear in runtime requirements.txt"

    pip_chk = subprocess.run(
        [sys.executable, "-m", "pip", "check"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert pip_chk.returncode == 0, f"pip check failed:\n{pip_chk.stdout}\n{pip_chk.stderr}"


def test_docker_compose_and_dockerfile_runtime_hardening():
    """docker-compose.yml must parse cleanly with full read-only/capability hardening and Dockerfile must set PYTHONDONTWRITEBYTECODE=1."""
    import yaml

    df_txt = Path("Dockerfile").read_text(encoding="utf-8")
    assert "PYTHONDONTWRITEBYTECODE=1" in df_txt

    compose_data = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
    app_svc = compose_data["services"]["app"]
    assert app_svc.get("read_only") is True
    assert "ALL" in (app_svc.get("cap_drop") or [])
    assert "no-new-privileges:true" in (app_svc.get("security_opt") or [])
    tmpfs_entries = app_svc.get("tmpfs") or []
    assert any(
        entry.startswith("/tmp:") and "noexec" in entry and "nosuid" in entry and "nodev" in entry
        for entry in tmpfs_entries
    )
    assert app_svc.get("mem_limit") == "512m"
    assert app_svc.get("pids_limit") == 64
    assert "PYTHONDONTWRITEBYTECODE=1" in (app_svc.get("environment") or [])

    main_txt = Path("backend/main.py").read_text(encoding="utf-8")
    assert "if not STATIC_DIR.exists():" in main_txt
    assert "if not DATA_DIR.exists():" in main_txt


# ============================================================================
# 18. Atomic Session Secret File & SQLite BEGIN IMMEDIATE Transactions
# ============================================================================


def test_atomic_session_secret_creation_cache_race_and_require_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """get_session_secret() must use O_CREAT|O_EXCL (0o600), handle FileExistsError races, cache per path, and enforce REQUIRE_SESSION_SECRET."""
    for var in ("SESSION_SECRET", "REQUIRE_SESSION_SECRET", "SESSION_SECRET_FILE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PROGRESS_DB_PATH", str(tmp_path / "sec_secret.db"))
    auth.clear_session_secret_cache()

    # 1) REQUIRE_SESSION_SECRET=true fails closed if SESSION_SECRET unset or < 32 chars
    monkeypatch.setenv("REQUIRE_SESSION_SECRET", "true")
    with pytest.raises(RuntimeError):
        auth.get_session_secret()
    monkeypatch.setenv("SESSION_SECRET", "too-short")
    with pytest.raises(RuntimeError):
        auth.get_session_secret()
    monkeypatch.setenv("SESSION_SECRET", "x" * 32)
    assert auth.get_session_secret() == "x" * 32

    # 2) File fallback uses os.O_CREAT | os.O_EXCL with 0o600 and caches per resolved path
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.delenv("REQUIRE_SESSION_SECRET", raising=False)
    auth.clear_session_secret_cache()

    open_calls: List[Tuple[str, int, int]] = []
    real_os_open = os.open

    def _spy_os_open(path_arg: str, flags: int, mode: int = 0o777, *args, **kwargs):
        open_calls.append((str(path_arg), flags, mode))
        return real_os_open(path_arg, flags, mode, *args, **kwargs)

    monkeypatch.setattr(os, "open", _spy_os_open)
    s1 = auth.get_session_secret()
    assert len(s1) >= 32
    expected_secret_file = tmp_path / ".session_secret"
    assert expected_secret_file.exists()
    assert any(
        Path(p) == expected_secret_file
        and (flags & os.O_CREAT)
        and (flags & os.O_EXCL)
        and mode == 0o600
        for p, flags, mode in open_calls
    )

    # Cached in memory: even if file is deleted, second call returns cached secret without touching os.open
    open_calls.clear()
    expected_secret_file.unlink()
    s2 = auth.get_session_secret()
    assert s2 == s1
    assert open_calls == []

    # 3) FileExistsError race fallback reads existing file created by competing worker
    race_file = tmp_path / "custom_race.secret"
    monkeypatch.setenv("SESSION_SECRET_FILE", str(race_file))
    auth.clear_session_secret_cache()
    race_secret = "competing-worker-secret-value-at-least-32-chars"

    def _racing_os_open(path_arg: str, flags: int, mode: int = 0o777, *args, **kwargs):
        if Path(path_arg) == race_file:
            race_file.write_text(race_secret, encoding="utf-8")
            raise FileExistsError(path_arg)
        return real_os_open(path_arg, flags, mode, *args, **kwargs)

    monkeypatch.setattr(os, "open", _racing_os_open)
    assert auth.get_session_secret() == race_secret
    auth.clear_session_secret_cache()


def test_sqlite_begin_immediate_and_concurrent_mutations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify PRAGMA busy_timeout = 5000 + BEGIN IMMEDIATE prevents lost updates across concurrent threads."""
    db_src = Path("backend/database.py").read_text(encoding="utf-8")
    assert "PRAGMA busy_timeout = 5000;" in db_src
    assert "BEGIN IMMEDIATE;" in db_src
    assert "isolation_level=isolation_level" in db_src

    db_path = tmp_path / "concurrent_tx.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    database.init_db()
    database.upsert_google_user(sub="conc-1", email="conc@example.com", name="Concurrent User")

    def _worker_answer(idx: int) -> None:
        database.record_learn_answer(
            question_id=str(idx),
            selected_option="A",
            is_correct=(idx % 2 == 0),
            category="Wyłączniki RCD",
            session_id="google:conc-1",
        )

    def _worker_session(idx: int) -> None:
        database.create_auth_session(
            jti_hash=f"hash-{idx:03d}",
            user_id="google:conc-1",
            expires_at=int(time.time()) + 3600,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_worker_answer, i) for i in range(1, 21)]
        futs += [pool.submit(_worker_session, i) for i in range(1, 11)]
        for fut in futs:
            fut.result()

    final_state = database.get_session(session_id="google:conc-1")
    assert final_state["stats"]["totalAnswered"] == 20
    assert final_state["stats"]["totalCorrect"] == 10
    assert len(final_state["learn_state"]["answeredMap"]) == 20
    assert len(final_state["mistakes"]) == 10

    with sqlite3.connect(str(db_path)) as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM auth_sessions WHERE user_id = ?",
            ("google:conc-1",),
        ).fetchone()[0]
        assert cnt == 10


# ============================================================================
# 19. Self-Hosted Fonts, Tightened CSP (form-action), & Error/Config Hygiene
# ============================================================================


def test_self_hosted_fonts_and_tightened_csp():
    """Verify fonts are self-hosted with woff2 assets and CSP locks style-src/font-src/form-action to 'self'."""
    resp = client.get("/")
    assert resp.status_code == 200
    csp = resp.headers.get("Content-Security-Policy", "")
    assert csp == CSP_POLICY

    assert "fonts.googleapis.com" not in csp
    assert "fonts.gstatic.com" not in csp

    style_src = re.search(r"style-src\s+([^;]+)", csp)
    font_src = re.search(r"font-src\s+([^;]+)", csp)
    form_action = re.search(r"form-action\s+([^;]+)", csp)
    assert style_src and style_src.group(1).strip() == "'self'", csp
    assert font_src and font_src.group(1).strip() == "'self'", csp
    assert form_action and form_action.group(1).strip() == "'self'", csp

    style_css = Path("static/style.css").read_text(encoding="utf-8")
    index_html = Path("static/index.html").read_text(encoding="utf-8")

    for forbidden in ("fonts.googleapis.com", "fonts.gstatic.com", "http://", "https://"):
        assert forbidden not in style_css, f"External reference '{forbidden}' found in static/style.css"

    # Every stylesheet/script reference in index.html must be local /static/
    for tag in re.findall(r"<(?:link|script)\b[^>]*>", index_html, flags=re.IGNORECASE):
        assert "fonts.googleapis.com" not in tag
        assert "fonts.gstatic.com" not in tag
        assert "http://" not in tag and "https://" not in tag

    font_urls = sorted(set(re.findall(r"url\(['\"]?(/static/fonts/[^'\")\s]+)['\"]?\)", style_css)))
    assert len(font_urls) >= 4, f"Expected local /static/fonts/*.woff2 @font-face rules, found: {font_urls}"
    assert any("latin-ext" in u for u in font_urls), "Expected latin-ext subset for Polish diacritics"
    assert any(u.endswith("-latin.woff2") for u in font_urls), "Expected latin subset font file"

    for font_url in font_urls:
        local_file = Path(font_url.lstrip("/"))
        assert local_file.exists(), f"Missing bundled font file: {local_file}"
        raw = local_file.read_bytes()
        assert len(raw) > 1024 and raw[:4] == b"wOF2", f"Invalid WOFF2 file: {local_file}"
        font_resp = client.get(font_url)
        assert font_resp.status_code == 200, f"Font route failed ({font_resp.status_code}): {font_url}"


def test_no_config_env_path_or_validation_schema_leakage(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    """Ensure client UI, HTTP error responses, and 422 validation errors do not leak config vars, paths, or Pydantic internals."""
    sensitive_tokens = (
        ".env",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "ADMIN_EMAILS",
        "ALLOWED_EMAILS",
        "progress.db",
    )

    for static_rel in ("static/index.html", "static/app.js", "static/style.css"):
        txt = Path(static_rel).read_text(encoding="utf-8")
        for token in sensitive_tokens:
            assert token not in txt, f"Disclosed internal token '{token}' in {static_rel}"

    # 1) Unconfigured Google OAuth 503 hides env var names
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    oauth_503 = client.get("/api/auth/google/login", follow_redirects=False)
    assert oauth_503.status_code == 503
    for token in sensitive_tokens:
        assert token not in oauth_503.text

    # 2) Non-admin 403 on admin endpoint hides ADMIN_EMAILS and .env
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.com")
    monkeypatch.setenv("ALLOWED_EMAILS", "user@example.com")
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-32-chars-minimum!!")

    with TestClient(app, base_url="https://testserver") as regular_c:
        _oauth_login_in_sec_test(
            regular_c,
            monkeypatch,
            sub="non-admin-403",
            email="user@example.com",
            name="Regular User",
        )
        adm_403 = regular_c.get("/api/admin/users")
        assert adm_403.status_code == 403
        for token in sensitive_tokens:
            assert token not in adm_403.text

        # 3) FastAPI RequestValidationError handler returns generic 422 JSON + security headers
        bad_query = regular_c.get("/api/exam?scope=E&count=not_an_integer")
        assert bad_query.status_code == 422
        assert bad_query.json() == {"detail": "Nieprawidłowe dane żądania."}
        assert "Content-Security-Policy" in bad_query.headers

        csrf_hdr = {auth.CSRF_HEADER_NAME: regular_c.cookies.get(auth.CSRF_COOKIE_NAME)}
        bad_body = regular_c.put(
            "/api/session/learn-position",
            json={"scope": 12345, "index": "invalid-int"},
            headers=csrf_hdr,
        )
        assert bad_body.status_code == 422
        assert bad_body.json() == {"detail": "Nieprawidłowe dane żądania."}
        assert "loc" not in bad_body.text
        assert "type" not in bad_body.text
        assert "Content-Security-Policy" in bad_body.headers


# ============================================================================
# 20. Avatar URL Validation, window.app Removal, auth_error Allowlist & Local Bind
# ============================================================================


def test_avatar_url_sanitization_backend_and_oauth_flow(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    """Ensure sanitize_avatar_url(), OAuth exchange, DB upsert/reads, and /api/auth/me reject non-HTTPS avatar URLs."""
    valid_url = "https://lh3.googleusercontent.com/a/ACg8ocK12345=s96-c"
    assert auth.sanitize_avatar_url(valid_url) == valid_url
    assert auth.sanitize_avatar_url(f"  HTTPS://lh3.googleusercontent.com/a/abc  ") == "https://lh3.googleusercontent.com/a/abc"

    bad_urls = [
        None,
        "",
        "   ",
        "http://lh3.googleusercontent.com/a/avatar.png",
        "javascript:alert(1)",
        "data:image/svg+xml,<svg onload=alert(1)>",
        "https:///missing-host",
        "https://user:pass@example.com/a.png",
        "https://example.com/a b.png",
        "https://example.com/a\nb.png",
        "https://example.com/\\evil.png",
        "https://[::1",
        "https://example.com:99999/avatar.png",
        "https://example.com/" + ("a" * 2040),
    ]
    for bad in bad_urls:
        assert auth.sanitize_avatar_url(bad) == "", f"Expected rejected avatar URL for {bad!r}"

    # upsert_google_user rejects unsafe picture and persists None; legacy unsafe DB rows are sanitized on read
    u_bad = database.upsert_google_user(
        sub="pic-bad",
        email="badpic@example.com",
        name="Bad Pic",
        picture="javascript:alert(1)",
    )
    assert u_bad["picture"] is None
    assert database.get_user_by_id("google:pic-bad")["picture"] is None

    u_ok = database.upsert_google_user(
        sub="pic-ok",
        email="okpic@example.com",
        name="Ok Pic",
        picture=valid_url,
    )
    assert u_ok["picture"] == valid_url

    # Inject a legacy non-HTTPS row directly into SQLite and verify backend refuses to serve it via /api/auth/me
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("ALLOWED_EMAILS", "oauthpic@example.com")
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-32-chars-minimum!!")

    class _MockResp:
        def __init__(self, status_code: int, payload: Dict[str, Any]):
            self.status_code = status_code
            self._payload = payload

        def json(self) -> Dict[str, Any]:
            return self._payload

    class _EvilAvatarClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, data: Dict[str, Any] = None, **kwargs):
            return _MockResp(200, {"access_token": "tok-evil-pic"})

        async def get(self, url: str, headers: Dict[str, str] = None, **kwargs):
            return _MockResp(
                200,
                {
                    "sub": "evil-pic-sub",
                    "email": "oauthpic@example.com",
                    "email_verified": True,
                    "name": "Evil Pic",
                    "picture": "javascript:alert(document.cookie)",
                },
            )

    monkeypatch.setattr(auth.httpx, "AsyncClient", _EvilAvatarClient)
    with TestClient(app, base_url="https://testserver") as c:
        login_r = c.get("/api/auth/google/login", follow_redirects=False)
        assert login_r.status_code == 302
        state = parse_qs(urlparse(login_r.headers["location"]).query)["state"][0]
        cb_r = c.get(f"/api/auth/google/callback?code=code-evil&state={state}", follow_redirects=False)
        assert cb_r.status_code == 302
        assert cb_r.headers["location"] == "/"

        me_r = c.get("/api/auth/me")
        assert me_r.status_code == 200
        assert me_r.json()["user"]["picture"] is None

        # Simulate pre-existing legacy row with unsafe picture -> /api/auth/me must still return None
        with sqlite3.connect(str(isolated_db)) as conn:
            conn.execute(
                "UPDATE users SET picture = ? WHERE user_id = ?",
                ("http://insecure.example.com/a.png", "google:evil-pic-sub"),
            )
            conn.commit()
        me_legacy = c.get("/api/auth/me")
        assert me_legacy.status_code == 200
        assert me_legacy.json()["user"]["picture"] is None

        # Callback error code redirect uses allowlist
        phish_r = c.get("/api/auth/google/callback?error=Kliknij_tutaj_phishing", follow_redirects=False)
        assert phish_r.status_code == 302
        assert phish_r.headers["location"] == "/?auth_error=oauth_failed"
        denied_r = c.get("/api/auth/google/callback?error=access_denied", follow_redirects=False)
        assert denied_r.status_code == 302
        assert denied_r.headers["location"] == "/?auth_error=access_denied"


def test_frontend_window_app_encapsulation_avatar_and_auth_error_allowlist():
    """Verify static/app.js does not assign window.app, rejects non-HTTPS avatars, and uses an auth_error allowlist."""
    app_js = Path("static/app.js").read_text(encoding="utf-8")
    assert "window.app" not in app_js

    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js not installed; skipped live ES module execution")

    node_script = r"""
import assert from 'node:assert/strict';

const store = new Map();
const elements = new Map();
function makeEl(id) {
  const attrs = new Map();
  const classes = new Set();
  const el = {
    id,
    textContent: '',
    title: '',
    src: '',
    classList: {
      add: (...c) => c.forEach(x => classes.add(x)),
      remove: (...c) => c.forEach(x => classes.delete(x)),
      toggle: (c, force) => (force === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (force ? classes.add(c) : classes.delete(c))),
      contains: c => classes.has(c),
    },
    setAttribute: (k, v) => attrs.set(k, String(v)),
    removeAttribute: k => { attrs.delete(k); if (k === 'src') el.src = ''; },
    hasAttribute: k => attrs.has(k) || (k === 'src' && Boolean(el.src)),
    addEventListener() {},
  };
  return el;
}
['auth-user-menu', 'auth-user-avatar', 'auth-user-initials', 'auth-user-label'].forEach(id => elements.set(id, makeEl(id)));

let currentSearch = '';
globalThis.window = {
  localStorage: {
    get length() { return store.size; },
    key: i => Array.from(store.keys())[i] ?? null,
    getItem: k => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(String(k), String(v)),
    removeItem: k => store.delete(String(k)),
    clear: () => store.clear(),
  },
  location: { get search() { return currentSearch; }, pathname: '/', hash: '' },
  history: { replaceState() {} },
  matchMedia: () => ({ matches: false }),
  addEventListener() {},
};
globalThis.document = {
  title: 'Test',
  documentElement: { classList: { add() {}, remove() {}, toggle() { return true; } } },
  getElementById: id => elements.get(id) ?? null,
  querySelectorAll: () => [],
  addEventListener() {},
};

const { app, sanitizeAvatarUrl } = await import('./static/app.js');
assert.equal(globalThis.window.app, undefined);

// 1) sanitizeAvatarUrl validation
assert.equal(sanitizeAvatarUrl('https://lh3.googleusercontent.com/a/valid'), 'https://lh3.googleusercontent.com/a/valid');
for (const bad of [
  'javascript:alert(1)',
  'data:image/png;base64,AA==',
  'http://example.com/a.png',
  'https://user:pass@example.com/a.png',
  'https://example.com/a b.png',
  'not a url',
  'https://example.com/' + 'a'.repeat(2040),
]) {
  assert.equal(sanitizeAvatarUrl(bad), '', `Expected empty for ${bad}`);
}

// 2) renderAuthHeaderUI drops malicious avatar URL and only renders valid https://
app.authState = { authenticated: true, auth_required: true, google_enabled: true, user: { id: 'u1', email: 'u1@example.com', name: 'Jan Kowalski', picture: 'javascript:alert(1)' } };
app.renderAuthHeaderUI();
assert.equal(elements.get('auth-user-avatar').src, '');
assert.equal(elements.get('auth-user-avatar').classList.contains('hidden'), true);
assert.equal(elements.get('auth-user-initials').classList.contains('hidden'), false);

app.authState.user.picture = 'https://lh3.googleusercontent.com/a/ok';
app.renderAuthHeaderUI();
assert.equal(elements.get('auth-user-avatar').src, 'https://lh3.googleusercontent.com/a/ok');
assert.equal(elements.get('auth-user-avatar').classList.contains('hidden'), false);
assert.equal(elements.get('auth-user-initials').classList.contains('hidden'), true);

// 3) consumeAuthErrorFromUrl uses strict allowlist & safe generic fallback
currentSearch = '?auth_error=access_denied';
assert.equal(app.consumeAuthErrorFromUrl(), 'Logowanie przez Google zostało anulowane.');

currentSearch = '?auth_error=TwojeKontoZablokowaneWyslijSMS';
const unknownMsg = app.consumeAuthErrorFromUrl();
assert.ok(unknownMsg && !unknownMsg.includes('TwojeKontoZablokowaneWyslijSMS'));

currentSearch = '?auth_error=toString';
const protoMsg = app.consumeAuthErrorFromUrl();
assert.equal(typeof protoMsg, 'string');
assert.equal(protoMsg, unknownMsg);

console.log('JS_ENCAPSULATION_AVATAR_AUTHERR_OK');
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "JS_ENCAPSULATION_AVATAR_AUTHERR_OK" in proc.stdout


def test_local_run_scripts_bind_localhost_by_default():
    """Verify run_app.sh and run_app.bat default to 127.0.0.1 while supporting HOST/BIND_HOST overrides."""
    sh_txt = Path("run_app.sh").read_text(encoding="utf-8")
    bat_txt = Path("run_app.bat").read_text(encoding="utf-8")
    readme_txt = Path("README.md").read_text(encoding="utf-8")

    for name, txt in (("run_app.sh", sh_txt), ("run_app.bat", bat_txt)):
        assert "127.0.0.1" in txt, f"{name} must bind 127.0.0.1 by default"
        assert "0.0.0.0" not in txt, f"{name} must not default to 0.0.0.0"
        assert "BIND_HOST" in txt and "HOST" in txt, f"{name} should allow HOST/BIND_HOST override"

    assert "--host 0.0.0.0" not in readme_txt
    assert "--host 127.0.0.1 --port 8080" in readme_txt

    bash_bin = shutil.which("bash") or (
        r"C:\Program Files\Git\bin\bash.exe" if Path(r"C:\Program Files\Git\bin\bash.exe").exists() else None
    )
    if bash_bin:
        chk = subprocess.run([bash_bin, "-n", "run_app.sh"], capture_output=True, text=True, timeout=15)
        assert chk.returncode == 0, f"bash -n run_app.sh failed:\n{chk.stderr}"


# ============================================================================
# 21. Final Security Coverage Sweep (Admin RBAC/CSRF, no-store, Assets, Bounds)
# ============================================================================


def test_admin_rbac_enforced_with_csrf_and_404_for_missing_targets(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    """Non-admin authenticated user with valid CSRF gets 403 on all /api/admin/* routes; admin gets 404 on unknown targets."""
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("ALLOWED_EMAILS", "regular@example.com,admin@example.com")
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-32-chars-minimum!!")

    with TestClient(app, base_url="https://testserver") as regular_c, TestClient(app, base_url="https://testserver") as admin_c:
        _oauth_login_in_sec_test(
            regular_c, monkeypatch, sub="rbac-reg", email="regular@example.com", name="Regular"
        )
        _oauth_login_in_sec_test(
            admin_c, monkeypatch, sub="rbac-adm", email="admin@example.com", name="Admin"
        )

        # Regular user has valid CSRF header attached, yet every /api/admin/* endpoint must return 403
        assert regular_c.get("/api/admin/users").status_code == 403
        assert regular_c.post("/api/admin/users/google:missing/reset").status_code == 403
        assert regular_c.delete("/api/admin/users/google:missing").status_code == 403

        # Admin user gets 200 on list and 404 on nonexistent targets
        assert admin_c.get("/api/admin/users").status_code == 200
        assert admin_c.post("/api/admin/users/google:does-not-exist/reset").status_code == 404
        assert admin_c.delete("/api/admin/users/google:does-not-exist").status_code == 404


def test_security_headers_no_store_and_all_static_assets_served(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify no-store & security headers on /api/auth/*, /api/session/*, /api/admin/* and 200 serving of all referenced static assets."""
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("ALLOWED_EMAILS", "admin@example.com")
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-32-chars-minimum!!")

    with TestClient(app, base_url="https://testserver") as admin_c:
        _oauth_login_in_sec_test(
            admin_c, monkeypatch, sub="hdr-adm", email="admin@example.com", name="Hdr Admin"
        )

        for api_path in ("/api/auth/me", "/api/session", "/api/admin/users"):
            r = admin_c.get(api_path)
            assert r.status_code == 200, f"Unexpected {r.status_code} for {api_path}"
            cc = r.headers.get("Cache-Control", "")
            assert "no-store" in cc and "no-cache" in cc, f"Missing no-store Cache-Control on {api_path}: {cc}"
            assert r.headers.get("Pragma") == "no-cache"
            assert r.headers.get("X-Content-Type-Options") == "nosniff"
            assert r.headers.get("X-Frame-Options") == "DENY"
            assert r.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
            assert "Content-Security-Policy" in r.headers

        index_html = Path("static/index.html").read_text(encoding="utf-8")
        style_css = Path("static/style.css").read_text(encoding="utf-8")

        referenced_assets = sorted(
            set(
                re.findall(r"""(?:href|src)=["'](/static/[^"']+)["']""", index_html)
                + re.findall(r"""url\(['"]?(/static/fonts/[^'")\s]+)['"]?\)""", style_css)
            )
        )
        assert len(referenced_assets) >= 7
        for asset_url in referenced_assets:
            assert Path(asset_url.lstrip("/")).exists(), f"Missing static asset on disk: {asset_url}"
            asset_resp = admin_c.get(asset_url)
            assert asset_resp.status_code == 200, f"Static asset {asset_url} returned {asset_resp.status_code}"
            assert "max-age=3600" in asset_resp.headers.get("Cache-Control", "")
            assert asset_resp.headers.get("X-Content-Type-Options") == "nosniff"


def test_demo_endpoint_count_bounds_validation():
    """Verify /api/demo enforces safe count bounds (3..8) and returns generic 422 on invalid/out-of-range inputs."""
    ok_resp = client.get("/api/demo?count=5")
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["total"] == 5
    assert len(body["questions"]) == 5

    for bad_count in ("999", "2", "0", "-5", "abc"):
        r = client.get(f"/api/demo?count={bad_count}")
        assert r.status_code == 422, f"Expected 422 for /api/demo?count={bad_count}, got {r.status_code}"
        assert r.json() == {"detail": "Nieprawidłowe dane żądania."}


def test_requirements_entries_are_hash_pinned_for_require_hashes_installs():
    """Every pinned package in requirements*.txt must carry sha256 hashes (installs use --require-hashes)."""
    for req_file in ("requirements.txt", "requirements-dev.txt"):
        lines = Path(req_file).read_text(encoding="utf-8").splitlines()
        entries = []
        current = None
        for ln in lines:
            if not ln.strip() or ln.startswith("#") or ln.startswith("-r "):
                continue
            if not ln[0].isspace():
                current = {"spec": ln, "hashes": 0}
                entries.append(current)
            elif ln.strip().startswith("--hash=sha256:") and current is not None:
                current["hashes"] += 1
        assert entries, f"{req_file} must declare pinned packages"
        for entry in entries:
            assert entry["hashes"] >= 1, f"Missing --hash entries in {req_file}: {entry['spec']}"
