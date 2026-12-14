/**
 * Shared UI rendering components (zero inline event handlers, strict escaping).
 */

import { escapeHtml } from './utils.js';

/**
 * Reusable question options renderer for Learn, Exam, and Review Drill modes.
 * @param {Object} question
 * @param {Object} config
 * @param {string} config.action - data-action attribute value
 * @param {string|null|undefined} config.selectedOption
 * @param {boolean} [config.showFeedback=false]
 * @param {boolean} [config.disabled=false]
 * @param {string} [config.hoverAccent='blue'] - 'blue' | 'emerald'
 * @returns {string}
 */
export function renderQuestionOptionsHtml(question, config = {}) {
  const {
    action,
    selectedOption = null,
    showFeedback = false,
    disabled = false,
    hoverAccent = 'blue'
  } = config;

  const options = Array.isArray(question?.options) ? question.options : [];

  return options.map((opt, i) => {
    const optId = typeof opt === 'object' ? opt.id : String.fromCharCode(65 + i);
    const optText = typeof opt === 'object' ? opt.text : opt;
    const isSelected = selectedOption !== null && selectedOption !== undefined && String(optId) === String(selectedOption);
    const isCorrect = String(optId) === String(question.correct_option_id);

    let btnClasses = 'option-btn w-full p-4 rounded-2xl border text-left flex items-start gap-3.5 transition cursor-pointer ';
    let iconClasses = 'w-7 h-7 rounded-xl font-mono text-xs font-bold flex items-center justify-center shrink-0 border ';
    let iconInner = escapeHtml(optId);

    if (!showFeedback) {
      if (isSelected) {
        btnClasses += 'border-blue-600 bg-blue-50/80 dark:bg-blue-950/40 text-blue-900 dark:text-blue-100 ring-2 ring-blue-500/30';
        iconClasses += 'bg-blue-600 border-blue-600 text-white';
      } else {
        const hoverCls = hoverAccent === 'emerald'
          ? 'hover:border-emerald-500 hover:bg-emerald-50/20'
          : 'hover:border-blue-500 hover:bg-blue-50/40 dark:hover:bg-slate-700';
        btnClasses += `border-slate-200 dark:border-slate-700/80 bg-white dark:bg-slate-800 ${hoverCls} text-slate-800 dark:text-slate-100`;
        iconClasses += 'bg-slate-100 dark:bg-slate-700 border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-300';
      }
    } else if (isCorrect) {
      btnClasses += 'border-emerald-500 bg-emerald-50/80 dark:bg-emerald-950/40 text-emerald-950 dark:text-emerald-100 ring-2 ring-emerald-500/30';
      iconClasses += 'bg-emerald-600 border-emerald-600 text-white';
      iconInner = '<i data-lucide="check" class="w-4 h-4"></i>';
    } else if (isSelected && !isCorrect) {
      btnClasses += 'border-rose-500 bg-rose-50/80 dark:bg-rose-950/40 text-rose-950 dark:text-rose-100 ring-2 ring-rose-500/30';
      iconClasses += 'bg-rose-600 border-rose-600 text-white';
      iconInner = '<i data-lucide="x" class="w-4 h-4"></i>';
    } else {
      btnClasses += 'border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/50 opacity-60 text-slate-500 dark:text-slate-400';
      iconClasses += 'bg-slate-200 dark:bg-slate-800 border-slate-300 dark:border-slate-700 text-slate-500';
    }

    return `
      <button
        type="button"
        data-action="${escapeHtml(action)}"
        data-opt="${escapeHtml(optId)}"
        ${disabled ? 'disabled' : ''}
        class="${btnClasses}"
      >
        <span class="${iconClasses}">${iconInner}</span>
        <div class="flex-1 pt-0.5 text-sm sm:text-base leading-relaxed">${escapeHtml(optText)}</div>
      </button>
    `;
  }).join('');
}

/**
 * Shared detailed question-by-question breakdown renderer for Exam Results and History Detail.
 */
