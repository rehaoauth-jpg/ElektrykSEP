/**
 * Exam Simulation Mode (Tryb Symulacji Egzaminu) rendering helpers.
 */

import { escapeHtml, renderLucide, soundfx } from '../utils.js';
import { renderQuestionOptionsHtml, renderQuestionsBreakdownHtml } from '../components.js';

export function updateExamScopeCardsUI(val) {
  document.querySelectorAll('.exam-scope-card').forEach(card => {
    const cardVal = card.getAttribute('data-val');
    const radio = card.querySelector('input[type="radio"]');
    if (cardVal === val) {
      card.className = 'cursor-pointer border-2 border-blue-600 bg-blue-50/50 dark:bg-blue-950/20 rounded-2xl p-4 flex flex-col justify-between transition hover:border-blue-500 exam-scope-card';
      if (radio) radio.checked = true;
    } else {
      card.className = 'cursor-pointer border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 rounded-2xl p-4 flex flex-col justify-between transition hover:border-blue-500 exam-scope-card';
      if (radio) radio.checked = false;
    }
  });
}

export function renderExamStartScreenView(activeExam) {
  const banner = document.getElementById('exam-resume-banner');
  if (!banner) return;

  if (!activeExam || !Array.isArray(activeExam.questions) || activeExam.questions.length === 0) {
    banner.classList.add('hidden');
    banner.innerHTML = '';
    return;
  }

  const total = activeExam.questions.length;
  const answeredCount = Object.values(activeExam.userAnswers || {}).filter(v => v !== undefined && v !== null).length;
  const remSec = Math.max(0, Number(activeExam.remainingSeconds) || 0);
  const mins = Math.floor(remSec / 60);
  const secs = remSec % 60;
  const timeFormatted = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  const scopeMap = { ALL: 'Pełny (E + D)', E: 'Eksploatacja (E)', D: 'Dozór (D)' };
  const scopeLabel = scopeMap[String(activeExam.scope || 'ALL').toUpperCase()] || activeExam.scope;
  const currentPos = Math.min(total, (Number(activeExam.currentIndex) || 0) + 1);

  banner.classList.remove('hidden');
  banner.innerHTML = `
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div class="space-y-1.5">
        <div class="flex items-center gap-2">
          <span class="px-2.5 py-0.5 rounded-full text-[11px] font-extrabold uppercase bg-amber-500 text-white">
            Niezakończony egzamin w toku
          </span>
          <span class="text-xs font-bold text-slate-600 dark:text-slate-300">${escapeHtml(scopeLabel)}</span>
        </div>
        <p class="text-sm font-bold text-slate-900 dark:text-white">
          Zapisano ${answeredCount}/${total} odpowiedzi • Pytanie ${currentPos}/${total} • Pozostały czas: <span class="font-mono text-amber-600 dark:text-amber-400">${timeFormatted}</span>
        </p>
        <p class="text-xs text-slate-500 dark:text-slate-400">
          Możesz kontynuować dokładnie od miejsca, w którym przerwano (również z innego urządzenia).
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 shrink-0">
        <button type="button" data-action="resume-active-exam" class="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-extrabold shadow-md shadow-blue-500/20 transition flex items-center gap-1.5">
          <i data-lucide="play" class="w-4 h-4 fill-white"></i>
          <span>Kontynuuj egzamin</span>
        </button>
        <button type="button" data-action="abandon-active-exam" class="px-4 py-2.5 rounded-xl border border-rose-200 dark:border-rose-800 text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40 text-xs font-bold transition">
          Porzuć i zacznij nowy
        </button>
      </div>
    </div>
  `;
  renderLucide();
}

export function renderExamGridView(examState) {
  const grid = document.getElementById('exam-grid-matrix');
  if (!grid) return;

  const { questions, currentIndex, userAnswers, flagged } = examState;

  grid.innerHTML = questions.map((q, idx) => {
    const isCurrent = idx === currentIndex;
    const userAnswer = (userAnswers || {})[String(q.id)];
    const isAnswered = userAnswer !== undefined && userAnswer !== null;
    const isFlagged = (flagged || {})[String(q.id)];

    let btnClass = 'h-9 rounded-xl font-mono text-xs font-bold transition flex items-center justify-center relative ';
    if (isCurrent) {
      btnClass += 'ring-2 ring-blue-600 ring-offset-2 dark:ring-offset-slate-900 ';
    }
    if (isAnswered) {
      btnClass += 'bg-blue-600 text-white shadow-sm ';
    } else {
      btnClass += 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700 ';
    }

    const flagDot = isFlagged
      ? '<span class="absolute -top-1 -right-1 w-2.5 h-2.5 bg-amber-400 rounded-full border-2 border-white dark:border-slate-900"></span>'
      : '';

    return `
      <button
        type="button"
        data-action="jump-exam-question"
        data-idx="${idx}"
        class="${btnClass}"
        title="Pytanie ${idx + 1}"
        aria-label="Przejdź do pytania ${idx + 1}"
      >
        ${idx + 1}
        ${flagDot}
      </button>
    `;
  }).join('');
}

