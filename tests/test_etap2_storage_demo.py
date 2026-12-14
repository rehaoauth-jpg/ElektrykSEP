import shutil
import subprocess
from pathlib import Path

import pytest


def _require_node() -> str:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js not installed; skipped JS behavioral verification")
    return node_bin


def test_etap2_js_syntax_storage_and_demo():
    """Verify node --check passes on static/js/storage.js and static/js/views/demo.js."""
    node_bin = _require_node()
    for js_file in ("static/js/storage.js", "static/js/views/demo.js"):
        assert Path(js_file).is_file(), f"Missing {js_file}"
        chk = subprocess.run(
            [node_bin, "--check", js_file],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert chk.returncode == 0, f"node --check failed for {js_file}:\n{chk.stderr}"


def test_etap2_storage_http_status_abort_and_logout_behavior():
    """Verify #15 (403 CSRF refresh+retry, 429/5xx != offline, AbortError status restore) and #13 (logout)."""
    node_bin = _require_node()

    node_script = r"""
import assert from 'node:assert/strict';

let cookieJar = 'elektryk_csrf=initial-csrf-token';
globalThis.window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {}, length: 0, key: () => null },
  location: { search: '', pathname: '/', hash: '' },
};
globalThis.document = {
  get cookie() { return cookieJar; },
};

let fetchHandler = async () => ({ ok: true, status: 200, json: async () => ({}) });
globalThis.fetch = (url, opts = {}) => fetchHandler(url, opts);

const { createSessionApi } = await import('./static/js/storage.js');

// 1) 403 on mutation -> refreshes CSRF via /api/auth/me and retries ONCE with refreshed token -> 'synced'
{
  const statuses = [];
  const calls = [];
  cookieJar = 'elektryk_csrf=stale-token';
  fetchHandler = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', csrf: opts.headers?.['X-CSRF-Token'] });
    if (url === '/api/auth/me') {
      cookieJar = 'elektryk_csrf=fresh-token-123';
      return { ok: true, status: 200, json: async () => ({ authenticated: true }) };
    }
    if (url === '/api/session/theme') {
      if (opts.headers?.['X-CSRF-Token'] === 'stale-token') {
        return { ok: false, status: 403, json: async () => ({ detail: 'CSRF invalid' }) };
      }
      if (opts.headers?.['X-CSRF-Token'] === 'fresh-token-123') {
        return { ok: true, status: 200, json: async () => ({ theme: 'dark' }) };
      }
    }
    return { ok: false, status: 500, json: async () => ({}) };
  };

  const api = createSessionApi({ onSyncStatusChange: (s) => statuses.push(s) });
  const res = await api.updateTheme('dark');
  assert.deepEqual(res, { theme: 'dark' });
  assert.deepEqual(statuses, ['saving', 'synced']);
  assert.deepEqual(calls, [
    { url: '/api/session/theme', method: 'PUT', csrf: 'stale-token' },
    { url: '/api/auth/me', method: 'GET', csrf: undefined },
    { url: '/api/session/theme', method: 'PUT', csrf: 'fresh-token-123' },
  ]);
}

// 2) Persistent 403 after single retry -> surfaces 'error' (NOT 'offline') and returns null
{
  const statuses = [];
  const calls = [];
  cookieJar = 'elektryk_csrf=bad-token';
  fetchHandler = async (url, opts = {}) => {
    calls.push(url);
    if (url === '/api/auth/me') {
      cookieJar = 'elektryk_csrf=still-bad-token';
      return { ok: true, status: 200, json: async () => ({ authenticated: true }) };
    }
    return { ok: false, status: 403, json: async () => ({ detail: 'Forbidden' }) };
  };

  const api = createSessionApi({ onSyncStatusChange: (s) => statuses.push(s) });
  const res = await api.updateTheme('light');
  assert.equal(res, null);
  assert.deepEqual(statuses, ['saving', 'error']);
  assert.ok(!statuses.includes('offline'), '403 must never be classified as offline');
  assert.deepEqual(calls, ['/api/session/theme', '/api/auth/me', '/api/session/theme']);
}

// 3) 429 and 5xx -> surface 'error' (NOT 'offline')
for (const statusCode of [429, 500, 502, 503]) {
  const statuses = [];
  fetchHandler = async () => ({ ok: false, status: statusCode, json: async () => ({}) });
  const api = createSessionApi({ onSyncStatusChange: (s) => statuses.push(s) });
  const res = await api.postLearnAnswer({ questionId: '1', selectedOption: 'A' });
  assert.equal(res, null);
  assert.deepEqual(statuses, ['saving', 'error'], `HTTP ${statusCode} must map to error`);
  assert.ok(!statuses.includes('offline'), `HTTP ${statusCode} must not map to offline`);
}

// 4) Genuine network error -> surfaces 'offline'
{
  const statuses = [];
  fetchHandler = async () => {
    throw new TypeError('Failed to fetch');
  };
  const api = createSessionApi({ onSyncStatusChange: (s) => statuses.push(s) });
  const res = await api.clearMistakes();
  assert.equal(res, null);
  assert.deepEqual(statuses, ['saving', 'offline']);
}

// 5) AbortError -> does NOT stay stuck on 'saving', restores idle 'synced' (or previous non-saving status)
{
  const statuses = [];
  fetchHandler = async (_url, opts = {}) => {
    return new Promise((_resolve, reject) => {
      opts.signal.addEventListener('abort', () => {
        const err = new Error('The operation was aborted');
        err.name = 'AbortError';
        reject(err);
      });
    });
  };
  const api = createSessionApi({ onSyncStatusChange: (s) => statuses.push(s) });
  const p = api.syncActiveExam({ examId: 'e1' });
  // Wait a microtask so requestJson enters 'saving' and awaits fetch
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(statuses[statuses.length - 1], 'saving');
  api.bumpExamGeneration();
  const res = await p;
  assert.equal(res, null);
  assert.deepEqual(statuses, ['saving', 'synced']);
}

// 6) AbortError after a previous 'error' status restores 'error', and superseded getSession() resolves cleanly
{
  const statuses = [];
  let callNum = 0;
  fetchHandler = async (_url, opts = {}) => {
    callNum += 1;
    if (callNum === 1) {
      return new Promise((_resolve, reject) => {
        opts.signal.addEventListener('abort', () => {
          const err = new Error('Aborted');
          err.name = 'AbortError';
          reject(err);
        });
      });
    }
    return { ok: true, status: 200, json: async () => ({ session_id: 'default' }) };
  };
  const api = createSessionApi({ onSyncStatusChange: (s) => statuses.push(s) });
  const p1 = api.getSession();
  await new Promise((r) => setTimeout(r, 10));
  const p2 = api.getSession(); // aborts p1 while p2 is in-flight
  const [r1, r2] = await Promise.all([p1, p2]);
  assert.equal(r1, null);
  assert.deepEqual(r2, { session_id: 'default' });
  assert.equal(statuses[statuses.length - 1], 'synced');

  const statuses2 = [];
  let failOnce = true;
  fetchHandler = async () => {
    if (failOnce) {
      failOnce = false;
      return { ok: false, status: 503, json: async () => ({}) };
    }
    const err = new Error('Aborted');
    err.name = 'AbortError';
    throw err;
  };
  const api2 = createSessionApi({ onSyncStatusChange: (s) => statuses2.push(s) });
  await api2.updateTheme('light'); // -> saving, error
  const abortedRes = await api2.getSession(); // -> saving, error
  assert.equal(abortedRes, null);
  assert.deepEqual(statuses2, ['saving', 'error', 'saving', 'error']);
}

// 7) logout() behavior (#13):
// 7a) 200 OK -> true
{
  fetchHandler = async (url, opts = {}) => {
    assert.equal(url, '/api/auth/logout');
    assert.equal(opts.method, 'POST');
    return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
  };
  const api = createSessionApi({});
  assert.equal(await api.logout(), true);
}

// 7b) 403 -> refreshes CSRF via getAuthMe() and retries once -> true if retry 200
{
  const calls = [];
  cookieJar = 'elektryk_csrf=old-logout-csrf';
  fetchHandler = async (url, opts = {}) => {
    calls.push({ url, csrf: opts.headers?.['X-CSRF-Token'] });
    if (url === '/api/auth/me') {
      cookieJar = 'elektryk_csrf=new-logout-csrf';
      return { ok: true, status: 200, json: async () => ({ authenticated: true }) };
    }
    if (url === '/api/auth/logout') {
      if (opts.headers?.['X-CSRF-Token'] === 'old-logout-csrf') {
        return { ok: false, status: 403, json: async () => ({ detail: 'CSRF' }) };
      }
      return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    }
    return { ok: false, status: 500, json: async () => ({}) };
  };
  const api = createSessionApi({});
  assert.equal(await api.logout(), true);
  assert.deepEqual(calls, [
    { url: '/api/auth/logout', csrf: 'old-logout-csrf' },
    { url: '/api/auth/me', csrf: undefined },
    { url: '/api/auth/logout', csrf: 'new-logout-csrf' },
  ]);
}

// 7c) 403 after retry, 429, 500, and network error -> all return false
{
  const api = createSessionApi({});
  for (const statusCode of [403, 429, 500, 503]) {
    fetchHandler = async (url) => {
      if (url === '/api/auth/me') {
        return { ok: true, status: 200, json: async () => ({ authenticated: true }) };
      }
      return { ok: false, status: statusCode, json: async () => ({}) };
    };
    assert.equal(await api.logout(), false, `logout() must return false on HTTP ${statusCode}`);
  }
  fetchHandler = async () => {
    throw new TypeError('Network down');
  };
  assert.equal(await api.logout(), false, 'logout() must return false on network failure');
}

console.log('JS_STORAGE_ETAP2_OK');
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node storage test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "JS_STORAGE_ETAP2_OK" in proc.stdout


def test_etap2_demo_view_resets_banners_on_loading_and_error():
    """Verify #16: renderDemoView() resets summary banner, score pill, and progress bar before loading/error early returns."""
    node_bin = _require_node()

    node_script = r"""
import assert from 'node:assert/strict';

function makeEl(id, initialClasses = []) {
  const classes = new Set(initialClasses);
  return {
    id,
    innerHTML: '',
    textContent: '',
    disabled: false,
    style: { width: '' },
    classList: {
      add: (...c) => c.forEach(x => classes.add(x)),
      remove: (...c) => c.forEach(x => classes.delete(x)),
      toggle: (c, force) => (
        force === undefined
          ? (classes.has(c) ? classes.delete(c) : classes.add(c))
          : (force ? classes.add(c) : classes.delete(c))
      ),
      contains: c => classes.has(c),
    },
  };
}

const elements = new Map([
  ['demo-card-container', makeEl('demo-card-container')],
  ['demo-progress-counter', makeEl('demo-progress-counter')],
  ['demo-progress-bar', makeEl('demo-progress-bar')],
  ['demo-score-pill', makeEl('demo-score-pill')],
  ['demo-btn-prev', makeEl('demo-btn-prev')],
  ['demo-btn-next', makeEl('demo-btn-next')],
  ['demo-summary-banner', makeEl('demo-summary-banner', ['hidden'])],
  ['demo-summary-score', makeEl('demo-summary-score')],
  ['btn-demo-summary-login', makeEl('btn-demo-summary-login')],
]);

globalThis.window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  lucide: { createIcons() {} },
};
globalThis.document = {
  getElementById: (id) => elements.get(id) ?? null,
};

const { renderDemoView } = await import('./static/js/views/demo.js');

const sampleQuestions = [
  {
    id: 'q1',
    scope: 'E',
    category: 'Pomiary',
    question: 'Pytanie 1?',
    options: [
      { id: 'A', text: 'Odp A' },
      { id: 'B', text: 'Odp B' },
    ],
    correct_option_id: 'A',
    explanation: 'Wyjaśnienie 1',
  },
  {
    id: 'q2',
    scope: 'D',
    category: 'Ochrona',
    question: 'Pytanie 2?',
    options: [
      { id: 'A', text: 'Odp A' },
      { id: 'B', text: 'Odp B' },
    ],
    correct_option_id: 'B',
    explanation: 'Wyjaśnienie 2',
  },
];

// 1) Complete a demo set so summary banner, score pill, and progress bar are populated
renderDemoView({
  questions: sampleQuestions,
  currentIndex: 1,
  answers: {
    q1: { selectedOption: 'A', isCorrect: true },
    q2: { selectedOption: 'B', isCorrect: true },
  },
  loading: false,
  error: null,
}, true);

assert.equal(elements.get('demo-summary-banner').classList.contains('hidden'), false);
assert.equal(elements.get('demo-summary-score').textContent, '2 / 2');
assert.equal(elements.get('demo-score-pill').textContent, 'Wynik demo: 2/2');
assert.equal(elements.get('demo-progress-bar').style.width, '100%');
assert.equal(elements.get('demo-progress-counter').textContent, 'Pytanie demo 2 z 2');

// 2) Reload demo -> loading: true must immediately hide summary banner and reset score & progress bar
renderDemoView({
  questions: sampleQuestions,
  currentIndex: 0,
  answers: {},
  loading: true,
  error: null,
}, true);

assert.equal(elements.get('demo-summary-banner').classList.contains('hidden'), true);
assert.equal(elements.get('demo-summary-score').textContent, '0 / 0');
assert.equal(elements.get('demo-score-pill').textContent, 'Wynik demo: 0/0');
assert.equal(elements.get('demo-progress-bar').style.width, '0%');
assert.equal(elements.get('demo-btn-prev').disabled, true);
assert.equal(elements.get('demo-btn-next').disabled, true);
assert.ok(elements.get('demo-card-container').innerHTML.includes('Ładowanie pytań trybu demo'));

// 3) Simulate stale DOM + error state -> error early return must also leave summary banner hidden & progress/score reset
elements.get('demo-summary-banner').classList.remove('hidden');
elements.get('demo-summary-score').textContent = '2 / 2';
elements.get('demo-score-pill').textContent = 'Wynik demo: 2/2';
elements.get('demo-progress-bar').style.width = '100%';
elements.get('demo-btn-prev').disabled = false;
elements.get('demo-btn-next').disabled = false;

renderDemoView({
  questions: sampleQuestions,
  currentIndex: 0,
  answers: {},
  loading: false,
  error: 'Błąd połączenia <script>',
}, true);

assert.equal(elements.get('demo-summary-banner').classList.contains('hidden'), true);
assert.equal(elements.get('demo-summary-score').textContent, '0 / 0');
assert.equal(elements.get('demo-score-pill').textContent, 'Wynik demo: 0/0');
assert.equal(elements.get('demo-progress-bar').style.width, '0%');
assert.equal(elements.get('demo-btn-prev').disabled, true);
assert.equal(elements.get('demo-btn-next').disabled, true);
assert.ok(elements.get('demo-card-container').innerHTML.includes('Błąd połączenia &lt;script&gt;'));

console.log('JS_DEMO_ETAP2_OK');
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node demo test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "JS_DEMO_ETAP2_OK" in proc.stdout