export function renderQuestionsBreakdownHtml(questions, userAnswers) {
  return (questions || []).map((q, idx) => {
    const userChoice = (userAnswers || {})[String(q.id)];
    const hasAnswered = userChoice !== undefined && userChoice !== null;
    const isCorrect = hasAnswered && String(userChoice) === String(q.correct_option_id);

    const exp = q.explanation || {};
    const simpleExp = exp.simple_explanation || (typeof exp === 'string' ? exp : '');
    const legalNorm = exp.legal_norm || '';

    return `
      <div class="bg-white dark:bg-slate-900 rounded-2xl p-5 border ${isCorrect ? 'border-emerald-200 dark:border-emerald-900/60' : 'border-rose-200 dark:border-rose-900/60'} shadow-sm space-y-4">
        <div class="flex items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 pb-3">
          <div class="flex items-center gap-2">
            <span class="w-6 h-6 rounded-lg text-xs font-mono font-bold flex items-center justify-center ${isCorrect ? 'bg-emerald-600 text-white' : 'bg-rose-600 text-white'}">
              ${idx + 1}
            </span>
            <span class="text-xs font-bold ${isCorrect ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'}">
              ${isCorrect ? 'Odpowiedź poprawna' : (hasAnswered ? 'Błędna odpowiedź' : 'Brak odpowiedzi')}
            </span>
          </div>
          <span class="text-xs text-slate-400 font-mono">${escapeHtml(q.category)}</span>
        </div>

        <div class="text-sm sm:text-base font-bold text-slate-900 dark:text-white">
          ${escapeHtml(q.question)}
        </div>

        <div class="space-y-2">
          ${(q.options || []).map((opt, i) => {
            const optId = typeof opt === 'object' ? opt.id : String.fromCharCode(65 + i);
            const optText = typeof opt === 'object' ? opt.text : opt;
            const isOptCorrect = String(optId) === String(q.correct_option_id);
            const isOptSelected = hasAnswered && String(optId) === String(userChoice);

            let rowClasses = 'p-3 rounded-xl text-xs sm:text-sm flex items-start gap-2.5 ';
            if (isOptCorrect) {
              rowClasses += 'bg-emerald-100/70 dark:bg-emerald-950/50 border border-emerald-300 dark:border-emerald-800 text-emerald-950 dark:text-emerald-200 font-semibold';
            } else if (isOptSelected && !isOptCorrect) {
              rowClasses += 'bg-rose-100/70 dark:bg-rose-950/50 border border-rose-300 dark:border-rose-800 text-rose-950 dark:text-rose-200';
            } else {
              rowClasses += 'bg-slate-50 dark:bg-slate-800/40 text-slate-600 dark:text-slate-400 border border-slate-100 dark:border-slate-800';
            }

            return `
              <div class="${rowClasses}">
                <span class="font-mono font-bold uppercase shrink-0">${escapeHtml(optId)}:</span>
                <span class="flex-1">${escapeHtml(optText)}</span>
                ${isOptCorrect ? '<span class="text-emerald-600 font-bold">✓ Prawidłowa</span>' : ''}
                ${isOptSelected && !isOptCorrect ? '<span class="text-rose-600 font-bold">✗ Twój wybór</span>' : ''}
              </div>
            `;
          }).join('')}
        </div>

        ${simpleExp || legalNorm ? `
          <div class="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/60 dark:border-slate-700/60 text-xs space-y-1.5">
            ${simpleExp ? `<p class="text-slate-700 dark:text-slate-300"><strong>Wyjaśnienie:</strong> ${escapeHtml(simpleExp)}</p>` : ''}
            ${legalNorm ? `<p class="text-slate-500 dark:text-slate-400"><strong>Norma:</strong> ${escapeHtml(legalNorm)}</p>` : ''}
          </div>
        ` : ''}
      </div>
    `;
  }).join('');
}

/**
 * Shared answer feedback + legal explanation block for Learn Mode and Landing Demo Mode.
 */
export function renderQuestionExplanationHtml(question, selectedOption) {
  const isCorrect = String(selectedOption) === String(question?.correct_option_id);
  const exp = question?.explanation || {};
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

  return `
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

export function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const toast = document.createElement('div');
  const colors = {
    success: 'bg-emerald-600 text-white',
    error: 'bg-rose-600 text-white',
    warning: 'bg-amber-600 text-white',
    info: 'bg-slate-800 dark:bg-slate-700 text-white'
  };

  toast.className = `p-3.5 rounded-2xl shadow-xl text-xs font-semibold flex items-center justify-between gap-3 pointer-events-auto transition-all transform duration-200 translate-y-2 opacity-0 ${colors[type] || colors.info}`;
  toast.innerHTML = `
    <div class="flex items-center gap-2">
      <span>${escapeHtml(message)}</span>
    </div>
    <button type="button" data-action="dismiss-toast" class="opacity-70 hover:opacity-100 p-1" aria-label="Zamknij">✕</button>
  `;

  container.appendChild(toast);
  requestAnimationFrame(() => {
    toast.classList.remove('translate-y-2', 'opacity-0');
  });

  setTimeout(() => {
    toast.classList.add('opacity-0', '-translate-y-2');
    setTimeout(() => toast.remove(), 250);
  }, 3500);
}
