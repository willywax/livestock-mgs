"""Animal Family tab: parents, offspring by calving, productivity, siblings; admin Set dam."""
from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field


class FamilyAnimalRef(BaseModel):
    animal_id: int
    tag_number: str
    sex: Optional[str] = None
    category: Optional[str] = None
    farm: Optional[str] = None
    status: Optional[str] = None
    birth_date: Optional[date] = None


class FamilyCalf(BaseModel):
    outcome: str                          # LIVE | STILLBIRTH
    animal_id: Optional[int] = None       # None: stillbirth, or a live row never registered
    tag_number: Optional[str] = None
    is_temp_tag: bool = False
    temp_tag_overdue: bool = False        # temp tag older than TEMP_TAG_MAX_DAYS
    sex: Optional[str] = None
    status: Optional[str] = None
    farm: Optional[str] = None
    birth_date: Optional[date] = None
    age_days: Optional[int] = None        # today if alive; at sale/death otherwise
    exit_date: Optional[date] = None
    sale_price: Optional[float] = None    # TZS per head
    death_cause: Optional[str] = None
    note: Optional[str] = None
    offspring_count: Optional[int] = None  # her own live offspring (female calves only)


class FamilyCalving(BaseModel):
    cycle_id: Optional[int] = None
    cycle_number: Optional[int] = None
    calving_date: Optional[date] = None
    result: str                           # CALVED | ABORTED | NO_RECORD (dam link, no calving)
    abortion_stage: Optional[str] = None
    calves: List[FamilyCalf] = []


class FamilyProductivity(BaseModel):
    calvings: int
    abortions: int = 0
    stillbirths: int = 0
    offspring_died_before_weaning: int = 0
    calving_records: List[dict] = Field(default_factory=list, exclude=True)
    live_calves: int
    weaning_base: int                     # all live-born calves (including those under 7 months)
    weaned: int
    weaned_pct: Optional[float] = None
    avg_interval_days: Optional[float] = None
    last_calving_date: Optional[date] = None
    offspring_sold: int
    offspring_sales_tzs: float
    offspring_sold_unpriced: int


class AnimalFamilyResponse(BaseModel):
    animal_id: int
    tag_number: str
    sex: str
    species: str
    dam: Optional[FamilyAnimalRef] = None
    dam_tag_unresolved: Optional[str] = None  # mother_tag text that names no single female
    sire: str = "Not recorded"
    offspring: Optional[List[FamilyCalving]] = None   # females only
    productivity: Optional[FamilyProductivity] = None  # females only
    productivity_this_year: Optional[FamilyProductivity] = None
    productivity_year: Optional[int] = None
    productivity_as_of: Optional[date] = None
    siblings: List[FamilyAnimalRef] = []
    temp_tag_max_days: int


class SetDamRequest(BaseModel):
    dam_tag: str = Field(min_length=1, max_length=100)
    note: Optional[str] = Field(default=None, max_length=500)


class SetDamResponse(BaseModel):
    family: AnimalFamilyResponse
    age_checked: bool
    message: str
