from datetime import datetime
import json
import os
from typing import Any, Dict, List, Optional
from urllib import request

from app.schemas.intent_schema import Intent


class VisualisationInsightAgent:
    """Agent 3 v1: rule-based short explanations for ranking and trend outputs."""

    def __init__(
        self,
        use_llm: bool = True,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> None:
        self.use_llm = use_llm
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.base_url = (base_url or os.getenv("OPENAI_BASE_URL", "https://api.openai.com")).rstrip("/")

    def explain(self, intent: Intent, rows: List[Dict[str, Any]], chart_type: str) -> str:
        if self.use_llm and self.api_key:
            try:
                llm_summary = self._llm_summary(intent, rows, chart_type)
                if llm_summary:
                    return llm_summary
            except Exception:
                # Silent fallback to deterministic summary.
                pass

        return self._rule_based_summary(intent, rows, chart_type)

    def _rule_based_summary(self, intent: Intent, rows: List[Dict[str, Any]], chart_type: str) -> str:
        if intent.question_type == "ranking" or chart_type == "bar":
            return self._explain_ranking(intent, rows)
        if intent.question_type == "trend" or chart_type == "line":
            return self._explain_trend(intent, rows)
        return "No explanation pattern is defined yet for this query type."

    def _llm_summary(self, intent: Intent, rows: List[Dict[str, Any]], chart_type: str) -> str:
        compact_context = self._build_compact_context(intent, rows, chart_type)
        prompt = (
            "You are a SmartViz assistant writing a concise, professional summary.\n"
            "Write 2-4 sentences in plain English.\n"
            "Use only the provided context. Do not invent facts.\n"
            "If data is limited, say so briefly.\n\n"
            f"User question: {intent.user_question}\n"
            f"Intent: {json.dumps(self._to_dict(intent), ensure_ascii=True)}\n"
            f"Result context: {json.dumps(compact_context, ensure_ascii=True)}\n"
        )
        text = self._call_llm(prompt).strip()
        return " ".join(text.split())

    def _call_llm(self, prompt: str) -> str:
        url = f"{self.base_url}/v1/chat/completions"
        body = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": "Return only the final summary text."},
                {"role": "user", "content": prompt},
            ],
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

    def _build_compact_context(self, intent: Intent, rows: List[Dict[str, Any]], chart_type: str) -> Dict[str, Any]:
        context: Dict[str, Any] = {
            "question_type": intent.question_type,
            "metric": intent.metric,
            "chart_type": chart_type,
            "row_count": len(rows),
        }
        if not rows:
            context["note"] = "No rows returned"
            return context

        if chart_type == "bar":
            top_n = rows[:5]
            context["top_rows"] = [
                {
                    "space_name": r.get("space_name"),
                    "value": round(float(r.get("value", 0.0)), 4),
                }
                for r in top_n
            ]
            context["top_value"] = round(float(rows[0].get("value", 0.0)), 4)
        else:
            values = [float(r.get("value", 0.0)) for r in rows if r.get("value") is not None]
            context["first_points"] = [
                {
                    "start_time_utc": str(r.get("start_time_utc")),
                    "value": round(float(r.get("value", 0.0)), 4),
                }
                for r in rows[:5]
            ]
            context["min_value"] = round(min(values), 4) if values else None
            context["max_value"] = round(max(values), 4) if values else None
            context["avg_value"] = round(sum(values) / len(values), 4) if values else None
        return context

    @staticmethod
    def _to_dict(model_obj: Any) -> Dict[str, Any]:
        if hasattr(model_obj, "model_dump"):
            return model_obj.model_dump()
        return model_obj.dict()

    def _explain_ranking(self, intent: Intent, rows: List[Dict[str, Any]]) -> str:
        if not rows:
            return "No ranking results were returned for the selected filters and time window."

        top_row = rows[0]
        top_room = top_row.get("space_name", "Unknown space")
        top_value = float(top_row.get("value", 0.0))
        period = self._format_period(intent.time_range.start, intent.time_range.end)

        return (
            f"In {period}, {top_room} appears to have the highest average {intent.metric}, at {top_value:.2f}.\n"
            "This result compares hierarchy-matched spaces using valid hourly records."
        )

    def _explain_trend(self, intent: Intent, rows: List[Dict[str, Any]]) -> str:
        if not rows:
            return "No trend points were returned for the selected filters and time window."

        room_name = self._extract_room_from_intent(intent) or "the selected space scope"
        period = self._format_period(intent.time_range.start, intent.time_range.end)
        values = [float(r.get("value", 0.0)) for r in rows if r.get("value") is not None]
        if not values:
            return f"No valid trend values were found for {room_name} in {period}."

        min_v = min(values)
        max_v = max(values)
        avg_v = sum(values) / len(values)
        first_v = values[0]
        last_v = values[-1]
        direction = "stable"
        if last_v > first_v:
            direction = "an upward move from start to end"
        elif last_v < first_v:
            direction = "a downward move from start to end"

        return (
            f"For {room_name}, the {intent.metric} trend over {period} includes {len(values)} hourly points.\n"
            f"Values range from {min_v:.2f} to {max_v:.2f} (average {avg_v:.2f}), with {direction}."
        )

    @staticmethod
    def _extract_room_from_intent(intent: Intent) -> Optional[str]:
        for condition in intent.filters:
            if condition.field == "display_name" and condition.operator == "=" and isinstance(condition.value, str):
                return condition.value
        return None

    @staticmethod
    def _format_period(start: Optional[str], end: Optional[str]) -> str:
        def as_short_date(ts: Optional[str]) -> Optional[str]:
            if not ts:
                return None
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                return dt.strftime("%Y-%m-%d")
            except ValueError:
                return ts

        s = as_short_date(start)
        e = as_short_date(end)
        if s and e:
            return f"{s} to {e}"
        if s:
            return f"from {s}"
        if e:
            return f"up to {e}"
        return "the selected period"
