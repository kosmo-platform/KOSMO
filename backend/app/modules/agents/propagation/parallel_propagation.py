"""Parallel cascading propagation module for KOSMO SDD system.

Orchestrates multi-phase downstream change analysis with full parallelism and smart cutoff.
"""

import asyncio
import contextlib
import contextvars
import logging
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_sync_session
from app.modules.agents.chat.progress import progress_message
from app.modules.agents.propagation.downstream_analyzer import (
    analyze_downstream_impact,
    reset_usage_context,
    set_usage_context,
)
from app.modules.agents.propagation.downstream_fetcher import (
    fetch_downstream_generated_artifacts,
)
from app.modules.agents.propagation.schemas import DownstreamImpact
from app.modules.projects.models import Document

logger = logging.getLogger(__name__)


async def _run_in_thread(func: Callable, *args: Any, **kwargs: Any) -> Any:
    """Helper to run a blocking synchronous function in a thread pool without blocking the event loop."""
    loop = asyncio.get_running_loop()
    context = contextvars.copy_context()
    return await loop.run_in_executor(
        None, lambda: context.run(func, *args, **kwargs)
    )


async def propagate_cascade(
    model: Any,
    access_token: str,
    project_id: str,
    source_doc_key: str,
    source_spec_id: str | None,
    source_original_content: str,
    source_proposed_content: str,
    change_summary: str,
    on_progress: Callable[[dict], None] | None = None,
    usage_context: dict[str, Any] | None = None,
) -> list[DownstreamImpact]:
    token = set_usage_context(usage_context)
    try:
        return await _propagate_cascade_impl(
            model=model,
            access_token=access_token,
            project_id=project_id,
            source_doc_key=source_doc_key,
            source_spec_id=source_spec_id,
            source_original_content=source_original_content,
            source_proposed_content=source_proposed_content,
            change_summary=change_summary,
            on_progress=on_progress,
        )
    finally:
        reset_usage_context(token)


