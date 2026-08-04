"""Unit tests for src/tools/regions.py.

is_valid_region_code is defense in depth: nothing was ever observed to
invent a region_code outside the known list, but get_region_members would
raise an unhandled KeyError if it did — validated here in isolation.
"""

from src.tools import regions


def test_is_valid_region_code_accepts_known_code():
    assert regions.is_valid_region_code("EU") is True


def test_is_valid_region_code_rejects_unknown_code():
    assert regions.is_valid_region_code("NOT_A_REAL_REGION") is False


def test_is_valid_region_code_rejects_none():
    assert regions.is_valid_region_code(None) is False
