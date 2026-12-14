"""Auditoría independiente de cobertura de requisitos EARS sobre el código generado.

Analiza los archivos Backend y Frontend del módulo respetando el `context_window` real
del modelo mediante lotes sintácticos y halving automático ante límites de proveedor.
"""

from __future__ import annotations

import ast
import contextlib
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.modules.codegen import static_gates
from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.events import CodegenEvent, status_event
from app.modules.codegen.schemas import CodegenTask

logger = logging.getLogger(__name__)


def resolve_audit_char_budget(provider: str, model: str) -> int:
    """Calcula presupuesto de caracteres por lote según el context_window real del modelo."""
    context_window: int | None = None
    max_output: int | None = None
    with contextlib.suppress(Exception):
        from app.core.pricing.service import PricingCatalogService

        rate = PricingCatalogService.get_rate(provider, model, allow_miss_refresh=False)
        if rate is not None:
            context_window = rate.context_window
            max_output = rate.max_output_tokens
    if not context_window:
        with contextlib.suppress(Exception):
            from sqlalchemy import select as sa_select

            from app.core.catalog.models import ProviderModel
            from app.db.session import get_sync_session

            with get_sync_session() as db:
                row = db.scalar(
                    sa_select(ProviderModel).where(
                        ProviderModel.provider == (provider or "").lower(),
                        ProviderModel.model_id == model,
                        ProviderModel.is_active.is_(True),
                    )
                )
                if row and row.context_window:
                    context_window = row.context_window

    effective_ctx = context_window if context_window and context_window > 0 else 32_000
    reserved = min(max_output or 4_096, 8_192) + 4_500
    safe_input_tokens = max(4_000, int((effective_ctx - reserved) * 0.50))
    return min(90_000, max(12_000, safe_input_tokens * 3))


def audit_symbol_index(workspace_dir: Path, files: list[Path]) -> str:
    """Índice compacto de archivos y símbolos/rutas para evitar falsos positivos entre lotes."""
    lines: list[str] = []
    for file_path in files:
        relative_path = file_path.relative_to(workspace_dir).as_posix()
        source_text = static_gates.read_generated_text(file_path)
        if not source_text:
            continue
        symbols: list[str] = []
        if file_path.suffix == ".py":
            try:
                tree = ast.parse(source_text)
                for stmt in tree.body:
                    if isinstance(stmt, ast.ClassDef):
                        symbols.append(f"class {stmt.name}")
                    elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        symbols.append(stmt.name)
            except SyntaxError:
                symbols = re.findall(r"^(?:def|async def|class)\s+([a-zA-Z_]\w*)", source_text, re.MULTILINE)
        else:
            symbols = [
                export_match.group(1) or export_match.group(2)
                for export_match in re.finditer(
                    r"export\s+(?:default\s+)?(?:async\s+)?function\s+([a-zA-Z_]\w*)|export\s+const\s+([a-zA-Z_]\w*)",
                    source_text,
                )
            ]
        lines.append(f"- {relative_path}: {', '.join(symbols) if symbols else '(módulo)'}")
    return "\n".join(lines)


def split_code_for_audit(relative_path: str, source_text: str, max_block_chars: int) -> list[tuple[str, str]]:
    """Divide un archivo grande por unidades sintácticas (AST en Python o bloques de líneas) sin perder contenido."""
    if len(source_text) <= max_block_chars:
        return [(relative_path, source_text)]

    split_chunks: list[str] = []
    if relative_path.endswith(".py"):
        try:
            tree = ast.parse(source_text)
            source_lines = source_text.splitlines(keepends=True)
            chunk_buffer: list[str] = []
            buffer_length = 0
            for stmt in tree.body:
                start = max(0, getattr(stmt, "lineno", 1) - 1)
                end = getattr(stmt, "end_lineno", len(source_lines)) or len(source_lines)
                segment = "".join(source_lines[start:end])
                if chunk_buffer and buffer_length + len(segment) > max_block_chars:
                    split_chunks.append("".join(chunk_buffer))
                    chunk_buffer = [segment]
                    buffer_length = len(segment)
                else:
                    chunk_buffer.append(segment)
                    buffer_length += len(segment)
            if chunk_buffer:
                split_chunks.append("".join(chunk_buffer))
        except SyntaxError:
            split_chunks = []

    if not split_chunks:
        chunk_buffer = []
        buffer_length = 0
        for line in source_text.splitlines(keepends=True):
            if chunk_buffer and buffer_length + len(line) > max_block_chars:
                split_chunks.append("".join(chunk_buffer))
                chunk_buffer = [line]
                buffer_length = len(line)
            else:
                chunk_buffer.append(line)
                buffer_length += len(line)
        if chunk_buffer:
            split_chunks.append("".join(chunk_buffer))

    total_parts = len(split_chunks)
    return [
        (f"{relative_path} [parte {part_index}/{total_parts}]", chunk)
        for part_index, chunk in enumerate(split_chunks, start=1)
    ]


