/**
 * Local fallback cache helpers and serialized server session API client
 * with AbortController and exam generation sequencing to prevent race conditions.
 */

export const KEYS = {
  MISTAKES: 'sep_2026_mistakes',
  BOOKMARKS: 'sep_2026_bookmarks',
  STATS: 'sep_2026_stats',
  THEME: 'sep_2026_theme',
  OWNER: 'sep_2026_owner'
};

export const CSRF_COOKIE_NAME = 'elektryk_csrf';
export const CSRF_HEADER_NAME = 'X-CSRF-Token';

export function getCsrfToken() {
  try {
    if (typeof document === 'undefined' || !document.cookie) return '';
    const pairs = document.cookie.split(';');
    for (const rawPair of pairs) {
      const idx = rawPair.indexOf('=');
      if (idx <= 0) continue;
      if (rawPair.slice(0, idx).trim() === CSRF_COOKIE_NAME) {
        return decodeURIComponent(rawPair.slice(idx + 1).trim());
      }
    }
    return '';
  } catch (e) {
    return '';
  }
}

export function buildMutationHeaders(extraHeaders = {}, includeJsonContentType = true) {
  const headers = { ...extraHeaders };
  if (includeJsonContentType && !('Content-Type' in headers) && !('content-type' in headers)) {
    headers['Content-Type'] = 'application/json';
  }
  const csrfToken = getCsrfToken();
  if (csrfToken && !('X-CSRF-Token' in headers) && !('x-csrf-token' in headers)) {
    headers[CSRF_HEADER_NAME] = csrfToken;
  }
  return headers;
}

const SCOPED_PROGRESS_BASES = [KEYS.MISTAKES, KEYS.BOOKMARKS, KEYS.STATS, KEYS.OWNER];

export function getScopedStorageKey(baseKey, userId = null) {
  const cleanId = userId ? String(userId).trim() : '';
  if (!cleanId || cleanId === 'default' || baseKey === KEYS.THEME) {
    return baseKey;
  }
  return `${baseKey}::${cleanId}`;
}

function listLocalStorageKeys() {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return [];
    const keys = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const k = window.localStorage.key(i);
      if (k) keys.push(k);
    }
    return keys;
  } catch (e) {
    return [];
  }
}

export function clearSessionStorage(preserveTheme = true) {
  for (const baseKey of SCOPED_PROGRESS_BASES) {
    safeStorageRemove(baseKey);
  }
  for (const k of listLocalStorageKeys()) {
    if (SCOPED_PROGRESS_BASES.some(base => k === base || k.startsWith(`${base}::`))) {
      safeStorageRemove(k);
    }
  }
  if (!preserveTheme) {
    safeStorageRemove(KEYS.THEME);
  }
}

export function clearForeignSessionStorage(activeUserId = null) {
  const cleanId = activeUserId ? String(activeUserId).trim() : '';
  if (!cleanId || cleanId === 'default') {
    for (const k of listLocalStorageKeys()) {
      if (SCOPED_PROGRESS_BASES.some(base => k.startsWith(`${base}::`))) {
        safeStorageRemove(k);
      }
    }
    return;
  }

  for (const baseKey of SCOPED_PROGRESS_BASES) {
    safeStorageRemove(baseKey);
  }
  const allowedSuffix = `::${cleanId}`;
  for (const k of listLocalStorageKeys()) {
    if (
      SCOPED_PROGRESS_BASES.some(base => k.startsWith(`${base}::`)) &&
      !k.endsWith(allowedSuffix)
    ) {
      safeStorageRemove(k);
    }
  }
}

export function safeStorageSet(key, value) {
  try {
    window.localStorage.setItem(key, typeof value === 'string' ? value : JSON.stringify(value));
  } catch (e) {
    console.warn(`localStorage.setItem failed for key "${key}":`, e);
  }
}

export function safeStorageRemove(key) {
  try {
    window.localStorage.removeItem(key);
  } catch (e) {
    console.warn(`localStorage.removeItem failed for key "${key}":`, e);
  }
}

export function readLocalMistakes(userId = null) {
  try {
    const raw = window.localStorage.getItem(getScopedStorageKey(KEYS.MISTAKES, userId));
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed)) {
      return parsed;
    }
    return {};
  } catch (e) {
    console.warn('Corrupted mistakes in localStorage, resetting to {}', e);
    return {};
  }
}

