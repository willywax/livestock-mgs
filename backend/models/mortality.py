"""Structured mortality: death causes and alert thresholds."""
from sqlalchemy import JSON, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, Enum as SQLEnum, String, Text, UniqueConstraint, func

from database import Base
from models.enums import SpeciesType


class DeathCause(Base):
    __tablename__ = "death_causes"
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, unique=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MortalityThreshold(Base):
    __tablename__ = "mortality_thresholds"
    id = Column(Integer, primary_key=True, autoincrement=True)
    species = Column(SQLEnum(SpeciesType), nullable=False, unique=True)
    threshold = Column(Numeric(5, 2), nullable=False)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now())


class HerdOpening(Base):
    """Head per farm/species/category on 1 January of a year (decision 0016).

    Written lazily by the mortality report the first time a year is needed, or by the admin rebuild.
    source: 'opening_balance' (1 Jan opening balances, i.e. a year close) or 'reconstructed' (events).
    """
    __tablename__ = "herd_opening"
    id = Column(Integer, primary_key=True, autoincrement=True)
    year = Column(Integer, nullable=False)
    location_id = Column(Integer, ForeignKey("locations.id"), nullable=False)
    species = Column(SQLEnum(SpeciesType), nullable=False)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=False)
    head = Column(Integer, nullable=False, default=0)
    source = Column(String(20), nullable=False)
    computed_at = Column(DateTime(timezone=True), server_default=func.now())
    computed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    # True when data dated before 1 Jan of `year` changed after these rows were saved (services/herd_opening.py
    # before_flush listener). Cleared by the admin rebuild. NULL on rows written before the column existed = False.
    stale = Column(Boolean, nullable=True, default=False, server_default="false")

    __table_args__ = (
        UniqueConstraint('year', 'location_id', 'species', 'category_id', name='uq_herd_opening'),
        Index('ix_herd_opening_year', 'year'),
    )


class MortalityTarget(Base):
    """Target mortality % per year and species; category_id NULL = whole species.

    Uniqueness of (year, species, category_id) is checked in the router: PostgreSQL treats NULLs as distinct.
    """
    __tablename__ = "mortality_targets"
    id = Column(Integer, primary_key=True, autoincrement=True)
    year = Column(Integer, nullable=False, index=True)
    species = Column(SQLEnum(SpeciesType), nullable=False)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True)
    target_pct = Column(Numeric(5, 2), nullable=False)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MortalityAlert(Base):
    """A cluster of sudden deaths on one farm and species (decision 0021). Open until an admin acknowledges
    it with a note. `kind`, `species` and `status` are plain strings (decision 0020 style), checked in
    services/mortality_alerts.py. `event_ids` lists the DEATH events in the cluster (no FK: a deleted
    event leaves its id here, and the alert simply links to fewer deaths)."""
    __tablename__ = "mortality_alerts"
    id = Column(Integer, primary_key=True, autoincrement=True)
    kind = Column(String(20), nullable=False, default="SUDDEN_CLUSTER")
    location_id = Column(Integer, ForeignKey("locations.id"), nullable=False)
    species = Column(String(10), nullable=False)                 # SpeciesType value, e.g. 'cattle'
    status = Column(String(14), nullable=False, default="OPEN")  # OPEN | ACKNOWLEDGED
    window_start = Column(Date, nullable=False)
    window_end = Column(Date, nullable=False)
    event_ids = Column(JSON, nullable=False)                     # list[int]
    head = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    acknowledged_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    note = Column(Text, nullable=True)

    __table_args__ = (Index('ix_mortality_alerts_farm_species_status', 'location_id', 'species', 'status'),)
