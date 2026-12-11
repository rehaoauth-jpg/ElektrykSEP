/**
 * Statistics & Completed Exams History (Statystyki i Postępy) rendering helpers.
 */

import { escapeHtml, formatPolishDateTime, renderLucide } from '../utils.js';
import { renderQuestionsBreakdownHtml } from '../components.js';

export function renderStatsViewPanel({ stats, mistakes, history, categories, uniqueLearnCount, totalPoolCount }) {
  const totalAnsweredEl = document.getElementById('stats-total-answered');
  const uniqueLearnEl = document.getElementById('stats-unique-learn');
  const accuracyRateEl = document.getElementById('stats-accuracy-rate');
  const examsRatioEl = document.getElementById('stats-exams-ratio');
  const examsRateEl = document.getElementById('stats-exams-rate');
  const mistakesCountEl = document.getElementById('stats-mistakes-count');
  const categoryBarsEl = document.getElementById('stats-category-bars');
  const historyListEl = document.getElementById('stats-exam-history-list');
  const clearHistoryBtn = document.getElementById('btn-clear-exam-history');

  const accuracy = stats.totalAnswered > 0 ? Math.round((stats.totalCorrect / stats.totalAnswered) * 100) : 0;
  const examPassRate = stats.examsAttempted > 0 ? Math.round((stats.examsPassed / stats.examsAttempted) * 100) : 0;
  const mistakeCount = Object.keys(mistakes).length;

  if (totalAnsweredEl) totalAnsweredEl.textContent = stats.totalAnswered;
  if (uniqueLearnEl) uniqueLearnEl.textContent = `${uniqueLearnCount} / ${totalPoolCount} unikalnych pytań w Trybie Nauki`;
  if (accuracyRateEl) accuracyRateEl.textContent = `${accuracy}%`;
  if (examsRatioEl) examsRatioEl.textContent = `${stats.examsPassed} / ${stats.examsAttempted}`;
  if (examsRateEl) examsRateEl.textContent = `Zdawalność: ${examPassRate}%`;
  if (mistakesCountEl) mistakesCountEl.textContent = mistakeCount;

  if (categoryBarsEl) {
    if (!categories || categories.length === 0) {
      categoryBarsEl.innerHTML = '<p class="text-xs text-slate-400">Brak danych kategorii</p>';
    } else {
      categoryBarsEl.innerHTML = categories.map(cat => {
        const name = cat.category || cat.name || cat;
        const catStat = (stats.categories && stats.categories[name]) ? stats.categories[name] : { answered: 0, correct: 0 };
        const catAcc = catStat.answered > 0 ? Math.round((catStat.correct / catStat.answered) * 100) : 0;

        return `
          <div class="space-y-1">
            <div class="flex items-center justify-between text-xs font-semibold">
              <span class="text-slate-700 dark:text-slate-300">${escapeHtml(name)}</span>
              <span class="text-slate-500 font-mono">${catAcc}% (${catStat.correct}/${catStat.answered})</span>
            </div>
            <div class="w-full bg-slate-200 dark:bg-slate-800 h-2 rounded-full overflow-hidden">
              <div class="progress-fill bg-blue-600 h-full rounded-full w-0" data-progress-width="${catAcc}"></div>
            </div>
          </div>
        `;
      }).join('');
      categoryBarsEl.querySelectorAll('[data-progress-width]').forEach((bar) => {
        const pct = Math.max(0, Math.min(100, Number(bar.dataset.progressWidth) || 0));
        bar.style.width = `${pct}%`;
      });
    }
  }

  if (clearHistoryBtn) {
    clearHistoryBtn.disabled = history.length === 0;
    clearHistoryBtn.classList.toggle('opacity-40', history.length === 0);
    clearHistoryBtn.classList.toggle('cursor-not-allowed', history.length === 0);
  }

  if (historyListEl) {
    if (history.length === 0) {
      historyListEl.innerHTML = `
        <div class="p-6 rounded-2xl bg-slate-50 dark:bg-slate-800/40 border border-dashed border-slate-200 dark:border-slate-700 text-center space-y-2">
          <p class="text-xs sm:text-sm font-semibold text-slate-600 dark:text-slate-300">Nie ukończono jeszcze żadnej symulacji egzaminu.</p>
          <p class="text-xs text-slate-400">Po zakończeniu testu w trybie Symulacji Egzaminu pojawi się tutaj pełna historia z podglądem odpowiedzi.</p>
        </div>
      `;
    } else {
      const scopeMap = { ALL: 'E + D', E: 'Stanowisko E', D: 'Stanowisko D' };
      historyListEl.innerHTML = history.map(entry => {
        const passed = Boolean(entry.passed);
        const scopeLabel = scopeMap[String(entry.scope || 'ALL').toUpperCase()] || entry.scope;
        const dateStr = formatPolishDateTime(entry.finishedAt || entry.startedAt);
        const durSec = Number(entry.timeSpentSeconds) || 0;
        const durStr = `${Math.floor(durSec / 60)} min ${durSec % 60} s`;

        return `
          <div class="p-4 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/80 dark:border-slate-700/60 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:border-blue-300 dark:hover:border-blue-800 transition">
            <div class="space-y-1">
              <div class="flex flex-wrap items-center gap-2">
                <span class="px-2.5 py-0.5 rounded-full text-[11px] font-extrabold uppercase ${passed ? 'bg-emerald-600 text-white' : 'bg-rose-600 text-white'}">
                  ${passed ? 'ZDANY' : 'NIEZDANY'}
                </span>
                <span class="px-2 py-0.5 rounded-lg bg-blue-100 dark:bg-blue-950 text-blue-800 dark:text-blue-300 text-[11px] font-bold">
                  ${escapeHtml(scopeLabel)}
                </span>
                <span class="text-xs text-slate-500 dark:text-slate-400 font-mono">${escapeHtml(dateStr)}</span>
              </div>
              <div class="text-sm font-bold text-slate-900 dark:text-white">
                Wynik: <span class="${passed ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'}">${escapeHtml(entry.score)}/${escapeHtml(entry.total)} (${escapeHtml(entry.percent)}%)</span>
                <span class="text-xs font-normal text-slate-500 ml-2">• Czas: ${durStr}</span>
              </div>
            </div>
            <button type="button" data-action="view-exam-history" data-id="${escapeHtml(entry.id)}" class="px-4 py-2 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-bold text-slate-700 dark:text-slate-200 flex items-center gap-1.5 shadow-sm self-start sm:self-auto transition">
              <i data-lucide="eye" class="w-4 h-4 text-blue-600"></i>
              <span>Podgląd odpowiedzi</span>
            </button>
          </div>
        `;
      }).join('');
    }
  }

  renderLucide();
}