def build_audit_batches(
    workspace_dir: Path,
    contract: ArchitectureContract,
    budget_chars: int,
) -> tuple[str, list[tuple[str, list[tuple[str, str]]]]]:
    """Arma lotes completos Backend y Frontend respetando el presupuesto del modelo sin descartar archivos."""
    backend_files: list[Path] = []
    backend_module_dir = workspace_dir / contract.backend_dir
    if backend_module_dir.is_dir():
        backend_files.extend(
            sorted(
                backend_file
                for backend_file in backend_module_dir.rglob("*.py")
                if "__pycache__" not in backend_file.parts and backend_file.name != "__init__.py"
            )
        )
    frontend_files: list[Path] = []
    frontend_src_dir = workspace_dir / "src" / "frontend" / "src"
    if (frontend_src_dir / "App.tsx").is_file():
        frontend_files.append(frontend_src_dir / "App.tsx")
    frontend_api_dir = frontend_src_dir / "api"
    if frontend_api_dir.is_dir():
        slug_tokens = [slug_token for slug_token in contract.module_slug.split("_") if len(slug_token) >= 4]
        frontend_files.extend(
            sorted(
                api_file
                for api_file in frontend_api_dir.glob("*.ts*")
                if api_file.name != "client.ts"
                and (
                    contract.module_slug in api_file.stem.lower()
                    or any(slug_token in api_file.stem.lower() for slug_token in slug_tokens)
                )
            )
        )
    frontend_module_dir = workspace_dir / contract.frontend_dir
    if frontend_module_dir.is_dir():
        frontend_files.extend(
            sorted(
                frontend_file
                for frontend_file in frontend_module_dir.rglob("*.ts*")
                if frontend_file.is_file() and ".test." not in frontend_file.name and ".spec." not in frontend_file.name
            )
        )

    symbol_index = audit_symbol_index(workspace_dir, backend_files + frontend_files)
    max_single = max(6_000, int(budget_chars * 0.75))
    batches: list[tuple[str, list[tuple[str, str]]]] = []

    for scope_name, file_list in (("backend", backend_files), ("frontend", frontend_files)):
        if not file_list:
            continue
        current_batch_entries: list[tuple[str, str]] = []
        current_chars = 0
        for source_path in file_list:
            relative_path = source_path.relative_to(workspace_dir).as_posix()
            source_text = static_gates.read_generated_text(source_path)
            if not source_text:
                continue
            for file_section_label, chunk in split_code_for_audit(relative_path, source_text, max_single):
                formatted_file_block = f"\n--- {file_section_label} ---\n{chunk}"
                if current_batch_entries and current_chars + len(formatted_file_block) > budget_chars:
                    batches.append((scope_name, current_batch_entries))
                    current_batch_entries = [(file_section_label, formatted_file_block)]
                    current_chars = len(formatted_file_block)
                else:
                    current_batch_entries.append((file_section_label, formatted_file_block))
                    current_chars += len(formatted_file_block)
        if current_batch_entries:
            batches.append((scope_name, current_batch_entries))

    return symbol_index, batches


def is_audit_size_or_rate_error(exc: Exception) -> bool:
    """Detecta errores de tamaño de contexto o límite de tokens por minuto para aplicar halving."""
    msg = str(exc or "").lower()
    return any(
        error_marker in msg
        for error_marker in (
            "context_length",
            "context window",
            "maximum context",
            "prompt is too long",
            "too large",
            "request too large",
            "413",
            "rate_limit",
            "rate limit",
            "tokens per min",
            "tpm",
        )
    )


