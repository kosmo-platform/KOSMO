"""Deterministic contract built from the four mandatory design artifacts.

The code generator must not infer a product from requirements alone.  The
design phase persists four focused artifacts and this module turns them into a
small, validated handoff which both generation agents can consume.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


class DesignContractError(ValueError):
    """Raised when the required design artifacts cannot drive generation."""


REQUIRED_DESIGN_KEYS = ("design_routes", "design_api", "design_files", "design")


@dataclass(frozen=True)
class DesignContract:
    routes_markdown: str
    api_markdown: str
    files_markdown: str
    uml_json: str
    endpoints: list[dict]
    web_routes: list[dict]
    dependencies: list[str]

    def handoff(self, spec_folder: str) -> dict:
        return {
            "base_url": "/api",
            "prefix": f"/{spec_folder}",
            "spec_folder": spec_folder,
            "endpoints": self.endpoints,
            "total_endpoints": len(self.endpoints),
            "suggested_pages": self.web_routes,
            "dependencies": self.dependencies,
        }


def build_design_contract(documents: dict[str, str]) -> DesignContract:
    missing = [key for key in REQUIRED_DESIGN_KEYS if not documents.get(key, "").strip()]
    if missing:
        raise DesignContractError(
            "Missing required design artifacts: "
            + ", ".join(missing)
            + ". Generate all four design artifacts before code generation."
        )

    endpoints = _parse_api_table(documents["design_api"])
    if not endpoints:
        raise DesignContractError(
            "design_api has no valid endpoint rows. Expected a Markdown table with "
            "ID, Método, Ruta, Auth, Request, Response and Errores columns."
        )

    web_routes = _parse_routes_table(documents["design_routes"])
    if not web_routes:
        raise DesignContractError(
            "design_routes has no valid web-route rows. Every design needs at least one route."
        )

    missing_states = [r["route"] for r in web_routes if not _has_required_states(r["states"])]
    if missing_states:
        raise DesignContractError(
            "design_routes is missing loading, empty, error or success states for: "
            + ", ".join(missing_states)
        )

    return DesignContract(
        routes_markdown=documents["design_routes"],
        api_markdown=documents["design_api"],
        files_markdown=documents["design_files"],
        uml_json=documents["design"],
        endpoints=endpoints,
        web_routes=web_routes,
        dependencies=_extract_dependencies(documents["design_api"], documents["design_files"]),
    )


def _parse_markdown_table(markdown: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    header: list[str] | None = None
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line.startswith("|") or line.count("|") < 2:
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells):
            continue
        if header is None:
            header = [_normalise_header(cell) for cell in cells]
            continue
        if len(cells) != len(header):
            continue
        rows.append(dict(zip(header, cells, strict=True)))
    return rows


def _parse_api_table(markdown: str) -> list[dict]:
    endpoints: list[dict] = []
    for row in _parse_markdown_table(markdown):
        endpoint_id = _cell(row, "id", "operacion", "operación")
        method = _cell(row, "metodo", "método", "method").upper()
        path = _cell(row, "ruta", "ruta_completa", "path")
        if not endpoint_id or method not in {"GET", "POST", "PUT", "PATCH", "DELETE"} or not path:
            continue
        # Historical documents used /api/... even though the generator adds the
        # spec prefix.  Accept them once, normalize them, and make the handoff
        # unambiguous for all new designs.
        path = _strip_code(path).split("?", 1)[0]
        if path.startswith("/api/"):
            path = path[4:]
        if not path.startswith("/"):
            path = "/" + path
        request = _parse_schema(_cell(row, "request", "entrada"))
        response = _parse_schema(_cell(row, "response", "exito", "éxito"))
        endpoints.append(
            {
                "id": _strip_code(endpoint_id),
                "method": method,
                "path": path,
                "path_params": re.findall(r"\{(\w+)\}", path),
                "query_params": _query_params(_cell(row, "ruta", "ruta_completa", "path")),
                "authorization": _strip_code(_cell(row, "auth", "autorizacion", "autorización")),
                "request": request,
                "response": response,
                "errors": _parse_errors(_cell(row, "errores", "errors")),
            }
        )
    return endpoints


def _parse_routes_table(markdown: str) -> list[dict]:
    routes: list[dict] = []
    for row in _parse_markdown_table(markdown):
        path = _strip_code(_cell(row, "ruta", "path"))
        states = _cell(row, "estados", "states")
        if path.startswith("/") and states:
            routes.append(
                {
                    "route": _strip_code(path),
                    "title": _strip_code(_cell(row, "usuario_y_objetivo", "usuario", "objetivo")),
                    "components": _strip_code(_cell(row, "componentes", "components")),
                    "states": _strip_code(states),
                }
            )
    return routes


def _parse_schema(value: str) -> dict | None:
    value = _strip_code(value)
    if not value or value in {"—", "-", "N/A"}:
        return None
    match = re.match(r"([A-Za-z_]\w*)\s*(?:\{(.*)\})?", value)
    if not match:
        return {"name": value, "fields": []}
    fields = []
    if match.group(2):
        for part in match.group(2).split(","):
            if ":" in part:
                name, type_name = part.split(":", 1)
                fields.append({"name": name.strip(), "type": type_name.strip()})
    return {"name": match.group(1), "fields": fields}


def _parse_errors(value: str) -> list[dict]:
    return [
        {"http_status": int(status), "code": code}
        for status, code in re.findall(r"\b(\d{3})\s+([A-Z][A-Z0-9_]+)", value)
    ]


def _query_params(path: str) -> list[str]:
    if "?" not in path:
        return []
    return [part.split("=", 1)[0].strip() for part in path.split("?", 1)[1].split("&") if part]


def _extract_dependencies(*documents: str) -> list[str]:
    known = {
        "python-jose": "python-jose[cryptography]",
        # passlib 1.7.4 introspects bcrypt's historical ``__about__`` module.
        # bcrypt 4.1+ removed it and bcrypt 5 also rejects passlib's internal
        # capability probe, which turns a normal password hash into a runtime
        # 500.  Keep the pair explicitly compatible in generated projects.
        "passlib": "passlib[bcrypt]==1.7.4",
        "bcrypt": "bcrypt==4.0.1",
        "python-multipart": "python-multipart",
        "email-validator": "email-validator",
    }
    text = "\n".join(documents).lower()
    return sorted({package for token, package in known.items() if token in text})


def _has_required_states(value: str) -> bool:
    normalized = value.lower()
    return all(state in normalized for state in ("loading", "empty", "error", "success"))


def _normalise_header(value: str) -> str:
    value = unicodedata.normalize("NFKD", _strip_code(value)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", value).strip("_")


def _cell(row: dict[str, str], *names: str) -> str:
    for name in names:
        value = row.get(_normalise_header(name), "")
        if value:
            return value
    return ""


def _strip_code(value: str) -> str:
    return value.strip().strip("`").strip()
