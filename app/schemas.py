import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cleaned):
            raise ValueError("Enter a valid email address.")
        return cleaned


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    education: list[str] | None = Field(default=None, max_length=20)
    skills: list[dict] | None = Field(default=None, max_length=100)
    projects: list[str] | None = Field(default=None, max_length=30)
    experience_details: list[str] | None = Field(default=None, max_length=30)
    certifications: list[str] | None = Field(default=None, max_length=30)
    experience_months: int | None = Field(default=None, ge=0, le=600)
    interests: list[str] | None = Field(default=None, max_length=20)
    locations: list[str] | None = Field(default=None, max_length=20)
    work_modes: list[str] | None = Field(default=None, max_length=3)

    @field_validator("education", "projects", "experience_details", "certifications", "interests", "locations")
    @classmethod
    def clean_text_items(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return values
        cleaned = []
        for value in values:
            item = value.strip()
            if len(item) > 500:
                raise ValueError("Profile entries must be 500 characters or fewer.")
            if item:
                cleaned.append(item)
        return list(dict.fromkeys(cleaned))

    @field_validator("work_modes")
    @classmethod
    def valid_work_modes(cls, values: list[str] | None) -> list[str] | None:
        allowed = {"Remote", "Hybrid", "Onsite"}
        if values is not None and any(value not in allowed for value in values):
            raise ValueError("Choose Remote, Hybrid, or Onsite for work preference.")
        return values

    @field_validator("skills")
    @classmethod
    def valid_skill_entries(cls, values: list[dict] | None) -> list[dict] | None:
        if values is None:
            return values
        allowed_levels = {"Beginner", "Intermediate", "Advanced"}
        cleaned = []
        for item in values:
            name = item.get("name")
            level = str(item.get("level", "Beginner")).title()
            if not isinstance(name, str) or not name.strip() or len(name) > 80:
                raise ValueError("Each skill needs a name of 1 to 80 characters.")
            if level not in allowed_levels:
                raise ValueError("Skill level must be Beginner, Intermediate, or Advanced.")
            cleaned.append({"name": name.strip(), "level": level})
        return cleaned


class OpportunityCreate(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    company: str = Field(min_length=2, max_length=160)
    description: str = Field(min_length=30, max_length=12000)
    required_skills: list[str] = Field(default_factory=list, max_length=50)
    required_education: str = Field(default="", max_length=240)
    experience_months: int = Field(default=0, ge=0, le=600)
    location: str = Field(default="India", max_length=120)
    state: str = Field(default="", max_length=100)
    work_mode: Literal["Remote", "Hybrid", "Onsite"] = "Remote"
    category: str = Field(default="Other", max_length=80)
    opportunity_type: Literal["Internship", "Apprenticeship", "Research", "Fresher job", "Graduate opportunity"] = "Internship"
    paid: bool = False
    stipend_min: int = Field(default=0, ge=0, le=10000000)
    stipend_max: int = Field(default=0, ge=0, le=10000000)
    duration_months: int = Field(default=3, ge=0, le=60)
    application_url: str = Field(min_length=8, max_length=1000)
    source_name: str = Field(min_length=2, max_length=180)
    source_url: str = Field(min_length=8, max_length=1000)
    verified: bool = False
    status: Literal["pending", "published", "closed"] = "pending"
    deadline: str = Field(default="", max_length=32)

    @field_validator("application_url", "source_url")
    @classmethod
    def http_url_only(cls, value: str) -> str:
        if not value.strip().lower().startswith(("https://", "http://")):
            raise ValueError("Use a valid http or https URL.")
        return value.strip()

    @field_validator("deadline")
    @classmethod
    def valid_deadline(cls, value: str) -> str:
        if value:
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("Deadline must use YYYY-MM-DD format.") from exc
        return value

    @field_validator("required_skills")
    @classmethod
    def clean_skills(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(skill.strip() for skill in values if skill.strip()))

    @model_validator(mode="after")
    def valid_stipend_range(self):
        if self.stipend_min > self.stipend_max:
            raise ValueError("Maximum stipend must be at least the minimum stipend.")
        return self


class OpportunityPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=180)
    company: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, min_length=30, max_length=12000)
    required_skills: list[str] | None = Field(default=None, max_length=50)
    required_education: str | None = Field(default=None, max_length=240)
    experience_months: int | None = Field(default=None, ge=0, le=600)
    location: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=100)
    work_mode: Literal["Remote", "Hybrid", "Onsite"] | None = None
    category: str | None = Field(default=None, max_length=80)
    opportunity_type: Literal["Internship", "Apprenticeship", "Research", "Fresher job", "Graduate opportunity"] | None = None
    paid: bool | None = None
    stipend_min: int | None = Field(default=None, ge=0, le=10000000)
    stipend_max: int | None = Field(default=None, ge=0, le=10000000)
    duration_months: int | None = Field(default=None, ge=0, le=60)
    application_url: str | None = Field(default=None, min_length=8, max_length=1000)
    source_name: str | None = Field(default=None, min_length=2, max_length=180)
    source_url: str | None = Field(default=None, min_length=8, max_length=1000)
    verified: bool | None = None
    status: Literal["pending", "published", "closed"] | None = None
    deadline: str | None = Field(default=None, max_length=32)

    @field_validator("application_url", "source_url")
    @classmethod
    def valid_optional_url(cls, value: str | None) -> str | None:
        if value is not None and not value.strip().lower().startswith(("https://", "http://")):
            raise ValueError("Use a valid http or https URL.")
        return value.strip() if value else value

    @field_validator("deadline")
    @classmethod
    def valid_optional_deadline(cls, value: str | None) -> str | None:
        if value:
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("Deadline must use YYYY-MM-DD format.") from exc
        return value


class ApplicationUpdate(BaseModel):
    opportunity_id: int = Field(gt=0)
    status: Literal["saved", "applied", "assessment", "interview", "selected", "rejected"]


class AssistantPrompt(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    consent_external_ai: bool = False


class AccountStatus(BaseModel):
    active: bool
