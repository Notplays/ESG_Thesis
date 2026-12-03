"""O `compute` diz a janela que leu (ADR 384, D7-01).

A reescrita da janela no texto saiu do verificador (ADR 394): o servidor diz a
janela no resultado, e o modelo escreve-a a partir daí."""

from src.agents.tools_registry import _janela_usada


def test_compute_states_the_window_it_used():
    entradas = [{"year": str(a)} for a in range(2016, 2024)]
    assert _janela_usada(entradas) == "2016–2023 (8 values)"
    assert _janela_usada([{"year": "2023"}]) is None
