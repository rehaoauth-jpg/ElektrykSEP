"""Regression and unit tests for Etap 2 fixes in static/app.js (#11, #12, #13, #14, #15, #17, #18)."""

import shutil
import subprocess
from pathlib import Path

import pytest


def _require_node() -> str:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js not installed; skipped JS unit tests")
    return node_bin


def _run_node_module(script_body: str, expected_marker: str) -> None:
    node_bin = _require_node()
    harness = r"""
import assert from 'node:assert/strict';

function createClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (...cls) => cls.forEach(c => set.add(c)),
    remove: (...cls) => cls.forEach(c => set.delete(c)),
    toggle: (c, force) => {
      if (force === undefined) {
        if (set.has(c)) { set.delete(c); return false; }
        set.add(c); return true;
      }
      if (force) { set.add(c); return true; }
      set.delete(c); return false;
    },
    contains: (c) => set.has(c),
    toArray: () => Array.from(set),
  };
}

function makeEl(id, { tagName = 'DIV', classes = [], attrs = {}, role = null, parentElement = null } = {}) {
  const attrMap = new Map(Object.entries(attrs));
  if (role) attrMap.set('role', role);
  const children = [];
  const el = {
    id,
    tagName,
    textContent: '',
    innerHTML: '',
    value: '',
    title: '',
    src: '',
    disabled: false,
    checked: false,
    hidden: false,
    isContentEditable: false,
    dataset: {},
    style: {},
    children,
    parentElement,
    parentNode: parentElement,
    className: '',
    classList: createClassList(classes),
    setAttribute: (k, v) => attrMap.set(k, String(v)),
    getAttribute: (k) => (attrMap.has(k) ? attrMap.get(k) : null),
    removeAttribute: (k) => { attrMap.delete(k); if (k === 'src') el.src = ''; },
    hasAttribute: (k) => attrMap.has(k) || (k === 'src' && Boolean(el.src)),
    appendChild: (child) => {
      child.parentElement = el;
      child.parentNode = el;
      children.push(child);
      return child;
    },
    removeChild: (child) => {
      const idx = children.indexOf(child);
      if (idx >= 0) children.splice(idx, 1);
      child.parentElement = null;
      child.parentNode = null;
      return child;
    },
    remove: () => {
      if (el.parentNode && typeof el.parentNode.removeChild === 'function') {
        el.parentNode.removeChild(el);
      }
    },
    addEventListener: () => {},
    querySelector: () => null,
    querySelectorAll: () => [],
    focus: () => {},
    select: () => {},
    setSelectionRange: () => {},
    closest: (selector) => {
      const parts = selector.split(',').map(s => s.trim());
      let cur = el;
      while (cur) {
        for (const p of parts) {
          if (p === '.hidden' && cur.classList && cur.classList.contains('hidden')) return cur;
          if (p === '[id^="modal-"]' && cur.id && cur.id.startsWith('modal-')) return cur;
          if (p === '[role="button"]' && cur.getAttribute && cur.getAttribute('role') === 'button') return cur;
          if (/^[a-z]+$/i.test(p) && cur.tagName && cur.tagName.toUpperCase() === p.toUpperCase()) return cur;
        }
        cur = cur.parentElement || null;
      }
      return null;
    },
  };
  return el;
}

const store = new Map();
const elements = new Map();
const windowListeners = new Map();
const documentListeners = new Map();
const createdElements = [];

const defaultIds = [
  'app-shell', 'auth-login-screen', 'auth-error-banner', 'auth-error-message',
  'auth-not-configured-box', 'btn-google-login', 'btn-landing-top-login',
  'auth-user-menu', 'auth-user-avatar', 'auth-user-initials', 'auth-user-label',
  'btn-open-admin', 'footer-admin-link',
  'session-sync-badge', 'session-sync-dot', 'session-sync-text', 'session-sync-text-short',
  'review-badge', 'mobile-review-badge', 'review-count-pill',
  'learn-category-select', 'knowledge-category-select', 'learn-card-container',
  'learn-progress-counter', 'learn-progress-bar', 'learn-btn-prev', 'learn-btn-next',
  'exam-screen-start', 'exam-screen-running', 'exam-screen-results', 'exam-resume-banner',
  'exam-timer-text', 'exam-timer-badge', 'exam-grid-matrix', 'exam-question-card',
  'exam-result-banner', 'exam-breakdown-list', 'modal-unanswered-warning',
  'review-drill-container', 'review-list-container', 'btn-start-review-drill',
  'stats-total-answered', 'stats-unique-learn', 'stats-accuracy-rate',
  'stats-exams-ratio', 'stats-exams-rate', 'stats-mistakes-count',
  'stats-category-bars', 'stats-exam-history-list', 'btn-clear-exam-history',
  'toast-container',
  'modal-info', 'modal-confirm-exam-end', 'modal-confirm-action', 'modal-exam-history-detail',
  'modal-confirm-action-title', 'modal-confirm-action-message', 'modal-confirm-action-submit',
  'modal-history-title', 'modal-history-subtitle', 'modal-history-body',
];

for (const id of defaultIds) {
  const classes = (id.startsWith('modal-') && !id.endsWith('-title') && !id.endsWith('-message') && !id.endsWith('-submit') && !id.endsWith('-body') && !id.endsWith('-subtitle') && id !== 'modal-unanswered-warning')
    ? ['fixed', 'hidden']
    : [];
  elements.set(id, makeEl(id, { classes }));
}
// Wire nested modal children to their parent modal overlays
for (const childId of ['modal-confirm-action-title', 'modal-confirm-action-message', 'modal-confirm-action-submit']) {
  elements.get('modal-confirm-action').appendChild(elements.get(childId));
}
elements.get('modal-confirm-exam-end').appendChild(elements.get('modal-unanswered-warning'));
for (const childId of ['modal-history-title', 'modal-history-subtitle', 'modal-history-body']) {
  elements.get('modal-exam-history-detail').appendChild(elements.get(childId));
}

const bodyEl = makeEl('body', { tagName: 'BODY' });
const toastContainer = elements.get('toast-container');

function getRecordedToasts() {
  return toastContainer.children.map(t => {
    const cls = t.className || '';
    let type = 'info';
    if (cls.includes('bg-emerald-600')) type = 'success';
    else if (cls.includes('bg-rose-600')) type = 'error';
    else if (cls.includes('bg-amber-600')) type = 'warning';
    return { html: t.innerHTML, type };
  });
}

function clearRecordedToasts() {
  toastContainer.children.length = 0;
}

const scheduledTimers = [];
let nextTimerId = 1;
const clearedTimerIds = [];

globalThis.requestAnimationFrame = (cb) => { if (typeof cb === 'function') cb(); return 1; };
globalThis.setTimeout = (fn, ms) => {
  const id = nextTimerId++;
  scheduledTimers.push({ id, fn, ms, type: 'timeout' });
  return id;
};
globalThis.clearTimeout = (id) => { clearedTimerIds.push(id); };
globalThis.setInterval = (fn, ms) => {
  const id = nextTimerId++;
  scheduledTimers.push({ id, fn, ms, type: 'interval' });
  return id;
};
globalThis.clearInterval = (id) => { clearedTimerIds.push(id); };

globalThis.window = {
  localStorage: {
    get length() { return store.size; },
    key: (i) => Array.from(store.keys())[i] ?? null,
    getItem: (k) => (store.has(String(k)) ? store.get(String(k)) : null),
    setItem: (k, v) => store.set(String(k), String(v)),
    removeItem: (k) => store.delete(String(k)),
    clear: () => store.clear(),
  },
  location: { search: '', pathname: '/', hash: '', href: '/' },
  history: { replaceState() {} },
  matchMedia: () => ({ matches: false }),
  scrollTo: () => {},
  print: () => {},
  addEventListener: (evt, fn) => {
    if (!windowListeners.has(evt)) windowListeners.set(evt, []);
    windowListeners.get(evt).push(fn);
  },
};

let execCommandResult = true;
let execCommandCalls = [];

globalThis.document = {
  title: 'Test',
  cookie: 'elektryk_csrf=test_csrf_token_123',
  visibilityState: 'visible',
  body: bodyEl,
  documentElement: { classList: createClassList() },
  getElementById: (id) => elements.get(id) ?? null,
  createElement: (tag) => {
    const el = makeEl('', { tagName: tag.toUpperCase() });
    createdElements.push(el);
    return el;
  },
  execCommand: (cmd) => {
    execCommandCalls.push(cmd);
    if (typeof execCommandResult === 'function') return execCommandResult(cmd);
    return execCommandResult;
  },
  querySelector: () => null,
  querySelectorAll: (sel) => {
    if (sel === '[id^="modal-"]') {
      return Array.from(elements.values()).filter(el => el.id && el.id.startsWith('modal-'));
    }
    return [];
  },
  addEventListener: (evt, fn) => {
    if (!documentListeners.has(evt)) documentListeners.set(evt, []);
    documentListeners.get(evt).push(fn);
  },
};

let fetchHandler = async () => ({ ok: true, status: 200, json: async () => ({}) });
globalThis.fetch = async (url, opts = {}) => fetchHandler(url, opts);

const { app } = await import('./static/app.js');
"""
    full_script = harness + "\n" + script_body
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", full_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert expected_marker in proc.stdout


