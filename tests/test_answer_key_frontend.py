"""
Frontend contract: the exam never grades or displays answers from the local bank,
and the anonymous demo reveals a key only for a question the visitor has answered.
"""

from tests.test_etap2_app import _run_node_module


def test_exam_submit_uses_server_grading_and_keeps_answers_on_failure():
    script = r"""
let completeCalls = [];
let failNext = true;
app.navigate = () => {};
app.authState = { authenticated: true, auth_required: false, google_enabled: false, user: null };

// The stripped question, as /api/exam serves it: no correct_option_id.
const servedQ = { id: '201', category: 'BHP', scope: 'ALL', question: 'Q201', options: [{ id: 'A', text: 'a' }, { id: 'B', text: 'b' }] };

app.sessionApi = {
  bumpExamGeneration() {},
  completeExam: async (payload) => {
    completeCalls.push(payload);
    if (failNext) return null;
    // The server decides that B is correct. A local key check would have scored this as wrong.
    return {
      session_id: 'default', mistakes: {}, bookmarks: [], stats: {}, learn_state: {}, exam_history: [], active_exam: null,
      exam_result: {
        score: 1, total: 1, percent: 100, passed: true, timeSpentSeconds: 60,
        userAnswers: { '201': 'B' },
        outcomes: [{ id: '201', is_correct: true }],
        questions: [{ ...servedQ, correct_option_id: 'B', explanation: { simple_explanation: 'because B' } }],
      },
    };
  },
};

app.examState = {
  status: 'running', examId: 'ex-2', scope: 'ALL', questions: [servedQ], currentIndex: 0,
  userAnswers: { '201': 'B' }, flagged: {}, durationSeconds: 1200, remainingSeconds: 1000,
  endTimestamp: null, timerInterval: null, startedAt: '2026-01-01T00:00:00Z', finishedAt: null,
  score: 0, passed: false, mistakes: [], completePromise: null, completeSyncOk: null,
};

assert.equal(typeof app.generateLocalExam, 'undefined', 'local bank exam generator must be removed');

await app.finishExamNow();
assert.equal(app.examState.status, 'completed');
assert.equal(completeCalls.length, 1);
assert.equal(app.examState.completeSyncOk, false);
assert.equal(app.examState.score, 0, 'no local scoring before the server answers');
assert.deepEqual(app.examState.userAnswers, { '201': 'B' }, 'answers survive a failed submit');
assert.ok(app.examState.submitPayload, 'payload kept for retry');
assert.equal(completeCalls[0].userAnswers['201'], 'B');

failNext = false;
await app.retryExamSubmit();
assert.equal(completeCalls.length, 2);
assert.equal(app.examState.completeSyncOk, true);
assert.equal(app.examState.score, 1, 'score comes from the server result');
assert.equal(app.examState.passed, true);
assert.equal(app.examState.questions[0].correct_option_id, 'B', 'review gets the key only from the server result');
assert.equal(app.examState.submitPayload, null);
assert.deepEqual(app.examState.mistakes, []);

console.log('ETAP_ANSWER_KEY_EXAM_OK');
"""
    _run_node_module(script, "ETAP_ANSWER_KEY_EXAM_OK")


def test_demo_answer_is_checked_on_server_and_key_is_revealed_only_after_answer():
    script = r"""
let checkCalls = [];
let nextResponse = null;
globalThis.fetch = async (url, opts) => {
  checkCalls.push({ url, opts });
  if (nextResponse === 'network') throw new Error('offline');
  return { ok: true, status: 200, json: async () => ({ correct: false, correct_option_id: 'A', explanation: { simple_explanation: 'why' } }) };
};

app.demoState.questions = [{ id: '301', category: 'BHP', scope: 'ALL', question: 'Q301', options: [{ id: 'A', text: 'a' }, { id: 'B', text: 'b' }] }];
app.demoState.currentIndex = 0;
app.demoState.answers = {};
app.demoState.pending = {};
app.demoState.answerError = null;

// Before answering, the client holds no key.
assert.equal(app.demoState.questions[0].correct_option_id, undefined);

nextResponse = 'network';
await app.selectDemoOption('B');
assert.deepEqual(app.demoState.answers, {}, 'a failed check records no answer');
assert.ok(app.demoState.answerError);
assert.deepEqual(app.demoState.pending, {});

nextResponse = null;
await app.selectDemoOption('B');
assert.equal(checkCalls.length, 2);
assert.equal(checkCalls[1].url, '/api/demo/check');
assert.equal(checkCalls[1].opts.method, 'POST');
assert.deepEqual(JSON.parse(checkCalls[1].opts.body), { question_id: '301', option_id: 'B' });
assert.equal(app.demoState.answers['301'].isCorrect, false);
assert.equal(app.demoState.answers['301'].reveal.correct_option_id, 'A');
assert.equal(app.demoState.questions[0].correct_option_id, undefined, 'question object itself is never mutated with the key');

// A second click on an answered question makes no further call.
await app.selectDemoOption('A');
assert.equal(checkCalls.length, 2);

console.log('ETAP_ANSWER_KEY_DEMO_OK');
"""
    _run_node_module(script, "ETAP_ANSWER_KEY_DEMO_OK")
