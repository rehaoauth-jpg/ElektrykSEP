/**
 * Egzamin Elektryka SEP G1 (E + D) 2026
 * Main ES Module Orchestrator with Persistent Server Session (SQLite) & Event Delegation
 */

import { escapeHtml, renderLucide, soundfx } from './js/utils.js';
import {
  KEYS,
  buildMutationHeaders,
  getScopedStorageKey,
  clearSessionStorage,
  clearForeignSessionStorage,
  safeStorageSet,
  safeStorageRemove,
  readLocalMistakes,
  readLocalBookmarks,
  readLocalStats,
  readLocalTheme,
  createSessionApi
} from './js/storage.js';
import { showToast } from './js/components.js';
import { updateLearnScopeButtonsUI, renderLearnView } from './js/views/learn.js';
import {
  updateExamScopeCardsUI,
  renderExamStartScreenView,
  renderExamGridView,
  renderExamQuestionView,
  renderExamResultsView,
  renderExamSubmitPendingView
} from './js/views/exam.js';
import { renderReviewListView } from './js/views/review.js';
import { filterKnowledgeQuestions, renderKnowledgeView } from './js/views/knowledge.js';
import { renderStatsViewPanel, openExamHistoryDetailModal } from './js/views/stats.js';
import { renderDemoView } from './js/views/demo.js';

let pendingConfirmAction = null;

const AUTH_ERROR_FALLBACK_MESSAGE = 'Wystąpił błąd podczas logowania przez Google. Spróbuj ponownie.';

const AUTH_ERROR_MESSAGES = {
  access_denied: 'Logowanie przez Google zostało anulowane.',
  oauth_denied: 'Logowanie przez Google zostało anulowane.',
  email_not_allowed: 'Ten adres e-mail nie ma uprawnień dostępu do tej aplikacji.',
  email_not_verified: 'Twoje konto Google nie ma zweryfikowanego adresu e-mail.',
  unverified_email: 'Twoje konto Google nie ma zweryfikowanego adresu e-mail.',
  invalid_state: 'Sesja logowania OAuth wygasła lub jest nieprawidłowa. Spróbuj zalogować się ponownie.',
  missing_params: 'Brak wymaganych parametrów odpowiedzi OAuth z Google. Spróbuj zalogować się ponownie.',
  oauth_not_configured: 'Logowanie Google nie jest skonfigurowane na serwerze.',
  token_exchange_failed: 'Nie udało się wymienić kodu autoryzacji Google na token dostępu. Sprawdź konfigurację.',
  userinfo_failed: 'Nie udało się pobrać danych profilu użytkownika z Google.',
  oauth_failed: 'Wystąpił błąd podczas logowania przez Google. Spróbuj ponownie.',
  auth_failed: 'Wystąpił błąd podczas logowania przez Google. Spróbuj ponownie.',
  not_configured: 'Logowanie Google nie jest skonfigurowane na serwerze.',
  session_expired: 'Twoja sesja wygasła. Zaloguj się ponownie przez Google.'
};

function sanitizeAvatarUrl(rawUrl) {
  if (typeof rawUrl !== 'string') return '';
  const trimmed = rawUrl.trim();
  if (!trimmed || trimmed.length > 2048) return '';
  if (/[\s\x00-\x1f\x7f\\]/.test(trimmed)) return '';
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'https:' || !parsed.hostname) return '';
    if (parsed.username || parsed.password) return '';
    return parsed.toString();
  } catch (_err) {
    return '';
  }
}

function sanitizeUserAnswers(raw) {
  const clean = {};
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return clean;
  for (const [key, val] of Object.entries(raw)) {
    if (val !== null && val !== undefined && val !== '') {
      clean[String(key)] = val;
    }
  }
  return clean;
}

