import json
import logging
import re
from datetime import datetime, timezone

# Includes the runner's fictional masked phone numbers as well as Bangla digits.
PHONE = re.compile(r"(?<![\w])(?:\+?[8৮][8৮][\s-]?)?[0০][1১][0-9০-৯Xx*][0-9০-৯Xx*\s-]{6,15}[0-9০-৯Xx*](?!\w)")


def redact(value: str) -> str:
    return PHONE.sub("[PHONE REDACTED]", value)


class PrivateJSONFormatter(logging.Formatter):
    def format(self, record):
        data = {
            "at": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        return redact(json.dumps(data, ensure_ascii=False, default=str))


def configure_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(PrivateJSONFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        log = logging.getLogger(name)
        log.handlers.clear()
        log.propagate = True
