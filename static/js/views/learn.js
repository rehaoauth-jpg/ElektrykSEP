/**
 * Learn Mode (Tryb Nauki - Krok po kroku) rendering helpers.
 */

import { escapeHtml, renderLucide } from '../utils.js';
import { renderQuestionOptionsHtml } from '../components.js';

export function updateLearnScopeButtonsUI(scope) {
  ['ALL', 'E', 'D'].forEach(s => {
    const btn = document.getElementById(`scope-btn-${s}`);
    if (!btn) return;
    if (s === scope) {
      btn.className = 'learn-scope-btn px-3 py-1.5 text-xs font-bold rounded-lg bg-white dark:bg-slate-700 text-blue-600 dark:text-blue-400 shadow-sm transition';
    } else {
      btn.className = 'learn-scope-btn px-3 py-1.5 text-xs font-medium rounded-lg text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white transition';
    }
  });
}

export function renderLearnView({ learnState, isBookmarked }) {
  const container = document.getElementById('learn-card-container');
  const counter = document.getElementById('learn-progress-counter');
  const bar = document.getElementById('learn-progress-bar');
  const prevBtn = document.getElementById('learn-btn-prev');
  const nextBtn = document.getElementById('learn-btn-next');

  const { filteredQuestions, currentIndex, selectedOption, answered, answeredMap } = learnState;
  const total = filteredQuestions.length;

  if (!container) return;

  if (total === 0) {
    container.innerHTML = `
      <div class="bg-white dark:bg-slate-900 rounded-3xl p-8 sm:p-12 border border-slate-200 dark:border-slate-800 text-center space-y-4 animate-fade-in shadow-sm">
        <div class="w-16 h-16 mx-auto rounded-2xl bg-amber-500/10 text-amber-500 flex items-center justify-center">
          <i data-lucide="filter-x" class="w-8 h-8"></i>
        </div>
        <h3 class="text-lg font-bold text-slate-900 dark:text-white">Brak pytań spełniających wybrane kryteria</h3>
        <p class="text-xs sm:text-sm text-slate-500 max-w-md mx-auto">Dla wybranego zakresu (${escapeHtml(learnState.scope)}) i kategorii (${escapeHtml(learnState.category)}) nie znaleziono żadnych pytań.</p>
        <div class="pt-2">
          <button type="button" data-action="reset-learn-filters" class="px-6 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold text-xs shadow-md shadow-blue-500/20 transition flex items-center gap-2 mx-auto">
            <i data-lucide="rotate-ccw" class="w-4 h-4"></i>
            <span>Zresetuj filtry i pokaż wszystkie pytania</span>
          </button>
        </div>
      </div>
    `;
    if (counter) counter.textContent = '0 z 0';
    if (bar) bar.style.width = '0%';
    if (prevBtn) prevBtn.disabled = true;
    if (nextBtn) nextBtn.disabled = true;
    renderLucide();
    return;
  }

  const q = filteredQuestions[currentIndex];
  const bookmarked = isBookmarked(q.id);
  const prevAttempt = answeredMap ? answeredMap[String(q.id)] : null;

  if (counter) counter.textContent = `Pytanie ${currentIndex + 1} z ${total}`;
  if (bar) bar.style.width = `${Math.round(((currentIndex + 1) / total) * 100)}%`;
  if (prevBtn) prevBtn.disabled = currentIndex === 0;
  if (nextBtn) nextBtn.disabled = currentIndex === total - 1;

  const scopeBadgeColors = {
    E: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-300 dark:border-emerald-800',
    D: 'bg-purple-100 text-purple-800 dark:bg-purple-950 dark:text-purple-300 border-purple-300 dark:border-purple-800',
    ALL: 'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border-blue-300 dark:border-blue-800'
  };
  const scopeLabel = q.scope === 'ALL' ? 'E + D (Komplet)' : (q.scope === 'E' ? 'Stanowisko E' : 'Stanowisko D');

  let prevStatusHtml = '';
  if (!answered && prevAttempt) {
    if (prevAttempt.isCorrect) {
      prevStatusHtml = `
        <div class="inline-flex items-center gap-1.5 px-3 py-1 rounded-xl bg-emerald-50 dark:bg-emerald-950/50 border border-emerald-200 dark:border-emerald-800/70 text-emerald-700 dark:text-emerald-300 text-xs font-semibold">
          <i data-lucide="check-circle-2" class="w-3.5 h-3.5"></i>
          <span>Rozwiązano wcześniej: ✓ Poprawnie (możesz ćwiczyć ponownie)</span>
        </div>
      `;
    } else {
      prevStatusHtml = `
        <div class="inline-flex items-center gap-1.5 px-3 py-1 rounded-xl bg-rose-50 dark:bg-rose-950/50 border border-rose-200 dark:border-rose-800/70 text-rose-700 dark:text-rose-300 text-xs font-semibold">
          <i data-lucide="alert-circle" class="w-3.5 h-3.5"></i>
          <span>Rozwiązano wcześniej: ✗ Błędnie (wybrano: ${escapeHtml(prevAttempt.selectedOption || '?')} — spróbuj ponownie)</span>
        </div>
      `;
    }
  }

  const optionsHtml = renderQuestionOptionsHtml(q, {
    action: 'select-learn-option',
    selectedOption,
    showFeedback: answered,
    disabled: answered,
    hoverAccent: 'blue'
  });

  let explanationHtml = '';
  if (answered) {
    const isCorrect = String(selectedOption) === String(q.correct_option_id);
    const exp = q.explanation || {};
    const simpleExp = exp.simple_explanation || (typeof exp === 'string' ? exp : '');
    const legalNorm = exp.legal_norm || '';
    const whyOthers = exp.why_others_wrong || '';

    let whyOthersFormatted = '';
    if (typeof whyOthers === 'object' && whyOthers !== null && !Array.isArray(whyOthers)) {
      whyOthersFormatted = Object.entries(whyOthers).map(([key, val]) => `
        <div class="flex items-start gap-2 text-xs">
          <span class="font-bold text-rose-500 dark:text-rose-400 font-mono">${escapeHtml(key)}:</span>
          <span class="text-slate-600 dark:text-slate-300">${escapeHtml(val)}</span>
        </div>
      `).join('');
    } else if (whyOthers) {
      whyOthersFormatted = `<p class="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">${escapeHtml(String(whyOthers))}</p>`;
    }

    explanationHtml = `
      <div class="mt-6 rounded-2xl p-5 border animate-fade-in ${isCorrect ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-950 dark:text-emerald-100' : 'bg-rose-500/10 border-rose-500/30 text-rose-950 dark:text-rose-100'}">
        <div class="flex items-center gap-2 mb-3">
          <div class="w-7 h-7 rounded-xl flex items-center justify-center ${isCorrect ? 'bg-emerald-600 text-white' : 'bg-rose-600 text-white'}">
            <i data-lucide="${isCorrect ? 'check' : 'x'}" class="w-4 h-4"></i>
          </div>
          <span class="font-extrabold text-sm sm:text-base">
            ${isCorrect ? 'Świetnie! Prawidłowa odpowiedź' : 'Niestety, to błąd! Zobacz wyjaśnienie poniżej'}
          </span>
        </div>

        ${simpleExp ? `
          <div class="space-y-1 mt-3 pt-3 border-t border-slate-200/50 dark:border-slate-700/50">
            <span class="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
              <i data-lucide="lightbulb" class="w-3.5 h-3.5 text-amber-500"></i> Wyjaśnienie zasady:
            </span>
            <p class="text-xs sm:text-sm text-slate-700 dark:text-slate-200 leading-relaxed">${escapeHtml(simpleExp)}</p>
          </div>
        ` : ''}

        ${whyOthersFormatted ? `
          <div class="space-y-1.5 mt-3 pt-3 border-t border-slate-200/50 dark:border-slate-700/50">
            <span class="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
              <i data-lucide="alert-triangle" class="w-3.5 h-3.5 text-amber-500"></i> Dlaczego pozostałe opcje są błędne:
            </span>
            <div class="space-y-1 pt-1">
              ${whyOthersFormatted}
            </div>
          </div>
        ` : ''}

        ${legalNorm ? `
          <div class="mt-3 pt-3 border-t border-slate-200/50 dark:border-slate-700/50 flex flex-wrap items-center gap-2">
            <span class="text-xs font-bold text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
              <i data-lucide="scale" class="w-3.5 h-3.5 text-blue-500"></i> Podstawa prawna / Norma:
            </span>
            <span class="px-2.5 py-1 rounded-lg bg-blue-100 dark:bg-blue-950/80 text-blue-800 dark:text-blue-300 border border-blue-300 dark:border-blue-800 font-mono text-xs font-semibold">
              ${escapeHtml(legalNorm)}
            </span>
          </div>
        ` : ''}
      </div>
    `;
  }

  container.innerHTML = `
    <div class="bg-white dark:bg-slate-900 rounded-3xl p-6 sm:p-8 border border-slate-200 dark:border-slate-800 shadow-sm space-y-5">
      <div class="flex items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800/80 pb-4">
        <div class="flex flex-wrap items-center gap-2">
          <span class="px-2.5 py-1 rounded-lg border text-xs font-bold uppercase ${scopeBadgeColors[q.scope] || scopeBadgeColors.ALL}">
            ${scopeLabel}
          </span>
          <span class="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 text-xs font-semibold">
            ${escapeHtml(q.category)}
          </span>
          <span class="text-xs font-mono text-slate-400">ID: ${escapeHtml(q.id)}</span>
        </div>

        <button
          type="button"
          data-action="toggle-bookmark"
          data-id="${escapeHtml(q.id)}"
          title="${bookmarked ? 'Usuń z zakładek' : 'Dodaj do zakładek'}"
          aria-label="Zakładka"
          class="p-2 rounded-xl transition ${bookmarked ? 'text-amber-500 bg-amber-50 dark:bg-amber-950/40' : 'text-slate-400 hover:text-amber-500 hover:bg-slate-100 dark:hover:bg-slate-800'}"
        >
          <i data-lucide="bookmark" class="w-5 h-5 ${bookmarked ? 'fill-amber-500' : ''}"></i>
        </button>
      </div>

      ${prevStatusHtml}

      <div class="text-base sm:text-lg font-bold text-slate-900 dark:text-white leading-relaxed">
        ${escapeHtml(q.question)}
      </div>

      <div class="space-y-3">
        ${optionsHtml}
      </div>

      ${explanationHtml}
    </div>
  `;

  renderLucide();
}
