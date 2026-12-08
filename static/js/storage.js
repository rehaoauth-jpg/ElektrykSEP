/**
 * Local fallback cache helpers and serialized server session API client
 * with AbortController and exam generation sequencing to prevent race conditions.
 */

export const KEYS = {
  MISTAKES: 'sep_2026_mistakes',
  BOOKMARKS: 'sep_2026_bookmarks',
  STATS: 'sep_2026_stats',
  THEME: 'sep_2026_theme'
};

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

export function readLocalMistakes() {
  try {
    const raw = window.localStorage.getItem(KEYS.MISTAKES);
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

export function readLocalBookmarks() {
  try {
    const raw = window.localStorage.getItem(KEYS.BOOKMARKS);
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

export function readLocalStats() {
  const defaults = {
    totalAnswered: 0,
    totalCorrect: 0,
    examsAttempted: 0,
    examsPassed: 0,
    categories: {}
  };
  try {
    const raw = window.localStorage.getItem(KEYS.STATS);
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

  function setStatus(status) {
    if (typeof onSyncStatusChange === 'function') {
      onSyncStatusChange(status);
    }
  }

  async function requestJson(url, options = {}) {
    setStatus('saving');
    try {
      const res = await fetch(url, {
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
        ...options
      });
      if (res.status === 401) {
        setStatus('offline');
        if (typeof onUnauthorized === 'function') {
          onUnauthorized();
        }
        return null;
      }
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      setStatus('synced');
      return data;
    } catch (e) {
      if (e && e.name === 'AbortError') {
        return null;
      }
      console.warn(`Session API request failed (${url}):`, e);
      setStatus('offline');
      return null;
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

  return {
    bumpExamGeneration,

    async getAuthMe() {
      try {
        const res = await fetch('/api/auth/me', {
          method: 'GET',
          credentials: 'same-origin',
          cache: 'no-store'
        });
        if (!res.ok) {
          return { authenticated: false, auth_required: false, google_enabled: false, user: null };
        }
        return await res.json();
      } catch (e) {
        console.warn('Auth check /api/auth/me unavailable:', e);
        return { authenticated: false, auth_required: false, google_enabled: false, user: null };
      }
    },

    async logout() {
      try {
        const res = await fetch('/api/auth/logout', {
          method: 'POST',
          credentials: 'same-origin'
        });
        return res.ok;
      } catch (e) {
        console.warn('Logout request failed:', e);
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
        credentials: 'same-origin'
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
        credentials: 'same-origin'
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
}