export function renderExamQuestionView(examState) {
  const container = document.getElementById('exam-question-card');
  const prevBtn = document.getElementById('exam-btn-prev');
  const nextBtn = document.getElementById('exam-btn-next');
  const flagBtn = document.getElementById('exam-btn-flag');

  const { questions, currentIndex, userAnswers, flagged } = examState;
  const q = questions[currentIndex];
  if (!container || !q) return;

  if (prevBtn) prevBtn.disabled = currentIndex === 0;
  if (nextBtn) {
    if (currentIndex === questions.length - 1) {
      nextBtn.innerHTML = '<span>Zakończ i oceń</span><i data-lucide="check-circle" class="w-4 h-4"></i>';
    } else {
      nextBtn.innerHTML = '<span>Następne</span><i data-lucide="chevron-right" class="w-4 h-4"></i>';
    }
  }

  if (flagBtn) {
    const isFlagged = flagged[String(q.id)];
    if (isFlagged) {
      flagBtn.className = 'px-3 py-1.5 rounded-xl border border-amber-400 bg-amber-50 dark:bg-amber-950/40 text-amber-600 dark:text-amber-400 text-xs font-semibold flex items-center gap-1.5 transition';
    } else {
      flagBtn.className = 'px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 text-xs font-semibold flex items-center gap-1.5 hover:bg-slate-50 dark:hover:bg-slate-800 transition';
    }
  }

  const selectedOpt = userAnswers[String(q.id)];
  const optionsHtml = renderQuestionOptionsHtml(q, {
    action: 'select-exam-option',
    selectedOption: selectedOpt,
    showFeedback: false,
    disabled: false,
    hoverAccent: 'blue'
  });

  container.innerHTML = `
    <div class="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
      <div class="flex items-center gap-2">
        <span class="text-xs font-bold px-2.5 py-1 rounded-lg bg-blue-100 dark:bg-blue-950 text-blue-800 dark:text-blue-300">
          Pytanie ${currentIndex + 1} z ${questions.length}
        </span>
        <span class="text-xs font-medium text-slate-500">
          ${escapeHtml(q.category)}
        </span>
      </div>
      <span class="text-xs font-mono text-slate-400">ID: ${escapeHtml(q.id)}</span>
    </div>

    <div class="text-base sm:text-lg font-bold text-slate-900 dark:text-white leading-relaxed">
      ${escapeHtml(q.question)}
    </div>

    <div class="space-y-3">
      ${optionsHtml}
    </div>
  `;

  renderLucide();
}

/**
 * Shown while the exam result is being graded on the server, or when submitting failed.
 * Answers stay in examState, so a retry sends the same payload again.
 */
export function renderExamSubmitPendingView(examState, errorMessage) {
  const banner = document.getElementById('exam-result-banner');
  const breakdown = document.getElementById('exam-breakdown-list');

  if (banner) {
    banner.className = 'rounded-3xl p-6 sm:p-8 border shadow-lg text-center space-y-4 bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 text-slate-900 dark:text-white';
    if (errorMessage) {
      banner.innerHTML = `
        <h2 class="text-2xl sm:text-3xl font-extrabold">Nie udało się zapisać wyniku</h2>
        <p class="text-sm text-slate-600 dark:text-slate-300">${escapeHtml(errorMessage)}</p>
        <button type="button" data-action="retry-exam-submit" class="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-extrabold shadow-md shadow-blue-500/20 transition">
          Spróbuj ponownie
        </button>
      `;
    } else {
      banner.innerHTML = `
        <h2 class="text-2xl sm:text-3xl font-extrabold">Sprawdzanie egzaminu...</h2>
        <p class="text-sm text-slate-600 dark:text-slate-300">Wynik jest obliczany na serwerze.</p>
      `;
    }
  }

  if (breakdown) {
    breakdown.innerHTML = '';
  }

  renderLucide();
}

