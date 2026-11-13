from __future__ import annotations

import uuid
from pathlib import Path

from app.core.config import settings


def project_workspace(user_id: str, project_id: str) -> Path:
    user_uuid = uuid.UUID(str(user_id).strip())
    project_uuid = uuid.UUID(str(project_id).strip())
    root = Path(settings.generated_code_root).resolve()
    workspace = (root / str(user_uuid) / str(project_uuid)).resolve()
    if workspace != root and root not in workspace.parents:
        raise ValueError("Workspace path escapes the generated code root")
    return workspace
