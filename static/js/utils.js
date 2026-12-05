/**
 * Shared utility helpers, diacritic-aware search highlighting, and Web Audio cues.
 */

export function escapeHtml(text) {
  if (text === null || text === undefined) return '';
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

export function removeDiacritics(str) {
  if (!str) return '';
  return String(str)
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/\u0142/g, 'l')
    .replace(/\u0141/g, 'l')
    .toLowerCase();
}

/**
 * Highlights matches of `term` inside `text`, matching case-insensitively and
 * ignoring Polish diacritics (e.g., searching "wylacznik" highlights "wyłącznik").
 */
export function highlightSearchTerm(text, term) {
  if (text === null || text === undefined) return '';
  const str = String(text);
  if (!term || !term.trim()) return escapeHtml(str);

  const normTerm = removeDiacritics(term.trim());
  if (!normTerm) return escapeHtml(str);

  const origChars = Array.from(str);
  let normStr = '';
  const charMap = [];

  for (let i = 0; i < origChars.length; i++) {
    const normPart = removeDiacritics(origChars[i]);
    for (let j = 0; j < normPart.length; j++) {
      normStr += normPart[j];
      charMap.push(i);
    }
  }

  const matches = [];
  let searchFrom = 0;
  while (searchFrom <= normStr.length - normTerm.length) {
    const foundIdx = normStr.indexOf(normTerm, searchFrom);
    if (foundIdx === -1) break;
    const origStart = charMap[foundIdx];
    const origEnd = charMap[foundIdx + normTerm.length - 1] + 1;
    matches.push([origStart, origEnd]);
    searchFrom = foundIdx + normTerm.length;
  }

  if (matches.length === 0) return escapeHtml(str);

  let html = '';
  let cursor = 0;
  for (const [start, end] of matches) {
    if (start > cursor) {
      html += escapeHtml(origChars.slice(cursor, start).join(''));
    }
    const matchedText = origChars.slice(start, end).join('');
    html += `<mark class="bg-amber-300 dark:bg-amber-600/80 text-slate-900 px-0.5 rounded font-semibold">${escapeHtml(matchedText)}</mark>`;
    cursor = end;
  }
  if (cursor < origChars.length) {
    html += escapeHtml(origChars.slice(cursor).join(''));
  }
  return html;
}

export function formatPolishDateTime(isoStr) {
  if (!isoStr) return '-';
  try {
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return String(isoStr);
    return d.toLocaleString('pl-PL', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit'
    });
  } catch (e) {
    return String(isoStr);
  }
}

export function renderLucide() {
  if (window.lucide && typeof window.lucide.createIcons === 'function') {
    window.lucide.createIcons();
  }
}

export const soundfx = {
  ctx: null,
  enabled: true,
  init() {
    if (!this.ctx && (window.AudioContext || window.webkitAudioContext)) {
      try {
        this.ctx = new (window.AudioContext || window.webkitAudioContext)();
      } catch (e) {
        this.enabled = false;
      }
    }
  },
  playSuccess() {
    if (!this.enabled) return;
    try {
      this.init();
      if (this.ctx && this.ctx.state === 'suspended') this.ctx.resume();
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.type = 'sine';
      osc.frequency.setValueAtTime(587.33, this.ctx.currentTime); // D5
      osc.frequency.setValueAtTime(880, this.ctx.currentTime + 0.1); // A5
      gain.gain.setValueAtTime(0.08, this.ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, this.ctx.currentTime + 0.35);
      osc.start();
      osc.stop(this.ctx.currentTime + 0.36);
    } catch (e) {}
  },
  playError() {
    if (!this.enabled) return;
    try {
      this.init();
      if (this.ctx && this.ctx.state === 'suspended') this.ctx.resume();
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(260, this.ctx.currentTime);
      osc.frequency.setValueAtTime(196, this.ctx.currentTime + 0.12);
      gain.gain.setValueAtTime(0.09, this.ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, this.ctx.currentTime + 0.35);
      osc.start();
      osc.stop(this.ctx.currentTime + 0.36);
    } catch (e) {}
  }
};
