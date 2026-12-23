"""Request bodies for people and death reviews (decision 0020). Choice values are checked in
services/death_reviews.py so every error is a plain-string 422."""
from datetime import date
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class PersonCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    role: str = 'STAFF'
    farm_id: Optional[int] = None
    phone: Optional[str] = Field(default=None, max_length=50)
    active: bool = True


class PersonUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    role: Optional[str] = None
    farm_id: Optional[int] = None
    phone: Optional[str] = Field(default=None, max_length=50)
    active: Optional[bool] = None


class ReviewDeathRef(BaseModel):
    event_id: int
    animal_id: Optional[int] = None   # None = the event's untagged remainder


class DeathReviewCreate(BaseModel):
    deaths: List[ReviewDeathRef] = Field(default_factory=list)
    cycle_id: Optional[int] = None    # a stillbirth or abortion cycle


class TreatmentIn(BaseModel):
    drug: str = Field(min_length=1, max_length=255)
    dose: Optional[str] = Field(default=None, max_length=100)
    route: Optional[str] = Field(default=None, max_length=50)
    treatment_date: Optional[date] = None
    person_id: Optional[int] = None
    source: str = 'MANUAL'
    source_ref: Optional[str] = Field(default=None, max_length=50)


class DeathReviewUpdate(BaseModel):
    """Save the form. Only fields sent are changed; `reason` is required once the review is locked."""
    model_config = ConfigDict(extra='forbid')

    confirmed_cause_id: Optional[int] = None
    confirmed_cause: Optional[str] = None
    cause_source: Optional[str] = None
    confidence: Optional[str] = None
    cause_group: Optional[str] = None
    first_sick_date: Optional[date] = None
    signs: Optional[List[str]] = None
    signs_notes: Optional[str] = None
    bcs_before: Optional[Decimal] = None
    weight_before: Optional[Decimal] = None
    vet_called: Optional[bool] = None
    treated_by_person_id: Optional[int] = None
    circumstances: Optional[str] = None
    others_sick: Optional[bool] = None
    preventable: Optional[str] = None
    prevention_notes: Optional[str] = None
    treatments: Optional[List[TreatmentIn]] = None
    reason: Optional[str] = None


class ActionCreate(BaseModel):
    action: str = Field(min_length=1)
    owner_person_id: Optional[int] = None
    due_date: Optional[date] = None


class ActionUpdate(BaseModel):
    action: Optional[str] = None
    owner_person_id: Optional[int] = None
    due_date: Optional[date] = None
    status: Optional[str] = None