export function readLocalBookmarks(userId = null) {
  try {
    const raw = window.localStorage.getItem(getScopedStorageKey(KEYS.BOOKMARKS, userId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed.map(String);
    }
    return [];
  } catch (e) {
    console.warn('Corrupted bookmarks in localStorage, resetting to []', e);
    return [];
  }
}

export function readLocalStats(userId = null) {
  const defaults = {
    totalAnswered: 0,
    totalCorrect: 0,
    examsAttempted: 0,
    examsPassed: 0,
    categories: {}
  };
  try {
    const raw = window.localStorage.getItem(getScopedStorageKey(KEYS.STATS, userId));
    if (!raw) return defaults;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return defaults;
    return {
      totalAnswered: Number(parsed.totalAnswered) || 0,
      totalCorrect: Number(parsed.totalCorrect) || 0,
      examsAttempted: Number(parsed.examsAttempted) || 0,
      examsPassed: Number(parsed.examsPassed) || 0,
      categories: (parsed.categories && typeof parsed.categories === 'object' && !Array.isArray(parsed.categories)) ? parsed.categories : {}
    };
  } catch (e) {
    console.warn('Corrupted stats in localStorage, resetting to defaults', e);
    return defaults;
  }
}

export function readLocalTheme() {
  try {
    const t = window.localStorage.getItem(KEYS.THEME);
    return (t === 'dark' || t === 'light') ? t : null;
  } catch (e) {
    return null;
  }
}

export function createSessionApi({ onSyncStatusChange, onUnauthorized } = {}) {
  let mutationQueue = Promise.resolve();
  let examSyncGeneration = 0;
  let activeExamAbortController = null;
  let getSessionAbortController = null;
  let lastNonSavingStatus = 'synced';
  let inFlightRequests = 0;

  function setStatus(status) {
    if (status !== 'saving') {
      lastNonSavingStatus = status;
    }
    if (typeof onSyncStatusChange === 'function') {
      onSyncStatusChange(status);
    }
  }

  function buildRequestHeaders(options, method) {
    return (method === 'GET' || method === 'HEAD')
      ? { ...(options.headers || {}) }
      : buildMutationHeaders(options.headers || {}, true);
  }

  async function getAuthMe() {
    try {
      const res = await fetch('/api/auth/me', {
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store'
      });
      if (!res.ok) {
        return { authenticated: false, auth_required: true, google_enabled: false, user: null };
      }
      return await res.json();
    } catch (e) {
      console.warn('Auth check /api/auth/me unavailable:', e);
      return { authenticated: false, auth_required: true, google_enabled: false, user: null };
    }
  }

  async function requestJson(url, options = {}) {
    inFlightRequests += 1;
    let wasAborted = false;
    setStatus('saving');
    try {
      const method = String(options.method || 'GET').toUpperCase();
      const isMutation = method !== 'GET' && method !== 'HEAD';
      let res = await fetch(url, {
        credentials: 'same-origin',
        ...options,
        headers: buildRequestHeaders(options, method)
      });

      if (res.status === 403 && isMutation) {
        if (options.signal && options.signal.aborted) {
          wasAborted = true;
          return null;
        }
        await api.getAuthMe();
        if (options.signal && options.signal.aborted) {
          wasAborted = true;
          return null;
        }
        res = await fetch(url, {
          credentials: 'same-origin',
          ...options,
          headers: buildRequestHeaders(options, method)
        });
      }

      if (res.status === 401) {
        setStatus('offline');
        if (typeof onUnauthorized === 'function') {
          onUnauthorized();
        }
        return null;
      }

      if (res.status === 429) {
        console.warn(`Session API rate-limited (${url}): HTTP 429`);
        setStatus('error');
        return null;
      }

      if (!res.ok) {
        console.warn(`Session API HTTP error (${url}): HTTP ${res.status}`);
        setStatus('error');
        return null;
      }

      let data;
      try {
        data = await res.json();
      } catch (parseErr) {
        if (parseErr && parseErr.name === 'AbortError') {
          wasAborted = true;
          return null;
        }
        console.warn(`Session API invalid JSON (${url}):`, parseErr);
        setStatus('error');
        return null;
      }
      setStatus('synced');
      return data;
    } catch (e) {
      if (e && e.name === 'AbortError') {
        wasAborted = true;
        return null;
      }
      console.warn(`Session API request failed (${url}):`, e);
      setStatus('offline');
      return null;
    } finally {
      inFlightRequests = Math.max(0, inFlightRequests - 1);
      if (wasAborted && inFlightRequests === 0) {
        setStatus(lastNonSavingStatus);
      }
    }
  }

  function enqueueMutation(taskFn) {
    const next = mutationQueue.then(taskFn, taskFn);
    mutationQueue = next.catch(() => null);
    return next;
  }

  function bumpExamGeneration() {
    examSyncGeneration += 1;
    if (activeExamAbortController) {
      activeExamAbortController.abort();
      activeExamAbortController = null;
    }
    return examSyncGeneration;
  }

  const api = {
    bumpExamGeneration,
    getAuthMe,

    async logout() {
      try {
        let res = await fetch('/api/auth/logout', {
          method: 'POST',
          credentials: 'same-origin',
          headers: buildMutationHeaders({}, false)
        });
        if (res.status === 403) {
          await api.getAuthMe();
          res = await fetch('/api/auth/logout', {
            method: 'POST',
            credentials: 'same-origin',
            headers: buildMutationHeaders({}, false)
          });
        }
        return Boolean(res && res.ok);
      } catch (e) {
        console.warn('Logout request failed:', e);
        return false;
      }
    },

    async logoutAll() {
      try {
        let res = await fetch('/api/auth/logout-all', {
          method: 'POST',
          credentials: 'same-origin',
          headers: buildMutationHeaders({}, false)
        });
        if (res.status === 403) {
          await api.getAuthMe();
          res = await fetch('/api/auth/logout-all', {
            method: 'POST',
            credentials: 'same-origin',
            headers: buildMutationHeaders({}, false)
          });
        }
        return Boolean(res && res.ok);
      } catch (e) {
        console.warn('Logout-all request failed:', e);
        return false;
      }
    },

    async getAdminUsers() {
      const res = await fetch('/api/admin/users', {
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store'
      });
      if (!res.ok) {
        if (res.status === 401 && typeof onUnauthorized === 'function') {
          onUnauthorized();
        }
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      return await res.json();
    },

    async resetAdminUser(userId) {
      const res = await fetch(`/api/admin/users/${encodeURIComponent(String(userId))}/reset`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: buildMutationHeaders({}, true)
      });
      if (!res.ok) {
        if (res.status === 401 && typeof onUnauthorized === 'function') {
          onUnauthorized();
        }
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      return await res.json();
    },

    async deleteAdminUser(userId) {
      const res = await fetch(`/api/admin/users/${encodeURIComponent(String(userId))}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: buildMutationHeaders({}, false)
      });
      if (!res.ok) {
        if (res.status === 401 && typeof onUnauthorized === 'function') {
          onUnauthorized();
        }
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      return await res.json();
    },

    getSession() {
      if (getSessionAbortController) {
        getSessionAbortController.abort();
      }
      getSessionAbortController = new AbortController();
      return requestJson('/api/session', {
        method: 'GET',
        signal: getSessionAbortController.signal
      });
    },

    importSession(payload) {
      return enqueueMutation(() =>
        requestJson('/api/session/import', {
          method: 'POST',
          body: JSON.stringify(payload)
        })
      );
    },

    updateLearnPosition(payload) {
      return enqueueMutation(() =>
        requestJson('/api/session/learn-position', {
          method: 'PUT',
          body: JSON.stringify(payload)
        })
      );
    },

    postLearnAnswer(payload) {
      return enqueueMutation(() =>
        requestJson('/api/session/learn-answer', {
          method: 'POST',
          body: JSON.stringify(payload)
        })
      );
    },

    addMistake(questionId) {
      return enqueueMutation(() =>
        requestJson(`/api/session/mistakes/${encodeURIComponent(String(questionId))}`, {
          method: 'POST'
        })
      );
    },

    addMistakesBatch(questionIds) {
      return enqueueMutation(() =>
        requestJson('/api/session/mistakes/batch', {
          method: 'POST',
          body: JSON.stringify({ question_ids: questionIds.map(String) })
        })
      );
    },

    removeMistake(questionId) {
      return enqueueMutation(() =>
        requestJson(`/api/session/mistakes/${encodeURIComponent(String(questionId))}`, {
          method: 'DELETE'
        })
      );
    },

    clearMistakes() {
      return enqueueMutation(() =>
        requestJson('/api/session/mistakes', {
          method: 'DELETE'
        })
      );
    },

    toggleBookmark(questionId) {
      return enqueueMutation(() =>
        requestJson(`/api/session/bookmarks/${encodeURIComponent(String(questionId))}/toggle`, {
          method: 'POST'
        })
      );
    },

    syncActiveExam(activeExamPayload) {
      const gen = examSyncGeneration;
      if (activeExamAbortController) {
        activeExamAbortController.abort();
      }
      const controller = new AbortController();
      activeExamAbortController = controller;

      return enqueueMutation(() => {
        if (gen !== examSyncGeneration || controller.signal.aborted) {
          return Promise.resolve(null);
        }
        return requestJson('/api/session/active-exam', {
          method: 'PUT',
          body: JSON.stringify({ active_exam: activeExamPayload }),
          signal: controller.signal
        });
      });
    },

    clearActiveExam() {
      bumpExamGeneration();
      return enqueueMutation(() =>
        requestJson('/api/session/active-exam', {
          method: 'PUT',
          body: JSON.stringify({ active_exam: null })
        })
      );
    },

    completeExam(payload) {
      bumpExamGeneration();
      return enqueueMutation(() =>
        requestJson('/api/session/exams/complete', {
          method: 'POST',
          body: JSON.stringify(payload)
        })
      );
    },

    resetStats() {
      return enqueueMutation(() =>
        requestJson('/api/session/stats', {
          method: 'DELETE'
        })
      );
    },

    clearExamHistory() {
      return enqueueMutation(() =>
        requestJson('/api/session/exam-history', {
          method: 'DELETE'
        })
      );
    },

    updateTheme(themeVal) {
      return enqueueMutation(() =>
        requestJson('/api/session/theme', {
          method: 'PUT',
          body: JSON.stringify({ theme: themeVal })
        })
      );
    }
  };

  return api;
}
