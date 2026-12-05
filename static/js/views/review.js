/**
 * Review Center (Centrum Powtórek - Trening Błędów) rendering helpers.
 */

import { escapeHtml, renderLucide } from '../utils.js';
import { renderQuestionOptionsHtml } from '../components.js';

export function renderReviewListView({ allQuestions, mistakes, bookmarks, reviewState }) {
  const drillContainer = document.getElementById('review-drill-container');
  const listContainer = document.getElementById('review-list-container');
  const startDrillBtn = document.getElementById('btn-start-review-drill');

  const questionIdSet = new Set([...Object.keys(mistakes), ...bookmarks]);
  const reviewQuestions = allQuestions.filter(q => questionIdSet.has(String(q.id)));

  if (startDrillBtn) {
    startDrillBtn.disabled = reviewQuestions.length === 0;
  }

  if (reviewState.activeDrill) {
    if (drillContainer) drillContainer.classList.remove('hidden');
    if (listContainer) listContainer.classList.add('hidden');
    renderReviewDrillCardView(reviewState);
    return;
  }

  if (drillContainer) drillContainer.classList.add('hidden');
  if (listContainer) listContainer.classList.remove('hidden');
  if (!listContainer) return;

  if (reviewQuestions.length === 0) {
    listContainer.innerHTML = `
      <div class="bg-white dark:bg-slate-900 rounded-3xl p-8 sm:p-14 border border-slate-200 dark:border-slate-800 text-center space-y-6 shadow-sm animate-fade-in">
        <div class="w-20 h-20 mx-auto rounded-3xl bg-gradient-to-tr from-emerald-500/20 to-teal-500/20 text-emerald-500 flex items-center justify-center shadow-inner">
          <i data-lucide="shield-check" class="w-10 h-10"></i>
        </div>
        <div class="space-y-2">
          <h3 class="text-xl sm:text-2xl font-extrabold text-slate-900 dark:text-white">Brak pytań do powtórki!</h3>
          <p class="text-xs sm:text-sm text-slate-500 max-w-lg mx-auto">
            Świetna robota! Wszelkie błędy popełnione podczas nauki lub egzaminu próbnego trafią tutaj automatycznie, aby umożliwić celowany trening.
          </p>
        </div>
        <div class="flex flex-wrap items-center justify-center gap-3 pt-2">
          <button type="button" data-action="navigate" data-view="learn" class="px-6 py-3 rounded-2xl bg-blue-600 hover:bg-blue-700 text-white font-bold text-xs shadow-md shadow-blue-500/20 transition flex items-center gap-2">
            <i data-lucide="book-open" class="w-4 h-4"></i>
            <span>Przejdź do Trybu Nauki</span>
          </button>
          <button type="button" data-action="navigate" data-view="exam" class="px-6 py-3 rounded-2xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 font-bold text-xs transition flex items-center gap-2">
            <i data-lucide="timer" class="w-4 h-4"></i>
            <span>Sprawdź się w Symulacji Egzaminu</span>
          </button>
        </div>
      </div>
    `;
    renderLucide();
    return;
  }

  listContainer.innerHTML = reviewQuestions.map((q, idx) => {
    const mistakeData = mistakes[String(q.id)];
    const isBookmarked = bookmarks.includes(String(q.id));

    return `
      <div class="bg-white dark:bg-slate-900 rounded-2xl p-5 border border-slate-200 dark:border-slate-800 shadow-sm space-y-3">
        <div class="flex items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 pb-2.5">
          <div class="flex items-center gap-2">
            <span class="text-xs font-mono font-bold px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
              #${idx + 1}
            </span>
            <span class="text-xs font-semibold text-slate-500">${escapeHtml(q.category)}</span>
            ${mistakeData ? `<span class="text-[11px] px-2 py-0.5 rounded bg-rose-100 dark:bg-rose-950 text-rose-700 dark:text-rose-300 font-bold">Błędów: ${escapeHtml(mistakeData.count)}</span>` : ''}
            ${isBookmarked ? `<span class="text-[11px] px-2 py-0.5 rounded bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300 font-bold">Zakładka</span>` : ''}
          </div>

          <div class="flex items-center gap-1.5">
            ${mistakeData ? `
              <button type="button" data-action="remove-mistake" data-id="${escapeHtml(q.id)}" class="text-xs text-rose-500 hover:text-rose-700 p-1.5 rounded-lg hover:bg-rose-50 dark:hover:bg-rose-950/40 transition" title="Usuń z powtórek" aria-label="Usuń z powtórek">
                <i data-lucide="trash-2" class="w-4 h-4"></i>
              </button>
            ` : `
              <button type="button" data-action="toggle-bookmark" data-id="${escapeHtml(q.id)}" class="text-xs text-amber-500 hover:text-amber-700 p-1.5 rounded-lg hover:bg-amber-50 dark:hover:bg-amber-950/40 transition" title="Usuń zakładkę" aria-label="Usuń zakładkę">
                <i data-lucide="bookmark-minus" class="w-4 h-4"></i>
              </button>
            `}
          </div>
        </div>

        <p class="text-sm font-bold text-slate-900 dark:text-white">${escapeHtml(q.question)}</p>

        <div class="text-xs text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-800/50 p-3 rounded-xl space-y-1">
          <span class="font-bold text-emerald-600 dark:text-emerald-400">Prawidłowa: ${escapeHtml(q.correct_option_id)}</span>
          ${q.explanation && q.explanation.simple_explanation ? `<p class="text-slate-500">${escapeHtml(q.explanation.simple_explanation)}</p>` : ''}
        </div>
      </div>
    `;
  }).join('');

  renderLucide();
}