async def _propagate_cascade_impl(
    model: Any,
    access_token: str,
    project_id: str,
    source_doc_key: str,
    source_spec_id: str | None,
    source_original_content: str,
    source_proposed_content: str,
    change_summary: str,
    on_progress: Callable[[dict], None] | None = None,
) -> list[DownstreamImpact]:
    """Execute complete downstream cascade propagation with parallel wave execution and smart cutoff."""
    all_impacts: list[DownstreamImpact] = []
    if (source_original_content or "").strip() == (source_proposed_content or "").strip():
        return all_impacts
    dk = source_doc_key.lower()

    def notify(msg: dict):
        if on_progress:
            with contextlib.suppress(Exception):
                on_progress(msg)

    # -------------------------------------------------------------------------
    # CASE 1: Source is Discovery Brief (Global)
    # -------------------------------------------------------------------------
    if dk in ("brief", "discovery"):
        # Fetch Roadmap and Specs
        global_artifacts = await _run_in_thread(
            fetch_downstream_generated_artifacts,
            access_token=access_token,
            project_id=project_id,
            source_doc_key="brief",
        )

        roadmap_arts = [a for a in global_artifacts if a.get("doc_key") == "roadmap"]
        specs_arts = [a for a in global_artifacts if a.get("doc_key") == "specs"]

        updated_roadmap_content = None
        updated_specs_content = None

        # Wave 1: Roadmap Maestro
        for r_art in roadmap_arts:
            notify(progress_message("downstream", phase="roadmap"))
            imp = await _run_in_thread(
                analyze_downstream_impact,
                model=model,
                source_original_content=source_original_content,
                source_proposed_content=source_proposed_content,
                proposed_change_summary=change_summary,
                downstream_artifact=r_art,
                source_doc_key="discovery",
            )
            all_impacts.append(imp)
            if imp.impact_level != "sin_cambio" and imp.proposed_content:
                updated_roadmap_content = imp.proposed_content

        # Wave 2: Specs Globales
        for s_art in specs_arts:
            notify(progress_message("downstream", phase="specs"))
            imp = await _run_in_thread(
                analyze_downstream_impact,
                model=model,
                source_original_content=source_original_content,
                source_proposed_content=source_proposed_content,
                proposed_change_summary=change_summary,
                downstream_artifact=s_art,
                roadmap_context=updated_roadmap_content,
                source_doc_key="discovery",
            )
            all_impacts.append(imp)
            if imp.impact_level != "sin_cambio" and imp.proposed_content:
                updated_specs_content = imp.proposed_content

        # Cascade into subphases: Specs -> Overview -> Requirements -> Design
        # Smart cutoff: only cascade into module subphases when Specs actually changed
        existing_specs_str = specs_arts[0].get("content", "") if specs_arts else ""
        if (
            updated_specs_content
            and updated_specs_content.strip()
            and updated_specs_content.strip() != existing_specs_str.strip()
        ):
            sub_impacts = await _cascade_from_specs(
                model=model,
                access_token=access_token,
                project_id=project_id,
                specs_original=existing_specs_str,
                specs_proposed=updated_specs_content,
                change_summary=change_summary,
                notify=notify,
            )
            all_impacts.extend(sub_impacts)

        return all_impacts

    # -------------------------------------------------------------------------
    # CASE 2: Source is Roadmap Maestro (Global)
    # -------------------------------------------------------------------------
    elif dk == "roadmap":
        global_artifacts = await _run_in_thread(
            fetch_downstream_generated_artifacts,
            access_token=access_token,
            project_id=project_id,
            source_doc_key="roadmap",
        )

        specs_arts = [a for a in global_artifacts if a.get("doc_key") == "specs"]
        updated_specs_content = None

        # Fetch brief for immutable business context
        brief_content = ""
        try:
            p_uuid = uuid.UUID(project_id)
            with get_sync_session() as session:
                b_stmt = select(Document.content).where(
                    Document.project_id == p_uuid,
                    Document.doc_key == "brief",
                    Document.spec_id.is_(None),
                )
                b_val = session.execute(b_stmt).scalar_one_or_none()
                if b_val:
                    brief_content = b_val
        except (SQLAlchemyError, ValueError, RuntimeError) as exc:
            logger.warning("[propagate_cascade] ORM fetch of brief failed: %s", exc)

        # Wave 1: Specs Globales
        for s_art in specs_arts:
            notify(progress_message("downstream", phase="specs"))
            imp = await _run_in_thread(
                analyze_downstream_impact,
                model=model,
                source_original_content=source_original_content,
                source_proposed_content=source_proposed_content,
                proposed_change_summary=change_summary,
                downstream_artifact=s_art,
                source_doc_key="roadmap",
                upstream_brief_context=brief_content,
            )
            all_impacts.append(imp)
            if imp.impact_level != "sin_cambio" and imp.proposed_content:
                updated_specs_content = imp.proposed_content

        # Cascade into subphases: Specs -> Overview -> Requirements -> Design
        # Smart cutoff: only cascade into module subphases when Specs actually changed
        existing_specs_str = specs_arts[0].get("content", "") if specs_arts else ""
        if (
            updated_specs_content
            and updated_specs_content.strip()
            and updated_specs_content.strip() != existing_specs_str.strip()
        ):
            sub_impacts = await _cascade_from_specs(
                model=model,
                access_token=access_token,
                project_id=project_id,
                specs_original=existing_specs_str,
                specs_proposed=updated_specs_content,
                change_summary=change_summary,
                notify=notify,
            )
            all_impacts.extend(sub_impacts)

        return all_impacts

    # -------------------------------------------------------------------------
    # CASE 3: Source is Specs Globales
    # -------------------------------------------------------------------------
    elif dk == "specs":
        sub_impacts = await _cascade_from_specs(
            model=model,
            access_token=access_token,
            project_id=project_id,
            specs_original=source_original_content,
            specs_proposed=source_proposed_content,
            change_summary=change_summary,
            notify=notify,
        )
        all_impacts.extend(sub_impacts)
        return all_impacts

    # -------------------------------------------------------------------------
    # CASE 4: Source is Overview of a specific module
    # -------------------------------------------------------------------------
    elif dk == "overview":
        sub_impacts = await _cascade_from_overview(
            model=model,
            access_token=access_token,
            project_id=project_id,
            spec_id=source_spec_id,
            overview_original=source_original_content,
            overview_proposed=source_proposed_content,
            change_summary=change_summary,
            notify=notify,
        )
        all_impacts.extend(sub_impacts)
        return all_impacts

    # -------------------------------------------------------------------------
    # CASE 5: Source is Requirements of a specific module
    # -------------------------------------------------------------------------
    elif dk == "requirements":
        sub_impacts = await _cascade_from_requirements(
            model=model,
            access_token=access_token,
            project_id=project_id,
            spec_id=source_spec_id,
            reqs_original=source_original_content,
            reqs_proposed=source_proposed_content,
            change_summary=change_summary,
            notify=notify,
        )
        all_impacts.extend(sub_impacts)
        return all_impacts

    return all_impacts


