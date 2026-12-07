"""Strict design validation and atomic persistence; never invent missing artifacts."""

import asyncio
import json
import re
import threading
import time
import uuid

from sqlalchemy import select

from app.db.session import get_sync_session
from app.modules.projects.models import Document, Project

DESIGN_TIMEOUT_SECONDS = 180


def check_generation_active(cancelled: threading.Event, deadline: float) -> None:
    if cancelled.is_set():
        raise RuntimeError("La generación de diseño fue cancelada. Se conserva el diseño anterior.")
    if time.monotonic() >= deadline:
        raise TimeoutError("El proveedor tardó más de 3 minutos. Se conserva el diseño anterior; vuelve a intentar o cambia de modelo.")


async def stream_design_output(model, messages, callbacks, cancelled, deadline, on_status):
    """Cancel the actual HTTP stream even if the provider sends only keepalives."""
    async def collect():
        result = None
        received = 0
        last_status = 0.0
        stream = model.astream(messages, config={"callbacks": callbacks})
        try:
            async for chunk in stream:
                check_generation_active(cancelled, deadline)
                result = chunk if result is None else result + chunk
                text = chunk.content
                if isinstance(text, list):
                    text = "".join(x.get("text", "") for x in text if isinstance(x, dict))
                received += len(text or "")
                if received and on_status and time.monotonic() - last_status >= 2:
                    on_status(f"Recibiendo diseño del modelo: {received} caracteres...")
                    last_status = time.monotonic()
            return result
        finally:
            if hasattr(stream, "aclose"):
                await stream.aclose()
            elif hasattr(stream, "close"):
                stream.close()


    check_generation_active(cancelled, deadline)
    task = asyncio.create_task(collect())
    try:
        while True:
            check_generation_active(cancelled, deadline)
            done, _ = await asyncio.wait({task}, timeout=min(0.2, max(0, deadline - time.monotonic())))
            if done:
                check_generation_active(cancelled, deadline)
                return task.result()
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def validate_design_artifacts(directory_tree_text: str, class_diagram_json: str) -> dict:
    if not directory_tree_text.strip().startswith("src/") or not re.search(r"[├└]|\n\s+\S", directory_tree_text):
        raise ValueError("El modelo no devolvió un árbol de directorios válido. Se conserva el diseño anterior.")
    try:
        diagram_payload = json.loads(class_diagram_json)
    except (TypeError, ValueError):
        try:
            import json_repair
            diagram_payload = json_repair.loads(class_diagram_json)
        except Exception as exc:
            raise ValueError("El modelo devolvió un diagrama JSON incompleto o inválido. Se conserva el diseño anterior.") from exc
    if not isinstance(diagram_payload, dict):
        raise ValueError("El diagrama debe ser un objeto JSON.")
    classes = diagram_payload.get("classes")
    if not isinstance(classes, list) or not classes:
        raise ValueError("El diagrama no contiene clases válidas. Se conserva el diseño anterior.")
    class_names = []
    for class_definition in classes:
        if (
            not isinstance(class_definition, dict)
            or not isinstance(class_definition.get("name"), str)
            or not class_definition["name"].strip()
        ):
            raise ValueError("Hay una clase sin nombre válido.")
        class_names.append(class_definition["name"])
        for field_name in ("attributes", "methods"):
            field_values = class_definition.get(field_name, [])
            if not isinstance(field_values, list) or not all(isinstance(entry, str) for entry in field_values):
                raise ValueError(f"Los {field_name} de las clases deben ser listas de texto.")
    if len(set(class_names)) != len(class_names):
        raise ValueError("El diagrama contiene nombres de clase duplicados.")
    relationships = diagram_payload.get("relationships", [])
    if not isinstance(relationships, list):
        raise ValueError("Las relaciones deben ser una lista.")
    for relationship in relationships:
        if (
            not isinstance(relationship, dict)
            or relationship.get("source") not in class_names
            or relationship.get("target") not in class_names
        ):
            raise ValueError("Una relación apunta a una clase inexistente.")
        if relationship.get("type") not in {
            "ClassUnidirectional", "ClassBidirectional", "ClassInheritance",
            "ClassComposition", "ClassAggregation", "ClassDependency", "ClassRealization",
        }:
            raise ValueError("El diagrama contiene un tipo de relación no admitido.")
    return diagram_payload


def save_design_artifacts(
    project_id: str,
    spec_id: str | None,
    directory_tree_text: str,
    class_diagram_json: str,
) -> None:
    """Commit both artifacts together and propagate database failures to the caller."""
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None
    with get_sync_session() as session:
        # Serialize concurrent saves, including the first creation of both documents.
        session.execute(select(Project.id).where(Project.id == project_uuid).with_for_update()).scalar_one()
        for document_key, document_content in (
            ("design_files", directory_tree_text),
            ("design", class_diagram_json),
        ):
            statement = select(Document).where(
                Document.project_id == project_uuid,
                Document.spec_id == spec_uuid,
                Document.doc_key == document_key,
            )
            document_row = session.execute(statement).scalar_one_or_none()
            if document_row is None:
                document_row = Document(project_id=project_uuid, spec_id=spec_uuid, doc_key=document_key)
                session.add(document_row)
            document_row.content = document_content
            document_row.generated = True