export function renderReviewDrillCardView(reviewState) {
  const container = document.getElementById('review-drill-container');
  if (!container) return;

  const { drillQuestions, drillIndex, drillAnswered, drillSelectedOption } = reviewState;
  const q = drillQuestions[drillIndex];
  if (!q) return;

  const optionsHtml = renderQuestionOptionsHtml(q, {
    action: 'select-review-option',
    selectedOption: drillSelectedOption,
    showFeedback: drillAnswered,
    disabled: drillAnswered,
    hoverAccent: 'emerald'
  });

  let footerHtml = '';
  if (drillAnswered) {
    const isCorrect = String(drillSelectedOption) === String(q.correct_option_id);
    footerHtml = `
      <div class="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-slate-100 dark:border-slate-800">
        <div>
          ${isCorrect ? `
            <button type="button" data-action="master-review-question" data-id="${escapeHtml(q.id)}" class="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold flex items-center gap-2 shadow-sm transition">
              <i data-lucide="check-check" class="w-4 h-4"></i>
              <span>Opanowane! Usuń z powtórek i dalej</span>
            </button>
          ` : `
            <span class="text-xs text-rose-500 font-bold">Wymaga dalszego utrwalenia</span>
          `}
        </div>
        <button type="button" data-action="next-review-drill" class="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 shadow-sm transition">
          <span>Następne pytanie</span>
          <i data-lucide="chevron-right" class="w-4 h-4"></i>
        </button>
      </div>
    `;
  }

  container.innerHTML = `
    <div class="bg-white dark:bg-slate-900 rounded-3xl p-6 sm:p-8 border border-slate-200 dark:border-slate-800 shadow-sm space-y-6">
      <div class="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
        <div class="flex items-center gap-2">
          <span class="text-xs font-bold px-2.5 py-1 rounded-lg bg-emerald-100 dark:bg-emerald-950 text-emerald-800 dark:text-emerald-300">
            Trening Błędów: ${drillIndex + 1} / ${drillQuestions.length}
          </span>
          <span class="text-xs text-slate-500">${escapeHtml(q.category)}</span>
        </div>
        <button type="button" data-action="stop-review-drill" class="text-xs font-bold text-slate-500 hover:text-slate-800 dark:hover:text-white px-3 py-1 rounded-lg border border-slate-200 dark:border-slate-700 transition">
          Zakończ sesję
        </button>
      </div>

      <div class="text-base sm:text-lg font-bold text-slate-900 dark:text-white leading-relaxed">
        ${escapeHtml(q.question)}
      </div>

      <div class="space-y-3">
        ${optionsHtml}
      </div>

      ${footerHtml}
    </div>
  `;

  renderLucide();
}
