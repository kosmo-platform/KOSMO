"""Stable UI message keys for chat/progression SSE events, separate from document language."""


def progress_message(key: str, **params) -> dict:
    fallback = {
        "analysis": "Starting document analysis...",
        "draft": "Drafting the proposed changes...",
        "sections": "Mapping changes by section...",
        "validate": "Checking the response structure...",
        "downstream": "Analyzing the impact on related documents...",
        "propagationWarning": "Some related documents could not be analyzed. Review the proposal before applying it.",
        "save": "Saving the proposal...",
    }
    return {"message_key": f"chat.progress.{key}", "params": params, "text": fallback[key]}
