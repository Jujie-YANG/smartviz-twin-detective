import json
import os
import re
from typing import Any, Dict, List, Optional
from urllib import request

from app.schemas.intent_schema import FilterCondition, Intent, RankingSpec, TimeRange


class QueryInterpretationAgent:
    """
    Agent 1: Natural-language question -> validated Intent using a direct LLM call.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> None:
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.base_url = (base_url or os.getenv("OPENAI_BASE_URL", "https://api.openai.com")).rstrip("/")
        if not self.api_key:
            raise ValueError("OPENAI_API_KEY is required for LLM-based query interpretation.")

    @staticmethod
    def _to_dict(model_obj: Any) -> Dict[str, Any]:
        if hasattr(model_obj, "model_dump"):
            return model_obj.model_dump()
        return model_obj.dict()

    def parse_question(self, user_question: str) -> Intent:
        prompt = self._build_prompt(user_question)
        raw_content = self._call_llm(prompt)
        payload = self._extract_json_object(raw_content)
        payload = self._normalize_payload(payload, user_question)
        return Intent(**payload)

    def _build_prompt(self, user_question: str) -> str:
        return f"""
You are Query Interpretation Agent for a SmartViz dissertation demo.
Convert the user's question to one JSON object matching this schema:

{{
  "question_type": "single_value|ranking|trend|comparison",
  "metric": "Occupancy|co2|temp|humidity|peopleCount",
  "aggregation": "mean|max|min",
  "time_grain": "hourly",
  "time_range": {{"start": "ISO datetime or null", "end": "ISO datetime or null"}},
  "group_by": ["name|display_name|parent|geometry_id|portfolio_name|hierarchy_type", ...],
  "hierarchy_match_required": true,
  "filters": [
    {{"field":"name|display_name|parent|geometry_id|portfolio_name|hierarchy_type","operator":"=|!=|in|not_in","value":"string or array"}}
  ],
  "ranking": {{"top_k": number|null, "bottom_k": number|null, "sort_by":"value", "order":"asc|desc"}} or null,
  "chart_type": "line|bar|heatmap|auto",
  "user_question": "original question"
}}

Rules:
- Return JSON only. No markdown.
- Allowed metrics are exactly: Occupancy, co2, temp, humidity, peopleCount.
- time_grain must always be "hourly".
- hierarchy_match_required must always be true.
- Use safe defaults if question is underspecified:
  - question_type: ranking for "highest/busiest/hottest/top", trend for "trend/over time", else single_value.
  - metric: Occupancy unless clearly co2, temp, humidity, or people count.
  - aggregation: mean
  - chart_type: bar for ranking, line for trend, auto otherwise.
  - ranking: top_k=5 for ranking unless user asks for one.
- If a room/space name is present, use filter field "display_name" with operator "=".
- Do NOT treat generic nouns as specific room names. Generic words include:
  room, space, building, area, floor.
- Only create display_name filter when a clearly identifiable place name exists
  (example: "PES Founders Room", "PES Library 1st floor", "PES Dining Room").
- Preserve user question exactly in user_question.

