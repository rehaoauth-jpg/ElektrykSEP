"""Etap 2 tests for Tailwind CSS (#10), exam review button label (#12), and exam/component JS fixes (#18)."""

from pathlib import Path
import json
import re
import subprocess

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = REPO_ROOT / "static"
TAILWIND_CSS_PATH = STATIC_DIR / "css" / "tailwind.css"
INDEX_HTML_PATH = STATIC_DIR / "index.html"
EXAM_JS_PATH = STATIC_DIR / "js" / "views" / "exam.js"
COMPONENTS_JS_PATH = STATIC_DIR / "js" / "components.js"


def _run_node(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_no_undefined_tailwind_classes_in_static():
    """#10: Ensure undefined slate-850, slate-750, and py-0.2 are completely absent in static/."""
    forbidden = ("slate-850", "slate-750", "py-0.2")
    scanned = 0
    for path in STATIC_DIR.rglob("*"):
        if not path.is_file() or path.suffix not in {".html", ".js", ".css"}:
            continue
        if "vendor" in path.parts:
            continue
        scanned += 1
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"Found forbidden Tailwind token '{token}' in {path}"
    assert scanned > 0


def test_compiled_tailwind_css_contains_required_dark_and_badge_utilities():
    """#10: Rebuilt minified tailwind.css must include all dark-mode & badge classes used by exam.js and index.html."""
    css = TAILWIND_CSS_PATH.read_text(encoding="utf-8")
    assert "tailwindcss v3.4.17" in css
    required_selectors = (
        ".dark\\:bg-slate-800:is(.dark *)",
        ".dark\\:hover\\:bg-slate-700:hover:is(.dark *)",
        ".dark\\:border-slate-700:is(.dark *)",
        ".dark\\:bg-blue-950\\/20:is(.dark *)",
        ".dark\\:text-white:is(.dark *)",
        ".py-0\\.5{",
    )
    for selector in required_selectors:
        assert selector in css, f"Compiled tailwind.css missing selector: {selector}"

    # Verify every static HTML class token exists in compiled tailwind.css or style.css
    html_text = INDEX_HTML_PATH.read_text(encoding="utf-8")
    style_css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
    combined_css = css + "\n" + style_css
    # Custom non-Tailwind semantic classes used as JS hooks or styled in style.css
    non_utility_hooks = {
        "nav-tab",
        "mobile-nav-btn",
        "learn-scope-btn",
        "exam-scope-card",
        "option-btn",
        "progress-fill",
        "animate-fade-in",
        "animate-scale-up",
        "no-print",
        "print-only",
        "print-page",
    }
    raw_classes = set()
    for match in re.finditer(r'class="([^"]+)"', html_text):
        for cls in match.group(1).split():
            if cls and cls not in non_utility_hooks:
                raw_classes.add(cls)

    def _to_css_selector_fragment(cls_name: str) -> str:
        out = []
        for ch in cls_name:
            if ch in {":", "/", ".", "[", "]"}:
                out.append("\\" + ch)
            else:
                out.append(ch)
        return "".join(out)

    missing = []
    for cls in sorted(raw_classes):
        selector_frag = re.escape(_to_css_selector_fragment(cls))
        if not re.search(rf"\.{selector_frag}(?:[:{{\s,>+~]|$)", combined_css):
            missing.append(cls)

    assert not missing, f"Classes used in static/index.html missing from compiled CSS: {missing}"


def test_exam_mistakes_button_label_reflects_auto_save_and_review_navigation():
    """#12: Button keeps id/action wiring while label reflects opening already-saved mistakes in Review."""
    html_text = INDEX_HTML_PATH.read_text(encoding="utf-8")
    match = re.search(
        r'<button[^>]*id="btn-save-exam-mistakes"[^>]*>(.*?)</button>',
        html_text,
        re.DOTALL,
    )
    assert match is not None, "Missing #btn-save-exam-mistakes button"
    button_markup = match.group(0)
    assert 'data-action="add-exam-errors-to-review"' in button_markup
    assert "Zapisz błędne pytania" not in button_markup
    assert "Otwórz błędne pytania w Centrum Powtórek" in button_markup


def test_js_syntax_with_node_check():
    """Verify valid JS module syntax for exam.js and components.js."""
    for js_file in (EXAM_JS_PATH, COMPONENTS_JS_PATH):
        proc = subprocess.run(
            ["node", "--check", str(js_file)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"node --check failed for {js_file}:\n{proc.stderr}"


def test_exam_and_components_null_answers_and_dynamic_pass_threshold():
    """#18 & #10: Node behavioral checks for null/undefined answers, dynamic 80% threshold, and scope card classes."""
    exam_url = EXAM_JS_PATH.as_uri()
    components_url = COMPONENTS_JS_PATH.as_uri()

    node_script = f"""
import assert from 'node:assert/strict';

const elements = new Map();
function makeEl(id) {{
  const el = {{
    id,
    innerHTML: '',
    disabled: false,
    className: '',
    classList: {{
      _set: new Set(['hidden']),
      add(...c) {{ c.forEach(x => this._set.add(x)); }},
      remove(...c) {{ c.forEach(x => this._set.delete(x)); }},
      contains(x) {{ return this._set.has(x); }}
    }}
  }};
  elements.set(id, el);
  return el;
}}

const scopeCards = ['ALL', 'E', 'D'].map(val => ({{
  className: '',
  _val: val,
  _radio: {{ checked: val === 'ALL' }},
  getAttribute(attr) {{ return attr === 'data-val' ? this._val : null; }},
  querySelector(sel) {{ return sel === 'input[type="radio"]' ? this._radio : null; }}
}}));

globalThis.window = {{}};
globalThis.document = {{
  getElementById(id) {{
    return elements.get(id) || makeEl(id);
  }},
  querySelectorAll(sel) {{
    return sel === '.exam-scope-card' ? scopeCards : [];
  }}
}};

const examMod = await import({json.dumps(exam_url)});
const compMod = await import({json.dumps(components_url)});

// 1. updateExamScopeCardsUI must use dark:bg-slate-800 (never dark:bg-slate-850)
examMod.updateExamScopeCardsUI('E');
for (const card of scopeCards) {{
  assert.ok(!card.className.includes('slate-850'), 'Must not include slate-850');
  if (card._val !== 'E') {{
    assert.ok(card.className.includes('dark:bg-slate-800'), 'Unselected card must include dark:bg-slate-800');
  }}
  assert.equal(card._radio.checked, card._val === 'E');
}}

// 2. renderExamStartScreenView ignores null/undefined in userAnswers count
const sampleQuestions = [
  {{ id: '1', category: 'Kat1', question: 'Q1?', correct_option_id: 'A', options: [{{ id: 'A', text: 'OptA' }}, {{ id: 'B', text: 'OptB' }}] }},
  {{ id: '2', category: 'Kat1', question: 'Q2?', correct_option_id: 'A', options: [{{ id: 'A', text: 'OptA' }}, {{ id: 'B', text: 'OptB' }}] }},
  {{ id: '3', category: 'Kat1', question: 'Q3?', correct_option_id: 'A', options: [{{ id: 'A', text: 'OptA' }}, {{ id: 'B', text: 'OptB' }}] }},
];
examMod.renderExamStartScreenView({{
  scope: 'E',
  questions: sampleQuestions,
  currentIndex: 1,
  remainingSeconds: 600,
  userAnswers: {{ '1': null, '2': undefined, '3': 'B' }}
}});
const resumeHtml = elements.get('exam-resume-banner').innerHTML;
assert.ok(resumeHtml.includes('Zapisano 1/3 odpowiedzi'), `Expected 1/3 answered, got: ${{resumeHtml}}`);

// 3. renderExamGridView treats null/undefined as unanswered
examMod.renderExamGridView({{
  questions: sampleQuestions,
  currentIndex: 0,
  userAnswers: {{ '1': null, '2': undefined, '3': 'B' }},
  flagged: {{}}
}});
const gridHtml = elements.get('exam-grid-matrix').innerHTML;
const btnMatches = [...gridHtml.matchAll(/<button[^>]*class="([^"]+)"[^>]*>\\s*(\\d+)/g)];
assert.equal(btnMatches.length, 3);
assert.ok(!btnMatches[0][1].includes('bg-blue-600'), 'Q1 with null answer must not appear answered');
assert.ok(!btnMatches[1][1].includes('bg-blue-600'), 'Q2 with undefined answer must not appear answered');
assert.ok(btnMatches[2][1].includes('bg-blue-600'), 'Q3 with B answer must appear answered');

// 4. renderQuestionsBreakdownHtml treats null/undefined strictly as "Brak odpowiedzi"
const breakdownHtml = compMod.renderQuestionsBreakdownHtml(sampleQuestions, {{ '1': null, '2': undefined, '3': 'B' }});
const brakCount = (breakdownHtml.match(/Brak odpowiedzi/g) || []).length;
const blednaCount = (breakdownHtml.match(/Błędna odpowiedź/g) || []).length;
assert.equal(brakCount, 2, `Expected 2 unanswered items, got ${{brakCount}}`);
assert.equal(blednaCount, 1, `Expected 1 wrong item, got ${{blednaCount}}`);

// 5. renderExamResultsView computes missing points dynamically from Math.ceil(total * 0.8)
const cases = [
  {{ total: 15, score: 9, expectedReq: 12, expectedMissing: 3 }},
  {{ total: 10, score: 5, expectedReq: 8, expectedMissing: 3 }},
  {{ total: 7, score: 5, expectedReq: 6, expectedMissing: 1 }},
  {{ total: 5, score: 4, expectedReq: 4, expectedMissing: 0 }},
];
for (const c of cases) {{
  examMod.renderExamResultsView(
    {{ questions: sampleQuestions, userAnswers: {{}} }},
    {{ score: c.score, total: c.total, percent: Math.round((c.score / c.total) * 100), passed: false, timeSpentSeconds: 90 }}
  );
  const bannerHtml = elements.get('exam-result-banner').innerHTML;
  assert.ok(bannerHtml.includes(`${{c.expectedReq}}/${{c.total}}`), `Expected ${{c.expectedReq}}/${{c.total}} in banner`);
  assert.ok(
    bannerHtml.includes(`Brakujące punkty</span>\\n            <span class="text-xl font-extrabold text-slate-700 dark:text-slate-300">${{c.expectedMissing}}</span>`),
    `Expected missing points ${{c.expectedMissing}} for total=${{c.total}}, score=${{c.score}}`
  );
}}

console.log('NODE_ETAP2_UI_CSS_OK');
"""
    proc = _run_node(node_script)
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "NODE_ETAP2_UI_CSS_OK" in proc.stdout
