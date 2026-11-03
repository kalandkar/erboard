from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator


def _normalize_confidence(val: Any, default: float = 0.85) -> Any:
    """Normalize percentage or numeric confidence, defaulting if missing or None."""
    if val is None:
        return default
    if isinstance(val, str):
        c_clean = val.strip()
        if c_clean.endswith("%"):
            try:
                return max(0.0, min(1.0, float(c_clean[:-1].strip()) / 100.0))
            except ValueError:
                return val
        try:
            num = float(c_clean)
            if num > 5.0 or (num > 1.0 and num.is_integer()):
                return max(0.0, min(1.0, num / 100.0))
            return num
        except ValueError:
            return val
    if isinstance(val, int) and val > 1:
        return max(0.0, min(1.0, float(val) / 100.0))
    if isinstance(val, float) and val > 5.0:
        return max(0.0, min(1.0, val / 100.0))
    return val


class Component(BaseModel):
    name: str
    responsibility: str
    evidence: list[str] = Field(
        default_factory=list,
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        if "evidence" not in d or d["evidence"] is None:
            d["evidence"] = []
        elif isinstance(d["evidence"], str):
            d["evidence"] = [d["evidence"]]
        if "name" not in d or not d["name"]:
            d["name"] = d.get("component") or "Unnamed Component"
        if "responsibility" not in d or not d["responsibility"]:
            d["responsibility"] = d.get("description") or "Component responsibility not specified."
        return d


class Interaction(BaseModel):
    source: str
    target: str
    mechanism: str
    evidence: list[str] = Field(
        default_factory=list,
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        if "evidence" not in d or d["evidence"] is None:
            d["evidence"] = []
        elif isinstance(d["evidence"], str):
            d["evidence"] = [d["evidence"]]
        if "source" not in d or not d["source"]:
            d["source"] = d.get("from") or "Unknown"
        if "target" not in d or not d["target"]:
            d["target"] = d.get("to") or "Unknown"
        if "mechanism" not in d or not d["mechanism"]:
            d["mechanism"] = d.get("protocol") or d.get("type") or "Unknown"
        return d


class ArchitecturalPattern(BaseModel):
    name: str
    description: str
    evidence: list[str] = Field(
        default_factory=list,
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        if "evidence" not in d or d["evidence"] is None:
            d["evidence"] = []
        elif isinstance(d["evidence"], str):
            d["evidence"] = [d["evidence"]]
        if "name" not in d or not d["name"]:
            d["name"] = d.get("pattern") or "Unknown Pattern"
        if "description" not in d or not d["description"]:
            d["description"] = d.get("summary") or "Pattern description not specified."
        d["confidence"] = _normalize_confidence(d.get("confidence"), default=0.85)
        return d


class RepositoryAnalystResult(BaseModel):
    summary: str

    primary_language: str | None = None

    languages: list[str] = Field(
        default_factory=list,
    )

    frameworks: list[str] = Field(
        default_factory=list,
    )

    package_managers: list[str] = Field(
        default_factory=list,
    )

    components: list[Component] = Field(
        default_factory=list,
    )

    interactions: list[Interaction] = Field(
        default_factory=list,
    )

    architectural_patterns: list[ArchitecturalPattern] = Field(
        default_factory=list,
    )

    strengths: list[str] = Field(
        default_factory=list,
    )

    risks_to_investigate: list[str] = Field(
        default_factory=list,
    )

    unknowns: list[str] = Field(
        default_factory=list,
    )

    confidence: float = Field(
        ge=0.0,
        le=1.0,
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)

        # 1. Summary coercion from alias keys or fallback
        if "summary" not in d or d["summary"] is None or d["summary"] == "":
            for alias in (
                "overview",
                "repository_summary",
                "executive_summary",
                "analysis",
                "description",
            ):
                if d.get(alias):
                    d["summary"] = str(d[alias])
                    break
            else:
                d["summary"] = "Repository structure and technology stack analysis."

        # 2. List fields normalization: None -> [], single string -> [value]
        list_fields = [
            "languages",
            "frameworks",
            "package_managers",
            "components",
            "interactions",
            "architectural_patterns",
            "strengths",
            "risks_to_investigate",
            "unknowns",
        ]
        string_list_fields = {
            "languages",
            "frameworks",
            "package_managers",
            "strengths",
            "risks_to_investigate",
            "unknowns",
        }
        for field in list_fields:
            val = d.get(field)
            if val is None:
                d[field] = []
            elif field in string_list_fields and isinstance(val, str):
                d[field] = [val]
            elif not isinstance(val, list):
                d[field] = [val]

        # 3. Primary language coercion
        if not d.get("primary_language"):
            for alias in ("language", "main_language"):
                if d.get(alias):
                    d["primary_language"] = str(d[alias])
                    break
            if not d.get("primary_language") and d.get("languages"):
                d["primary_language"] = d["languages"][0]

        # 4. Confidence normalization
        d["confidence"] = _normalize_confidence(d.get("confidence"), default=0.85)

        return d
