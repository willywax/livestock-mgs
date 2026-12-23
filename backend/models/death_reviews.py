"""People and death reviews (decision 0020). New tables only; created by create_all.

Status and choice columns are plain strings checked in services/death_reviews.py, not PostgreSQL
enums, so adding a value later needs no enum migration.
"""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from database import Base


def _now():
    return datetime.now(timezone.utc)


class Person(Base):
    """Staff, vets and others named on reviews. Deactivated, never deleted, so old reviews keep names."""
    __tablename__ = "people"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    role = Column(String(10), nullable=False)                 # STAFF | VET | OTHER
    farm_id = Column(Integer, ForeignKey("locations.id"), nullable=True)
    phone = Column(String(50), nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now)


class DeathReview(Base):
    __tablename__ = "death_reviews"

    id = Column(Integer, primary_key=True, index=True)
    status = Column(String(10), nullable=False, default="PENDING")   # PENDING | DRAFT | SUBMITTED
    due_at = Column(DateTime(timezone=True), nullable=False)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    submitted_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    confirmed_cause_id = Column(Integer, ForeignKey("death_causes.id"), nullable=True)
    confirmed_cause = Column(Text, nullable=True)                     # free-text detail
    cause_source = Column(String(12), nullable=True)                  # OBSERVED | VET | POST_MORTEM | LAB
    confidence = Column(String(10), nullable=True)                    # CONFIRMED | SUSPECTED | UNKNOWN
    cause_group = Column(String(12), nullable=True)                   # DISEASE | NUTRITION | PREDATOR | ...
    first_sick_date = Column(Date, nullable=True)
    signs = Column(JSON().with_variant(JSONB(), "postgresql"), nullable=True)   # list of checklist keys
    signs_notes = Column(Text, nullable=True)
    bcs_before = Column(Numeric(3, 1), nullable=True)
    weight_before = Column(Numeric(7, 2), nullable=True)
    vet_called = Column(Boolean, nullable=True)
    treated_by_person_id = Column(Integer, ForeignKey("people.id"), nullable=True)
    circumstances = Column(Text, nullable=True)
    others_sick = Column(Boolean, nullable=True)
    preventable = Column(String(6), nullable=True)                    # YES | LIKELY | NO
    prevention_notes = Column(Text, nullable=True)
    locked = Column(Boolean, default=False, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    deaths = relationship("DeathReviewDeath", back_populates="review", cascade="all, delete-orphan")
    treatments = relationship("DeathReviewTreatment", cascade="all, delete-orphan",
                              order_by="DeathReviewTreatment.treatment_date")
    actions = relationship("DeathReviewAction", cascade="all, delete-orphan", order_by="DeathReviewAction.id")
    files = relationship("DeathReviewFile", cascade="all, delete-orphan", order_by="DeathReviewFile.id")

    __table_args__ = (Index("ix_death_reviews_status_due", "status", "due_at"),)


class DeathReviewDeath(Base):
    """One death a review covers: a DEATH event's animal, its untagged remainder (animal_id NULL),
    or a birth loss (cycle_id: a stillbirth or abortion cycle; no FK, the cycle can be reverted).
    A death belongs to at most one review; services/death_reviews.py enforces it."""
    __tablename__ = "death_review_deaths"

    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(Integer, ForeignKey("death_reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    event_id = Column(Integer, ForeignKey("events.id"), nullable=True, index=True)
    animal_id = Column(Integer, ForeignKey("animals.id"), nullable=True, index=True)
    cycle_id = Column(Integer, nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), default=_now)

    review = relationship("DeathReview", back_populates="deaths")

    __table_args__ = (
        # Partial unique indexes: two concurrent saves cannot put one death in two reviews.
        Index("uq_death_review_deaths_animal", "event_id", "animal_id", unique=True,
              postgresql_where=text("animal_id IS NOT NULL"), sqlite_where=text("animal_id IS NOT NULL")),
        Index("uq_death_review_deaths_untagged", "event_id", unique=True,
              postgresql_where=text("animal_id IS NULL AND event_id IS NOT NULL"),
              sqlite_where=text("animal_id IS NULL AND event_id IS NOT NULL")),
        Index("uq_death_review_deaths_cycle", "cycle_id", unique=True,
              postgresql_where=text("cycle_id IS NOT NULL"), sqlite_where=text("cycle_id IS NOT NULL")),
    )


class DeathReviewTreatment(Base):
    __tablename__ = "death_review_treatments"

    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(Integer, ForeignKey("death_reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    drug = Column(String(255), nullable=False)
    dose = Column(String(100), nullable=True)
    route = Column(String(50), nullable=True)
    treatment_date = Column(Date, nullable=True)
    person_id = Column(Integer, ForeignKey("people.id"), nullable=True)
    source = Column(String(12), nullable=False, default="MANUAL")     # HEALTH_LOG | MANUAL
    source_ref = Column(String(50), nullable=True)                    # e.g. 'farm_health_event:7'


class DeathReviewAction(Base):
    __tablename__ = "death_review_actions"

    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(Integer, ForeignKey("death_reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    action = Column(Text, nullable=False)
    owner_person_id = Column(Integer, ForeignKey("people.id"), nullable=True)
    due_date = Column(Date, nullable=True)
    status = Column(String(8), nullable=False, default="OPEN")        # OPEN | DONE | DROPPED
    closed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now)


class DeathReviewFile(Base):
    """Evidence stored in Google Cloud Storage (object path only, never a URL)."""
    __tablename__ = "death_review_files"

    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(Integer, ForeignKey("death_reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(12), nullable=False)                         # PHOTO | VET_REPORT | LAB
    gcs_path = Column(String(500), nullable=False)
    content_type = Column(String(100), nullable=True)
    caption = Column(String(255), nullable=True)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    uploaded_at = Column(DateTime(timezone=True), default=_now)


class DeathReviewChange(Base):
    """Audit row: who, when, why, before/after. review_id has no FK so the log outlives a deleted review."""
    __tablename__ = "death_review_changes"

    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(Integer, nullable=False, index=True)
    changed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    changed_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    action = Column(String(20), nullable=False)   # CREATED | SUBMITTED | EDITED | ACTION | FILE | DELETED
    reason = Column(Text, nullable=True)
    before = Column(JSON, nullable=True)
    after = Column(JSON, nullable=True)
