"""Cálculo determinista de hashes normalizados y cambios en especificaciones para regeneración incremental."""
from __future__ import annotations

import difflib
import hashlib
from dataclasses import dataclass, field

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.technical_requirements import split_requirement_sections

_MAX_DIFF_CHARS_PER_BLOCK = 4500


def normalize_spec_document_text(value: str | None) -> str:
    """Normaliza saltos de línea y espacios finales para evitar falsos positivos al comparar docs."""
    raw = (value or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in raw.split("\n")]
    return "\n".join(lines).strip()


def spec_document_hash(value: str | None) -> str:
    """SHA-256 estable de un documento de spec (`overview` o `requirements`) tras normalizarlo."""
    normalized = normalize_spec_document_text(value)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _unified_diff_text(before: str, after: str, *, label: str) -> str:
    before_lines = normalize_spec_document_text(before).splitlines()
    after_lines = normalize_spec_document_text(after).splitlines()
    if before_lines == after_lines:
        return ""
    diff_lines = list(
        difflib.unified_diff(
            before_lines,
            after_lines,
            fromfile=f"{label} (compilado)",
            tofile=f"{label} (actual)",
            lineterm="",
            n=2,
        )
    )
    rendered = "\n".join(diff_lines)
    if len(rendered) > _MAX_DIFF_CHARS_PER_BLOCK:
        return rendered[: _MAX_DIFF_CHARS_PER_BLOCK - 18].rstrip() + "\n... [diff truncado]"
    return rendered


@dataclass
class SpecRegenerationChanges:
    spec_id: str
    spec_name: str
    module_slug: str
    overview_changed: bool
    overview_diff: str
    previous_overview: str
    current_overview: str
    requirements_changed: bool
    requirements_diff: str
    previous_requirements: str
    current_requirements: str
    added_requirements: list[tuple[str, str]] = field(default_factory=list)
    modified_requirements: list[tuple[str, str, str]] = field(default_factory=list)
    removed_requirements: list[tuple[str, str]] = field(default_factory=list)
    unchanged_requirements: list[str] = field(default_factory=list)
    previous_technical_requirements_json: str = ""
    previous_tasks_markdown: str = ""

    @property
    def has_changes(self) -> bool:
        return self.overview_changed or self.requirements_changed


def analyze_spec_changes_for_regeneration(
    *,
    spec_id: str,
    spec_name: str,
    previous_overview: str,
    current_overview: str,
    previous_requirements: str,
    current_requirements: str,
    previous_technical_requirements_json: str = "",
    previous_tasks_markdown: str = "",
) -> SpecRegenerationChanges:
    """Analiza diferencias estructurales entre el snapshot compilado y los documentos vigentes."""
    module_slug = ArchitectureContract.for_spec(spec_name, spec_id).module_slug
    norm_prev_ov = normalize_spec_document_text(previous_overview)
    norm_curr_ov = normalize_spec_document_text(current_overview)
    overview_changed = norm_prev_ov != norm_curr_ov
    overview_diff = (
        _unified_diff_text(norm_prev_ov, norm_curr_ov, label=f"specs/{spec_id}/overview.md")
        if overview_changed
        else ""
    )

    norm_prev_req = normalize_spec_document_text(previous_requirements)
    norm_curr_req = normalize_spec_document_text(current_requirements)
    requirements_changed = norm_prev_req != norm_curr_req
    requirements_diff = (
        _unified_diff_text(
            norm_prev_req, norm_curr_req, label=f"specs/{spec_id}/requirements.md"
        )
        if requirements_changed
        else ""
    )

    _, prev_sections = split_requirement_sections(norm_prev_req)
    _, curr_sections = split_requirement_sections(norm_curr_req)
    prev_map = {req_id: normalize_spec_document_text(text) for req_id, text in prev_sections}
    curr_map = {req_id: normalize_spec_document_text(text) for req_id, text in curr_sections}

    added: list[tuple[str, str]] = []
    modified: list[tuple[str, str, str]] = []
    removed: list[tuple[str, str]] = []
    unchanged: list[str] = []

    for req_id, curr_text in curr_sections:
        curr_norm = normalize_spec_document_text(curr_text)
        if req_id not in prev_map:
            added.append((req_id, curr_norm))
        elif prev_map[req_id] != curr_norm:
            section_diff = _unified_diff_text(
                prev_map[req_id], curr_norm, label=f"{spec_id}/{req_id}"
            )
            modified.append((req_id, section_diff, curr_norm))
        else:
            unchanged.append(req_id)

    for req_id, prev_text in prev_sections:
        if req_id not in curr_map:
            removed.append((req_id, normalize_spec_document_text(prev_text)))

    return SpecRegenerationChanges(
        spec_id=spec_id,
        spec_name=spec_name,
        module_slug=module_slug,
        overview_changed=overview_changed,
        overview_diff=overview_diff,
        previous_overview=norm_prev_ov,
        current_overview=norm_curr_ov,
        requirements_changed=requirements_changed,
        requirements_diff=requirements_diff,
        previous_requirements=norm_prev_req,
        current_requirements=norm_curr_req,
        added_requirements=added,
        modified_requirements=modified,
        removed_requirements=removed,
        unchanged_requirements=unchanged,
        previous_technical_requirements_json=previous_technical_requirements_json,
        previous_tasks_markdown=previous_tasks_markdown,
    )


