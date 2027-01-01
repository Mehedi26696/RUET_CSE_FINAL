import logging

import pytest

from app.logging_config import PrivateJSONFormatter, redact


@pytest.mark.parametrize(
    "phone", ["01712345678", "+8801712345678", "01XXX-220871", "০১৭১২৩৪৫৬৭৮", "01712-345678"]
)
def test_phone_redaction(phone):
    assert phone not in redact(f"Phone: {phone}.")


def test_formatted_args_and_exception():
    record = logging.LogRecord("test", logging.ERROR, "", 1, "Code sent to %s", ("01712345678",), None)
    assert "01712345678" not in PrivateJSONFormatter().format(record)
    assert "TX-7043816" in redact("TX-7043816")