export function openExamHistoryDetailModal(entry) {
  const modal = document.getElementById('modal-exam-history-detail');
  const titleEl = document.getElementById('modal-history-title');
  const subtitleEl = document.getElementById('modal-history-subtitle');
  const bodyEl = document.getElementById('modal-history-body');

  const scopeMap = { ALL: 'Pełny (E + D)', E: 'Eksploatacja (E)', D: 'Dozór (D)' };
  const scopeLabel = scopeMap[String(entry.scope || 'ALL').toUpperCase()] || entry.scope;
  const dateStr = formatPolishDateTime(entry.finishedAt || entry.startedAt);
  const durSec = Number(entry.timeSpentSeconds) || 0;
  const durStr = `${Math.floor(durSec / 60)} min ${durSec % 60} s`;
  const passed = Boolean(entry.passed);

  if (titleEl) {
    titleEl.textContent = `Egzamin ${scopeLabel} — ${passed ? 'ZDANY' : 'NIEZDANY'} (${entry.score}/${entry.total}, ${entry.percent}%)`;
  }
  if (subtitleEl) {
    subtitleEl.textContent = `Data: ${dateStr} • Czas trwania: ${durStr}`;
  }
  if (bodyEl) {
    const questions = Array.isArray(entry.questions) ? entry.questions : [];
    if (questions.length === 0) {
      bodyEl.innerHTML = '<p class="text-sm text-slate-500">Brak zapisanych szczegółów pytań dla tego podejścia.</p>';
    } else {
      bodyEl.innerHTML = renderQuestionsBreakdownHtml(questions, entry.userAnswers || {});
    }
  }

  if (modal) {
    modal.classList.remove('hidden');
    modal.classList.add('flex');
  }
  renderLucide();
}
