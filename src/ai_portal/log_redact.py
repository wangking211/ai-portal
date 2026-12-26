from __future__ import annotations

import logging
import re
from typing import Any

_PREVIEW_HANDLE = re.compile(r"(/api/admin/content-preview/)[^\s?\"]+")


def redact_target(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if "?" in value:
        value = value.split("?", 1)[0]
    return _PREVIEW_HANDLE.sub(r"\1[redacted]", value)


class AccessLogRedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(redact_target(item) for item in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: redact_target(value) for key, value in record.args.items()}
        if isinstance(record.msg, str):
            record.msg = redact_target(record.msg)
        return True


def install_access_log_redaction() -> None:
    logging.getLogger("uvicorn.access").addFilter(AccessLogRedactFilter())
