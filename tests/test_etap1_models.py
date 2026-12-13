"""Unit tests for Etap 1 Pydantic model validation constraints (#2, #3, #7)."""

import pytest
from pydantic import ValidationError

from backend.models import (
    ActiveExamPayload,
    ExamCompleteRequest,
    ImportCategoryStat,
    ImportExamHistoryEntry,
    ImportHistoryBreakdownEntry,
    ImportStatsPayload,
    LearnAnswerRequest,
    LearnPositionUpdate,
)


# ============================================================================
# #2: LearnAnswerRequest & LearnPositionUpdate
# ============================================================================


def test_learn_answer_request_strips_and_bounds_selected_option():
    req = LearnAnswerRequest(questionId="1", selectedOption="  B  ")
    assert req.selectedOption == "B"

    req_alias = LearnAnswerRequest(question_id=2, selected_option="  " + ("X" * 32) + " ")
    assert req_alias.selectedOption == "X" * 32

    req_int = LearnAnswerRequest(questionId=3, selectedOption=1)
    assert req_int.selectedOption == 1

    for bad_option in ("", "   ", "\t\n", "A" * 33, "  " + ("A" * 33), True, False, 10**32):
        with pytest.raises(ValidationError):
            LearnAnswerRequest(questionId="1", selectedOption=bad_option)


def test_learn_position_update_optionality_and_bounds():
    # Optional fields remain optional for partial updates
    empty = LearnPositionUpdate()
    assert empty.scope is None
    assert empty.category is None
    assert empty.currentIndex is None

    partial = LearnPositionUpdate(scope="E", currentIndex=0, currentQuestionId="1")
    assert partial.currentIndex == 0
    assert partial.category is None

    max_cat = "K" * 64
    valid = LearnPositionUpdate(
        scope="ALL",
        category=f"  {max_cat}  ",
        current_index=10_000,
    )
    assert valid.category == max_cat
    assert valid.currentIndex == 10_000

    # Invalid currentIndex values
    for bad_index in (-1, 10_001, True, False, "5", 1.5):
        with pytest.raises(ValidationError):
            LearnPositionUpdate(currentIndex=bad_index)

    # Invalid category values
    for bad_category in ("", "   ", "\t", "C" * 65, 123):
        with pytest.raises(ValidationError):
            LearnPositionUpdate(category=bad_category)


# ============================================================================
# #3: ActiveExamPayload.questions & ExamCompleteRequest.questions
# ============================================================================


def test_exam_payloads_require_non_empty_questions():
    q = {"id": "1"}

    active_ok = ActiveExamPayload(scope="E", questions=[q])
    assert len(active_ok.questions) == 1

    complete_ok = ExamCompleteRequest(scope="D", questions=[q])
    assert len(complete_ok.questions) == 1

    # Missing or empty questions must fail
    with pytest.raises(ValidationError):
        ActiveExamPayload(scope="ALL")
    with pytest.raises(ValidationError):
        ActiveExamPayload(scope="ALL", questions=[])

    with pytest.raises(ValidationError):
        ExamCompleteRequest(scope="ALL")
    with pytest.raises(ValidationError):
        ExamCompleteRequest(scope="ALL", questions=[])

    # Max length 100 still enforced
    with pytest.raises(ValidationError):
        ActiveExamPayload(scope="ALL", questions=[q] * 101)
    with pytest.raises(ValidationError):
        ExamCompleteRequest(scope="ALL", questions=[q] * 101)


# ============================================================================
# #7: ImportExamHistoryEntry & ImportStatsPayload
# ============================================================================


def test_import_exam_history_entry_validation():
    ok = ImportExamHistoryEntry(
        id="exam-1",
        scope=" e ",
        score=4,
        total=5,
        percent=80,
        passed=True,
        breakdown={
            "RCD": {"total": 3, "correct": 3},
            "Pomiary": {"total": 2, "correct": 1},
            "Empty": {"total": 0, "correct": 0},
        },
    )
    assert ok.scope == "E"
    assert ok.score == 4
    assert ok.total == 5
    assert ok.breakdown["RCD"].correct == 3

    for valid_scope in ("d", "ALL", " all "):
        entry = ImportExamHistoryEntry(scope=valid_scope, score=0, total=1)
        assert entry.scope == valid_scope.strip().upper()

    # Invalid scope
    for bad_scope in ("", "X", "SUPER_ADMIN"):
        with pytest.raises(ValidationError):
            ImportExamHistoryEntry(scope=bad_scope, score=0, total=1)

    # Invalid total / score relationships
    with pytest.raises(ValidationError):
        ImportExamHistoryEntry(scope="ALL", score=0, total=0)
    with pytest.raises(ValidationError):
        ImportExamHistoryEntry(scope="ALL", score=0, total=-1)
    with pytest.raises(ValidationError):
        ImportExamHistoryEntry(scope="ALL", score=-1, total=1)
    with pytest.raises(ValidationError):
        ImportExamHistoryEntry(scope="ALL", score=6, total=5)

    # Invalid breakdown entries
    for bad_breakdown in (
        {"RCD": {"total": 2, "correct": 3}},
        {"RCD": {"total": -1, "correct": 0}},
        {"RCD": {"total": 2, "correct": -1}},
        {"RCD": {"total": True, "correct": 0}},
        {"RCD": {"total": 2, "correct": 1, "extra": 1}},
    ):
        with pytest.raises(ValidationError):
            ImportExamHistoryEntry(scope="ALL", score=1, total=2, breakdown=bad_breakdown)

    with pytest.raises(ValidationError):
        ImportHistoryBreakdownEntry(total=2, correct=3)


def test_import_stats_payload_consistency_validation():
    valid = ImportStatsPayload(
        totalAnswered=20,
        totalCorrect=20,
        examsAttempted=3,
        examsPassed=3,
        categories={
            "Wyłączniki RCD": {"answered": 10, "correct": 8},
            "Pomiary": {"answered": 10, "correct": 10},
            "Zero": {"answered": 0, "correct": 0},
        },
    )
    assert valid.totalCorrect == 20
    assert valid.examsPassed == 3

    # totalCorrect > totalAnswered
    with pytest.raises(ValidationError):
        ImportStatsPayload(totalAnswered=5, totalCorrect=6)

    # examsPassed > examsAttempted
    with pytest.raises(ValidationError):
        ImportStatsPayload(examsAttempted=2, examsPassed=3)

    # per-category correct > answered
    with pytest.raises(ValidationError):
        ImportStatsPayload(
            totalAnswered=10,
            totalCorrect=5,
            categories={"RCD": {"answered": 3, "correct": 4}},
        )

    with pytest.raises(ValidationError):
        ImportCategoryStat(answered=2, correct=3)