const app = {
  // State
  currentView: 'learn',
  allQuestions: [],
  categories: [],
  dataLoaded: false,
  syncStatus: 'synced',
  KEYS,

  // Auth State
  authState: {
    authenticated: false,
    auth_required: false,
    google_enabled: false,
    user: null
  },

  // Persistent Server Session Mirror
  sessionState: {
    session_id: 'default',
    session_name: 'Sesja główna',
    is_empty: true,
    stats: {
      totalAnswered: 0,
      totalCorrect: 0,
      examsAttempted: 0,
      examsPassed: 0,
      categories: {}
    },
    mistakes: {},
    bookmarks: [],
    learn_state: {
      scope: 'ALL',
      category: 'ALL',
      currentIndex: 0,
      currentQuestionId: null,
      answeredMap: {}
    },
    active_exam: null,
    exam_history: [],
    theme: null,
    updated_at: null
  },

  // Learn Mode State
  learnState: {
    scope: 'ALL',
    category: 'ALL',
    filteredQuestions: [],
    currentIndex: 0,
    selectedOption: null,
    answered: false,
    answeredMap: {}
  },

  // Exam Mode State
  examState: {
    status: 'idle', // 'idle' | 'running' | 'completed'
    examId: null,
    scope: 'ALL',
    questions: [],
    currentIndex: 0,
    userAnswers: {},
    flagged: {},
    durationSeconds: 20 * 60,
    remainingSeconds: 20 * 60,
    endTimestamp: null,
    timerInterval: null,
    startedAt: null,
    finishedAt: null,
    score: 0,
    passed: false,
    mistakes: [],
    completePromise: null,
    completeSyncOk: null
  },

  // Review / Mistakes State
  reviewState: {
    activeDrill: false,
    drillQuestions: [],
    drillIndex: 0,
    drillAnswered: false,
    drillSelectedOption: null
  },

  // Knowledge Base State
  knowledgeState: {
    searchTerm: '',
    scope: 'ALL',
    category: 'ALL',
    filtered: []
  },

  // Admin Panel State
  adminState: {
    loading: false,
    searchTerm: '',
    summary: null,
    users: []
  },

  // Ephemeral Landing Demo State (never persisted to SQLite or localStorage)
  demoState: {
    questions: [],
    currentIndex: 0,
    answers: {},
    pending: {},
    answerError: null,
    loading: false,
    error: null
  },

  sessionApi: null,
  isStartingExam: false,
  isMasteringReviewQuestion: false,

  // --- INITIALIZATION ---
  async init() {
    this.sessionApi = createSessionApi({
      onSyncStatusChange: (status) => this.setSyncStatus(status),
      onUnauthorized: () => this.handleUnauthorized()
    });

    this.initTheme();
    this.initAvatarFallbackListener();
    this.initEventDelegation();
    this.initKeyboardShortcuts();
    this.initLifecycleListeners();
    this.loadAppHealth();

    const authErrorMsg = this.consumeAuthErrorFromUrl();
    const me = await this.sessionApi.getAuthMe();
    this.applyAuthMe(me);

    if (authErrorMsg || (!this.authState.authenticated && this.authState.auth_required)) {
      this.showLoginScreen(authErrorMsg);
      renderLucide();
      return;
    }

    await this.enterAppShell();
  },

  initAvatarFallbackListener() {
    const avatarImg = document.getElementById('auth-user-avatar');
    const initialsEl = document.getElementById('auth-user-initials');
    if (avatarImg) {
      avatarImg.addEventListener('error', () => {
        avatarImg.classList.add('hidden');
        if (initialsEl) initialsEl.classList.remove('hidden');
      });
    }
  },

  consumeAuthErrorFromUrl() {
    try {
      const params = new URLSearchParams(window.location.search);
      const errCode = params.get('auth_error');
      if (!errCode) return null;
      params.delete('auth_error');
      const remainingQuery = params.toString();
      const cleanUrl = window.location.pathname + (remainingQuery ? `?${remainingQuery}` : '') + window.location.hash;
      window.history.replaceState({}, document.title, cleanUrl);
      return Object.hasOwn(AUTH_ERROR_MESSAGES, errCode)
        ? AUTH_ERROR_MESSAGES[errCode]
        : AUTH_ERROR_FALLBACK_MESSAGE;
    } catch (e) {
      return null;
    }
  },

  applyAuthMe(me) {
    if (!me || typeof me !== 'object') return;
    this.authState.authenticated = Boolean(me.authenticated);
    this.authState.auth_required = Boolean(me.auth_required);
    this.authState.google_enabled = Boolean(me.google_enabled);
    this.authState.user = me.user || null;
  },

  showLoginScreen(errorMessage = null) {
    this.closeAllModals();
    const appShell = document.getElementById('app-shell');
    const loginScreen = document.getElementById('auth-login-screen');
    const errBanner = document.getElementById('auth-error-banner');
    const errMsgEl = document.getElementById('auth-error-message');
    const notConfBox = document.getElementById('auth-not-configured-box');
    const googleBtn = document.getElementById('btn-google-login');
    const topLoginBtn = document.getElementById('btn-landing-top-login');

    if (appShell) appShell.classList.add('hidden');
    if (loginScreen) loginScreen.classList.remove('hidden');

    if (errBanner && errMsgEl) {
      if (errorMessage) {
        errMsgEl.textContent = errorMessage;
        errBanner.classList.remove('hidden');
      } else {
        errMsgEl.textContent = '';
        errBanner.classList.add('hidden');
      }
    }

    const googleReady = this.authState.google_enabled;
    if (notConfBox) notConfBox.classList.toggle('hidden', googleReady);
    if (googleBtn) googleBtn.disabled = !googleReady;
    if (topLoginBtn) topLoginBtn.disabled = !googleReady;

    this.ensureDemoLoaded();
    renderDemoView(this.demoState, googleReady);
    renderLucide();
  },

  renderAuthHeaderUI() {
    const userMenu = document.getElementById('auth-user-menu');
    const avatarImg = document.getElementById('auth-user-avatar');
    const initialsEl = document.getElementById('auth-user-initials');
    const userLabel = document.getElementById('auth-user-label');

    if (this.authState.authenticated && this.authState.user) {
      const u = this.authState.user;
      const displayName = u.name || u.email || 'Konto Google';
      const initials = displayName
        .split(/\s+/)
        .filter(Boolean)
        .slice(0, 2)
        .map(part => part[0].toUpperCase())
        .join('') || 'G';

      if (userLabel) {
        userLabel.textContent = displayName;
        userLabel.title = u.email || displayName;
      }
      if (initialsEl) initialsEl.textContent = initials;

      if (avatarImg) {
        const safeAvatarUrl = sanitizeAvatarUrl(u.picture);
        if (safeAvatarUrl) {
          avatarImg.src = safeAvatarUrl;
          avatarImg.classList.remove('hidden');
          if (initialsEl) initialsEl.classList.add('hidden');
        } else {
          avatarImg.removeAttribute('src');
          avatarImg.classList.add('hidden');
          if (initialsEl) initialsEl.classList.remove('hidden');
        }
      }

      if (userMenu) {
        userMenu.classList.remove('hidden');
        userMenu.classList.add('flex');
      }
    } else {
      if (userMenu) {
        userMenu.classList.add('hidden');
        userMenu.classList.remove('flex');
      }
    }

    const isAdmin = Boolean(this.authState.authenticated && this.authState.user && this.authState.user.is_admin);
    const adminBtn = document.getElementById('btn-open-admin');
    const adminFooterLink = document.getElementById('footer-admin-link');
    if (adminBtn) {
      adminBtn.classList.toggle('hidden', !isAdmin);
      adminBtn.classList.toggle('flex', isAdmin);
    }
    if (adminFooterLink) {
      adminFooterLink.classList.toggle('hidden', !isAdmin);
    }
  },

  async enterAppShell() {
    if (!this.authState.authenticated && this.authState.auth_required) {
      this.showLoginScreen(null);
      return;
    }

    const loginScreen = document.getElementById('auth-login-screen');
    const appShell = document.getElementById('app-shell');

    if (loginScreen) loginScreen.classList.add('hidden');
    if (appShell) appShell.classList.remove('hidden');

    this.renderAuthHeaderUI();
    this.setSyncStatus(this.syncStatus);

    if (!this.dataLoaded) {
      await this.loadData({ skipInitialRender: true });
      if (!this.authState.authenticated && this.authState.auth_required) return;
      this.dataLoaded = true;
    }

    await this.initServerSession();
    this.updateReviewBadges();
    this.navigate(this.currentView || 'learn');
    const isAdmin = Boolean(this.authState.authenticated && this.authState.user && this.authState.user.is_admin);
    const adminBtn = document.getElementById('btn-open-admin');
    const adminFooterLink = document.getElementById('footer-admin-link');
    if (adminBtn) {
      adminBtn.classList.toggle('hidden', !isAdmin);
      adminBtn.classList.toggle('flex', isAdmin);
    }
    if (adminFooterLink) {
      adminFooterLink.classList.toggle('hidden', !isAdmin);
    }

    renderLucide();
  },

  googleLogin() {
    if (!this.authState.google_enabled) {
      showToast('Logowanie Google nie jest skonfigurowane na serwerze', 'warning');
      return;
    }
    window.location.href = '/api/auth/google/login';
  },

  getActiveStorageScopeId() {
    if (this.authState.authenticated && this.authState.user && this.authState.user.id) {
      return String(this.authState.user.id);
    }
    return null;
  },

  clearUserClientState() {
    if (this.examState.timerInterval) {
      clearInterval(this.examState.timerInterval);
      this.examState.timerInterval = null;
    }
    this.examState.endTimestamp = null;
    this.examState.status = 'idle';
    if (this.sessionApi) {
      this.sessionApi.bumpExamGeneration();
    }
    clearSessionStorage(true);
    this.resetInMemorySession();
  },

  async logout() {
    const ok = this.sessionApi ? await this.sessionApi.logout() : false;
    if (!ok) {
      showToast('Nie udało się wylogować z serwera. Spróbuj ponownie.', 'error');
      return;
    }
    await this.finishLogout('Wylogowano pomyślnie');
  },

  logoutAll() {
    this.showConfirmModal({
      title: 'Wylogować ze wszystkich urządzeń?',
      message: 'Sesja zostanie zakończona tutaj i na każdym innym urządzeniu, na którym jesteś zalogowany.',
      confirmLabel: 'Tak, wyloguj wszędzie',
      onConfirm: async () => {
        const ok = this.sessionApi ? await this.sessionApi.logoutAll() : false;
        if (!ok) {
          showToast('Nie udało się wylogować ze wszystkich urządzeń. Spróbuj ponownie.', 'error');
          return;
        }
        await this.finishLogout('Wylogowano ze wszystkich urządzeń');
      }
    });
  },

  async finishLogout(message) {
    // Clear user-specific local cache and memory so subsequent users do not inherit prior session data
    this.clearUserClientState();

    const me = await this.sessionApi.getAuthMe();
    this.applyAuthMe(me);
    this.renderAuthHeaderUI();
    this.showLoginScreen(null);
    showToast(message, 'info');
  },

  resetInMemorySession() {
    this.sessionState = {
      session_id: 'default',
      session_name: 'Sesja główna',
      is_empty: true,
      stats: { totalAnswered: 0, totalCorrect: 0, examsAttempted: 0, examsPassed: 0, categories: {} },
      mistakes: {},
      bookmarks: [],
      learn_state: { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: {} },
      active_exam: null,
      exam_history: [],
      theme: this.sessionState.theme,
      updated_at: null
    };
    this.learnState.currentIndex = 0;
    this.learnState.answeredMap = {};
    this.learnState.selectedOption = null;
    this.learnState.answered = false;
    this.examState.examId = null;
    this.examState.questions = [];
    this.examState.userAnswers = {};
    this.examState.flagged = {};
    this.examState.endTimestamp = null;
    this.examState.mistakes = [];
    this.examState.completePromise = null;
    this.examState.completeSyncOk = null;
    this.adminState = {
      loading: false,
      searchTerm: '',
      summary: null,
      users: []
    };
    this.updateReviewBadges();
  },

  handleUnauthorized() {
    this.closeAllModals();
    this.authState.authenticated = false;
    this.authState.auth_required = true;
    this.authState.user = null;
    this.clearUserClientState();
    this.renderAuthHeaderUI();
    this.showLoginScreen(AUTH_ERROR_MESSAGES.session_expired);
  },

  // --- SERVER SESSION SYNC & MIGRATION ---
  setSyncStatus(status) {
    this.syncStatus = status;
    const badge = document.getElementById('session-sync-badge');
    const dot = document.getElementById('session-sync-dot');
    const text = document.getElementById('session-sync-text');
    const shortText = document.getElementById('session-sync-text-short');
    if (!badge || !dot) return;

    const isGoogle = this.authState.authenticated;
    const baseBadgeClass = 'flex items-center gap-1.5 px-2 sm:px-2.5 lg:px-2 xl:px-2.5 py-1.5 sm:py-1 lg:py-1.5 xl:py-1 rounded-full text-[11px] font-semibold whitespace-nowrap shrink-0 transition-colors';

    if (status === 'saving') {
      badge.className = `${baseBadgeClass} bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800/70`;
      dot.className = 'w-2 h-2 rounded-full bg-amber-500 animate-pulse shrink-0';
      if (text) text.textContent = isGoogle ? 'Zapisywanie na koncie...' : 'Zapisywanie...';
      if (shortText) shortText.textContent = 'Zapis...';
    } else if (status === 'offline') {
      badge.className = `${baseBadgeClass} bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-300 border border-rose-200 dark:border-rose-800/70`;
      dot.className = 'w-2 h-2 rounded-full bg-rose-500 shrink-0';
      if (text) text.textContent = 'Tryb lokalny (brak połączenia)';
      if (shortText) shortText.textContent = 'Offline';
    } else if (status === 'error') {
      badge.className = `${baseBadgeClass} bg-rose-100 dark:bg-rose-950/80 text-rose-700 dark:text-rose-200 border border-rose-300 dark:border-rose-800`;
      dot.className = 'w-2 h-2 rounded-full bg-rose-600 shrink-0';
      if (text) text.textContent = isGoogle ? 'Błąd synchronizacji z kontem' : 'Błąd zapisu na serwerze';
      if (shortText) shortText.textContent = 'Błąd zapisu';
    } else {
      badge.className = `${baseBadgeClass} bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/70`;
      dot.className = 'w-2 h-2 rounded-full bg-emerald-500 shrink-0';
      if (text) text.textContent = isGoogle ? 'Zapisano na koncie Google' : 'Sesja aktywna (Zapis na serwerze)';
      if (shortText) shortText.textContent = isGoogle ? 'Konto OK' : 'Serwer OK';
    }
  },

  async initServerSession() {
    const isAuthedUser = Boolean(this.authState.authenticated && this.authState.user && this.authState.user.id);
    const scopeId = isAuthedUser ? String(this.authState.user.id) : null;
    if (isAuthedUser) {
      clearForeignSessionStorage(scopeId);
    }

    const session = await this.sessionApi.getSession();
    if (!session) {
      if (isAuthedUser || !this.authState.auth_required) {
        this.loadLocalCacheIntoSession();
      }
      this.filterLearnQuestions({ skipRender: true });
      return;
    }

    let activeSession = session;

    // One-time migration of progress from localStorage is allowed only in unauthenticated
    // local guest mode (AUTH_REQUIRED=false). Authenticated Google accounts must never
    // auto-import leftover unscoped or another user's localStorage on shared browsers.
    if (session.is_empty && typeof window.localStorage !== 'undefined') {
      const localTheme = readLocalTheme();
      if (!isAuthedUser && !this.authState.auth_required) {
        const localStats = readLocalStats(null);
        const localMistakes = readLocalMistakes(null);
        const localBookmarks = readLocalBookmarks(null);

        const hasLegacyData =
          (localStats.totalAnswered > 0) ||
          (localStats.examsAttempted > 0) ||
          (Object.keys(localMistakes).length > 0) ||
          (localBookmarks.length > 0) ||
          (localTheme === 'light' || localTheme === 'dark');

        if (hasLegacyData) {
          const imported = await this.sessionApi.importSession({
            stats: localStats,
            mistakes: localMistakes,
            bookmarks: localBookmarks,
            theme: localTheme
          });
          if (imported) {
            activeSession = imported;
            if (imported.imported) {
              showToast('Zsynchronizowano lokalne postępy z sesją serwerową', 'success');
            }
          }
        }
      } else if (localTheme === 'light' || localTheme === 'dark') {
        const imported = await this.sessionApi.importSession({ theme: localTheme });
        if (imported) {
          activeSession = imported;
        }
      }
    }

    this.applyServerSession(activeSession, { restoreLearnPosition: true, applyTheme: true, skipRender: true });
  },

  loadLocalCacheIntoSession() {
    const scopeId = this.getActiveStorageScopeId();
    this.sessionState.stats = readLocalStats(scopeId);
    this.sessionState.mistakes = readLocalMistakes(scopeId);
    this.sessionState.bookmarks = readLocalBookmarks(scopeId);
    this.sessionState.theme = readLocalTheme();
  },

  mirrorSessionToLocalCache() {
    if (!this.authState.authenticated && this.authState.auth_required) {
      return;
    }
    const scopeId = this.getActiveStorageScopeId();
    clearForeignSessionStorage(scopeId);
    safeStorageSet(getScopedStorageKey(KEYS.STATS, scopeId), this.sessionState.stats);
    safeStorageSet(getScopedStorageKey(KEYS.MISTAKES, scopeId), this.sessionState.mistakes);
    safeStorageSet(getScopedStorageKey(KEYS.BOOKMARKS, scopeId), this.sessionState.bookmarks);
    if (scopeId) {
      safeStorageSet(getScopedStorageKey(KEYS.OWNER, scopeId), scopeId);
    }
    if (this.sessionState.theme === 'light' || this.sessionState.theme === 'dark') {
      safeStorageSet(KEYS.THEME, this.sessionState.theme);
    }
  },

  applyServerSession(data, options = {}) {
    if (!data || typeof data !== 'object') return;
    const {
      restoreLearnPosition = false,
      applyTheme = false,
      skipActiveExam = false,
      skipRender = false
    } = options;

    this.sessionState.session_id = data.session_id || 'default';
    this.sessionState.session_name = data.session_name || 'Sesja główna';
    this.sessionState.is_empty = Boolean(data.is_empty);
    this.sessionState.stats = (data.stats && typeof data.stats === 'object') ? data.stats : this.sessionState.stats;
    this.sessionState.mistakes = (data.mistakes && typeof data.mistakes === 'object') ? data.mistakes : {};
    this.sessionState.bookmarks = Array.isArray(data.bookmarks) ? data.bookmarks.map(String) : [];
    this.sessionState.learn_state = (data.learn_state && typeof data.learn_state === 'object')
      ? data.learn_state
      : { scope: 'ALL', category: 'ALL', currentIndex: 0, currentQuestionId: null, answeredMap: {} };

    if (!skipActiveExam) {
      this.sessionState.active_exam = (data.active_exam && typeof data.active_exam === 'object')
        ? { ...data.active_exam, userAnswers: sanitizeUserAnswers(data.active_exam.userAnswers) }
        : null;
    }
    this.sessionState.exam_history = Array.isArray(data.exam_history) ? data.exam_history : [];
    this.sessionState.theme = (data.theme === 'light' || data.theme === 'dark') ? data.theme : this.sessionState.theme;
    this.sessionState.updated_at = data.updated_at || this.sessionState.updated_at;

    this.learnState.answeredMap = (this.sessionState.learn_state.answeredMap && typeof this.sessionState.learn_state.answeredMap === 'object')
      ? this.sessionState.learn_state.answeredMap
      : {};

    if (applyTheme && (data.theme === 'light' || data.theme === 'dark')) {
      this.applyThemeClass(data.theme === 'dark');
    }

    if (restoreLearnPosition) {
      const ls = this.sessionState.learn_state;
      const validScope = ['ALL', 'E', 'D'].includes(String(ls.scope || '').toUpperCase())
        ? String(ls.scope).toUpperCase()
        : 'ALL';
      this.learnState.scope = validScope;
      updateLearnScopeButtonsUI(validScope);

      const availableCats = new Set(this.categories.map(c => c.category || c.name || c));
      const restoredCat = (ls.category && (ls.category === 'ALL' || availableCats.has(ls.category)))
        ? ls.category
        : 'ALL';
      this.learnState.category = restoredCat;
      const catSelect = document.getElementById('learn-category-select');
      if (catSelect) catSelect.value = restoredCat;

      this.filterLearnQuestions({
        preservePosition: true,
        targetIndex: Number(ls.currentIndex) || 0,
        targetQuestionId: ls.currentQuestionId ? String(ls.currentQuestionId) : null,
        skipRender
      });
    }

    this.mirrorSessionToLocalCache();
    this.updateReviewBadges();
  },

  initLifecycleListeners() {
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') {
        if (this.examState.status === 'running' && Number.isFinite(this.examState.endTimestamp)) {
          this.updateExamTimerDisplay();
        }
        this.refreshSessionOnResume();
      }
    });

    let lastFlushedExamFingerprint = null;
    const flushActiveExam = () => {
      if (this.examState.status !== 'running' || (!this.authState.authenticated && this.authState.auth_required)) {
        lastFlushedExamFingerprint = null;
        return;
      }
      const activeExamPayload = this.buildActiveExamPayload();
      const { updatedAt: _ignoredUpdatedAt, ...comparableState } = activeExamPayload;
      const fingerprint = JSON.stringify(comparableState);
      if (fingerprint === lastFlushedExamFingerprint) {
        return;
      }
      lastFlushedExamFingerprint = fingerprint;
      const payload = JSON.stringify({ active_exam: activeExamPayload });
      try {
        fetch('/api/session/active-exam', {
          method: 'PUT',
          credentials: 'same-origin',
          headers: buildMutationHeaders(),
          body: payload,
          keepalive: true
        });
      } catch (e) {
        lastFlushedExamFingerprint = null;
      }
    };

    window.addEventListener('pagehide', flushActiveExam);
    window.addEventListener('beforeunload', flushActiveExam);
  },

  async refreshSessionOnResume() {
    const appShell = document.getElementById('app-shell');
    if (appShell && appShell.classList.contains('hidden')) return;
    if (!this.authState.authenticated && this.authState.auth_required) return;

    const data = await this.sessionApi.getSession();
    if (!data) return;

    if (data.updated_at && data.updated_at === this.sessionState.updated_at) {
      return;
    }

    const isExamRunning = this.examState.status === 'running';
    this.applyServerSession(data, {
      restoreLearnPosition: !isExamRunning && (this.currentView !== 'learn' || !this.learnState.answered),
      applyTheme: true,
      skipActiveExam: isExamRunning
    });

    if (this.currentView === 'learn') {
      this.renderLearnQuestion();
    } else if (this.currentView === 'exam' && this.examState.status === 'idle') {
      renderExamStartScreenView(this.sessionState.active_exam);
    } else if (this.currentView === 'review' && !this.reviewState.activeDrill) {
      this.renderReviewView();
    } else if (this.currentView === 'knowledge') {
      this.filterKnowledgeBase();
    } else if (this.currentView === 'stats') {
      this.renderStatsView();
    }
  },

  // --- THEME MANAGEMENT ---
  applyThemeClass(isDark) {
    if (isDark) {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
  },

  initTheme() {
    try {
      const savedTheme = readLocalTheme();
      const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
      this.applyThemeClass(savedTheme === 'dark' || (!savedTheme && prefersDark));
    } catch (e) {
      console.warn('Theme init fallback', e);
    }
  },

  async toggleTheme() {
    const isDark = document.documentElement.classList.toggle('dark');
    const themeVal = isDark ? 'dark' : 'light';
    this.sessionState.theme = themeVal;
    safeStorageSet(KEYS.THEME, themeVal);
    renderLucide();

    if (!this.authState.authenticated && this.authState.auth_required) {
      return;
    }
    if (!this.sessionApi) {
      return;
    }

    const updated = await this.sessionApi.updateTheme(themeVal);
    if (updated) {
      this.applyServerSession(updated);
    }
  },

  // --- SESSION-BACKED ACCESSORS & MUTATIONS ---
  getMistakes() {
    return this.sessionState.mistakes || {};
  },

  getBookmarks() {
    return this.sessionState.bookmarks || [];
  },

  getStats() {
    return this.sessionState.stats || {
      totalAnswered: 0,
      totalCorrect: 0,
      examsAttempted: 0,
      examsPassed: 0,
      categories: {}
    };
  },

  isBookmarked(questionId) {
    return this.getBookmarks().includes(String(questionId));
  },

  async recordMistake(questionId) {
    const qIdStr = String(questionId);
    const mistakes = this.getMistakes();
    const current = mistakes[qIdStr] || { count: 0, date: new Date().toISOString() };
    current.count = (Number(current.count) || 0) + 1;
    current.date = new Date().toISOString();
    current.mastered = false;
    mistakes[qIdStr] = current;
    this.sessionState.mistakes = mistakes;
    this.mirrorSessionToLocalCache();
    this.updateReviewBadges();

    const updated = await this.sessionApi.addMistake(qIdStr);
    if (updated) {
      this.applyServerSession(updated);
    }
  },

  async removeMistake(questionId) {
    const qIdStr = String(questionId);
    if (this.sessionState.mistakes[qIdStr]) {
      delete this.sessionState.mistakes[qIdStr];
      this.mirrorSessionToLocalCache();
      this.updateReviewBadges();
    }

    const updated = await this.sessionApi.removeMistake(qIdStr);
    if (updated) {
      this.applyServerSession(updated);
    }
    if (this.currentView === 'review') {
      this.renderReviewView();
    }
  },

  clearAllMistakes() {
    this.showConfirmModal({
      title: 'Wyczyścić Centrum Powtórek?',
      message: 'Wszystkie zapisane błędne pytania zostaną usunięte z listy powtórek na wszystkich urządzeniach.',
      confirmLabel: 'Tak, wyczyść listę',
      onConfirm: async () => {
        this.sessionState.mistakes = {};
        safeStorageRemove(getScopedStorageKey(KEYS.MISTAKES, this.getActiveStorageScopeId()));
        this.updateReviewBadges();
        this.renderReviewView();

        const updated = await this.sessionApi.clearMistakes();
        if (updated) {
          this.applyServerSession(updated);
        }
        showToast('Wyczyszczono listę powtórek', 'info');
      }
    });
  },

  async toggleBookmark(questionId) {
    const qIdStr = String(questionId);
    const bookmarks = [...this.getBookmarks()];
    const index = bookmarks.indexOf(qIdStr);
    let added = false;
    if (index >= 0) {
      bookmarks.splice(index, 1);
    } else {
      bookmarks.push(qIdStr);
      added = true;
    }
    this.sessionState.bookmarks = bookmarks;
    this.mirrorSessionToLocalCache();
    this.updateReviewBadges();

    if (this.currentView === 'learn') this.renderLearnQuestion();
    if (this.currentView === 'review') this.renderReviewView();
    if (this.currentView === 'knowledge') this.filterKnowledgeBase();

    const updated = await this.sessionApi.toggleBookmark(qIdStr);
    if (updated) {
      this.applyServerSession(updated);
      added = Boolean(updated.bookmarked);
      if (this.currentView === 'learn') this.renderLearnQuestion();
      if (this.currentView === 'review') this.renderReviewView();
      if (this.currentView === 'knowledge') this.filterKnowledgeBase();
    }
    showToast(added ? 'Dodano do zakładek' : 'Usunięto z zakładek', added ? 'success' : 'info');
  },

  resetAllStats() {
    this.showConfirmModal({
      title: 'Zresetować statystyki postępu?',
      message: 'Licznik rozwiązanych pytań, skuteczność oraz statystyki wg działów zostaną wyzerowane.',
      confirmLabel: 'Tak, zresetuj',
      onConfirm: async () => {
        this.sessionState.stats = {
          totalAnswered: 0,
          totalCorrect: 0,
          examsAttempted: 0,
          examsPassed: 0,
          categories: {}
        };
        this.learnState.answeredMap = {};
        if (this.sessionState.learn_state && typeof this.sessionState.learn_state === 'object') {
          this.sessionState.learn_state.answeredMap = {};
        }
        safeStorageRemove(getScopedStorageKey(KEYS.STATS, this.getActiveStorageScopeId()));
        this.renderStatsView();

        const updated = await this.sessionApi.resetStats();
        if (updated) {
          this.applyServerSession(updated);
          this.learnState.answeredMap = {};
          if (this.sessionState.learn_state && typeof this.sessionState.learn_state === 'object') {
            this.sessionState.learn_state.answeredMap = {};
          }
          this.renderStatsView();
        }
        showToast('Statystyki zostały zresetowane', 'info');
      }
    });
  },

  clearExamHistory() {
    this.showConfirmModal({
      title: 'Wyczyścić historię egzaminów?',
      message: 'Wszystkie zapisane wyniki i podglądy wcześniejszych symulacji egzaminów zostaną trwale usunięte.',
      confirmLabel: 'Tak, wyczyść historię',
      onConfirm: async () => {
        this.sessionState.exam_history = [];
        this.renderStatsView();

        const updated = await this.sessionApi.clearExamHistory();
        if (updated) {
          this.applyServerSession(updated);
          this.renderStatsView();
        }
        showToast('Historia egzaminów została wyczyszczona', 'info');
      }
    });
  },

  updateReviewBadges() {
    const mistakeIds = Object.keys(this.getMistakes());
    const bookmarkIds = this.getBookmarks();
    const total = new Set([...mistakeIds, ...bookmarkIds]).size;

    const badge = document.getElementById('review-badge');
    const mobileBadge = document.getElementById('mobile-review-badge');
    const reviewPill = document.getElementById('review-count-pill');

    if (badge) {
      if (total > 0) {
        badge.textContent = total;
        badge.classList.remove('hidden');
      } else {
        badge.classList.add('hidden');
      }
    }

    if (mobileBadge) {
      if (total > 0) {
        mobileBadge.classList.remove('hidden');
      } else {
        mobileBadge.classList.add('hidden');
      }
    }

    if (reviewPill) {
      reviewPill.textContent = `${total} pytań`;
    }
  },

  // --- DATA LOADING ---
  async loadData({ skipInitialRender = false } = {}) {
    try {
      const catRes = await fetch('/api/categories', { credentials: 'same-origin' });
      if (catRes.status === 401) {
        this.handleUnauthorized();
        return;
      }
      if (catRes.ok) {
        const catData = await catRes.json();
        this.categories = Array.isArray(catData) ? catData : (catData.categories || []);
      }
    } catch (e) {
      console.warn('API /api/categories unavailable, extracting from questions.', e);
    }

    try {
      const qRes = await fetch('/api/questions', { credentials: 'same-origin' });
      if (qRes.status === 401) {
        this.handleUnauthorized();
        return;
      }
      if (qRes.ok) {
        const qData = await qRes.json();
        this.allQuestions = Array.isArray(qData) ? qData : (qData.questions || []);
      } else {
        throw new Error(`HTTP ${qRes.status}`);
      }
    } catch (e) {
      console.error('Failed to load questions from /api/questions:', e);
      showToast('Nie udało się pobrać bazy pytań z serwera', 'error');
    }

    if ((!this.categories || this.categories.length === 0) && this.allQuestions.length > 0) {
      const catMap = {};
      this.allQuestions.forEach(q => {
        catMap[q.category] = (catMap[q.category] || 0) + 1;
      });
      this.categories = Object.keys(catMap).map(c => ({ category: c, count: catMap[c] }));
    }

    this.populateCategorySelects();
    this.filterLearnQuestions({ skipRender: skipInitialRender });
    this.filterKnowledgeBase({ skipRender: skipInitialRender });
  },

  populateCategorySelects() {
    const learnSelect = document.getElementById('learn-category-select');
    const knowSelect = document.getElementById('knowledge-category-select');
    if (!learnSelect || !knowSelect) return;

    const optsHtml = [`<option value="ALL">Wszystkie działy (${this.allQuestions.length} pytań)</option>`];
    this.categories.forEach(cat => {
      const name = cat.category || cat.name || cat;
      const count = cat.count !== undefined ? cat.count : this.allQuestions.filter(q => q.category === name).length;
      optsHtml.push(`<option value="${escapeHtml(name)}">${escapeHtml(name)} (${count})</option>`);
    });

    learnSelect.innerHTML = optsHtml.join('');
    knowSelect.innerHTML = optsHtml.join('');
  },

  // --- NAVIGATION ---
  navigate(view) {
    if (view === 'admin' && !(this.authState.authenticated && this.authState.user && this.authState.user.is_admin)) {
      showToast('Brak uprawnień administratora', 'error');
      return;
    }

    this.currentView = view;

    const navViews = ['learn', 'exam', 'review', 'knowledge', 'stats'];
    navViews.forEach(v => {
      const btn = document.getElementById(`nav-btn-${v}`);
      const sec = document.getElementById(`view-${v}`);
      if (btn) {
        if (v === view) {
          btn.className = 'nav-tab px-2 xl:px-3 py-1.5 rounded-lg text-xs xl:text-sm font-semibold flex items-center gap-1.5 whitespace-nowrap shrink-0 transition-all text-blue-700 dark:text-blue-300 bg-white dark:bg-slate-700 shadow-sm';
        } else {
          btn.className = 'nav-tab px-2 xl:px-3 py-1.5 rounded-lg text-xs xl:text-sm font-semibold flex items-center gap-1.5 whitespace-nowrap shrink-0 transition-all text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white';
        }
      }
      if (sec) {
        sec.classList.toggle('hidden', v !== view);
      }
    });

    const adminSec = document.getElementById('view-admin');
    if (adminSec) {
      adminSec.classList.toggle('hidden', view !== 'admin');
    }

    document.querySelectorAll('.mobile-nav-btn').forEach(btn => {
      const btnView = btn.getAttribute('data-view');
      if (btnView === view) {
        btn.className = 'mobile-nav-btn flex flex-col items-center gap-0.5 text-blue-600 dark:text-blue-400';
      } else {
        btn.className = 'mobile-nav-btn flex flex-col items-center gap-0.5 text-slate-500 dark:text-slate-400';
      }
    });

    if (view === 'learn') {
      this.renderLearnQuestion();
    } else if (view === 'exam') {
      if (this.examState.status === 'idle') {
        renderExamStartScreenView(this.sessionState.active_exam);
      }
    } else if (view === 'review') {
      this.renderReviewView();
    } else if (view === 'knowledge') {
      this.filterKnowledgeBase();
    } else if (view === 'stats') {
      this.renderStatsView();
    } else if (view === 'admin') {
      this.loadAdminDashboard();
    }

    window.scrollTo({ top: 0, behavior: 'smooth' });
    const isAdmin = Boolean(this.authState.authenticated && this.authState.user && this.authState.user.is_admin);
    const adminBtn = document.getElementById('btn-open-admin');
    const adminFooterLink = document.getElementById('footer-admin-link');
    if (adminBtn) {
      adminBtn.classList.toggle('hidden', !isAdmin);
      adminBtn.classList.toggle('flex', isAdmin);
    }
    if (adminFooterLink) {
      adminFooterLink.classList.toggle('hidden', !isAdmin);
    }

    renderLucide();
  },

  // --- TRYB NAUKI ---
  setLearnScope(scope) {
    this.learnState.scope = scope;
    updateLearnScopeButtonsUI(scope);
    this.filterLearnQuestions();
    this.syncLearnPositionToServer();
  },

  setLearnCategory(cat) {
    this.learnState.category = cat;
    this.filterLearnQuestions();
    this.syncLearnPositionToServer();
  },

  resetLearnFilters() {
    this.learnState.scope = 'ALL';
    this.learnState.category = 'ALL';
    updateLearnScopeButtonsUI('ALL');
    const catSelect = document.getElementById('learn-category-select');
    if (catSelect) catSelect.value = 'ALL';
    this.filterLearnQuestions();
    this.syncLearnPositionToServer();
    showToast('Zresetowano filtry trybu nauki', 'info');
  },

  filterLearnQuestions(options = {}) {
    const { preservePosition = false, targetIndex = 0, targetQuestionId = null, skipRender = false } = options;
    const { scope, category } = this.learnState;
    let filtered = [...this.allQuestions];

    if (scope !== 'ALL') {
      filtered = filtered.filter(q => q.scope === scope || q.scope === 'ALL');
    }

    if (category !== 'ALL') {
      filtered = filtered.filter(q => q.category === category);
    }

    this.learnState.filteredQuestions = filtered;

    let nextIndex = 0;
    if (preservePosition && filtered.length > 0) {
      if (targetQuestionId !== null) {
        const foundIdx = filtered.findIndex(q => String(q.id) === String(targetQuestionId));
        nextIndex = foundIdx >= 0 ? foundIdx : Math.max(0, Math.min(targetIndex, filtered.length - 1));
      } else {
        nextIndex = Math.max(0, Math.min(targetIndex, filtered.length - 1));
      }
    }

    this.learnState.currentIndex = nextIndex;
    this.learnState.selectedOption = null;
    this.learnState.answered = false;

    if (!skipRender) {
      this.renderLearnQuestion();
    }
  },

  async syncLearnPositionToServer() {
    const { scope, category, filteredQuestions, currentIndex } = this.learnState;
    const currentQ = filteredQuestions[currentIndex] || null;
    const updated = await this.sessionApi.updateLearnPosition({
      scope,
      category,
      currentIndex,
      currentQuestionId: currentQ ? String(currentQ.id) : null
    });
    if (updated) {
      this.applyServerSession(updated);
    }
  },

  renderLearnQuestion() {
    renderLearnView({
      learnState: this.learnState,
      isBookmarked: (qId) => this.isBookmarked(qId)
    });
  },

  async selectLearnOption(optId) {
    if (this.learnState.answered) return;
    const { filteredQuestions, currentIndex } = this.learnState;
    const q = filteredQuestions[currentIndex];
    if (!q) return;

    const isCorrect = String(optId) === String(q.correct_option_id);
    this.learnState.selectedOption = optId;
    this.learnState.answered = true;

    if (isCorrect) {
      soundfx.playSuccess();
    } else {
      soundfx.playError();
    }

    const qIdStr = String(q.id);
    this.learnState.answeredMap[qIdStr] = {
      selectedOption: String(optId),
      isCorrect,
      updatedAt: new Date().toISOString()
    };
    this.applyLocalAnswerStats(q, isCorrect);
    if (!isCorrect) {
      const existing = this.sessionState.mistakes[qIdStr] || { count: 0, date: new Date().toISOString() };
      this.sessionState.mistakes[qIdStr] = {
        count: (Number(existing.count) || 0) + 1,
        date: new Date().toISOString(),
        mastered: false
      };
    }
    this.mirrorSessionToLocalCache();
    this.updateReviewBadges();
    this.renderLearnQuestion();

    const updated = await this.sessionApi.postLearnAnswer({
      questionId: qIdStr,
      selectedOption: String(optId),
      isCorrect,
      category: q.category
    });
    if (updated) {
      this.applyServerSession(updated);
    }
  },

  applyLocalAnswerStats(question, isCorrect) {
    const stats = this.getStats();
    stats.totalAnswered = (Number(stats.totalAnswered) || 0) + 1;
    if (isCorrect) stats.totalCorrect = (Number(stats.totalCorrect) || 0) + 1;
    if (question && question.category) {
      if (!stats.categories[question.category]) {
        stats.categories[question.category] = { answered: 0, correct: 0 };
      }
      stats.categories[question.category].answered += 1;
      if (isCorrect) stats.categories[question.category].correct += 1;
    }
    this.sessionState.stats = stats;
  },

  nextLearnQuestion() {
    const { filteredQuestions, currentIndex } = this.learnState;
    if (currentIndex < filteredQuestions.length - 1) {
      this.learnState.currentIndex += 1;
      this.learnState.selectedOption = null;
      this.learnState.answered = false;
      this.renderLearnQuestion();
      this.syncLearnPositionToServer();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  },

  prevLearnQuestion() {
    const { currentIndex } = this.learnState;
    if (currentIndex > 0) {
      this.learnState.currentIndex -= 1;
      this.learnState.selectedOption = null;
      this.learnState.answered = false;
      this.renderLearnQuestion();
      this.syncLearnPositionToServer();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  },

  randomLearnQuestion() {
    const { filteredQuestions } = this.learnState;
    if (filteredQuestions.length <= 1) return;
    const newIdx = Math.floor(Math.random() * filteredQuestions.length);
    this.learnState.currentIndex = newIdx;
    this.learnState.selectedOption = null;
    this.learnState.answered = false;
    this.renderLearnQuestion();
    this.syncLearnPositionToServer();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  },

  // --- TRYB SYMULACJI EGZAMINU ---
  selectExamScope(val) {
    updateExamScopeCardsUI(val);
  },

  buildActiveExamPayload() {
    const remainingSeconds = (this.examState.status === 'running' && Number.isFinite(this.examState.endTimestamp))
      ? Math.max(0, Math.ceil((this.examState.endTimestamp - Date.now()) / 1000))
      : this.examState.remainingSeconds;
    return {
      examId: this.examState.examId,
      scope: this.examState.scope,
      questions: this.examState.questions,
      currentIndex: this.examState.currentIndex,
      userAnswers: this.examState.userAnswers,
      flagged: this.examState.flagged,
      durationSeconds: this.examState.durationSeconds,
      remainingSeconds,
      startedAt: this.examState.startedAt,
      updatedAt: new Date().toISOString()
    };
  },

  async syncActiveExamToServer() {
    if (this.examState.status !== 'running') return;
    const payload = this.buildActiveExamPayload();
    this.sessionState.active_exam = payload;
    const updated = await this.sessionApi.syncActiveExam(payload);
    if (updated && this.examState.status === 'running') {
      this.applyServerSession(updated, { skipActiveExam: false });
    }
  },

  resumeActiveExam() {
    const active = this.sessionState.active_exam;
    if (!active || !Array.isArray(active.questions) || active.questions.length === 0) {
      showToast('Brak aktywnego egzaminu do wznowienia.', 'warning');
      renderExamStartScreenView(this.sessionState.active_exam);
      return;
    }

    this.sessionApi.bumpExamGeneration();
    this.examState.status = 'running';
    this.examState.examId = active.examId || ('exam-' + Date.now());
    this.examState.scope = active.scope || 'ALL';
    this.examState.questions = active.questions;
    this.examState.currentIndex = Math.max(0, Math.min(Number(active.currentIndex) || 0, active.questions.length - 1));
    this.examState.userAnswers = sanitizeUserAnswers(active.userAnswers);
    this.examState.flagged = (active.flagged && typeof active.flagged === 'object') ? { ...active.flagged } : {};
    this.examState.durationSeconds = Number(active.durationSeconds) || 20 * 60;
    const rawRemaining = active.remainingSeconds;
    const parsedRemaining = (rawRemaining !== null && rawRemaining !== undefined && rawRemaining !== '')
      ? Number(rawRemaining)
      : NaN;
    this.examState.remainingSeconds = Number.isFinite(parsedRemaining) ? Math.max(0, parsedRemaining) : 20 * 60;
    this.examState.startedAt = active.startedAt || new Date().toISOString();
    this.examState.completePromise = null;
    this.examState.completeSyncOk = null;

    document.getElementById('exam-screen-start').classList.add('hidden');
    document.getElementById('exam-screen-results').classList.add('hidden');
    document.getElementById('exam-screen-running').classList.remove('hidden');

    renderExamQuestionView(this.examState);
    renderExamGridView(this.examState);
    this.startExamTimer();
    window.scrollTo({ top: 0, behavior: 'smooth' });
    if (this.examState.status === 'running') {
      showToast('Wznowiono zapisany egzamin', 'info');
    }
  },

  abandonActiveExam() {
    this.showConfirmModal({
      title: 'Porzucić zapisany egzamin?',
      message: 'Niezakończona symulacja egzaminu zostanie usunięta bez zapisywania wyniku.',
      confirmLabel: 'Tak, porzuć egzamin',
      onConfirm: async () => {
        this.sessionState.active_exam = null;
        const updated = await this.sessionApi.clearActiveExam();
        if (updated) {
          this.applyServerSession(updated);
        }
        renderExamStartScreenView(this.sessionState.active_exam);
        showToast('Porzucono poprzedni egzamin', 'info');
      }
    });
  },

  async startExam() {
    if (this.isStartingExam) return;
    this.isStartingExam = true;
    try {
      const selectedScopeEl = document.querySelector('input[name="exam-scope-choice"]:checked');
      const scope = selectedScopeEl ? selectedScopeEl.value : 'ALL';

      let examQuestions = [];
      let serverExamId = null;
      try {
        const res = await fetch(`/api/exam?scope=${encodeURIComponent(scope)}`, {
          credentials: 'same-origin'
        });
        if (res.status === 401) {
          this.handleUnauthorized();
          return;
        }
        if (res.ok) {
          const data = await res.json();
          examQuestions = data.questions || [];
          serverExamId = data.examId || null;
        } else {
          throw new Error(`HTTP ${res.status}`);
        }
      } catch (e) {
        // No fallback to the locally cached bank: it contains answer keys.
        console.warn('Could not load exam from server', e);
        showToast('Nie udało się pobrać egzaminu z serwera. Spróbuj ponownie.', 'error');
        return;
      }

      if (examQuestions.length === 0) {
        showToast('Brak pytań do wygenerowania egzaminu!', 'error');
        return;
      }
      if (!serverExamId) {
        // The server issues the exam id and start time; without it the exam cannot be saved or graded.
        showToast('Serwer nie wydał egzaminu. Spróbuj ponownie.', 'error');
        return;
      }

      this.sessionApi.bumpExamGeneration();
      this.examState.examId = serverExamId;
      this.examState.scope = scope;
      this.examState.status = 'running';
      this.examState.questions = examQuestions;
      this.examState.userAnswers = {};
      this.examState.flagged = {};
      this.examState.currentIndex = 0;
      this.examState.durationSeconds = 20 * 60;
      this.examState.remainingSeconds = 20 * 60;
      this.examState.startedAt = new Date().toISOString();
      this.examState.completePromise = null;
      this.examState.completeSyncOk = null;

      document.getElementById('exam-screen-start').classList.add('hidden');
      document.getElementById('exam-screen-results').classList.add('hidden');
      document.getElementById('exam-screen-running').classList.remove('hidden');

      this.startExamTimer();
      renderExamQuestionView(this.examState);
      renderExamGridView(this.examState);
      this.syncActiveExamToServer();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } finally {
      this.isStartingExam = false;
    }
  },

  updateExamTimerDisplay() {
    if (this.examState.status !== 'running') return false;
    const remaining = Number.isFinite(this.examState.endTimestamp)
      ? Math.max(0, Math.ceil((this.examState.endTimestamp - Date.now()) / 1000))
      : Math.max(0, Number(this.examState.remainingSeconds) || 0);
    this.examState.remainingSeconds = remaining;

    const minutes = Math.floor(remaining / 60);
    const seconds = remaining % 60;
    const textEl = document.getElementById('exam-timer-text');
    const badgeEl = document.getElementById('exam-timer-badge');

    if (textEl) {
      textEl.textContent = `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
    }

    if (badgeEl) {
      if (remaining <= 3 * 60) {
        badgeEl.className = 'px-3.5 py-1.5 rounded-xl bg-rose-100 dark:bg-rose-950/80 border border-rose-300 dark:border-rose-800 text-rose-700 dark:text-rose-300 pulse-danger flex items-center gap-2';
      } else {
        badgeEl.className = 'px-3.5 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 flex items-center gap-2 text-slate-800 dark:text-slate-200';
      }
    }

    if (remaining <= 0) {
      if (this.examState.timerInterval) {
        clearInterval(this.examState.timerInterval);
        this.examState.timerInterval = null;
      }
      showToast('Czas minął! Egzamin został automatycznie zakończony.', 'warning');
      this.finishExamNow();
      return false;
    }
    return true;
  },

  startExamTimer() {
    if (this.examState.timerInterval) {
      clearInterval(this.examState.timerInterval);
      this.examState.timerInterval = null;
    }

    const initialRemaining = Math.max(0, Number(this.examState.remainingSeconds) || 0);
    this.examState.endTimestamp = Date.now() + initialRemaining * 1000;

    if (!this.updateExamTimerDisplay()) {
      return;
    }

    let lastSyncedAt = Date.now();
    this.examState.timerInterval = setInterval(() => {
      if (!this.updateExamTimerDisplay()) {
        return;
      }
      const now = Date.now();
      if (now - lastSyncedAt >= 10000) {
        lastSyncedAt = now;
        this.syncActiveExamToServer();
      }
    }, 1000);
  },

  jumpToExamQuestion(index) {
    if (index >= 0 && index < this.examState.questions.length) {
      this.examState.currentIndex = index;
      renderExamQuestionView(this.examState);
      renderExamGridView(this.examState);
      this.syncActiveExamToServer();
    }
  },

  selectExamOption(optId) {
    const { questions, currentIndex } = this.examState;
    const q = questions[currentIndex];
    if (!q) return;

    this.examState.userAnswers[String(q.id)] = optId;
    renderExamQuestionView(this.examState);
    renderExamGridView(this.examState);
    this.syncActiveExamToServer();
  },

  toggleExamFlag() {
    const { questions, currentIndex, flagged } = this.examState;
    const q = questions[currentIndex];
    if (!q) return;

    const qid = String(q.id);
    flagged[qid] = !flagged[qid];
    renderExamQuestionView(this.examState);
    renderExamGridView(this.examState);
    this.syncActiveExamToServer();
  },

  nextExamQuestion() {
    const { questions, currentIndex } = this.examState;
    if (currentIndex < questions.length - 1) {
      this.examState.currentIndex += 1;
      renderExamQuestionView(this.examState);
      renderExamGridView(this.examState);
      this.syncActiveExamToServer();
    } else {
      this.confirmEndExam();
    }
  },

  prevExamQuestion() {
    const { currentIndex } = this.examState;
    if (currentIndex > 0) {
      this.examState.currentIndex -= 1;
      renderExamQuestionView(this.examState);
      renderExamGridView(this.examState);
      this.syncActiveExamToServer();
    }
  },

  confirmEndExam() {
    const { questions, userAnswers } = this.examState;
    const answeredCount = questions.filter((q) => {
      const ans = userAnswers ? userAnswers[String(q.id)] : undefined;
      return ans !== null && ans !== undefined && ans !== '';
    }).length;
    const unanswered = Math.max(0, questions.length - answeredCount);

    const modal = document.getElementById('modal-confirm-exam-end');
    const warningText = document.getElementById('modal-unanswered-warning');

    if (warningText) {
      if (unanswered > 0) {
        warningText.textContent = `Uwaga: Masz jeszcze ${unanswered} pytań bez udzielonej odpowiedzi!`;
        warningText.classList.remove('hidden');
      } else {
        warningText.classList.add('hidden');
      }
    }

    if (modal) {
      modal.classList.remove('hidden');
      modal.classList.add('flex');
    }
  },

  closeConfirmExamEndModal() {
    const modal = document.getElementById('modal-confirm-exam-end');
    if (modal) {
      modal.classList.add('hidden');
      modal.classList.remove('flex');
    }
  },

  async finishExamNow() {
    if (this.examState.status !== 'running') return;
    this.closeConfirmExamEndModal();
    if (this.examState.timerInterval) {
      clearInterval(this.examState.timerInterval);
      this.examState.timerInterval = null;
    }
    if (Number.isFinite(this.examState.endTimestamp)) {
      this.examState.remainingSeconds = Math.max(0, Math.ceil((this.examState.endTimestamp - Date.now()) / 1000));
    }
    this.examState.endTimestamp = null;

    this.examState.status = 'completed';
    this.examState.finishedAt = new Date().toISOString();
    // Grading happens on the server. The client keeps the answers and sends them; it never scores locally.
    this.examState.submitPayload = this.buildExamSubmitPayload();

    document.getElementById('exam-screen-running').classList.add('hidden');
    document.getElementById('exam-screen-results').classList.remove('hidden');
    renderExamSubmitPendingView(this.examState, null);
    window.scrollTo({ top: 0, behavior: 'smooth' });

    await this.submitExamToServer();
  },

  buildExamSubmitPayload() {
    const { examId, scope, questions, userAnswers, durationSeconds, remainingSeconds, startedAt, finishedAt } = this.examState;
    const remaining = Math.max(0, Number(remainingSeconds) || 0);
    const timeSpentSeconds = Math.max(0, (Number(durationSeconds) || 1200) - remaining);
    return {
      examId,
      scope,
      questions,
      userAnswers: sanitizeUserAnswers(userAnswers),
      durationSeconds,
      remainingSeconds: remaining,
      timeSpentSeconds,
      startedAt,
      finishedAt
    };
  },

  async submitExamToServer() {
    const payload = this.examState.submitPayload;
    if (!payload) return;

    this.examState.completeSyncOk = null;
    const completePromise = this.sessionApi.completeExam(payload);
    this.examState.completePromise = completePromise;
    const updated = await completePromise;
    if (this.examState.completePromise === completePromise) {
      this.examState.completePromise = null;
    }

    const result = updated && updated.exam_result;
    if (!result || !Array.isArray(result.questions)) {
      // Network or server error: keep the answers so the user can retry.
      this.examState.completeSyncOk = false;
      renderExamSubmitPendingView(
        this.examState,
        'Nie udało się zapisać wyniku egzaminu. Twoje odpowiedzi są zachowane — spróbuj ponownie.'
      );
      showToast('Nie udało się zsynchronizować wyników egzaminu z serwerem. Spróbuj ponownie.', 'error');
      return;
    }

    // The server's graded result is the only source of score, pass state, mistakes and answer key.
    const outcomeById = new Map((result.outcomes || []).map(o => [String(o.id), Boolean(o.is_correct)]));
    this.examState.completeSyncOk = true;
    this.examState.submitPayload = null;
    this.examState.questions = result.questions;
    this.examState.userAnswers = result.userAnswers || {};
    this.examState.score = Number(result.score) || 0;
    this.examState.passed = Boolean(result.passed);
    this.examState.mistakes = result.questions.filter(q => !outcomeById.get(String(q.id)));

    this.applyServerSession(updated);
    this.updateReviewBadges();

    renderExamResultsView(this.examState, {
      score: this.examState.score,
      total: Number(result.total) || result.questions.length,
      percent: Number(result.percent) || 0,
      passed: this.examState.passed,
      timeSpentSeconds: Number(result.timeSpentSeconds) || 0
    });
  },

  async retryExamSubmit() {
    if (this.examState.status !== 'completed' || !this.examState.submitPayload) return;
    renderExamSubmitPendingView(this.examState, null);
    await this.submitExamToServer();
  },

  async addExamErrorsToReview() {
    const mistakes = this.examState.mistakes || [];
    if (mistakes.length === 0) {
      showToast('Brak błędnych pytań w tym podejściu! Wszystko zaliczone.', 'success');
      return;
    }

    if (this.examState.completePromise) {
      await this.examState.completePromise;
    }

    if (!this.authState.authenticated && this.authState.auth_required) {
      return;
    }

    if (this.examState.completeSyncOk === false) {
      showToast('Nie udało się zsynchronizować wyników egzaminu z serwerem. Spróbuj ponownie.', 'error');
      return;
    }

    this.reviewState.activeDrill = false;
    this.navigate('review');
    showToast(`Błędne pytania (${mistakes.length}) znajdują się już w Centrum Powtórek`, 'info');
  },

  resetExamToStart() {
    document.getElementById('exam-screen-results').classList.add('hidden');
    document.getElementById('exam-screen-running').classList.add('hidden');
    document.getElementById('exam-screen-start').classList.remove('hidden');
    this.examState.status = 'idle';
    renderExamStartScreenView(this.sessionState.active_exam);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  },

  // --- CENTRUM POWTÓREK ---
  renderReviewView() {
    renderReviewListView({
      allQuestions: this.allQuestions,
      mistakes: this.getMistakes(),
      bookmarks: this.getBookmarks(),
      reviewState: this.reviewState
    });
  },

  startReviewDrill() {
    const mistakes = this.getMistakes();
    const bookmarks = this.getBookmarks();
    const questionIdSet = new Set([...Object.keys(mistakes), ...bookmarks]);
    const questions = this.allQuestions.filter(q => questionIdSet.has(String(q.id)));

    if (questions.length === 0) return;

    this.reviewState.activeDrill = true;
    this.reviewState.drillQuestions = questions.sort(() => 0.5 - Math.random());
    this.reviewState.drillIndex = 0;
    this.reviewState.drillAnswered = false;
    this.reviewState.drillSelectedOption = null;

    this.renderReviewView();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  },

  stopReviewDrill() {
    this.reviewState.activeDrill = false;
    this.renderReviewView();
  },

  async masterAndAdvanceReviewDrill(qId) {
    if (this.isMasteringReviewQuestion) return;
    this.isMasteringReviewQuestion = true;
    try {
      await this.removeMistake(qId);
      if (this.isBookmarked(qId)) {
        await this.toggleBookmark(qId);
      }
      if (this.reviewState.activeDrill) {
        this.nextReviewDrillQuestion();
      }
    } finally {
      this.isMasteringReviewQuestion = false;
    }
  },

  selectReviewDrillOption(optId) {
    if (this.reviewState.drillAnswered) return;
    const { drillQuestions, drillIndex } = this.reviewState;
    const q = drillQuestions[drillIndex];
    if (!q) return;

    const isCorrect = String(optId) === String(q.correct_option_id);
    this.reviewState.drillSelectedOption = optId;
    this.reviewState.drillAnswered = true;

    if (isCorrect) {
      soundfx.playSuccess();
    } else {
      soundfx.playError();
      this.recordMistake(q.id);
    }

    this.renderReviewView();
  },

  nextReviewDrillQuestion() {
    const { drillQuestions, drillIndex } = this.reviewState;
    if (drillIndex < drillQuestions.length - 1) {
      this.reviewState.drillIndex += 1;
      this.reviewState.drillAnswered = false;
      this.reviewState.drillSelectedOption = null;
      this.renderReviewView();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } else {
      showToast('Gratulacje! Ukończyłeś sesję powtórkową.', 'success');
      this.stopReviewDrill();
    }
  },

  // --- BAZA WIEDZY ---
  handleKnowledgeSearch(term) {
    this.knowledgeState.searchTerm = term.trim();
    const clearBtn = document.getElementById('btn-clear-search');
    if (clearBtn) {
      clearBtn.classList.toggle('hidden', this.knowledgeState.searchTerm.length === 0);
    }
    this.filterKnowledgeBase();
  },

  clearKnowledgeSearch() {
    const input = document.getElementById('knowledge-search-input');
    if (input) input.value = '';
    this.knowledgeState.searchTerm = '';
    const clearBtn = document.getElementById('btn-clear-search');
    if (clearBtn) clearBtn.classList.add('hidden');
    this.filterKnowledgeBase();
  },

  clearAllKnowledgeFilters() {
    this.clearKnowledgeSearch();
    const scopeEl = document.getElementById('knowledge-scope-select');
    const catEl = document.getElementById('knowledge-category-select');
    if (scopeEl) scopeEl.value = 'ALL';
    if (catEl) catEl.value = 'ALL';
    this.knowledgeState.scope = 'ALL';
    this.knowledgeState.category = 'ALL';
    this.filterKnowledgeBase();
    showToast('Wyczyszczono filtry wyszukiwania', 'info');
  },

  handleKnowledgeFilterChange() {
    const scopeEl = document.getElementById('knowledge-scope-select');
    const catEl = document.getElementById('knowledge-category-select');
    if (scopeEl) this.knowledgeState.scope = scopeEl.value;
    if (catEl) this.knowledgeState.category = catEl.value;
    this.filterKnowledgeBase();
  },

  applyKnowledgeTag(term) {
    const input = document.getElementById('knowledge-search-input');
    if (input) input.value = term;
    this.handleKnowledgeSearch(term);
  },

  filterKnowledgeBase({ skipRender = false } = {}) {
    this.knowledgeState.filtered = filterKnowledgeQuestions(this.allQuestions, this.knowledgeState);
    if (!skipRender) {
      renderKnowledgeView({
        knowledgeState: this.knowledgeState,
        isBookmarked: (qId) => this.isBookmarked(qId)
      });
    }
  },

  copyQuestionText(qId) {
    const q = this.allQuestions.find(item => String(item.id) === String(qId));
    if (!q) return;

    const opts = (q.options || []).map((opt, i) => {
      const id = typeof opt === 'object' ? opt.id : String.fromCharCode(65 + i);
      const text = typeof opt === 'object' ? opt.text : opt;
      return `${id}) ${text}`;
    }).join('\n');

    const textToCopy = `Pytanie SEP G1: ${q.question}\n\nOpcje:\n${opts}\n\nPrawidłowa odpowiedź: ${q.correct_option_id}\nNorma: ${q.explanation?.legal_norm || '-'}`;

    const fallbackCopy = (text) => {
      let textarea = null;
      try {
        if (typeof document === 'undefined' || typeof document.createElement !== 'function' || !document.body) {
          return false;
        }
        textarea = document.createElement('textarea');
        textarea.value = text;
        if (typeof textarea.setAttribute === 'function') {
          textarea.setAttribute('readonly', '');
        }
        if (textarea.style) {
          textarea.style.position = 'fixed';
          textarea.style.top = '-9999px';
          textarea.style.left = '-9999px';
          textarea.style.opacity = '0';
        }
        document.body.appendChild(textarea);
        if (typeof textarea.focus === 'function') textarea.focus();
        if (typeof textarea.select === 'function') textarea.select();
        if (typeof textarea.setSelectionRange === 'function') {
          textarea.setSelectionRange(0, text.length);
        }
        return typeof document.execCommand === 'function' ? Boolean(document.execCommand('copy')) : false;
      } catch (_err) {
        return false;
      } finally {
        if (textarea && textarea.parentNode) {
          textarea.parentNode.removeChild(textarea);
        } else if (textarea && typeof textarea.remove === 'function') {
          textarea.remove();
        }
      }
    };

    if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(textToCopy).then(() => {
        showToast('Skopiowano treść pytania do schowka', 'success');
      }).catch(() => {
        if (fallbackCopy(textToCopy)) {
          showToast('Skopiowano treść pytania do schowka', 'success');
        } else {
          showToast('Nie udało się skopiować do schowka', 'error');
        }
      });
    } else if (fallbackCopy(textToCopy)) {
      showToast('Skopiowano treść pytania do schowka', 'success');
    } else {
      showToast('Nie udało się skopiować do schowka', 'error');
    }
  },

  // --- STATYSTYKI I HISTORIA ---
  renderStatsView() {
    renderStatsViewPanel({
      stats: this.getStats(),
      mistakes: this.getMistakes(),
      history: this.sessionState.exam_history || [],
      categories: this.categories,
      uniqueLearnCount: Object.keys(this.learnState.answeredMap || {}).length,
      totalPoolCount: this.allQuestions.length
    });
  },

  viewExamHistoryDetail(examId) {
    const history = this.sessionState.exam_history || [];
    const entry = history.find(item => String(item.id) === String(examId));
    if (!entry) {
      showToast('Nie znaleziono szczegółów wybranego egzaminu.', 'error');
      return;
    }
    openExamHistoryDetailModal(entry);
  },

  closeExamHistoryDetail() {
    const modal = document.getElementById('modal-exam-history-detail');
    if (modal) {
      modal.classList.add('hidden');
      modal.classList.remove('flex');
    }
  },

  // --- EPHEMERAL LANDING DEMO (NO PROGRESS PERSISTENCE) ---
  ensureDemoLoaded() {
    if (this.demoState.questions.length === 0 && !this.demoState.loading) {
      this.loadDemoQuestions();
    }
  },

  async loadDemoQuestions() {
    this.demoState.loading = true;
    this.demoState.error = null;
    this.demoState.currentIndex = 0;
    this.demoState.answers = {};
    this.demoState.pending = {};
    this.demoState.answerError = null;
    renderDemoView(this.demoState, this.authState.google_enabled);

    try {
      const resp = await fetch('/api/demo?count=5', { cache: 'no-store' });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      this.demoState.questions = Array.isArray(data?.questions) ? data.questions : [];
      this.demoState.loading = false;
      renderDemoView(this.demoState, this.authState.google_enabled);
    } catch (e) {
      this.demoState.loading = false;
      this.demoState.error = 'Nie udało się załadować pytań trybu demo. Sprawdź połączenie z serwerem.';
      renderDemoView(this.demoState, this.authState.google_enabled);
    }
  },

  async selectDemoOption(optionId) {
    const q = this.demoState.questions[this.demoState.currentIndex];
    if (!q) return;
    const qid = String(q.id);
    if (this.demoState.answers[qid] || this.demoState.pending[qid]) return;

    this.demoState.pending[qid] = true;
    this.demoState.answerError = null;

    let data = null;
    try {
      const resp = await fetch('/api/demo/check', {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question_id: q.id, option_id: String(optionId) })
      });
      if (resp.ok) {
        data = await resp.json();
      }
    } catch (e) {
      console.warn('Demo answer check failed', e);
    }
    delete this.demoState.pending[qid];

    if (!data || typeof data.correct !== 'boolean') {
      this.demoState.answerError = 'Nie udało się sprawdzić odpowiedzi. Spróbuj ponownie.';
      renderDemoView(this.demoState, this.authState.google_enabled);
      return;
    }

    this.demoState.answers[qid] = {
      selectedOption: String(optionId),
      isCorrect: data.correct,
      reveal: {
        correct_option_id: data.correct_option_id,
        explanation: data.explanation || null
      }
    };

    if (data.correct) {
      soundfx.playSuccess();
    } else {
      soundfx.playError();
    }

    renderDemoView(this.demoState, this.authState.google_enabled);
  },

  prevDemoQuestion() {
    if (this.demoState.currentIndex > 0) {
      this.demoState.currentIndex -= 1;
      renderDemoView(this.demoState, this.authState.google_enabled);
    }
  },

  nextDemoQuestion() {
    if (this.demoState.currentIndex < this.demoState.questions.length - 1) {
      this.demoState.currentIndex += 1;
      renderDemoView(this.demoState, this.authState.google_enabled);
    }
  },

  scrollToDemo() {
    const sec = document.getElementById('demo-section');
    if (sec) {
      sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  },

  // --- ADMIN PANEL ---
  formatDateTimePl(isoStr) {
    if (!isoStr) return '—';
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
    } catch (_) {
      return String(isoStr);
    }
  },

  async loadAdminDashboard() {
    const listEl = document.getElementById('admin-users-list');
    if (listEl) {
      listEl.innerHTML = '<div class="p-6 text-center text-xs text-slate-500 dark:text-slate-400">Ładowanie statystyk użytkowników...</div>';
    }
    this.adminState.loading = true;
    try {
      const data = await this.sessionApi.getAdminUsers();
      this.adminState.summary = data.summary || {};
      this.adminState.users = Array.isArray(data.users) ? data.users : [];
      this.renderAdminDashboard();
    } catch (err) {
      if (listEl) {
        listEl.innerHTML = `<div class="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-700 dark:text-rose-300 font-semibold">${escapeHtml(err.message || 'Nie udało się pobrać danych panelu administratora.')}</div>`;
      }
    } finally {
      this.adminState.loading = false;
    }
  },

  handleAdminSearch(term) {
    this.adminState.searchTerm = String(term || '').trim().toLowerCase();
    this.renderAdminDashboard();
  },

  renderAdminDashboard() {
    const sum = this.adminState.summary || {};
    const setTxt = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = val;
    };

    setTxt('admin-kpi-total-users', String(sum.total_users ?? 0));
    setTxt('admin-kpi-active-24h', String(sum.active_last_24h ?? 0));
    setTxt('admin-kpi-active-7d', `${sum.active_last_7d ?? 0} aktywnych w 7 dni`);
    setTxt('admin-kpi-total-logins', String(sum.total_logins ?? 0));
    setTxt('admin-kpi-total-answers', String(sum.total_questions_answered ?? 0));
    setTxt('admin-kpi-total-exams', `${sum.total_exams_completed ?? 0} ukończonych egzaminów`);

    const q = this.adminState.searchTerm;
    const users = (this.adminState.users || []).filter(u => {
      if (!q) return true;
      return (u.email || '').toLowerCase().includes(q) || (u.name || '').toLowerCase().includes(q);
    });

    setTxt('admin-users-count-badge', `Wyświetlono ${users.length} z ${(this.adminState.users || []).length} kont`);

    const listEl = document.getElementById('admin-users-list');
    if (!listEl) return;

    if (users.length === 0) {
      listEl.innerHTML = '<div class="p-8 text-center rounded-2xl border border-dashed border-slate-200 dark:border-slate-700 text-xs sm:text-sm text-slate-500 dark:text-slate-400">Brak użytkowników spełniających kryteria wyszukiwania.</div>';
      return;
    }

    const currentUserId = this.authState.user ? this.authState.user.id : null;
    listEl.innerHTML = users.map(u => {
      const isSelf = currentUserId && u.id === currentUserId;
      const accuracy = u.total_answered > 0
        ? Math.round((u.total_correct / u.total_answered) * 100)
        : 0;
      const initials = (u.name || u.email || 'U')
        .split(/\s+/)
        .filter(Boolean)
        .slice(0, 2)
        .map(p => p[0].toUpperCase())
        .join('') || 'U';

      const badges = [];
      if (u.is_admin) {
        badges.push('<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300 border border-amber-300 dark:border-amber-800">Admin</span>');
      }
      if (isSelf) {
        badges.push('<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300">Ty</span>');
      }
      if (u.has_active_exam) {
        badges.push('<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">W trakcie egzaminu</span>');
      }

      const deleteBtnHtml = isSelf
        ? '<span class="px-2.5 py-1.5 rounded-xl text-[11px] font-semibold text-slate-400 dark:text-slate-500 border border-slate-200 dark:border-slate-700/60" title="Nie możesz usunąć własnego konta podczas tej sesji">Bieżący admin</span>'
        : `<button type="button" data-action="admin-delete-user" data-user-id="${escapeHtml(u.id)}" data-user-email="${escapeHtml(u.email)}" class="px-3 py-1.5 rounded-xl bg-rose-50 hover:bg-rose-100 dark:bg-rose-950/50 dark:hover:bg-rose-900/60 text-rose-700 dark:text-rose-300 border border-rose-200 dark:border-rose-800 text-xs font-bold transition flex items-center gap-1.5"><i data-lucide="trash-2" class="w-3.5 h-3.5"></i><span>Usuń</span></button>`;

      return `
        <div class="p-4 rounded-2xl bg-slate-50/80 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700/70 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div class="flex items-start gap-3 min-w-0">
            <div class="w-10 h-10 rounded-full bg-blue-600 text-white font-bold text-xs flex items-center justify-center shrink-0">${escapeHtml(initials)}</div>
            <div class="min-w-0 space-y-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="font-bold text-sm text-slate-900 dark:text-white truncate">${escapeHtml(u.name || u.email)}</span>
                ${badges.join('')}
              </div>
              <div class="text-xs font-mono text-slate-500 dark:text-slate-400 break-all">${escapeHtml(u.email)}</div>
              <div class="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500 dark:text-slate-400 pt-0.5">
                <span>Ostatnie logowanie: <strong class="text-slate-700 dark:text-slate-200">${escapeHtml(this.formatDateTimePl(u.last_login_at))}</strong></span>
                <span>Rejestracja: <strong>${escapeHtml(this.formatDateTimePl(u.created_at))}</strong></span>
                <span>Logowań: <strong>${u.login_count}</strong></span>
              </div>
            </div>
          </div>

          <div class="flex flex-wrap items-center justify-between lg:justify-end gap-3 pt-2 lg:pt-0 border-t lg:border-t-0 border-slate-200/80 dark:border-slate-700/60 shrink-0">
            <div class="text-left lg:text-right text-xs space-y-0.5 mr-1">
              <div class="font-semibold text-slate-700 dark:text-slate-200">
                Pytania: ${u.total_answered} (${accuracy}% ok) • Egzaminy: ${u.exams_passed}/${u.exams_attempted}
              </div>
              <div class="text-[11px] text-slate-500 dark:text-slate-400">
                Błędy: ${u.mistakes_count} • Zakładki: ${u.bookmarks_count}
              </div>
            </div>

            <div class="flex items-center gap-2">
              <button type="button" data-action="admin-reset-user" data-user-id="${escapeHtml(u.id)}" data-user-email="${escapeHtml(u.email)}" class="px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-xs font-semibold transition flex items-center gap-1.5">
                <i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i>
                <span>Resetuj</span>
              </button>
              ${deleteBtnHtml}
            </div>
          </div>
        </div>
      `;
    }).join('');

    renderLucide();
  },

  confirmResetAdminUser(userId, email) {
    if (!userId) return;
    this.showConfirmModal({
      title: 'Resetować postępy użytkownika?',
      message: `Statystyki nauki, błędy, zakładki oraz historia egzaminów konta ${email || userId} zostaną wyzerowane (samo konto Google pozostanie w bazie).`,
      confirmLabel: 'Resetuj postępy',
      onConfirm: async () => {
        try {
          await this.sessionApi.resetAdminUser(userId);
          showToast(`Zresetowano postępy konta ${email || ''}`, 'success');
          if (this.authState.user && this.authState.user.id === userId) {
            await this.initServerSession();
          }
          await this.loadAdminDashboard();
        } catch (err) {
          showToast(err.message || 'Nie udało się zresetować postępów', 'error');
        }
      }
    });
  },

  confirmDeleteAdminUser(userId, email) {
    if (!userId) return;
    this.showConfirmModal({
      title: 'Usunąć użytkownika z bazy?',
      message: `Konto ${email || userId} oraz cała jego historia i postępy zostaną trwale usunięte z bazy SQLite, a jego aktywna sesja natychmiast wygaśnie.`,
      confirmLabel: 'Tak, usuń konto',
      onConfirm: async () => {
        try {
          await this.sessionApi.deleteAdminUser(userId);
          showToast(`Usunięto użytkownika ${email || ''}`, 'success');
          await this.loadAdminDashboard();
        } catch (err) {
          showToast(err.message || 'Nie udało się usunąć użytkownika', 'error');
        }
      }
    });
  },

  // --- MODALS ---
  async loadAppHealth() {
    try {
      const resp = await fetch('/api/health', { cache: 'no-store' });
      if (!resp.ok) return;
      const health = await resp.json();
      if (health && health.version) {
        const formatted = `v${String(health.version).replace(/^v/i, '')}`;
        document.querySelectorAll('[data-app-version]').forEach(el => {
          el.textContent = formatted;
        });
      }
      const countsEl = document.getElementById('app-questions-count-modal');
      if (countsEl && Number.isFinite(Number(health?.question_count))) {
        const qCount = Number(health.question_count);
        const cCount = Number(health.categories_count) || 9;
        const qWord = qCount === 1
          ? 'pytanie'
          : (qCount % 10 >= 2 && qCount % 10 <= 4 && (qCount % 100 < 10 || qCount % 100 >= 20) ? 'pytania' : 'pytań');
        const cWord = cCount === 1
          ? 'dział'
          : (cCount % 10 >= 2 && cCount % 10 <= 4 && (cCount % 100 < 10 || cCount % 100 >= 20) ? 'działy' : 'działów');
        countsEl.textContent = `${qCount} ${qWord} • ${cCount} ${cWord}`;
      }
    } catch (_) {
      // Fallback version remains rendered from static HTML
    }
  },

  isAnyModalOpen() {
    if (typeof document === 'undefined' || typeof document.querySelectorAll !== 'function') {
      return false;
    }
    const nodes = Array.from(document.querySelectorAll('[id^="modal-"]') || []);
    return nodes.some((el) => {
      if (!el) return false;
      const isNestedModalChild = typeof el.closest === 'function' && el.parentElement && typeof el.parentElement.closest === 'function'
        ? Boolean(el.parentElement.closest('[id^="modal-"]'))
        : false;
      if (isNestedModalChild) return false;
      if (el.classList && el.classList.contains('hidden')) return false;
      if (typeof el.closest === 'function' && el.closest('.hidden')) return false;
      if (el.hidden) return false;
      if (el.style && el.style.display === 'none') return false;
      return true;
    });
  },

  closeAllModals() {
    this.closeInfoModal();
    this.closeConfirmExamEndModal();
    this.closeExamHistoryDetail();
    this.closeConfirmModal();

    if (typeof document !== 'undefined' && typeof document.querySelectorAll === 'function') {
      const nodes = Array.from(document.querySelectorAll('[id^="modal-"]') || []);
      nodes.forEach((el) => {
        if (!el || !el.classList) return;
        const isNestedModalChild = el.parentElement && typeof el.parentElement.closest === 'function'
          ? Boolean(el.parentElement.closest('[id^="modal-"]'))
          : false;
        if (isNestedModalChild) return;
        el.classList.add('hidden');
        el.classList.remove('flex');
      });
    }
  },

  showInfoModal() {
    const modal = document.getElementById('modal-info');
    if (modal) {
      modal.classList.remove('hidden');
      modal.classList.add('flex');
    }
  },

  closeInfoModal() {
    const modal = document.getElementById('modal-info');
    if (modal) {
      modal.classList.add('hidden');
      modal.classList.remove('flex');
    }
  },

  showConfirmModal({ title, message, confirmLabel = 'Potwierdź', onConfirm }) {
    const modal = document.getElementById('modal-confirm-action');
    const titleEl = document.getElementById('modal-confirm-action-title');
    const msgEl = document.getElementById('modal-confirm-action-message');
    const btnEl = document.getElementById('modal-confirm-action-submit');

    if (titleEl) titleEl.textContent = title || 'Potwierdź operację';
    if (msgEl) msgEl.textContent = message || '';
    if (btnEl) btnEl.textContent = confirmLabel;

    pendingConfirmAction = typeof onConfirm === 'function' ? onConfirm : null;

    if (modal) {
      modal.classList.remove('hidden');
      modal.classList.add('flex');
    }
  },

  closeConfirmModal() {
    pendingConfirmAction = null;
    const modal = document.getElementById('modal-confirm-action');
    if (modal) {
      modal.classList.add('hidden');
      modal.classList.remove('flex');
    }
  },

  async executeConfirmModal() {
    const action = pendingConfirmAction;
    this.closeConfirmModal();
    if (action) {
      await action();
    }
  },

  // --- CENTRALIZED EVENT DELEGATION ---
  initEventDelegation() {
    document.addEventListener('click', (e) => {
      const target = e.target.closest('[data-action]');
      if (!target) return;

      const action = target.getAttribute('data-action');
      switch (action) {
        case 'google-login':
          this.googleLogin();
          break;
        case 'logout':
          this.logout();
          break;
        case 'logout-all':
          this.logoutAll();
          break;
        case 'scroll-to-demo':
          this.scrollToDemo();
          break;
        case 'reload-demo':
          this.loadDemoQuestions();
          break;
        case 'select-demo-option':
          this.selectDemoOption(target.getAttribute('data-opt'));
          break;
        case 'prev-demo':
          this.prevDemoQuestion();
          break;
        case 'next-demo':
          this.nextDemoQuestion();
          break;
        case 'navigate':
          this.navigate(target.getAttribute('data-view'));
          break;
        case 'toggle-theme':
          this.toggleTheme();
          break;
        case 'show-info-modal':
          this.showInfoModal();
          break;
        case 'close-info-modal':
          this.closeInfoModal();
          break;
        case 'set-learn-scope':
          this.setLearnScope(target.getAttribute('data-scope'));
          break;
        case 'random-learn-question':
          this.randomLearnQuestion();
          break;
        case 'prev-learn-question':
          this.prevLearnQuestion();
          break;
        case 'next-learn-question':
          this.nextLearnQuestion();
          break;
        case 'reset-learn-filters':
          this.resetLearnFilters();
          break;
        case 'select-learn-option':
          this.selectLearnOption(target.getAttribute('data-opt'));
          break;
        case 'toggle-bookmark':
          this.toggleBookmark(target.getAttribute('data-id'));
          break;
        case 'select-exam-scope':
          this.selectExamScope(target.getAttribute('data-scope'));
          break;
        case 'start-exam':
          this.startExam();
          break;
        case 'resume-active-exam':
          this.resumeActiveExam();
          break;
        case 'abandon-active-exam':
          this.abandonActiveExam();
          break;
        case 'toggle-exam-flag':
          this.toggleExamFlag();
          break;
        case 'confirm-end-exam':
          this.confirmEndExam();
          break;
        case 'close-confirm-exam-end':
          this.closeConfirmExamEndModal();
          break;
        case 'finish-exam-now':
          this.finishExamNow();
          break;
        case 'retry-exam-submit':
          this.retryExamSubmit();
          break;
        case 'jump-exam-question':
          this.jumpToExamQuestion(Number(target.getAttribute('data-idx')));
          break;
        case 'select-exam-option':
          this.selectExamOption(target.getAttribute('data-opt'));
          break;
        case 'prev-exam-question':
          this.prevExamQuestion();
          break;
        case 'next-exam-question':
          this.nextExamQuestion();
          break;
        case 'add-exam-errors-to-review':
          this.addExamErrorsToReview();
          break;
        case 'print-page':
          window.print();
          break;
        case 'reset-exam-to-start':
          this.resetExamToStart();
          break;
        case 'start-review-drill':
          this.startReviewDrill();
          break;
        case 'clear-all-mistakes':
          this.clearAllMistakes();
          break;
        case 'remove-mistake':
          this.removeMistake(target.getAttribute('data-id'));
          break;
        case 'select-review-option':
          this.selectReviewDrillOption(target.getAttribute('data-opt'));
          break;
        case 'master-review-question':
          this.masterAndAdvanceReviewDrill(target.getAttribute('data-id'));
          break;
        case 'next-review-drill':
          this.nextReviewDrillQuestion();
          break;
        case 'stop-review-drill':
          this.stopReviewDrill();
          break;
        case 'clear-knowledge-search':
          this.clearKnowledgeSearch();
          break;
        case 'clear-knowledge-filters':
          this.clearAllKnowledgeFilters();
          break;
        case 'apply-knowledge-tag':
          this.applyKnowledgeTag(target.getAttribute('data-tag'));
          break;
        case 'copy-question':
          this.copyQuestionText(target.getAttribute('data-id'));
          break;
        case 'reset-all-stats':
          this.resetAllStats();
          break;
        case 'clear-exam-history':
          this.clearExamHistory();
          break;
        case 'view-exam-history':
          this.viewExamHistoryDetail(target.getAttribute('data-id'));
          break;
        case 'close-exam-history-detail':
          this.closeExamHistoryDetail();
          break;
        case 'close-confirm-action':
          this.closeConfirmModal();
          break;
        case 'execute-confirm-action':
          this.executeConfirmModal();
          break;
        case 'refresh-admin':
          this.loadAdminDashboard();
          break;
        case 'admin-reset-user':
          this.confirmResetAdminUser(target.getAttribute('data-user-id'), target.getAttribute('data-user-email'));
          break;
        case 'admin-delete-user':
          this.confirmDeleteAdminUser(target.getAttribute('data-user-id'), target.getAttribute('data-user-email'));
          break;
        case 'dismiss-toast':
          if (target.parentElement) target.parentElement.remove();
          break;
        default:
          break;
      }
    });

    document.addEventListener('input', (e) => {
      const target = e.target.closest('[data-action]');
      if (!target) return;
      const action = target.getAttribute('data-action');
      if (action === 'knowledge-search') {
        this.handleKnowledgeSearch(target.value);
      } else if (action === 'admin-search') {
        this.handleAdminSearch(target.value);
      }
    });

    document.addEventListener('change', (e) => {
      const target = e.target.closest('[data-action]');
      if (!target) return;
      const action = target.getAttribute('data-action');
      if (action === 'set-learn-category') {
        this.setLearnCategory(target.value);
      } else if (action === 'knowledge-filter-change') {
        this.handleKnowledgeFilterChange();
      }
    });
  },

  // --- KEYBOARD SHORTCUTS ---
  initKeyboardShortcuts() {
    const keyToIndex = {
      '1': 0, 'A': 0,
      '2': 1, 'B': 1,
      '3': 2, 'C': 2,
      '4': 3, 'D': 3
    };
    const fallbackIds = ['A', 'B', 'C', 'D'];

    const resolveOptionId = (question, idx) => {
      if (!question || !Array.isArray(question.options)) return fallbackIds[idx];
      const opt = question.options[idx];
      if (opt && typeof opt === 'object' && opt.id !== undefined) {
        return String(opt.id);
      }
      return fallbackIds[idx];
    };

    window.addEventListener('keydown', (e) => {
      if (!e || e.ctrlKey || e.metaKey || e.altKey) {
        return;
      }

      const rawKey = typeof e.key === 'string' ? e.key : '';
      if (rawKey === 'Escape') {
        this.closeAllModals();
        return;
      }

      if (this.isAnyModalOpen()) {
        return;
      }

      const appShell = document.getElementById('app-shell');
      if (appShell && appShell.classList.contains('hidden')) {
        return;
      }

      const target = e.target;
      const tag = target && target.tagName ? String(target.tagName).toUpperCase() : '';
      if (
        tag === 'INPUT' ||
        tag === 'TEXTAREA' ||
        tag === 'SELECT' ||
        (target && target.isContentEditable)
      ) {
        return;
      }

      const key = rawKey.toUpperCase();
      const isSpaceOrEnter = key === ' ' || e.code === 'Space' || key === 'ENTER';
      if (isSpaceOrEnter && target) {
        const targetRole = typeof target.getAttribute === 'function' ? target.getAttribute('role') : target.role;
        const isInteractiveDirect =
          tag === 'BUTTON' ||
          tag === 'A' ||
          tag === 'INPUT' ||
          tag === 'TEXTAREA' ||
          tag === 'SELECT' ||
          String(targetRole || '').toLowerCase() === 'button';
        const isInsideInteractive = typeof target.closest === 'function'
          && Boolean(target.closest('button, a, input, textarea, select, [role="button"]'));
        if (isInteractiveDirect || isInsideInteractive) {
          return;
        }
      }

      if (this.currentView === 'learn') {
        if (key in keyToIndex) {
          const q = this.learnState.filteredQuestions[this.learnState.currentIndex];
          if (q) this.selectLearnOption(resolveOptionId(q, keyToIndex[key]));
        } else if (key === 'ARROWLEFT') {
          this.prevLearnQuestion();
        } else if (key === 'ARROWRIGHT' || key === ' ' || e.code === 'Space' || (key === 'ENTER' && this.learnState.answered)) {
          e.preventDefault();
          this.nextLearnQuestion();
        }
      } else if (this.currentView === 'exam' && this.examState.status === 'running') {
        if (key in keyToIndex) {
          const q = this.examState.questions[this.examState.currentIndex];
          if (q) this.selectExamOption(resolveOptionId(q, keyToIndex[key]));
        } else if (key === 'ARROWLEFT') {
          this.prevExamQuestion();
        } else if (key === 'ARROWRIGHT') {
          this.nextExamQuestion();
        }
      }
    });
  },

  // --- UTILITIES ---
  escapeHtml,
  showToast,
  renderLucide
};

export { app, sanitizeAvatarUrl };

document.addEventListener('DOMContentLoaded', () => {
  app.init();
});
