from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Assessment(Base):
    __tablename__ = "assessment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(120), index=True)
    user_text: Mapped[str] = mapped_column(Text)
    perception_json: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(50), default="needs_clarification")
    risk_level: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    provider: Mapped[str] = mapped_column(String(50), default="mock")
    model: Mapped[str] = mapped_column(String(120), default="mock-model")
    prompt_version: Mapped[str] = mapped_column(String(40), default="0.1.0")
    agent_version: Mapped[str] = mapped_column(String(40), default="0.1.0")
    rule_version: Mapped[str] = mapped_column(String(40), default="2026-05-23")
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    advice: Mapped["Advice"] = relationship(back_populates="assessment", uselist=False, cascade="all, delete-orphan")
    evidence: Mapped["Evidence"] = relationship(back_populates="assessment", uselist=False, cascade="all, delete-orphan")


class Advice(Base):
    __tablename__ = "advice"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessment.id"), unique=True)
    recommendation: Mapped[str] = mapped_column(Text)
    contact_team_recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    safety_disclaimer: Mapped[str] = mapped_column(Text)
    next_steps_json: Mapped[list] = mapped_column(JSON, default=list)

    assessment: Mapped[Assessment] = relationship(back_populates="advice")


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessment.id"), unique=True)
    matched_rule_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    matched_rule_ids_json: Mapped[list] = mapped_column(JSON, default=list)
    insufficiency_rule_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    rule_version: Mapped[str] = mapped_column(String(40))
    rule_source: Mapped[str] = mapped_column(String(120))
    rationale: Mapped[str] = mapped_column(Text)
    missing_fields_json: Mapped[list] = mapped_column(JSON, default=list)

    assessment: Mapped[Assessment] = relationship(back_populates="evidence")


class EventLog(Base):
    __tablename__ = "event_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[Optional[int]] = mapped_column(ForeignKey("assessment.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ContactRequest(Base):
    __tablename__ = "contact_request"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessment.id"))
    patient_id: Mapped[str] = mapped_column(String(120), index=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(40), default="created")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PatientHistorySnapshot(Base):
    __tablename__ = "patient_history_snapshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(120), index=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessment.id"))
    history_version: Mapped[str] = mapped_column(String(40), default="0.1.0")
    snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PatientHistoryEvent(Base):
    __tablename__ = "patient_history_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(120), index=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessment.id"))
    field: Mapped[str] = mapped_column(String(120))
    old_value_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    new_value_json: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    status: Mapped[str] = mapped_column(String(40), default="inferred")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
