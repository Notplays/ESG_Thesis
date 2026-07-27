"""Unit tests for src/tools/regions.py.

is_valid_region_code é a defesa em profundidade adicionada depois de se
confirmar (docs/decisions.md, ADR 29) que o Supervisor nunca observado a
inventar um region_code fora da lista, mas que get_region_members faria
KeyError não tratado se isso acontecesse — validado aqui isoladamente.
"""

from src.tools import regions


def test_is_valid_region_code_accepts_known_code():
    assert regions.is_valid_region_code("EU") is True


def test_is_valid_region_code_rejects_unknown_code():
    assert regions.is_valid_region_code("NOT_A_REAL_REGION") is False


def test_is_valid_region_code_rejects_none():
    assert regions.is_valid_region_code(None) is False
