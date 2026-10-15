import contextlib


def report_progress(listener: object, message: str) -> None:
    if listener and callable(listener):
        with contextlib.suppress(Exception):
            listener(message)


def report_evaluation(listener: object, evaluation_payload: dict | None) -> None:
    if listener and callable(listener) and evaluation_payload:
        with contextlib.suppress(Exception):
            listener(evaluation_payload)