def format_regeneration_changes_for_prompt(
    spec_changes: list[SpecRegenerationChanges],
    *,
    frozen_specs: list[tuple[str, str]] | None = None,
    max_chars: int = 16000,
) -> str:
    """Formatea el bloque de cambios incrementales para el planificador y OpenCode."""
    lines: list[str] = [
        "=== SPECIFICATION CHANGES SINCE LAST GENERATION (MANDATORY SCOPE) ===",
        "You are operating in INCREMENTAL REGENERATION MODE on an existing codebase in `src/`.",
        "Apply ONLY the specification changes below. Do NOT rewrite unchanged modules or requirements from scratch.",
    ]
    if frozen_specs:
        frozen_labels = ", ".join(f"'{name}' (`{slug}`)" for name, slug in frozen_specs)
        lines.append(
            f"FROZEN MODULES (no doc changes — STRICTLY READ-ONLY, do NOT rewrite): {frozen_labels}."
        )

    for change_entry in spec_changes:
        contract = ArchitectureContract.for_spec(change_entry.spec_name, change_entry.spec_id)
        lines.append("")
        lines.append(
            f"--- CHANGES FOR SPEC '{change_entry.spec_name}' (`{change_entry.spec_id}`, slug `{change_entry.module_slug}`) ---"
        )
        lines.append(
            f"Authorized paths for this spec: `{contract.backend_dir}/`, `{contract.frontend_dir}/`, shared `main.py`/`App.tsx`/migrations/tests."
        )
        if change_entry.unchanged_requirements:
            lines.append(
                "UNCHANGED REQUIREMENTS (preserve existing implementation & tests, do NOT rewrite): "
                + ", ".join(change_entry.unchanged_requirements)
            )
        if change_entry.overview_changed and change_entry.overview_diff:
            lines.append("Overview diff:\n```diff\n" + change_entry.overview_diff + "\n```")
        if change_entry.added_requirements:
            lines.append("ADDED REQUIREMENTS (implement fully + new tests/UI + Alembic migration if schema changes):")
            for req_id, section_text in change_entry.added_requirements:
                lines.append(f"[{req_id} ADDED]\n{section_text}")
        if change_entry.modified_requirements:
            lines.append("MODIFIED REQUIREMENTS (edit existing implementation & tests to match changes):")
            for req_id, section_diff, _ in change_entry.modified_requirements:
                lines.append(f"[{req_id} MODIFIED]\n```diff\n{section_diff}\n```")
        if change_entry.removed_requirements:
            lines.append("REMOVED REQUIREMENTS (remove/deprecate obsolete routes, UI controls and dead tests):")
            for req_id, prev_text in change_entry.removed_requirements:
                snippet = prev_text[:600].strip()
                lines.append(f"[{req_id} REMOVED]\n{snippet}")
        if (
            change_entry.requirements_changed
            and not change_entry.added_requirements
            and not change_entry.modified_requirements
            and not change_entry.removed_requirements
            and change_entry.requirements_diff
        ):
            lines.append("Requirements diff:\n```diff\n" + change_entry.requirements_diff + "\n```")

    rendered = "\n".join(lines).strip()
    if len(rendered) > max_chars:
        return rendered[: max_chars - 24].rstrip() + "\n... [cambios truncados]"
    return rendered
