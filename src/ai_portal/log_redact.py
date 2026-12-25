from __future__ import annotations

import logging
from typing import Any


def redact_target(value: Any) -> Any:
    if isinstance(value, str) and "?" in value:
        return value.split("?", 1)[0]
    return value


class AccessLogRedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(redact_target(item) for item in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: redact_target(value) for key, value in record.args.items()}
        if isinstance(record.msg, str) and "?" in record.msg:
            record.msg = record.msg.split("?", 1)[0]
        return True


def install_access_log_redaction() -> None:
    logging.getLogger("uvicorn.access").addFilter(AccessLogRedactFilter())
    logging.getLogger("werkzeug").addFilter(AccessLogRedactFilter())
