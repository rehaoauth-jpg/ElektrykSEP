/**
 * Ephemeral Landing Demo Mode rendering (in-memory only, never persists progress).
 */

import { escapeHtml, renderLucide } from '../utils.js';
import { renderQuestionOptionsHtml, renderQuestionExplanationHtml } from '../components.js';

export function renderDemoView(demoState, googleEnabled) {
  const container = document.getElementById('demo-card-container');
  const counterEl = document.getElementById('demo-progress-counter');
  const barEl = document.getElementById('demo-progress-bar');
  const scoreEl = document.getElementById('demo-score-pill');
  const prevBtn = document.getElementById('demo-btn-prev');
  const nextBtn = document.getElementById('demo-btn-next');
  const summaryEl = document.getElementById('demo-summary-banner');
  const summaryScoreEl = document.getElementById('demo-summary-score');

  if (!container) return;

  if (summaryEl) {
    summaryEl.classList.add('hidden');
  }
  if (summaryScoreEl) {
    summaryScoreEl.textContent = '0 / 0';
  }
  if (scoreEl) {
    scoreEl.textContent = 'Wynik demo: 0/0';
  }
  if (barEl) {
    barEl.style.width = '0%';
  }
  if (counterEl) {
    counterEl.textContent = 'Pytanie demo 0 z 0';
  }
  if (prevBtn) prevBtn.disabled = true;
  if (nextBtn) nextBtn.disabled = true;

  if (demoState.loading) {
    container.innerHTML = `
      <div class="bg-white dark:bg-slate-900 rounded-3xl p-8 border border-slate-200 dark:border-slate-800 text-center space-y-3 animate-pulse">
        <div class="w-10 h-10 mx-auto rounded-full bg-blue-100 dark:bg-blue-950/60 flex items-center justify-center text-blue-600">
          <i data-lucide="zap" class="w-5 h-5"></i>
        </div>
        <p class="text-xs sm:text-sm font-medium text-slate-500 dark:text-slate-400">Ładowanie pytań trybu demo...</p>
      </div>
    `;
    renderLucide();
    return;
  }

  if (demoState.error) {
    container.innerHTML = `
      <div class="bg-white dark:bg-slate-900 rounded-3xl p-6 border border-rose-200 dark:border-rose-800 text-center space-y-3">
        <p class="text-xs sm:text-sm font-semibold text-rose-600 dark:text-rose-400">${escapeHtml(demoState.error)}</p>
        <button type="button" data-action="reload-demo" class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold transition">
          Spróbuj ponownie
        </button>
      </div>
    `;
    return;
  }

  const questions = demoState.questions || [];
  const total = questions.length;
  if (total === 0) {
    container.innerHTML = `
      <div class="bg-white dark:bg-slate-900 rounded-3xl p-6 border border-slate-200 dark:border-slate-800 text-center text-xs text-slate-500">
        Brak pytań w trybie demo.
      </div>
    `;
    return;
  }

  const idx = Math.max(0, Math.min(demoState.currentIndex || 0, total - 1));
  const q = questions[idx];
  const attempt = (demoState.answers || {})[String(q.id)] || null;
  const answeredCount = Object.keys(demoState.answers || {}).length;
  const correctCount = Object.values(demoState.answers || {}).filter(a => a && a.isCorrect).length;

  if (counterEl) counterEl.textContent = `Pytanie demo ${idx + 1} z ${total}`;
  if (barEl) barEl.style.width = `${Math.round(((idx + 1) / total) * 100)}%`;
  if (scoreEl) scoreEl.textContent = `Wynik demo: ${correctCount}/${answeredCount}`;
  if (prevBtn) prevBtn.disabled = idx === 0;
  if (nextBtn) nextBtn.disabled = idx === total - 1;

  if (summaryEl) {
    const finishedAll = answeredCount >= total;
    summaryEl.classList.toggle('hidden', !finishedAll);
    if (finishedAll && summaryScoreEl) {
      summaryScoreEl.textContent = `${correctCount} / ${total}`;
    }
    const ctaBtn = document.getElementById('btn-demo-summary-login');
    if (ctaBtn) ctaBtn.disabled = !googleEnabled;
  }

  const scopeBadgeColors = {
    E: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-300 dark:border-emerald-800',
    D: 'bg-purple-100 text-purple-800 dark:bg-purple-950 dark:text-purple-300 border-purple-300 dark:border-purple-800',
    ALL: 'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border-blue-300 dark:border-blue-800'
  };
  const scopeLabel = q.scope === 'ALL' ? 'E + D (Komplet)' : (q.scope === 'E' ? 'Stanowisko E' : 'Stanowisko D');

  // The answer key exists on the client only for questions the visitor has already answered (from /api/demo/check).
  const qView = attempt && attempt.reveal
    ? { ...q, correct_option_id: attempt.reveal.correct_option_id, explanation: attempt.reveal.explanation }
    : q;

  const optionsHtml = renderQuestionOptionsHtml(qView, {
    action: 'select-demo-option',
    selectedOption: attempt ? attempt.selectedOption : null,
    showFeedback: Boolean(attempt),
    disabled: Boolean(attempt),
    hoverAccent: 'blue'
  });

  const explanationHtml = attempt
    ? renderQuestionExplanationHtml(qView, attempt.selectedOption)
    : '';

  const answerErrorHtml = demoState.answerError
    ? `<p class="text-xs font-semibold text-rose-600 dark:text-rose-400">${escapeHtml(demoState.answerError)}</p>`
    : '';

  container.innerHTML = `
    <div class="bg-white dark:bg-slate-900 rounded-3xl p-5 sm:p-7 border border-slate-200 dark:border-slate-800 shadow-sm space-y-5">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800/80 pb-3.5">
        <div class="flex flex-wrap items-center gap-2">
          <span class="px-2.5 py-1 rounded-lg border text-xs font-bold uppercase ${scopeBadgeColors[q.scope] || scopeBadgeColors.ALL}">
            ${scopeLabel}
          </span>
          <span class="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-xs font-semibold">
            ${escapeHtml(q.category)}
          </span>
        </div>
        <span class="text-[11px] font-medium text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800 px-2.5 py-0.5 rounded-full">
          Podgląd demo • Bez zapisu
        </span>
      </div>

      <h3 class="text-base sm:text-lg font-bold text-slate-900 dark:text-white leading-snug">
        ${escapeHtml(q.question)}
      </h3>

      <div class="space-y-2.5">
        ${optionsHtml}
      </div>

      ${answerErrorHtml}

      ${explanationHtml}
    </div>
  `;

  renderLucide();
}
