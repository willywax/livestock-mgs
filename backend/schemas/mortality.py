"""Death causes, mortality thresholds and mortality report schemas."""
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import List, Optional
from datetime import date, datetime
from decimal import Decimal

from models import SpeciesType


class DeathCauseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: Optional[str] = None
    sort_order: int = 0

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if not value.strip():
            raise ValueError("Name cannot be blank")
        return value.strip()


class DeathCauseUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None

    @field_validator("name", "sort_order", "is_active")
    @classmethod
    def validate_nonnull(cls, value):
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ValueError("Field cannot be null or blank")
        return value.strip() if isinstance(value, str) else value


class DeathCauseResponse(DeathCauseCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    is_active: bool
    created_at: datetime


class MortalityThresholdUpdate(BaseModel):
    species: SpeciesType
    threshold: Decimal = Field(ge=0, max_digits=5, decimal_places=2)


class MortalityThresholdResponse(MortalityThresholdUpdate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    updated_by: Optional[int]
    updated_at: datetime


class MortalityBySpecies(BaseModel):
    species: SpeciesType
    deaths: int
    avg_stock: float
    mortality_rate_pct: Optional[float]
    threshold_pct: Optional[float]
    is_alert: bool


class MortalityByFarm(MortalityBySpecies):
    farm: str
    location_id: int


class MortalityByCause(BaseModel):
    cause_name: str
    cause_id: Optional[int] = None  # drill-down key for GET /api/deaths?cause_id=
    count: int
    pct_of_total: float


class MortalityByMonth(BaseModel):
    month: str
    deaths: int
    by_species: dict[str, int]


class MortalityCategoryKey(BaseModel):
    key: str  # str(category_id), or "none" for deaths recorded without a category
    species: SpeciesType
    category_id: Optional[int]
    category_name: str


class MortalitySeriesBucket(BaseModel):
    start: date
    end: date
    label: str
    deaths: int
    by_category: dict[str, int]  # zero-filled for every key in `categories`
    avg_7d: Optional[float] = None  # trailing 7-day mean of deaths, daily buckets only


class MortalityCategoryRow(BaseModel):
    key: str
    species: SpeciesType
    category_id: Optional[int]
    category_name: str
    at_risk: int
    deaths: int
    rate_pct: Optional[float]
    last_year_rate_pct: Optional[float]
    target_pct: Optional[float]
    top_cause: Optional[str]


class MortalityCauseCell(BaseModel):
    cause_name: str
    by_category: dict[str, int]
    total: int


class MortalityCumulativePoint(BaseModel):
    day_of_year: int
    this_year: Optional[int]  # None after as_of
    last_year: Optional[int]  # None past the end of last year (day 366)


class MortalityTiles(BaseModel):
    deaths: int
    at_risk: int
    rate_ytd: Optional[float]
    rate_last_year_same_point: Optional[float]
    projected_full_year: Optional[float]  # deaths
    projected_rate_pct: Optional[float]
    target: Optional[float]


class MortalityCalfLoss(BaseModel):
    born: int
    died_under_7m: int
    loss_pct: Optional[float]
    source: str = "register"  # registered animals only; unregistered calves are not covered


class MortalityReportResponse(BaseModel):
    summary: dict
    by_species: List[MortalityBySpecies]
    by_farm: List[MortalityByFarm]
    by_cause: List[MortalityByCause]
    by_month: List[MortalityByMonth]
    flagged: List[MortalityByFarm]
    # Calendar-year analytics (decision 0016). Additive: older clients ignore them.
    year: Optional[int] = None
    as_of: Optional[date] = None
    last_year_as_of: Optional[date] = None
    bucket: Optional[str] = None
    herd_opening_source: Optional[str] = None  # opening_balance | reconstructed | mixed | none
    opening_source: Optional[str] = None  # "saved" | "computed (not saved)" (this year's 1 Jan head)
    stale: Optional[bool] = None  # saved 1 Jan rows of this year or last year need an admin rebuild
    stale_years: List[int] = []
    categories: List[MortalityCategoryKey] = []
    series: List[MortalitySeriesBucket] = []
    by_category: List[MortalityCategoryRow] = []
    cause_matrix: List[MortalityCauseCell] = []
    cumulative: List[MortalityCumulativePoint] = []
    tiles: Optional[MortalityTiles] = None
    calf_loss: Optional[MortalityCalfLoss] = None
    insights: List[str] = []


class MortalityTargetCreate(BaseModel):
    year: int = Field(ge=2000, le=2100)
    species: SpeciesType
    category_id: Optional[int] = None
    target_pct: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)


class MortalityTargetUpdate(BaseModel):
    year: Optional[int] = Field(default=None, ge=2000, le=2100)
    species: Optional[SpeciesType] = None
    category_id: Optional[int] = None
    target_pct: Optional[Decimal] = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)

    @field_validator("year", "species", "target_pct")
    @classmethod
    def validate_nonnull(cls, value):
        if value is None:
            raise ValueError("Field cannot be null")
        return value


class MortalityTargetResponse(MortalityTargetCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    updated_by: Optional[int]
    updated_at: Optional[datetime]


class CloseYearResult(BaseModel):
    year: int
    status: str  # saved | already_saved | nothing_to_save
    rows: int


class HerdOpeningRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    year: int
    location_id: int
    species: SpeciesType
    category_id: int
    head: int
    source: str
    computed_at: Optional[datetime] = None
    stale: Optional[bool] = False