def invoke_audit_batch(
    *,
    task: CodegenTask,
    chat_model: Any,
    tracker: Any,
    sys_prompt: str,
    requirements_text: str,
    symbol_index: str,
    scope_name: str,
    items: list[tuple[str, str]],
    depth: int = 0,
    spec_name: str | None = None,
) -> list[str]:
    """Ejecuta la auditoría de un lote con halving automático si algún proveedor rechaza el tamaño."""
    from app.modules.agents.common.content_sanitizers import extract_response_text
    from app.modules.codegen.technical_requirements import _extract_json

    code_text = "".join(block for _label, block in items)
    req_slice = requirements_text if len(requirements_text) <= 16_000 else requirements_text[:16_000]
    effective_spec_name = spec_name or task.spec_name
    human_prompt = (
        f"=== REQUISITOS EARS ({effective_spec_name}) ===\n{req_slice}\n\n"
        f"=== ÍNDICE COMPLETO DE ARCHIVOS Y SÍMBOLOS DEL MÓDULO (para contexto cruzado) ===\n{symbol_index}\n\n"
        f"=== LOTE ACTUAL ({scope_name.upper()} — no asumas ausente nada que esté en el índice anterior salvo si el símbolo pertenece a este lote) ===\n"
        f"{code_text}"
    )
    try:
        response = chat_model.invoke(
            [SystemMessage(content=sys_prompt), HumanMessage(content=human_prompt)],
            config={"callbacks": [tracker]},
        )
    except Exception as exc:
        if depth < 3 and is_audit_size_or_rate_error(exc):
            if len(items) > 1:
                batch_midpoint = len(items) // 2
                left = invoke_audit_batch(
                    task=task,
                    chat_model=chat_model,
                    tracker=tracker,
                    sys_prompt=sys_prompt,
                    requirements_text=requirements_text,
                    symbol_index=symbol_index,
                    scope_name=scope_name,
                    items=items[:batch_midpoint],
                    depth=depth + 1,
                    spec_name=effective_spec_name,
                )
                right = invoke_audit_batch(
                    task=task,
                    chat_model=chat_model,
                    tracker=tracker,
                    sys_prompt=sys_prompt,
                    requirements_text=requirements_text,
                    symbol_index=symbol_index,
                    scope_name=scope_name,
                    items=items[batch_midpoint:],
                    depth=depth + 1,
                    spec_name=effective_spec_name,
                )
                return left + right
            if len(items) == 1 and len(items[0][1]) > 8_000:
                label, block = items[0]
                lines = block.splitlines(keepends=True)
                if len(lines) > 20:
                    lines_midpoint = len(lines) // 2
                    return invoke_audit_batch(
                        task=task,
                        chat_model=chat_model,
                        tracker=tracker,
                        sys_prompt=sys_prompt,
                        requirements_text=requirements_text,
                        symbol_index=symbol_index,
                        scope_name=scope_name,
                        items=[(f"{label} [a]", "".join(lines[:lines_midpoint]))],
                        depth=depth + 1,
                        spec_name=effective_spec_name,
                    ) + invoke_audit_batch(
                        task=task,
                        chat_model=chat_model,
                        tracker=tracker,
                        sys_prompt=sys_prompt,
                        requirements_text=requirements_text,
                        symbol_index=symbol_index,
                        scope_name=scope_name,
                        items=[(f"{label} [b]", "".join(lines[lines_midpoint:]))],
                        depth=depth + 1,
                        spec_name=effective_spec_name,
                    )
        raise

    parsed = _extract_json(extract_response_text(response))
    if not isinstance(parsed, dict) or parsed.get("compliant") is True:
        return []
    gaps: list[str] = []
    for entry in (parsed.get("gaps") or [])[:8]:
        if isinstance(entry, dict) and entry.get("issue"):
            req_id = str(entry.get("req_id") or "REQ").strip()
            gaps.append(f"Auditoría requisitos ({req_id}): {str(entry['issue']).strip()}")
    return gaps


