from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

# ── CHECKLIST SCHEMAS ────────────────────────────────────────────────────────

class ChecklistItem(BaseModel):
    id: str = Field(..., description="Identificador único del item, ej: CHK-001")
    dimension: Literal["Completeness", "Clarity", "Consistency", "Measurability", "Coverage"]
    question: str
    reference: str | None = None
    scenario_type: Literal["primary", "alternate", "exception", "recovery", "non_functional"] = "primary"
    status: Literal["pending", "satisfied", "failed", "deferred"] = "pending"
    reviewer_note: str | None = None


class ChecklistResponse(BaseModel):
    id: str
    project_id: str
    spec_id: str | None = None
    doc_key: str
    focus: str = "general"
    items: list[ChecklistItem] = []
    total_items: int = 0
    satisfied_items: int = 0
    created_at: str | None = None
    updated_at: str | None = None
    updated_content: str | None = None


class ChecklistGenerateRequest(BaseModel):
    doc_key: str
    spec_id: str | None = None
    focus: str = "general"
    provider: str | None = None
    model: str | None = None


class ChecklistUpdateRequest(BaseModel):
    items: list[ChecklistItem]


class ChecklistRemediateRequest(BaseModel):
    checklist_id: str
    doc_key: str
    spec_id: str | None = None
    failed_item_ids: list[str] = []


# ── CLARIFY SCHEMAS ─────────────────────────────────────────────────────────

class ClarifyOption(BaseModel):
    id: str
    label: str
    description: str


class ClarifyProposedChange(BaseModel):
    doc_key: str
    spec_id: str | None = None
    section: str
    original_text: str = ""
    proposed_text: str = ""
    summary: str = ""


class ClarifyQuestion(BaseModel):
    question_id: str
    question_number: int
    category: str
    question: str
    why_it_matters: str
    question_type: Literal["multiple_choice", "short_answer"] = "multiple_choice"
    options: list[ClarifyOption] = []
    recommended_option: str | None = None
    user_answer: str | None = None
    proposed_change: ClarifyProposedChange | None = None
    change_applied: bool = False
    status: Literal["pending", "answered", "skipped"] = "pending"


class ClarifySessionResponse(BaseModel):
    id: str
    project_id: str
    spec_id: str | None = None
    doc_key: str
    status: Literal["active", "completed", "cancelled"] = "active"
    questions_asked: int = 0
    max_questions: int = 5
    coverage_map: dict[str, str] = {}
    current_question: ClarifyQuestion | None = None
    questions: list[ClarifyQuestion] = []
    history: list[ClarifyQuestion] = []
    is_finished: bool = False
    updated_content: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ClarifyRequest(BaseModel):
    doc_key: str
    spec_id: str | None = None
    answer: str | None = None
    skip: bool = False
    finish_early: bool = False
    apply_change: bool = False
    provider: str | None = None
    model: str | None = None


class ClarifyApplyRequest(BaseModel):
    session_id: str
    doc_key: str
    spec_id: str | None = None
    question_ids: list[str] = []
    answers: dict[str, str] = {}


# ── ANALYZE SCHEMAS ──────────────────────────────────────────────────────────

class AnalysisFinding(BaseModel):
    id: str = ""
    category: Literal[
        "duplication",
        "ambiguity",
        "underspecification",
        "constitution_alignment",
        "coverage",
        "inconsistency",
    ] = "inconsistency"
    severity: Literal["critical", "high", "medium", "low"] = "medium"
    locations: list[str] = []
    summary: str = ""
    recommendation: str = ""
    status: Literal["open", "acknowledged", "resolved", "wont_fix"] = "open"

    model_config = {"extra": "ignore"}

    @model_validator(mode="before")
    @classmethod
    def _normalize_finding(cls, data: Any) -> Any:
        if isinstance(data, dict):
            cat = str(data.get("category", "inconsistency")).lower().strip()
            if cat in ("constitution", "alignment", "constitution-alignment", "constitution_violation"):
                cat = "constitution_alignment"
            elif cat not in ("duplication", "ambiguity", "underspecification", "constitution_alignment", "coverage", "inconsistency"):
                cat = "inconsistency"
            data["category"] = cat

            sev = str(data.get("severity", "medium")).lower().strip()
            if sev not in ("critical", "high", "medium", "low"):
                if "crit" in sev:
                    sev = "critical"
                elif "hi" in sev:
                    sev = "high"
                elif "low" in sev:
                    sev = "low"
                else:
                    sev = "medium"
            data["severity"] = sev

            stat = str(data.get("status", "open")).lower().strip()
            if stat not in ("open", "acknowledged", "resolved", "wont_fix"):
                stat = "open"
            data["status"] = stat

            raw_locs = data.get("locations", [])
            if isinstance(raw_locs, list):
                data["locations"] = [str(location) for location in raw_locs if location]
            elif isinstance(raw_locs, str) and raw_locs:
                data["locations"] = [raw_locs]
            else:
                data["locations"] = []
        return data


class AnalysisMetrics(BaseModel):
    requirements_count: int = 0
    tasks_count: int = 0
    coverage_percentage: float = 100.0
    critical_issues: int = 0
    high_issues: int = 0
    medium_issues: int = 0
    low_issues: int = 0
    unmapped_tasks: int = 0
    ambiguities: int = 0
    inconsistencies: int = 0


class AnalysisCoverageItem(BaseModel):
    requirement_id: str = ""
    requirement_text: str = ""
    mapped_tasks: list[str] = []
    mapped_designs: list[str] = []
    status: Literal["covered", "partial", "uncovered"] = "covered"

    model_config = {"extra": "ignore"}

    @model_validator(mode="before")
    @classmethod
    def _normalize_legacy_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("requirement_text") and data.get("requirement_title"):
                data["requirement_text"] = data["requirement_title"]
            elif not data.get("requirement_text") and data.get("text"):
                data["requirement_text"] = data["text"]
            elif not data.get("requirement_text") and data.get("title"):
                data["requirement_text"] = data["title"]
            elif not data.get("requirement_text") and data.get("requirement_id"):
                data["requirement_text"] = str(data["requirement_id"])

            if not data.get("mapped_tasks") and data.get("task_id"):
                data["mapped_tasks"] = [str(data["task_id"])]
            elif not isinstance(data.get("mapped_tasks"), list):
                data["mapped_tasks"] = []

            if not data.get("mapped_designs") and data.get("design_section"):
                data["mapped_designs"] = [str(data["design_section"])]
            elif not isinstance(data.get("mapped_designs"), list):
                data["mapped_designs"] = []

            status_val = str(data.get("status", "covered")).lower().strip()
            if status_val not in ("covered", "partial", "uncovered"):
                data["status"] = "covered"
            else:
                data["status"] = status_val
        return data


class AnalysisReportResponse(BaseModel):
    id: str
    project_id: str
    spec_id: str | None = None
    doc_key: str
    scope: Literal["pre_task", "full"] = "pre_task"
    findings: list[AnalysisFinding] = []
    metrics: AnalysisMetrics = Field(default_factory=AnalysisMetrics)
    coverage_map: list[AnalysisCoverageItem] = []
    updated_content: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class AnalyzeRequest(BaseModel):
    doc_key: str
    spec_id: str | None = None
    provider: str | None = None
    model: str | None = None


class AnalyzeApplyRequest(BaseModel):
    report_id: str
    doc_key: str
    spec_id: str | None = None
    accepted_finding_ids: list[str] = []
    remediations: dict[str, str] | None = None


class UpdateFindingStatusRequest(BaseModel):
    status: Literal["open", "acknowledged", "resolved", "wont_fix"]