async def _cascade_from_specs(
    model: Any,
    access_token: str,
    project_id: str,
    specs_original: str,
    specs_proposed: str,
    change_summary: str,
    notify: Callable[[dict], None],
) -> list[DownstreamImpact]:
    """Cascades changes from Specs Globales to Overview -> Requirements -> Design."""
    results: list[DownstreamImpact] = []

    # Fetch all generated Overviews for this project
    overview_artifacts = await _run_in_thread(
        fetch_downstream_generated_artifacts,
        access_token=access_token,
        project_id=project_id,
        source_doc_key="specs",
    )

    if not overview_artifacts:
        return results

    # Wave: Overviews in PARALLEL
    notify(progress_message("downstream", phase="overview", count=len(overview_artifacts)))

    async def _eval_overview(art: dict[str, Any]) -> DownstreamImpact:
        return await _run_in_thread(
            analyze_downstream_impact,
            model=model,
            source_original_content=specs_original,
            source_proposed_content=specs_proposed,
            proposed_change_summary=change_summary,
            downstream_artifact=art,
            source_doc_key="specs",
        )

    overview_tasks = [_eval_overview(art) for art in overview_artifacts]
    overview_impacts: list[DownstreamImpact] = await asyncio.gather(*overview_tasks, return_exceptions=False)
    results.extend(overview_impacts)

    # SMART CUTOFF: Only continue cascade for specs where Overview CHANGED
    changed_overviews = [
        imp for imp in overview_impacts
        if imp.impact_level != "sin_cambio" and imp.spec_id
    ]

    if not changed_overviews:
        return results

    # Wave: Requirements in PARALLEL for affected modules
    notify(progress_message("downstream", phase="requirements", count=len(changed_overviews)))

    async def _eval_reqs_for_changed_overview(ov_imp: DownstreamImpact) -> list[DownstreamImpact]:
        # Fetch requirements for this spec
        req_artifacts = await _run_in_thread(
            fetch_downstream_generated_artifacts,
            access_token=access_token,
            project_id=project_id,
            source_doc_key="overview",
            source_spec_id=ov_imp.spec_id,
        )
        if not req_artifacts:
            return []

        req_results = []
        for r_art in req_artifacts:
            r_imp = await _run_in_thread(
                analyze_downstream_impact,
                model=model,
                source_original_content=ov_imp.original_content,
                source_proposed_content=ov_imp.proposed_content,
                proposed_change_summary=ov_imp.proposed_summary,
                downstream_artifact=r_art,
                source_doc_key="overview",
            )
            req_results.append(r_imp)
        return req_results

    req_tasks = [_eval_reqs_for_changed_overview(ov) for ov in changed_overviews]
    req_impact_lists = await asyncio.gather(*req_tasks, return_exceptions=False)

    changed_requirements: list[DownstreamImpact] = []
    for req_list in req_impact_lists:
        for r_imp in req_list:
            results.append(r_imp)
            if r_imp.impact_level != "sin_cambio" and r_imp.spec_id:
                changed_requirements.append(r_imp)

    if not changed_requirements:
        return results

    seen_targets: set[tuple[str, str | None]] = {
        (r_imp.doc_key, r_imp.spec_id)
        for req_list in req_impact_lists
        for r_imp in req_list
    }
    eval_lock_targets: set[tuple[str, str | None]] = set(seen_targets)

    # Wave: Design (Class Diagram) & dependent DAG requirements in PARALLEL
    notify(progress_message("downstream", phase="design", count=len(changed_requirements)))

    async def _eval_design_for_changed_reqs(req_imp: DownstreamImpact) -> list[DownstreamImpact]:
        design_artifacts = await _run_in_thread(
            fetch_downstream_generated_artifacts,
            access_token=access_token,
            project_id=project_id,
            source_doc_key="requirements",
            source_spec_id=req_imp.spec_id,
        )
        if not design_artifacts:
            return []

        design_results = []
        for d_art in design_artifacts:
            target_key = (d_art.get("doc_key", ""), d_art.get("spec_id"))
            if target_key in eval_lock_targets:
                continue
            eval_lock_targets.add(target_key)
            d_imp = await _run_in_thread(
                analyze_downstream_impact,
                model=model,
                source_original_content=req_imp.original_content,
                source_proposed_content=req_imp.proposed_content,
                proposed_change_summary=req_imp.proposed_summary,
                downstream_artifact=d_art,
                source_doc_key="requirements",
            )
            design_results.append(d_imp)
        return design_results

    design_tasks = [_eval_design_for_changed_reqs(req) for req in changed_requirements]
    design_impact_lists = await asyncio.gather(*design_tasks, return_exceptions=False)

    for d_list in design_impact_lists:
        results.extend(d_list)

    return results