def _target_audit_specs(task: CodegenTask) -> list[tuple[str, str, str]]:
    """Lista `(spec_id, spec_name, requirements_text)` a auditar según el modo."""
    specs_by_id = {str(s.get("id") or ""): str(s.get("name") or "") for s in (task.specs or [])}
    if getattr(task, "is_regeneration", False):
        candidate_ids = list(
            dict.fromkeys(
                sid
                for sid in [*(getattr(task, "regeneration_changed_spec_ids", None) or []), task.spec_id or ""]
                if sid
            )
        )
    else:
        candidate_ids = [task.spec_id] if task.spec_id else []

    targets: list[tuple[str, str, str]] = []
    for sid in candidate_ids:
        spec_docs = task.documents.get("specs", {}).get(sid, {})
        requirements_text = str(spec_docs.get("requirements") or "").strip()
        if not requirements_text:
            continue
        spec_name = specs_by_id.get(sid) or (task.spec_name or sid)
        targets.append((sid, spec_name, requirements_text))
    return targets


def audit_requirements_coverage(
    task: CodegenTask,
    emit_event: Callable[[CodegenTask, CodegenEvent], CodegenEvent | None] | None = None,
) -> list[str]:
    """Auditoría independiente multi-lote de cobertura de requisitos sin truncamiento ciego."""
    if task.level != "full" or not task.spec_id or task.publish_only:
        return []
    api_key = task.api_keys.get(task.provider, "")
    if not api_key:
        return []
    targets = _target_audit_specs(task)
    if not targets:
        return []

    budget_chars = resolve_audit_char_budget(task.provider, task.model)
    work_items: list[tuple[str, str, str, list[tuple[str, list[tuple[str, str]]]]]] = []
    for spec_id, spec_name, requirements_text in targets:
        contract = ArchitectureContract.for_spec(spec_name, spec_id)
        symbol_index, batches = build_audit_batches(task.workspace_dir, contract, budget_chars)
        if batches:
            work_items.append((spec_name, requirements_text, symbol_index, batches))
    if not work_items:
        return []

    if emit_event is not None:
        emit_event(task, status_event("verifying", "Ejecutando auditoría de cobertura de requisitos..."))
    try:
        from app.modules.agents.common.model_factory import get_chat_model
        from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback

        sys_prompt = (
            "Eres un auditor estricto de QA y seguridad. Compara los Criterios de Aceptación EARS "
            "contra el código REAL del lote visible. Reporta ÚNICAMENTE brechas demostrables en los archivos de este lote: "
            "(1) criterios o ramas faltantes (p. ej. dice 'entidad A o entidad B' y solo valida una), "
            "(2) falta de protección de cuentas/roles críticos en endpoints hermanos, "
            "(3) endpoints expuestos en backend sin UI ni botón conectado (verifica primero el índice de archivos del módulo), o "
            "(4) formularios/estados rotos tras errores 403/404/423. "
            "PROHIBIDO reportar faltantes de funciones/vistas que aparezcan en otro archivo del ÍNDICE COMPLETO o en un bloque distinto al de este lote. "
            "NO inventes requisitos fuera del documento ni sugieras refactors de estilo. "
            "Responde SOLO JSON válido: "
            '{"compliant": bool, "gaps": [{"req_id": "REQ-XX", "issue": "descripción breve con archivo y símbolo exacto"}]}.'
        )
        chat_model = get_chat_model(task.provider, task.model, api_key, temperature=0.0)
        tracker = TokenUsageLoggerCallback(
            project_id=task.project_id,
            user_id=task.user_id,
            feature="code_generation",
            stage="AuditoriaRequisitos",
            agent_role="Auditor",
            provider=task.provider,
            model=task.model,
        )

        all_gaps: list[str] = []
        total_batches = sum(len(batches) for _, _, _, batches in work_items)
        with ThreadPoolExecutor(max_workers=min(4, max(1, total_batches))) as pool:
            futures = [
                pool.submit(
                    invoke_audit_batch,
                    task=task,
                    chat_model=chat_model,
                    tracker=tracker,
                    sys_prompt=sys_prompt,
                    requirements_text=requirements_text,
                    symbol_index=symbol_index,
                    scope_name=scope_name,
                    items=items,
                    spec_name=spec_name,
                )
                for spec_name, requirements_text, symbol_index, batches in work_items
                for scope_name, items in batches
            ]
            for batch_future in futures:
                all_gaps.extend(batch_future.result())

        seen: set[str] = set()
        deduped: list[str] = []
        for audit_gap in all_gaps:
            key = audit_gap.lower()
            if key not in seen:
                seen.add(key)
                deduped.append(audit_gap)
            if len(deduped) >= 8:
                break
        return deduped
    except Exception as exc:
        logger.warning("[requirements_audit] Auditoría de requisitos omitida: %s", exc)
        return []
