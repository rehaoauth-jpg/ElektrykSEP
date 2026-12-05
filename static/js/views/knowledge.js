/**
 * Knowledge Base & Live Search (Baza Wiedzy / Wyszukiwarka) rendering helpers.
 */

import { escapeHtml, highlightSearchTerm, removeDiacritics, renderLucide } from '../utils.js';

export function filterKnowledgeQuestions(allQuestions, knowledgeState) {
  const { searchTerm, scope, category } = knowledgeState;
  const lowerTerm = searchTerm.toLowerCase();
  const normalizedTerm = removeDiacritics(searchTerm);

  return allQuestions.filter(q => {
    if (scope !== 'ALL' && q.scope !== scope && q.scope !== 'ALL') return false;
    if (category !== 'ALL' && q.category !== category) return false;

    if (lowerTerm.length > 0) {
      const matchField = (field) => {
        if (!field) return false;
        const str = String(field);
        return str.toLowerCase().includes(lowerTerm) || removeDiacritics(str).includes(normalizedTerm);
      };

      const matchQuestion = matchField(q.question);
      const matchCategory = matchField(q.category);
      const matchOptions = (q.options || []).some(opt => {
        const txt = typeof opt === 'object' ? opt.text : opt;
        return matchField(txt);
      });
      const exp = q.explanation || {};
      const simpleExp = exp.simple_explanation || (typeof exp === 'string' ? exp : '');
      const legalNorm = exp.legal_norm || '';
      const matchExp = matchField(simpleExp) || matchField(legalNorm);

      return matchQuestion || matchCategory || matchOptions || matchExp;
    }

    return true;
  });
}

export function renderKnowledgeView({ knowledgeState, isBookmarked }) {
  const container = document.getElementById('knowledge-cards-container');
  const countEl = document.getElementById('knowledge-results-count');
  const results = knowledgeState.filtered || [];

  if (countEl) countEl.textContent = `Znaleziono: ${results.length} pytań`;
  if (!container) return;

  if (results.length === 0) {
    container.innerHTML = `
      <div class="bg-white dark:bg-slate-900 rounded-3xl p-8 sm:p-12 border border-slate-200 dark:border-slate-800 text-center space-y-4 animate-fade-in shadow-sm">
        <div class="w-16 h-16 mx-auto rounded-2xl bg-amber-500/10 text-amber-500 flex items-center justify-center">
          <i data-lucide="search-x" class="w-8 h-8"></i>
        </div>
        <h3 class="text-base sm:text-lg font-bold text-slate-900 dark:text-white">Brak pytań pasujących do wyszukiwania</h3>
        <p class="text-xs sm:text-sm text-slate-500 max-w-md mx-auto">
          Nie znaleziono pozycji dla: <strong>"${escapeHtml(knowledgeState.searchTerm || 'wybranych filtrów')}"</strong>.
        </p>
        <div class="pt-2">
          <button type="button" data-action="clear-knowledge-filters" class="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold text-xs shadow-md shadow-blue-500/20 transition flex items-center gap-2 mx-auto">
            <i data-lucide="rotate-ccw" class="w-4 h-4"></i>
            <span>Wyczyść filtry i pokaż całą bazę</span>
          </button>
        </div>
      </div>
    `;
    renderLucide();
    return;
  }

  const term = knowledgeState.searchTerm;

  container.innerHTML = results.map(q => {
    const bookmarked = isBookmarked(q.id);
    const exp = q.explanation || {};
    const simpleExp = exp.simple_explanation || (typeof exp === 'string' ? exp : '');
    const legalNorm = exp.legal_norm || '';
    const scopeLabel = q.scope === 'ALL' ? 'E + D' : (q.scope === 'E' ? 'Stanowisko E' : 'Stanowisko D');

    return `
      <div class="bg-white dark:bg-slate-900 rounded-2xl p-5 sm:p-6 border border-slate-200 dark:border-slate-800 shadow-sm space-y-4 hover:border-slate-300 dark:hover:border-slate-700 transition">
        <div class="flex items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 pb-3">
          <div class="flex flex-wrap items-center gap-2">
            <span class="px-2 py-0.5 rounded text-[11px] font-bold uppercase bg-blue-100 dark:bg-blue-950 text-blue-800 dark:text-blue-300">
              ${scopeLabel}
            </span>
            <span class="text-xs font-semibold text-slate-600 dark:text-slate-400">${highlightSearchTerm(q.category, term)}</span>
            <span class="text-xs font-mono text-slate-400">ID: ${escapeHtml(q.id)}</span>
          </div>

          <div class="flex items-center gap-1">
            <button type="button" data-action="copy-question" data-id="${escapeHtml(q.id)}" title="Kopiuj pytanie" aria-label="Kopiuj pytanie" class="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition">
              <i data-lucide="copy" class="w-4 h-4"></i>
            </button>
            <button type="button" data-action="toggle-bookmark" data-id="${escapeHtml(q.id)}" title="Zakładka" aria-label="Zakładka" class="p-1.5 rounded-lg ${bookmarked ? 'text-amber-500' : 'text-slate-400 hover:text-amber-500'} hover:bg-slate-100 dark:hover:bg-slate-800 transition">
              <i data-lucide="bookmark" class="w-4 h-4 ${bookmarked ? 'fill-amber-500' : ''}"></i>
            </button>
          </div>
        </div>

        <div class="text-sm sm:text-base font-bold text-slate-900 dark:text-white leading-relaxed">
          ${highlightSearchTerm(q.question, term)}
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
          ${(q.options || []).map((opt, i) => {
            const optId = typeof opt === 'object' ? opt.id : String.fromCharCode(65 + i);
            const optText = typeof opt === 'object' ? opt.text : opt;
            const isCorrect = String(optId) === String(q.correct_option_id);

            return `
              <div class="p-2.5 rounded-xl border flex items-start gap-2 ${isCorrect ? 'bg-emerald-50 dark:bg-emerald-950/40 border-emerald-300 dark:border-emerald-800 font-semibold text-emerald-950 dark:text-emerald-200' : 'bg-slate-50 dark:bg-slate-800/40 border-slate-100 dark:border-slate-800 text-slate-600 dark:text-slate-400'}">
                <span class="font-mono font-bold uppercase shrink-0">${escapeHtml(optId)}:</span>
                <span class="flex-1">${highlightSearchTerm(optText, term)}</span>
                ${isCorrect ? '<span class="text-emerald-600 font-bold shrink-0">✓</span>' : ''}
              </div>
            `;
          }).join('')}
        </div>

        ${simpleExp || legalNorm ? `
          <div class="mt-3 p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/60 dark:border-slate-700/60 text-xs space-y-1.5">
            ${simpleExp ? `<p class="text-slate-700 dark:text-slate-300"><strong>💡 Wyjaśnienie:</strong> ${highlightSearchTerm(simpleExp, term)}</p>` : ''}
            ${legalNorm ? `<p class="text-slate-500 dark:text-slate-400"><strong>📜 Podstawa prawna / Norma:</strong> <span class="font-mono font-semibold">${highlightSearchTerm(legalNorm, term)}</span></p>` : ''}
          </div>
        ` : ''}
      </div>
    `;
  }).join('');

  renderLucide();
}