def test_static_app_js_syntax_check():
    """Verify static/app.js passes Node syntax checking."""
    node_bin = _require_node()
    chk = subprocess.run(
        [node_bin, "--check", str(Path("static/app.js"))],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert chk.returncode == 0, f"node --check static/app.js failed:\n{chk.stderr}"


def test_etap2_keyboard_shortcuts_11():
    """#11: Ignore modifier combos, ignore shortcuts when any modal is open, and never hijack Space/Enter on interactive controls."""
    script = r"""
app.initKeyboardShortcuts();
const keydownHandlers = windowListeners.get('keydown') || [];
assert.equal(keydownHandlers.length, 1);
const onKeydown = keydownHandlers[0];

const sampleQ = {
  id: 'q1',
  category: 'BHP',
  question: 'Test?',
  correct_option_id: 'A',
  options: [{ id: 'A', text: '1' }, { id: 'B', text: '2' }],
};

let selectedCalls = [];
let nextCalls = 0;
let prevCalls = 0;
app.selectLearnOption = (opt) => { selectedCalls.push(opt); };
app.nextLearnQuestion = () => { nextCalls += 1; };
app.prevLearnQuestion = () => { prevCalls += 1; };
app.currentView = 'learn';
app.learnState = {
  scope: 'ALL',
  category: 'ALL',
  filteredQuestions: [sampleQ],
  currentIndex: 0,
  selectedOption: 'A',
  answered: true,
  answeredMap: {},
};

function dispatchKey(opts) {
  let prevented = false;
  const ev = {
    key: '',
    code: '',
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    target: bodyEl,
    preventDefault: () => { prevented = true; },
    ...opts,
  };
  onKeydown(ev);
  return prevented;
}

// 1) Normal baseline works even when nested modal children (#modal-confirm-action-title) have no .hidden class
dispatchKey({ key: '1' });
assert.deepEqual(selectedCalls, ['A']);
assert.equal(dispatchKey({ key: 'ArrowRight' }), true);
assert.equal(nextCalls, 1);
assert.equal(dispatchKey({ key: ' ', code: 'Space' }), true);
assert.equal(nextCalls, 2);
assert.equal(dispatchKey({ key: 'Enter' }), true);
assert.equal(nextCalls, 3);
dispatchKey({ key: 'ArrowLeft' });
assert.equal(prevCalls, 1);

// 2) Modifier keys (Ctrl, Meta, Alt) must be ignored
selectedCalls = [];
nextCalls = 0;
dispatchKey({ key: 'a', ctrlKey: true });
dispatchKey({ key: '1', metaKey: true });
dispatchKey({ key: 'ArrowRight', altKey: true });
assert.deepEqual(selectedCalls, []);
assert.equal(nextCalls, 0);

// 3) Any visible [id^="modal-"] blocks shortcuts (including #modal-shortcuts / #modal-info / #modal-confirm-action)
const shortcutsModal = makeEl('modal-shortcuts', { classes: ['fixed'] }); // visible!
elements.set('modal-shortcuts', shortcutsModal);
dispatchKey({ key: '1' });
dispatchKey({ key: 'ArrowRight' });
assert.deepEqual(selectedCalls, []);
assert.equal(nextCalls, 0);

// Escape closes all open modals
dispatchKey({ key: 'Escape' });
assert.equal(shortcutsModal.classList.contains('hidden'), true);

// Opening #modal-info also blocks shortcuts
app.showInfoModal();
assert.equal(elements.get('modal-info').classList.contains('hidden'), false);
dispatchKey({ key: '2' });
dispatchKey({ key: ' ', code: 'Space' });
assert.deepEqual(selectedCalls, []);
assert.equal(nextCalls, 0);
app.closeInfoModal();

// 4) Space and Enter must NOT be intercepted when focus is on <button>, <a>, <input>, <textarea>, <select>, [role="button"]
const btnEl = makeEl('btn1', { tagName: 'BUTTON' });
const spanInsideBtn = makeEl('sp1', { tagName: 'SPAN', parentElement: btnEl });
const linkEl = makeEl('lnk1', { tagName: 'A' });
const roleBtnEl = makeEl('rb1', { tagName: 'DIV', role: 'button' });
const spanInsideRoleBtn = makeEl('sp2', { tagName: 'SPAN', parentElement: roleBtnEl });
const inputEl = makeEl('inp1', { tagName: 'INPUT' });
const textareaEl = makeEl('ta1', { tagName: 'TEXTAREA' });
const selectEl = makeEl('sel1', { tagName: 'SELECT' });

for (const interactiveTarget of [btnEl, spanInsideBtn, linkEl, roleBtnEl, spanInsideRoleBtn, inputEl, textareaEl, selectEl]) {
  const prevSpace = dispatchKey({ key: ' ', code: 'Space', target: interactiveTarget });
  const prevEnter = dispatchKey({ key: 'Enter', target: interactiveTarget });
  assert.equal(prevSpace, false, `Space should not be prevented on ${interactiveTarget.tagName}`);
  assert.equal(prevEnter, false, `Enter should not be prevented on ${interactiveTarget.tagName}`);
}
assert.equal(nextCalls, 0);

console.log('ETAP2_SHORTCUTS_OK');
"""
    _run_node_module(script, "ETAP2_SHORTCUTS_OK")


def test_etap2_exam_mistakes_button_12():
    """#12: #btn-save-exam-mistakes does not call mistakes/batch, navigates to review, and never fakes success on error."""
    script = r"""
let batchCalled = 0;
let completeCalled = 0;
let navigatedTo = null;

app.navigate = (view) => { navigatedTo = view; app.currentView = view; };
app.authState = { authenticated: true, auth_required: true, google_enabled: true, user: { id: 'u1' } };

const qWrong = {
  id: '101',
  category: 'BHP',
  question: 'Q101',
  correct_option_id: 'A',
  options: [{ id: 'A', text: 'a' }, { id: 'B', text: 'b' }],
};

// 1) Normal exam completion -> completeExam succeeds -> addExamErrorsToReview navigates to review without mistakes/batch
app.sessionApi = {
  bumpExamGeneration() {},
  addMistakesBatch: async () => { batchCalled += 1; return {}; },
  completeExam: async () => {
    completeCalled += 1;
    return {
      session_id: 'default',
      mistakes: { '101': { count: 1, date: '2026-01-01T00:00:00Z', mastered: false } },
      bookmarks: [],
      stats: { totalAnswered: 1, totalCorrect: 0, examsAttempted: 1, examsPassed: 0, categories: {} },
      learn_state: { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: {} },
      exam_history: [],
      exam_result: {
        score: 0,
        total: 1,
        percent: 0,
        passed: false,
        timeSpentSeconds: 200,
        userAnswers: { '101': 'B' },
        outcomes: [{ id: '101', is_correct: false }],
        questions: [qWrong],
      },
    };
  },
};

app.examState = {
  status: 'running',
  examId: 'ex-1',
  scope: 'ALL',
  questions: [qWrong],
  currentIndex: 0,
  userAnswers: { '101': 'B' },
  flagged: {},
  durationSeconds: 1200,
  remainingSeconds: 1000,
  endTimestamp: null,
  timerInterval: null,
  startedAt: '2026-01-01T00:00:00Z',
  finishedAt: null,
  score: 0,
  passed: false,
  mistakes: [],
  completePromise: null,
  completeSyncOk: null,
};

clearRecordedToasts();
await app.finishExamNow();
assert.equal(completeCalled, 1);
assert.equal(app.sessionState.mistakes['101'].count, 1);

app.reviewState.activeDrill = true;
await app.addExamErrorsToReview();
assert.equal(batchCalled, 0, 'Must NOT call mistakes/batch again');
assert.equal(navigatedTo, 'review');
assert.equal(app.reviewState.activeDrill, false);
const toastsOk = getRecordedToasts();
assert.ok(toastsOk.some(t => t.type === 'info'));
assert.equal(toastsOk.some(t => t.type === 'success'), false);

// 2) Server error on completeExam -> no fake success toast, shows error toast
navigatedTo = null;
clearRecordedToasts();
app.sessionApi.completeExam = async () => null;
app.examState.status = 'running';
app.examState.userAnswers = { '101': 'B' };
await app.finishExamNow();
await app.addExamErrorsToReview();
assert.equal(batchCalled, 0);
const toastsErr = getRecordedToasts();
assert.equal(toastsErr.some(t => t.type === 'success'), false, 'Must not show fake success when completeExam failed');
assert.ok(toastsErr.some(t => t.type === 'error'), 'Should show error toast on sync failure');

// 3) Zero mistakes -> shows 'Brak błędnych pytań...' without calling batch
clearRecordedToasts();
app.examState.mistakes = [];
app.examState.completeSyncOk = true;
await app.addExamErrorsToReview();
assert.equal(batchCalled, 0);
assert.ok(getRecordedToasts().some(t => t.html.includes('Brak błędnych pytań')));

console.log('ETAP2_MISTAKES_BUTTON_OK');
"""
    _run_node_module(script, "ETAP2_MISTAKES_BUTTON_OK")


def test_etap2_logout_failure_and_success_13():
    """#13: logout() aborts cleanly on server failure without wiping state or showing fake success."""
    script = r"""
let getAuthMeCalled = 0;
let showLoginCalled = 0;
const origShowLogin = app.showLoginScreen.bind(app);
app.showLoginScreen = (msg) => { showLoginCalled += 1; return origShowLogin(msg); };

app.authState = { authenticated: true, auth_required: true, google_enabled: true, user: { id: 'u42', email: 'u42@example.com' } };
app.sessionState.mistakes = { '7': { count: 2 } };
elements.get('app-shell').classList.remove('hidden');
elements.get('auth-login-screen').classList.add('hidden');
window.localStorage.setItem('sep_2026_mistakes::u42', '{"7":{"count":2}}');

// 1) Failed logout
app.sessionApi = {
  bumpExamGeneration() {},
  logout: async () => false,
  getAuthMe: async () => { getAuthMeCalled += 1; return { authenticated: false, auth_required: true }; },
};

clearRecordedToasts();
await app.logout();
assert.equal(app.authState.authenticated, true, 'User must stay logged in on failed logout');
assert.equal(app.sessionState.mistakes['7'].count, 2, 'Local in-memory state must not be wiped');
assert.equal(window.localStorage.getItem('sep_2026_mistakes::u42'), '{"7":{"count":2}}');
assert.equal(showLoginCalled, 0);
assert.equal(getAuthMeCalled, 0);
assert.equal(elements.get('app-shell').classList.contains('hidden'), false);
const failToasts = getRecordedToasts();
assert.equal(failToasts.length, 1);
assert.equal(failToasts[0].type, 'error');
assert.ok(failToasts[0].html.includes('Nie udało się wylogować z serwera. Spróbuj ponownie.'));

// 2) Successful logout
app.sessionApi.logout = async () => true;
clearRecordedToasts();
await app.logout();
assert.equal(app.authState.authenticated, false);
assert.deepEqual(app.sessionState.mistakes, {});
assert.equal(window.localStorage.getItem('sep_2026_mistakes::u42'), null);
assert.equal(showLoginCalled, 1);
assert.equal(getAuthMeCalled, 1);
assert.equal(elements.get('auth-login-screen').classList.contains('hidden'), false);
const okToasts = getRecordedToasts();
assert.ok(okToasts.some(t => t.html.includes('Wylogowano pomyślnie')));

console.log('ETAP2_LOGOUT_OK');
"""
    _run_node_module(script, "ETAP2_LOGOUT_OK")


def test_etap2_401_and_login_screen_close_modals_14():
    """#14: handleUnauthorized() and showLoginScreen() close all open modals cleanly."""
    script = r"""
// Add optional modal IDs mentioned in spec too
for (const extraId of ['modal-confirm', 'modal-admin', 'modal-shortcuts']) {
  elements.set(extraId, makeEl(extraId, { classes: ['fixed', 'hidden'] }));
}

let confirmCallbackCalled = false;
function openAllTestModals() {
  app.showInfoModal();
  app.confirmEndExam();
  app.showConfirmModal({
    title: 'Delete?',
    message: 'Sure?',
    onConfirm: async () => { confirmCallbackCalled = true; },
  });
  for (const id of ['modal-exam-history-detail', 'modal-confirm', 'modal-admin', 'modal-shortcuts']) {
    const el = elements.get(id);
    el.classList.remove('hidden');
    el.classList.add('flex');
  }
}

openAllTestModals();
assert.equal(app.isAnyModalOpen(), true);

app.handleUnauthorized();
for (const id of ['modal-info', 'modal-confirm-exam-end', 'modal-confirm-action', 'modal-exam-history-detail', 'modal-confirm', 'modal-admin', 'modal-shortcuts']) {
  const el = elements.get(id);
  assert.equal(el.classList.contains('hidden'), true, `${id} must be hidden after 401`);
  assert.equal(el.classList.contains('flex'), false, `${id} must not have flex after 401`);
}
assert.equal(app.isAnyModalOpen(), false);
await app.executeConfirmModal();
assert.equal(confirmCallbackCalled, false, 'pendingConfirmAction must be cleared');

// Also check direct showLoginScreen() closes modals
openAllTestModals();
assert.equal(app.isAnyModalOpen(), true);
app.showLoginScreen(null);
assert.equal(app.isAnyModalOpen(), false);

console.log('ETAP2_MODALS_401_OK');
"""
    _run_node_module(script, "ETAP2_MODALS_401_OK")


def test_etap2_reentrancy_locks_17():
    """#17: In-flight guards prevent concurrent startExam() and double-advancing masterAndAdvanceReviewDrill()."""
    script = r"""
app.sessionApi = {
  bumpExamGeneration() {},
  syncActiveExam: async () => null,
  removeMistake: async () => null,
  toggleBookmark: async () => null,
};

// 1) startExam() lock
let resolveExamFetch;
let examFetchCount = 0;
fetchHandler = () => {
  examFetchCount += 1;
  return new Promise((resolve) => {
    resolveExamFetch = resolve;
  });
};

const p1 = app.startExam();
const p2 = app.startExam(); // rapid double-click while fetch is in flight
assert.equal(examFetchCount, 1, 'Second concurrent startExam() must be ignored');

resolveExamFetch({
  ok: true,
  status: 200,
  json: async () => ({
    questions: [{ id: '1', category: 'BHP', question: 'Q', correct_option_id: 'A', options: [{ id: 'A', text: 'a' }] }],
  }),
});
await Promise.all([p1, p2]);
assert.equal(app.isStartingExam, false);

// Lock releases after completion so a new startExam() works
fetchHandler = async () => {
  examFetchCount += 1;
  return {
    ok: true,
    status: 200,
    json: async () => ({
      questions: [{ id: '2', category: 'BHP', question: 'Q2', correct_option_id: 'A', options: [{ id: 'A', text: 'a' }] }],
    }),
  };
};
await app.startExam();
assert.equal(examFetchCount, 2);

// 2) masterAndAdvanceReviewDrill() lock
let resolveRemove;
let removeCalls = 0;
app.sessionApi.removeMistake = () => {
  removeCalls += 1;
  return new Promise((resolve) => {
    resolveRemove = resolve;
  });
};
app.sessionState.mistakes = { '10': { count: 1 }, '11': { count: 1 }, '12': { count: 1 } };
app.sessionState.bookmarks = [];
app.reviewState = {
  activeDrill: true,
  drillQuestions: [
    { id: '10', category: 'BHP', question: 'Q10', correct_option_id: 'A', options: [{ id: 'A', text: 'a' }] },
    { id: '11', category: 'BHP', question: 'Q11', correct_option_id: 'A', options: [{ id: 'A', text: 'a' }] },
    { id: '12', category: 'BHP', question: 'Q12', correct_option_id: 'A', options: [{ id: 'A', text: 'a' }] },
  ],
  drillIndex: 0,
  drillAnswered: true,
  drillSelectedOption: 'A',
};

const m1 = app.masterAndAdvanceReviewDrill('10');
const m2 = app.masterAndAdvanceReviewDrill('10');
assert.equal(removeCalls, 1, 'Second concurrent masterAndAdvanceReviewDrill() must be ignored');
resolveRemove(null);
await Promise.all([m1, m2]);
assert.equal(app.reviewState.drillIndex, 1, 'Must advance by exactly 1 question, not 2');
assert.equal(app.isMasteringReviewQuestion, false);

console.log('ETAP2_LOCKS_OK');
"""
    _run_node_module(script, "ETAP2_LOCKS_OK")


def test_etap2_remaining_edge_cases_18():
    """#18: Test remaining edge cases (remainingSeconds=0, wall-clock timer, null/undefined answers, local auth_required=false sync, master+bookmark removal, clipboard fallback, unload dedup, resetAllStats answeredMap)."""
    script = r"""
app.sessionApi = {
  bumpExamGeneration() {},
  syncActiveExam: async () => null,
  completeExam: async () => ({
    session_id: 'default',
    stats: { totalAnswered: 1, totalCorrect: 0, examsAttempted: 1, examsPassed: 0, categories: {} },
    mistakes: {},
    bookmarks: [],
    learn_state: { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: {} },
    exam_history: [],
  }),
  getSession: async () => ({
    session_id: 'default',
    updated_at: '2026-01-02T00:00:00Z',
    stats: { totalAnswered: 0, totalCorrect: 0, examsAttempted: 0, examsPassed: 0, categories: {} },
    mistakes: {},
    bookmarks: [],
    learn_state: { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: {} },
    exam_history: [],
  }),
  updateTheme: async (t) => ({
    session_id: 'default',
    theme: t,
    stats: { totalAnswered: 0, totalCorrect: 0, examsAttempted: 0, examsPassed: 0, categories: {} },
    mistakes: {},
    bookmarks: [],
    learn_state: { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: {} },
    exam_history: [],
  }),
  removeMistake: async () => null,
  toggleBookmark: async () => null,
  resetStats: async () => ({
    session_id: 'default',
    stats: { totalAnswered: 0, totalCorrect: 0, examsAttempted: 0, examsPassed: 0, categories: {} },
    mistakes: {},
    bookmarks: [],
    // Simulate backend returning non-empty learn_state.answeredMap on stats reset
    learn_state: { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: { '1': { isCorrect: true } } },
    exam_history: [],
  }),
};

const q1 = { id: '1', category: 'BHP', question: 'Q1', correct_option_id: 'A', options: [{ id: 'A', text: 'OptA' }, { id: 'B', text: 'OptB' }], explanation: { legal_norm: 'PN-HD' } };
const q2 = { id: '2', category: 'BHP', question: 'Q2', correct_option_id: 'B', options: [{ id: 'A', text: 'OptA' }, { id: 'B', text: 'OptB' }] };
app.allQuestions = [q1, q2];
app.categories = [{ category: 'BHP', count: 2 }];

// A) remainingSeconds === 0 preserved & null/undefined treated as unanswered in resumeActiveExam
app.sessionState.active_exam = {
  examId: 'ex-zero',
  scope: 'ALL',
  questions: [q1, q2],
  currentIndex: 0,
  userAnswers: { '1': null, '2': undefined },
  flagged: {},
  durationSeconds: 1200,
  remainingSeconds: 0,
  startedAt: '2026-01-01T00:00:00Z',
};
let finishCalls = 0;
const origFinish = app.finishExamNow.bind(app);
app.finishExamNow = async () => { finishCalls += 1; return origFinish(); };

app.resumeActiveExam();
assert.equal(app.examState.remainingSeconds, 0, 'Must preserve 0 instead of defaulting to 1200');
assert.deepEqual(app.examState.userAnswers, {}, 'null/undefined answers must be stripped as unanswered');
assert.equal(finishCalls, 1, 'Resuming with 0s left must immediately finish exam');

// B) confirmEndExam treats null/undefined as unanswered
app.examState.status = 'running';
app.examState.questions = [q1, q2];
app.examState.userAnswers = { '1': null, '2': 'B' };
app.confirmEndExam();
assert.ok(elements.get('modal-unanswered-warning').textContent.includes('1 pytań'), 'Should count null as unanswered');
assert.equal(elements.get('modal-unanswered-warning').classList.contains('hidden'), false);
app.closeConfirmExamEndModal();

// C) Wall-clock timer resists background throttling
const origDateNow = Date.now;
let fakeNow = 1_000_000;
Date.now = () => fakeNow;
try {
  scheduledTimers.length = 0;
  app.examState.status = 'running';
  app.examState.remainingSeconds = 1200;
  app.startExamTimer();
  assert.equal(elements.get('exam-timer-text').textContent, '20:00');

  const intervalTimer = scheduledTimers.find(t => t.type === 'interval');
  assert.ok(intervalTimer);

  // Simulate 45 seconds of wall-clock time passing during a single throttled tick
  fakeNow += 45_000;
  intervalTimer.fn();
  assert.equal(app.examState.remainingSeconds, 1155);
  assert.equal(elements.get('exam-timer-text').textContent, '19:15');

  // Simulate remaining time expiring
  const prevFinishCalls = finishCalls;
  fakeNow += 1155_000;
  intervalTimer.fn();
  assert.equal(app.examState.remainingSeconds, 0);
  assert.equal(finishCalls, prevFinishCalls + 1);
} finally {
  Date.now = origDateNow;
}

// D) toggleTheme() & refreshSessionOnResume() sync when auth_required === false
app.authState = { authenticated: false, auth_required: false, google_enabled: false, user: null };
let themeApiCalls = 0;
let getSessionCalls = 0;
const origUpdateTheme = app.sessionApi.updateTheme;
const origGetSession = app.sessionApi.getSession;
app.sessionApi.updateTheme = async (t) => { themeApiCalls += 1; return origUpdateTheme(t); };
app.sessionApi.getSession = async () => { getSessionCalls += 1; return origGetSession(); };

elements.get('app-shell').classList.remove('hidden');
app.sessionState.updated_at = '2026-01-01T00:00:00Z';
await app.toggleTheme();
await app.refreshSessionOnResume();
assert.equal(themeApiCalls, 1, 'toggleTheme must sync when auth_required=false');
assert.equal(getSessionCalls, 1, 'refreshSessionOnResume must sync when auth_required=false');

// When auth_required=true and not authenticated, both must skip server sync
app.authState.auth_required = true;
await app.toggleTheme();
await app.refreshSessionOnResume();
assert.equal(themeApiCalls, 1);
assert.equal(getSessionCalls, 1);

// E) masterAndAdvanceReviewDrill also removes bookmark if bookmarked
app.authState = { authenticated: true, auth_required: true, google_enabled: true, user: { id: 'u1' } };
app.sessionState.mistakes = { '1': { count: 1 } };
app.sessionState.bookmarks = ['1'];
app.reviewState = {
  activeDrill: true,
  drillQuestions: [q1, q2],
  drillIndex: 0,
  drillAnswered: true,
  drillSelectedOption: 'A',
};
await app.masterAndAdvanceReviewDrill('1');
assert.equal(app.sessionState.mistakes['1'], undefined);
assert.equal(app.isBookmarked('1'), false, 'Mastered question must also be removed from bookmarks');
assert.equal(app.reviewState.drillIndex, 1);

// F) copyQuestionText fallback without navigator.clipboard
delete globalThis.navigator;
execCommandCalls = [];
execCommandResult = true;
clearRecordedToasts();
app.copyQuestionText('1');
assert.deepEqual(execCommandCalls, ['copy']);
assert.ok(getRecordedToasts().some(t => t.type === 'success'));
assert.equal(bodyEl.children.length, 0, 'Temporary textarea must be removed from DOM');

execCommandResult = false;
clearRecordedToasts();
app.copyQuestionText('1');
assert.ok(getRecordedToasts().some(t => t.type === 'error'), 'Must show error toast when execCommand returns false');

// G) Deduplicate pagehide + beforeunload keepalive PUTs for unchanged state
const putBodies = [];
fetchHandler = async (url, opts) => {
  if (url === '/api/session/active-exam' && opts.method === 'PUT' && opts.keepalive) {
    putBodies.push(opts.body);
  }
  return { ok: true, status: 200, json: async () => ({}) };
};
app.initLifecycleListeners();
const pagehideHandlers = windowListeners.get('pagehide') || [];
const beforeunloadHandlers = windowListeners.get('beforeunload') || [];
assert.ok(pagehideHandlers.length >= 1 && beforeunloadHandlers.length >= 1);

app.examState.status = 'running';
app.examState.examId = 'ex-dedup';
app.examState.questions = [q1];
app.examState.userAnswers = {};
app.examState.currentIndex = 0;
app.examState.endTimestamp = null;
app.examState.remainingSeconds = 500;

beforeunloadHandlers[beforeunloadHandlers.length - 1]();
await new Promise(r => origDateNow && globalThis.Promise.resolve().then(r));
pagehideHandlers[pagehideHandlers.length - 1]();
assert.equal(putBodies.length, 1, 'Duplicate pagehide for identical state must not fire second keepalive PUT');

// Changing exam state allows a new keepalive PUT
app.examState.userAnswers = { '1': 'A' };
beforeunloadHandlers[beforeunloadHandlers.length - 1]();
assert.equal(putBodies.length, 2, 'Changed exam state must flush new keepalive PUT');

// H) resetAllStats clears learnState.answeredMap and updates #stats-unique-learn
app.learnState.answeredMap = { '1': { isCorrect: true }, '2': { isCorrect: false } };
app.sessionState.learn_state = { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: { '1': { isCorrect: true } } };
app.resetAllStats();
await app.executeConfirmModal();
assert.deepEqual(app.learnState.answeredMap, {});
assert.deepEqual(app.sessionState.learn_state.answeredMap, {});
assert.ok(elements.get('stats-unique-learn').textContent.startsWith('0 / '), `Expected 0 / ... got: ${elements.get('stats-unique-learn').textContent}`);

console.log('ETAP2_EDGE_CASES_OK');
"""
    _run_node_module(script, "ETAP2_EDGE_CASES_OK")


def test_etap2_sync_status_error_15():
    """#15 contract: app.setSyncStatus('error') renders rose error badge and Polish label, never green saved badge."""
    script = r"""
const badge = elements.get('session-sync-badge');
const dot = elements.get('session-sync-dot');
const text = elements.get('session-sync-text');
const shortText = elements.get('session-sync-text-short');

// Authenticated Google account mode
app.authState = { authenticated: true, auth_required: true, google_enabled: true, user: { id: 'u1' } };
app.setSyncStatus('error');

assert.equal(app.syncStatus, 'error');
assert.ok(badge.className.includes('bg-rose-100'), `Expected rose error badge, got: ${badge.className}`);
assert.ok(badge.className.includes('text-rose-700'), `Expected rose text class, got: ${badge.className}`);
assert.ok(!badge.className.includes('emerald'), `Error badge must not use emerald classes: ${badge.className}`);
assert.ok(dot.className.includes('bg-rose-600'), `Expected rose dot class, got: ${dot.className}`);
assert.equal(text.textContent, 'Błąd synchronizacji z kontem');
assert.equal(shortText.textContent, 'Błąd zapisu');
assert.ok(!text.textContent.includes('Zapisano'), 'Must not display saved label on error');

// Unauthenticated / server-session mode
app.authState = { authenticated: false, auth_required: false, google_enabled: false, user: null };
app.setSyncStatus('error');

assert.equal(app.syncStatus, 'error');
assert.ok(badge.className.includes('bg-rose-100'));
assert.ok(!badge.className.includes('emerald'));
assert.equal(text.textContent, 'Błąd zapisu na serwerze');
assert.equal(shortText.textContent, 'Błąd zapisu');

// Verify 'synced' still restores green badge cleanly afterwards
app.setSyncStatus('synced');
assert.ok(badge.className.includes('bg-emerald-50'));
assert.equal(text.textContent, 'Sesja aktywna (Zapis na serwerze)');

console.log('ETAP2_SYNC_STATUS_ERROR_OK');
"""
    _run_node_module(script, "ETAP2_SYNC_STATUS_ERROR_OK")