async def _cascade_from_overview(
    model: Any,
    access_token: str,
    project_id: str,
    spec_id: str | None,
    overview_original: str,
    overview_proposed: str,
    change_summary: str,
    notify: Callable[[dict], None],
) -> list[DownstreamImpact]:
    """Cascades changes from Overview -> Requirements -> Design for a single spec or all specs."""
    results: list[DownstreamImpact] = []

    req_artifacts = await _run_in_thread(
        fetch_downstream_generated_artifacts,
        access_token=access_token,
        project_id=project_id,
        source_doc_key="overview",
        source_spec_id=spec_id,
    )

    if not req_artifacts:
        return results

    notify(progress_message("downstream", phase="requirements", count=len(req_artifacts)))

    async def _eval_req(art: dict[str, Any]) -> DownstreamImpact:
        return await _run_in_thread(
            analyze_downstream_impact,
            model=model,
            source_original_content=overview_original,
            source_proposed_content=overview_proposed,
            proposed_change_summary=change_summary,
            downstream_artifact=art,
            source_doc_key="overview",
        )

    req_impacts: list[DownstreamImpact] = await asyncio.gather(
        *[_eval_req(art) for art in req_artifacts],
        return_exceptions=False,
    )
    results.extend(req_impacts)

    # SMART CUTOFF: Only evaluate Design if Requirements changed
    changed_reqs = [r for r in req_impacts if r.impact_level != "sin_cambio" and r.spec_id]
    if not changed_reqs:
        return results

    notify(progress_message("downstream", phase="design", count=len(changed_reqs)))

    async def _eval_design_for_req(req_imp: DownstreamImpact) -> list[DownstreamImpact]:
        design_artifacts = await _run_in_thread(
            fetch_downstream_generated_artifacts,
            access_token=access_token,
            project_id=project_id,
            source_doc_key="requirements",
            source_spec_id=req_imp.spec_id,
        )
        design_results = []
        for d_art in design_artifacts:
            d_imp = await _run_in_thread(
                analyze_downstream_impact,
                model=model,
                source_original_content=req_imp.original_content,
                source_proposed_content=req_imp.proposed_content,
                proposed_change_summary=req_imp.proposed_summary,
                downstream_artifact=d_art,
                source_doc_key="requirements",
            )
            design_results.append(d_imp)
        return design_results

    design_tasks = [_eval_design_for_req(req) for req in changed_reqs]
    design_impact_lists = await asyncio.gather(*design_tasks, return_exceptions=False)

    for d_list in design_impact_lists:
        results.extend(d_list)

    return results


