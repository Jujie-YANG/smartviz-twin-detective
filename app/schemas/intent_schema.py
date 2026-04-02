from typing import List, Literal, Optional, Union

from pydantic import BaseModel, Field

MetricName = Literal["Occupancy", "co2", "temp", "humidity", "peopleCount"]
TimeGrain = Literal["hourly"]
Aggregation = Literal["mean", "max", "min"]
ChartType = Literal["line", "bar", "heatmap", "auto"]
SortOrder = Literal["asc", "desc"]
QuestionType = Literal["single_value", "ranking", "trend", "comparison"]

HierarchyField = Literal[
    "name",
    "display_name",
    "parent",
    "geometry_id",
    "portfolio_name",
    "hierarchy_type",
]

Operator = Literal["=", "!=", "in", "not_in"]


class TimeRange(BaseModel):
    start: Optional[str] = Field(default=None, description="ISO date/datetime")
    end: Optional[str] = Field(default=None, description="ISO date/datetime")


class FilterCondition(BaseModel):
    field: HierarchyField
    operator: Operator
    value: Union[str, List[str]]


class RankingSpec(BaseModel):
    top_k: Optional[int] = Field(default=None, ge=1, le=50)
    bottom_k: Optional[int] = Field(default=None, ge=1, le=50)
    sort_by: Literal["value"] = "value"
    order: SortOrder = "desc"


class Intent(BaseModel):
    question_type: QuestionType
    metric: MetricName
    aggregation: Aggregation = "mean"
    time_grain: TimeGrain = "hourly"
    time_range: TimeRange = Field(default_factory=TimeRange)
    group_by: List[HierarchyField] = Field(default_factory=list)
    hierarchy_match_required: bool = True
    filters: List[FilterCondition] = Field(default_factory=list)
    ranking: Optional[RankingSpec] = None
    chart_type: ChartType = "auto"
    user_question: str
