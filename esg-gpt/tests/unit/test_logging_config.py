"""Unit tests for src/api/logging_config.py (Fase 1.3, IMPLEMENTATION_PLAN.md)."""

import json
import logging

import pytest

from src.api.logging_config import JSONFormatter, get_trace_id, set_trace_id


@pytest.fixture
def record() -> logging.LogRecord:
    return logging.LogRecord(
        name="esg_gpt.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )


def test_formats_valid_json_with_required_fields(record: logging.LogRecord) -> None:
    payload = json.loads(JSONFormatter().format(record))
    assert payload["message"] == "hello world"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "esg_gpt.test"
    assert "timestamp" in payload


def test_trace_id_defaults_to_none(record: logging.LogRecord) -> None:
    set_trace_id(None)
    payload = json.loads(JSONFormatter().format(record))
    assert payload["trace_id"] is None


def test_trace_id_propagates_via_contextvar(record: logging.LogRecord) -> None:
    set_trace_id("trace-abc-123")
    try:
        assert get_trace_id() == "trace-abc-123"
        payload = json.loads(JSONFormatter().format(record))
        assert payload["trace_id"] == "trace-abc-123"
    finally:
        set_trace_id(None)


def test_extra_fields_are_merged_into_payload(record: logging.LogRecord) -> None:
    record.user_id = "user-42"
    record.indicator_code = "SP.POP.TOTL"
    payload = json.loads(JSONFormatter().format(record))
    assert payload["user_id"] == "user-42"
    assert payload["indicator_code"] == "SP.POP.TOTL"


def test_exception_info_is_included(record: logging.LogRecord) -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record.exc_info = sys.exc_info()
    payload = json.loads(JSONFormatter().format(record))
    assert "ValueError: boom" in payload["exc_info"]