User question: {user_question}
""".strip()

    def _call_llm(self, prompt: str) -> str:
        url = f"{self.base_url}/v1/chat/completions"
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": "You output strict JSON only."},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        req = request.Request(
            url=url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]

    @staticmethod
    def _is_generic_space_term(value: Any) -> bool:
        if not isinstance(value, str):
            return False
        normalized = value.strip().lower()
        generic_terms = {"room", "space", "building", "area", "floor"}
        return normalized in generic_terms

    def _sanitize_filters(self, filters_out: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Drop bad display_name filters that are only generic nouns.
        This protects ranking questions like 'room with highest CO2'
        from turning into a false specific-room filter.
        """
        sanitized: List[Dict[str, Any]] = []
        for f in filters_out:
            field = f.get("field")
            value = f.get("value")
            if field == "display_name" and self._is_generic_space_term(value):
                continue
            sanitized.append(f)
        return sanitized

    @staticmethod
    def _extract_explicit_top_k(user_question: str) -> Optional[int]:
        """
        Return explicit top-k only when user clearly requests it, e.g.:
        - top 1 / top 3 / top 5 / top 10
        - top-3
        """
        text = (user_question or "").lower()
        match = re.search(r"\btop[\s\-]*(1|3|5|10)\b", text)
        if not match:
            return None
        return int(match.group(1))

    @staticmethod
    def _extract_json_object(raw: str) -> Dict[str, Any]:
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if not match:
                raise ValueError("LLM did not return valid JSON.")
            return json.loads(match.group(0))

    def _normalize_payload(self, payload: Dict[str, Any], user_question: str) -> Dict[str, Any]:
        allowed_question_types = {"single_value", "ranking", "trend", "comparison"}
        allowed_metrics = {"Occupancy", "co2", "temp", "humidity", "peopleCount"}
        allowed_aggs = {"mean", "max", "min"}
        allowed_chart_types = {"line", "bar", "heatmap", "auto"}
        allowed_group_fields = {"name", "display_name", "parent", "geometry_id", "portfolio_name", "hierarchy_type"}
        allowed_filter_fields = allowed_group_fields
        allowed_ops = {"=", "!=", "in", "not_in"}

        normalized: Dict[str, Any] = {}
        q = str(payload.get("question_type", "")).strip()
        if q not in allowed_question_types:
            low = user_question.lower()
            if "trend" in low or "over time" in low:
                q = "trend"
            elif any(k in low for k in ["highest", "busiest", "hottest", "top"]):
                q = "ranking"
            else:
                q = "single_value"
        normalized["question_type"] = q

        metric = str(payload.get("metric", "")).strip()
        if metric not in allowed_metrics:
            low = user_question.lower()
            if "co2" in low:
                metric = "co2"
            elif "humidity" in low:
                metric = "humidity"
            elif "people count" in low or "peoplecount" in low:
                metric = "peopleCount"
            elif "temp" in low or "hot" in low or "temperature" in low:
                metric = "temp"
            else:
                metric = "Occupancy"
        normalized["metric"] = metric

        agg = str(payload.get("aggregation", "")).strip()
        normalized["aggregation"] = agg if agg in allowed_aggs else "mean"
        normalized["time_grain"] = "hourly"

        tr = payload.get("time_range") or {}
        if not isinstance(tr, dict):
            tr = {}
        normalized["time_range"] = self._to_dict(TimeRange(start=tr.get("start"), end=tr.get("end")))

        group_by = payload.get("group_by") or []
        if not isinstance(group_by, list):
            group_by = []
        normalized["group_by"] = [g for g in group_by if g in allowed_group_fields]
        normalized["hierarchy_match_required"] = True

        filters_in = payload.get("filters") or []
        filters_out: List[Dict[str, Any]] = []
        if isinstance(filters_in, list):
            for f in filters_in:
                if not isinstance(f, dict):
                    continue
                field = f.get("field")
                op = f.get("operator")
                value = f.get("value")
                if field in allowed_filter_fields and op in allowed_ops and value is not None:
                    validated = FilterCondition(field=field, operator=op, value=value)
                    filters_out.append(self._to_dict(validated))
        normalized["filters"] = self._sanitize_filters(filters_out)

        ranking = payload.get("ranking")
        if normalized["question_type"] == "ranking":
            explicit_top_k = self._extract_explicit_top_k(user_question)
            if not isinstance(ranking, dict):
                ranking = {"top_k": 5, "bottom_k": None, "sort_by": "value", "order": "desc"}

            # Dissertation demo default:
            # - explicit "top N" => honor N (N in {1,3,5,10})
            # - generic ranking ("highest", "busiest", "hottest", etc.) => default top 5
            effective_top_k = explicit_top_k if explicit_top_k is not None else 5
            ranking_obj = RankingSpec(
                top_k=effective_top_k,
                bottom_k=ranking.get("bottom_k"),
                sort_by="value",
                order=ranking.get("order", "desc"),
            )
            normalized["ranking"] = self._to_dict(ranking_obj)
            if str(payload.get("chart_type", "")).strip() not in allowed_chart_types:
                normalized["chart_type"] = "bar"
        else:
            normalized["ranking"] = None
            chart = str(payload.get("chart_type", "")).strip()
            if chart not in allowed_chart_types:
                normalized["chart_type"] = "line" if normalized["question_type"] == "trend" else "auto"
            else:
                normalized["chart_type"] = chart

        normalized["user_question"] = user_question
        return normalized