async def _cascade_from_requirements(
    model: Any,
    access_token: str,
    project_id: str,
    spec_id: str | None,
    reqs_original: str,
    reqs_proposed: str,
    change_summary: str,
    notify: Callable[[dict], None],
) -> list[DownstreamImpact]:
    """Cascades changes from Requirements -> Design."""
    results: list[DownstreamImpact] = []

    design_artifacts = await _run_in_thread(
        fetch_downstream_generated_artifacts,
        access_token=access_token,
        project_id=project_id,
        source_doc_key="requirements",
        source_spec_id=spec_id,
    )

    if not design_artifacts:
        return results

    seen_targets: set[tuple[str, str | None]] = set()
    deduped_artifacts = []
    for art in design_artifacts:
        key = (art.get("doc_key", ""), art.get("spec_id"))
        if key not in seen_targets:
            seen_targets.add(key)
            deduped_artifacts.append(art)

    dep_req_arts = [a for a in deduped_artifacts if a.get("doc_key") == "requirements"]
    design_only_arts = [a for a in deduped_artifacts if a.get("doc_key") != "requirements"]

    async def _eval_art(art: dict[str, Any]) -> DownstreamImpact:
        return await _run_in_thread(
            analyze_downstream_impact,
            model=model,
            source_original_content=reqs_original,
            source_proposed_content=reqs_proposed,
            proposed_change_summary=change_summary,
            downstream_artifact=art,
            source_doc_key="requirements",
        )

    if dep_req_arts:
        notify(progress_message("downstream", phase="requirements", count=len(dep_req_arts)))
        dep_impacts: list[DownstreamImpact] = await asyncio.gather(
            *[_eval_art(art) for art in dep_req_arts],
            return_exceptions=False,
        )
        results.extend(dep_impacts)

    if design_only_arts:
        notify(progress_message("downstream", phase="design", count=len(design_only_arts)))
        design_impacts: list[DownstreamImpact] = await asyncio.gather(
            *[_eval_art(art) for art in design_only_arts],
            return_exceptions=False,
        )
        results.extend(design_impacts)

    return results


def propagate_cascade_sync(
    model: Any,
    access_token: str,
    project_id: str,
    source_doc_key: str,
    source_spec_id: str | None,
    source_original_content: str,
    source_proposed_content: str,
    change_summary: str,
    on_progress: Callable[[dict], None] | None = None,
    usage_context: dict[str, Any] | None = None,
) -> list[DownstreamImpact]:
    """Synchronous wrapper for propagate_cascade to be used in synchronous chat agent functions."""
    try:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop is not None and loop.is_running():
            # If called inside an existing running loop, run in a separate worker thread
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(
                    lambda: asyncio.run(
                        propagate_cascade(
                            model=model,
                            access_token=access_token,
                            project_id=project_id,
                            source_doc_key=source_doc_key,
                            source_spec_id=source_spec_id,
                            source_original_content=source_original_content,
                            source_proposed_content=source_proposed_content,
                            change_summary=change_summary,
                            on_progress=on_progress,
                            usage_context=usage_context,
                        )
                    )
                )
                return future.result()
        else:
            return asyncio.run(
                propagate_cascade(
                    model=model,
                    access_token=access_token,
                    project_id=project_id,
                    source_doc_key=source_doc_key,
                    source_spec_id=source_spec_id,
                    source_original_content=source_original_content,
                    source_proposed_content=source_proposed_content,
                    change_summary=change_summary,
                    on_progress=on_progress,
                    usage_context=usage_context,
                )
            )
    except Exception as e:
        logger.error("[propagate_cascade_sync] Error: %s", e)
        return []
