from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from devpulse.core.code import hash_code, normalise_code


class Difficulty(StrEnum):
    EASY = "Easy"
    MEDIUM = "Medium"
    HARD = "Hard"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Problem(_Frozen):
    platform: str = "leetcode"
    number: int = Field(ge=1)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    title: str = Field(min_length=1)
    url: str = Field(pattern=r"^https://")
    difficulty: Difficulty | None = None
    topics: tuple[str, ...] = ()


class Submission(_Frozen):
    language: str = Field(pattern=r"^[a-z][a-z0-9]*$")
    code: str
    accepted: bool = True

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        normalised = normalise_code(value)
        if not normalised:
            raise ValueError("code must not be blank")
        return normalised


class Provenance(_Frozen):
    repository: str = Field(pattern=r"^[\w.-]+/[\w.-]+$")
    commit_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    path: str = Field(min_length=1)


class SolutionEvent(_Frozen):
    """A solved problem in the shape the core consumes, whatever its source."""

    source: str = Field(min_length=1)
    source_event_id: str = Field(min_length=1)
    occurred_at: datetime
    problem: Problem
    submission: Submission
    provenance: Provenance

    @field_validator("occurred_at")
    @classmethod
    def validate_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must be timezone-aware")
        return value

    @property
    def content_hash(self) -> str:
        return hash_code(self.submission.code)

    @property
    def problem_key(self) -> str:
        problem = self.problem
        return f"{problem.platform}:{problem.number:04d}:{self.submission.language}"

    @property
    def dedupe_key(self) -> str:
        return f"{self.problem_key}:{self.content_hash}"
