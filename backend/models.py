from typing import Any, Dict, List, Optional, Union
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator


class Option(BaseModel):
    id: Union[str, int]
    text: str


class Explanation(BaseModel):
    simple_explanation: Optional[str] = ""
    why_others_wrong: Optional[Union[Dict[str, str], str, List[Any]]] = None
    legal_norm: Optional[str] = ""


class Question(BaseModel):
    id: Union[str, int]
    category: str
    scope: str  # "E", "D", or "ALL"
    question: str
    options: List[Union[Option, Dict[str, Any], str]]
    correct_option_id: Union[str, int]
    explanation: Optional[Union[Explanation, Dict[str, Any], str]] = None


class HealthResponse(BaseModel):
    status: str = "ok"
    question_count: int
    categories_count: int
    version: str = "1.4.0"


class CategoryInfo(BaseModel):
    category: str
    count: int
    scopes: Dict[str, int] = Field(default_factory=dict)


class ExamResponse(BaseModel):
    scope: str
    total: int
    duration_minutes: int = 20
    passing_score_percent: int = 80
    questions: List[Question]


class DemoResponse(BaseModel):
    total: int
    total_bank_questions: int
    total_categories: int
    questions: List[Question]


# --- Session Persistence Models ---


class SessionStateResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    session_id: str = "default"
    session_name: str = "Sesja główna"
    is_empty: bool = True
    stats: Dict[str, Any] = Field(default_factory=dict)
    mistakes: Dict[str, Any] = Field(default_factory=dict)
    bookmarks: List[str] = Field(default_factory=list)
    learn_state: Dict[str, Any] = Field(default_factory=dict)
    active_exam: Optional[Dict[str, Any]] = None
    exam_history: List[Dict[str, Any]] = Field(default_factory=list)
    theme: Optional[str] = None
    updated_at: str
    bookmarked: Optional[bool] = None
    imported: Optional[bool] = None


class LearnPositionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Optional[str] = Field(default=None, max_length=16)
    category: Optional[str] = Field(default=None, max_length=200)
    currentIndex: Optional[int] = Field(
        default=None,
        validation_alias=AliasChoices("currentIndex", "current_index"),
    )
    currentQuestionId: Optional[Union[str, int]] = Field(
        default=None,
        validation_alias=AliasChoices("currentQuestionId", "current_question_id"),
    )


class LearnAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questionId: Union[str, int] = Field(
        validation_alias=AliasChoices("questionId", "question_id")
    )
    selectedOption: Union[str, int] = Field(
        validation_alias=AliasChoices("selectedOption", "selected_option")
    )
    isCorrect: Optional[bool] = Field(
        default=None,
        validation_alias=AliasChoices("isCorrect", "is_correct"),
    )
    category: Optional[str] = Field(default=None, max_length=200)


class MistakesBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_ids: List[Union[str, int]] = Field(
        default_factory=list,
        max_length=200,
        validation_alias=AliasChoices("question_ids", "questionIds"),
    )


class ActiveExamPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    examId: Optional[str] = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("examId", "exam_id", "id"),
    )
    scope: str = Field(default="ALL", max_length=16)
    questions: List[Dict[str, Any]] = Field(default_factory=list, max_length=100)
    currentIndex: int = Field(
        default=0,
        ge=0,
        le=100,
        validation_alias=AliasChoices("currentIndex", "current_index"),
    )
    userAnswers: Dict[str, Optional[Union[str, int]]] = Field(
        default_factory=dict,
        max_length=100,
        validation_alias=AliasChoices("userAnswers", "user_answers"),
    )
    flagged: Union[Dict[str, StrictBool], List[Union[str, int]]] = Field(default_factory=dict)
    durationSeconds: int = Field(
        default=1200,
        gt=0,
        le=86400,
        validation_alias=AliasChoices("durationSeconds", "duration_seconds"),
    )
    remainingSeconds: int = Field(
        default=1200,
        ge=0,
        le=86400,
        validation_alias=AliasChoices("remainingSeconds", "remaining_seconds"),
    )
    startedAt: Optional[str] = Field(
        default=None,
        max_length=64,
        validation_alias=AliasChoices("startedAt", "started_at"),
    )
    updatedAt: Optional[str] = Field(
        default=None,
        max_length=64,
        validation_alias=AliasChoices("updatedAt", "updated_at"),
    )

    @field_validator("scope")
    @classmethod
    def validate_scope(cls, v: str) -> str:
        s = str(v).strip().upper()
        if s not in {"E", "D", "ALL"}:
            raise ValueError(f"Nieprawidłowy zakres '{v}'. Dopuszczalne wartości: E, D, ALL.")
        return s

    @field_validator("flagged")
    @classmethod
    def validate_flagged_length(cls, v: Union[Dict[str, StrictBool], List[Union[str, int]]]) -> Union[Dict[str, StrictBool], List[Union[str, int]]]:
        if len(v) > 100:
            raise ValueError("Zbyt wiele oznaczonych pytań.")
        return v


class ExamCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    examId: Optional[str] = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("examId", "exam_id", "id"),
    )
    scope: str = Field(default="ALL", max_length=16)
    questions: List[Dict[str, Any]] = Field(default_factory=list, max_length=100)
    userAnswers: Dict[str, Optional[Union[str, int]]] = Field(
        default_factory=dict,
        max_length=100,
        validation_alias=AliasChoices("userAnswers", "user_answers"),
    )
    durationSeconds: Optional[int] = Field(
        default=1200,
        ge=1,
        le=86400,
        validation_alias=AliasChoices("durationSeconds", "duration_seconds"),
    )
    remainingSeconds: Optional[int] = Field(
        default=None,
        ge=0,
        le=86400,
        validation_alias=AliasChoices("remainingSeconds", "remaining_seconds"),
    )
    timeSpentSeconds: Optional[int] = Field(
        default=None,
        ge=0,
        le=86400,
        validation_alias=AliasChoices("timeSpentSeconds", "time_spent_seconds"),
    )
    startedAt: Optional[str] = Field(
        default=None,
        max_length=64,
        validation_alias=AliasChoices("startedAt", "started_at"),
    )
    finishedAt: Optional[str] = Field(
        default=None,
        max_length=64,
        validation_alias=AliasChoices("finishedAt", "finished_at"),
    )


class ThemeUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Optional[str] = Field(default=None, max_length=16)


class ImportCategoryStat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answered: StrictInt = Field(default=0, ge=0, le=1_000_000)
    correct: StrictInt = Field(default=0, ge=0, le=1_000_000)


class ImportStatsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    totalAnswered: StrictInt = Field(default=0, ge=0, le=1_000_000)
    totalCorrect: StrictInt = Field(default=0, ge=0, le=1_000_000)
    examsAttempted: StrictInt = Field(default=0, ge=0, le=100_000)
    examsPassed: StrictInt = Field(default=0, ge=0, le=100_000)
    categories: Dict[str, ImportCategoryStat] = Field(default_factory=dict, max_length=50)


class ImportMistakeEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: StrictInt = Field(default=1, ge=1, le=100_000)
    date: Optional[str] = Field(default=None, max_length=64)
    mastered: StrictBool = False


class ImportAnsweredEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selectedOption: Union[str, StrictInt]
    isCorrect: StrictBool = False
    updatedAt: Optional[str] = Field(default=None, max_length=64)


class ImportLearnStatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: str = Field(default="ALL", max_length=16)
    category: str = Field(default="ALL", max_length=200)
    currentIndex: StrictInt = Field(default=0, ge=0, le=10_000)
    currentQuestionId: Optional[Union[str, int]] = None
    answeredMap: Dict[str, ImportAnsweredEntry] = Field(default_factory=dict, max_length=500)


class ImportExamHistoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Optional[str] = Field(default=None, max_length=128)
    scope: str = Field(default="ALL", max_length=16)
    score: StrictInt = Field(default=0, ge=0, le=500)
    total: StrictInt = Field(default=0, ge=0, le=500)
    percent: StrictInt = Field(default=0, ge=0, le=100)
    passed: StrictBool = False
    timeSpentSeconds: StrictInt = Field(default=0, ge=0, le=86400)
    startedAt: Optional[str] = Field(default=None, max_length=64)
    finishedAt: Optional[str] = Field(default=None, max_length=64)
    breakdown: Optional[Dict[str, Dict[str, StrictInt]]] = Field(default=None, max_length=50)
    questions: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=100)
    questionIds: Optional[List[Union[str, StrictInt]]] = Field(default=None, max_length=100)
    userAnswers: Dict[str, Optional[Union[str, int]]] = Field(default_factory=dict, max_length=100)


class SessionImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stats: Optional[ImportStatsPayload] = None
    mistakes: Optional[Dict[str, ImportMistakeEntry]] = Field(default=None, max_length=500)
    bookmarks: Optional[List[Union[str, int]]] = Field(default=None, max_length=500)
    learn_state: Optional[ImportLearnStatePayload] = Field(
        default=None,
        validation_alias=AliasChoices("learn_state", "learnState"),
    )
    active_exam: Optional[ActiveExamPayload] = Field(
        default=None,
        validation_alias=AliasChoices("active_exam", "activeExam"),
    )
    exam_history: Optional[List[ImportExamHistoryEntry]] = Field(
        default=None,
        max_length=50,
        validation_alias=AliasChoices("exam_history", "examHistory"),
    )
    theme: Optional[str] = Field(default=None, max_length=16)


# --- Google OAuth2 / User Models ---


class AuthUser(BaseModel):
    id: str
    email: str
    name: Optional[str] = None
    picture: Optional[str] = None
    is_admin: bool = False


class AuthMeResponse(BaseModel):
    authenticated: bool
    auth_required: bool
    google_enabled: bool
    user: Optional[AuthUser] = None


class AdminSummaryStats(BaseModel):
    total_users: int = 0
    active_last_24h: int = 0
    active_last_7d: int = 0
    total_logins: int = 0
    total_questions_answered: int = 0
    total_exams_completed: int = 0


class AdminUserRecord(BaseModel):
    id: str
    email: str
    name: str
    picture: Optional[str] = None
    is_admin: bool = False
    created_at: str
    last_login_at: str
    last_activity_at: Optional[str] = None
    login_count: int = 1
    total_answered: int = 0
    total_correct: int = 0
    exams_attempted: int = 0
    exams_passed: int = 0
    mistakes_count: int = 0
    bookmarks_count: int = 0
    has_active_exam: bool = False


class AdminDashboardResponse(BaseModel):
    summary: AdminSummaryStats
    users: List[AdminUserRecord] = Field(default_factory=list)