export function renderExamResultsView(examState, { score, total, percent, passed, timeSpentSeconds }) {
  const banner = document.getElementById('exam-result-banner');
  const breakdown = document.getElementById('exam-breakdown-list');

  const minutes = Math.floor(timeSpentSeconds / 60);
  const seconds = timeSpentSeconds % 60;
  const timeStr = `${minutes} min ${seconds} s`;

  if (banner) {
    if (passed) {
      soundfx.playSuccess();
      banner.className = 'rounded-3xl p-6 sm:p-8 border shadow-lg text-center space-y-4 bg-gradient-to-b from-emerald-500/15 via-emerald-500/5 to-transparent border-emerald-500/30 text-emerald-950 dark:text-emerald-100';
      banner.innerHTML = `
        <div class="w-20 h-20 mx-auto rounded-3xl bg-emerald-600 text-white flex items-center justify-center shadow-lg shadow-emerald-500/30">
          <i data-lucide="award" class="w-12 h-12"></i>
        </div>
        <div>
          <span class="inline-block px-3 py-1 rounded-full text-xs font-extrabold bg-emerald-600 text-white uppercase tracking-wider mb-2">
            EGZAMIN ZDANY (WYNIK POZYTYWNY)
          </span>
          <h2 class="text-3xl sm:text-4xl font-extrabold text-slate-900 dark:text-white">Gratulacje! Zdałeś egzamin SEP G1</h2>
          <p class="text-sm text-slate-600 dark:text-slate-300 mt-1">Twój wynik kwalifikuje Cię do uzyskania świadectwa kwalifikacyjnego.</p>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 max-w-xl mx-auto pt-2">
          <div class="p-3 rounded-2xl bg-white/80 dark:bg-slate-800/80 border border-emerald-500/20 text-center">
            <span class="text-xs text-slate-500 block">Wynik</span>
            <span class="text-xl font-extrabold text-emerald-600 dark:text-emerald-400">${score} / ${total}</span>
          </div>
          <div class="p-3 rounded-2xl bg-white/80 dark:bg-slate-800/80 border border-emerald-500/20 text-center">
            <span class="text-xs text-slate-500 block">Skuteczność</span>
            <span class="text-xl font-extrabold text-emerald-600 dark:text-emerald-400">${percent}%</span>
          </div>
          <div class="p-3 rounded-2xl bg-white/80 dark:bg-slate-800/80 border border-emerald-500/20 text-center">
            <span class="text-xs text-slate-500 block">Wymagany próg</span>
            <span class="text-xl font-extrabold text-slate-700 dark:text-slate-300">80%</span>
          </div>
          <div class="p-3 rounded-2xl bg-white/80 dark:bg-slate-800/80 border border-emerald-500/20 text-center">
            <span class="text-xs text-slate-500 block">Czas trwania</span>
            <span class="text-xl font-extrabold text-slate-700 dark:text-slate-300">${timeStr}</span>
          </div>
        </div>
      `;
    } else {
      soundfx.playError();
      banner.className = 'rounded-3xl p-6 sm:p-8 border shadow-lg text-center space-y-4 bg-gradient-to-b from-rose-500/15 via-rose-500/5 to-transparent border-rose-500/30 text-rose-950 dark:text-rose-100';
      const requiredCorrect = Math.ceil(total * 0.8);
      banner.innerHTML = `
        <div class="w-20 h-20 mx-auto rounded-3xl bg-rose-600 text-white flex items-center justify-center shadow-lg shadow-rose-500/30">
          <i data-lucide="alert-octagon" class="w-12 h-12"></i>
        </div>
        <div>
          <span class="inline-block px-3 py-1 rounded-full text-xs font-extrabold bg-rose-600 text-white uppercase tracking-wider mb-2">
            EGZAMIN NIEZALICZONY (WYNIK NEGATYWNY)
          </span>
          <h2 class="text-3xl sm:text-4xl font-extrabold text-slate-900 dark:text-white">Wymagana dalsza powtórka</h2>
          <p class="text-sm text-slate-600 dark:text-slate-300 mt-1">Do zaliczenia wymagane jest min. 80% (${requiredCorrect}/${total} poprawnych odpowiedzi). Przeanalizuj popełnione błędy poniżej.</p>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 max-w-xl mx-auto pt-2">
          <div class="p-3 rounded-2xl bg-white/80 dark:bg-slate-800/80 border border-rose-500/20 text-center">
            <span class="text-xs text-slate-500 block">Twój wynik</span>
            <span class="text-xl font-extrabold text-rose-600 dark:text-rose-400">${score} / ${total}</span>
          </div>
          <div class="p-3 rounded-2xl bg-white/80 dark:bg-slate-800/80 border border-rose-500/20 text-center">
            <span class="text-xs text-slate-500 block">Skuteczność</span>
            <span class="text-xl font-extrabold text-rose-600 dark:text-rose-400">${percent}%</span>
          </div>
          <div class="p-3 rounded-2xl bg-white/80 dark:bg-slate-800/80 border border-rose-500/20 text-center">
            <span class="text-xs text-slate-500 block">Brakujące punkty</span>
            <span class="text-xl font-extrabold text-slate-700 dark:text-slate-300">${Math.max(0, requiredCorrect - score)}</span>
          </div>
          <div class="p-3 rounded-2xl bg-white/80 dark:bg-slate-800/80 border border-rose-500/20 text-center">
            <span class="text-xs text-slate-500 block">Czas trwania</span>
            <span class="text-xl font-extrabold text-slate-700 dark:text-slate-300">${timeStr}</span>
          </div>
        </div>
      `;
    }
  }

  if (breakdown) {
    breakdown.innerHTML = renderQuestionsBreakdownHtml(examState.questions, examState.userAnswers);
  }

  renderLucide();
}
