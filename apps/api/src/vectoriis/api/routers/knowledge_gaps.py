"""Staff review endpoints for the shared Knowledge Gap Loop store."""

import logging
import re
import sqlite3
from typing import Annotated, Literal

from urllib.parse import unquote

from fastapi import APIRouter, Header, Path
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from vectoriis.api.errors import ApiError
from vectoriis.modules.knowledge.gaps.store import GapStore, TOPICS, track

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/knowledge-gaps")
GapId = Annotated[str, Path(pattern=r"^GAP-[A-F0-9]{12}$")]


class ReviewRequest(BaseModel):
    decision: Literal["approve", "reject", "open", "apply"]
    expected_updated_at: str = Field(min_length=1, max_length=80)
    answer: str = Field(default="", max_length=4000)
    source: str = Field(default="", max_length=1000)
    reason: str = Field(default="", max_length=1000)
    required_phrases: list[Annotated[str, Field(max_length=250)]] = Field(default_factory=list, max_length=12)


def summary(row: dict) -> dict:
    observations = row["observations"]
    return {
        **{key: row[key] for key in ("id", "question", "topic", "kind", "status", "updated_at")},
        "sources": sorted({item["source"] for item in observations if item.get("source")}),
        "observation_count": len(observations),
        "can_publish": row["topic"] in TOPICS and row["kind"] in {"missing_knowledge", "retrieval_review"},
        "track": track(row["kind"], row["topic"]),
    }


def get_gap(store: GapStore, gap_id: str) -> dict:
    row = next(iter(store.list(gap_id=gap_id)), None)
    if row is None:
        raise ApiError(404, "GAP_NOT_FOUND", "Không tìm thấy câu hỏi.")
    return {
        **summary(row),
        "review": row["review"],
        "observations": row["observations"],
        "history": [{key: item[key] for key in ("at", "actor", "action")} for item in row["history"]],
        "reviewer_kind": (row["review"] or {}).get("reviewer_kind") if row["review"] else None,
    }


@router.get("")
def list_gaps():
    return {"data": [summary(row) for row in GapStore().list(include_details=False)]}


@router.get("/{gap_id}")
def gap_detail(gap_id: GapId):
    return get_gap(GapStore(), gap_id)


def staff_reviewer(x_staff_user: str | None) -> str:
    """The signed-in account the Next.js proxy forwards. The proxy drops any client-sent copy of this
    header, and /api requires the internal token, so the value is the proxy's own."""
    username = unquote(x_staff_user or "").strip()
    if not username:
        raise ApiError(403, "STAFF_REVIEWER_REQUIRED", "Cần đăng nhập bằng tài khoản nhân viên để duyệt.")
    return "staff:" + username


@router.post("/{gap_id}/review")
def review_gap(gap_id: GapId, request: ReviewRequest,
               x_staff_user: Annotated[str | None, Header(max_length=200)] = None):
    reviewer = staff_reviewer(x_staff_user)
    store = GapStore()
    current = get_gap(store, gap_id)
    revision = request.expected_updated_at
    if request.decision == "apply" and current["status"] != "approved":
        raise ApiError(409, "GAP_NOT_APPROVED", "Chỉ có thể thử lại mục đã duyệt.")
    try:
        if request.decision != "apply":
            revision = store.review(
                gap_id, request.decision, reviewer, reviewer_kind="staff",
                answer=request.answer.strip(), source=request.source.strip(), reason=request.reason.strip(),
                checks={"required_patterns": [re.escape(p.strip()) for p in request.required_phrases if p.strip()]},
                expected_updated_at=revision,
            )
        if request.decision in {"approve", "apply"}:
            try:
                store.apply(gap_id, expected_updated_at=revision)
            except (OSError, sqlite3.Error, SQLAlchemyError):
                logger.exception("Could not publish knowledge gap %s", gap_id)
                return {"gap": get_gap(store, gap_id), "apply_error": True}
    except ValueError as error:
        if str(error).startswith("Gap changed."):
            raise ApiError(409, "GAP_CHANGED", "Mục này đã thay đổi. Hãy tải lại trước khi xử lý.") from error
        raise ApiError(422, "GAP_REVIEW_INVALID", str(error)) from error
    return {"gap": get_gap(store, gap_id), "apply_error": False}
