"""A classificação de cobertura cobre todos os casos derivados, e sabe somar.

O teste que importa é o primeiro: um caso derivado NOVO que ninguém classifique
entra na tabela como `desconhecida` e desaparece do agregado sem ninguém notar.
A métrica continuaria a imprimir um número — só que sobre menos casos do que
diz. É a mesma falha de processo que a regeneração destrutiva do dataset teve:
silenciosa, e visível só em quem comparasse dois artefactos.
"""

import io
import json
import pathlib
from contextlib import redirect_stdout

import yaml

from scripts.thesis.compute_adoption import COBERTURA, ESPERADO, analisar

RAIZ = pathlib.Path(__file__).resolve().parents[2]


def _casos_derivados(ficheiro: str) -> list[str]:
    casos = yaml.safe_load((RAIZ / "evals" / ficheiro).read_text())["cases"]
    return [c["id"] for c in casos if c.get("type") == "derived_analysis"]


def test_todos_os_casos_derivados_do_golden_estao_classificados() -> None:
    faltam = [cid for cid in _casos_derivados("golden_dataset.yaml") if cid not in COBERTURA]
    assert not faltam, (
        f"casos derivados sem classe de cobertura: {faltam}. Classifica-os em "
        "COBERTURA com a razao, ANTES de correr — uma classe atribuida depois "
        "de ver o resultado nao mede adopcao, justifica-a."
    )


def test_cada_classe_usada_tem_um_esperado_declarado() -> None:
    classes = {classe for classe, _ in COBERTURA.values()}
    assert classes <= set(ESPERADO), f"classes sem esperado declarado: {classes - set(ESPERADO)}"


def test_cada_caso_classificado_tem_uma_razao() -> None:
    sem_razao = [cid for cid, (_, razao) in COBERTURA.items() if not razao.strip()]
    assert not sem_razao, sem_razao


def test_a_taxa_ignora_as_corridas_nao_avaliadas() -> None:
    """Um 429 não é uma corrida em que o modelo não adoptou a ferramenta.

    Contá-lo no denominador baixava a adopção por a quota ter acabado, que é a
    leitura errada que o ADR 182 já pagou uma vez."""
    resultados = [
        {"id": "D-01", "tools": ["fetch_indicator_data", "compute"], "desfecho": "correto"},
        {"id": "D-01", "tools": [], "nao_avaliado": "429", "desfecho": None},
    ]
    saida = io.StringIO()
    with redirect_stdout(saida):
        analisar(resultados)
    assert "1/1" in saida.getvalue()
    assert "1/2" not in saida.getvalue()


def test_avisa_quando_o_compute_aparece_numa_pergunta_que_a_biblioteca_nao_cobre() -> None:
    nao_cobertos = [cid for cid, (classe, _) in COBERTURA.items() if classe == "nao_coberta"]
    assert nao_cobertos, "sem controlo negativo, a taxa de adopcao nao tem contra-prova"
    resultados = [{"id": nao_cobertos[0], "tools": ["compute"], "desfecho": "errado"}]
    saida = io.StringIO()
    with redirect_stdout(saida):
        analisar(resultados)
    assert "ATENCAO" in saida.getvalue()


def test_corre_sobre_o_artefacto_real_se_existir() -> None:
    """Não assere resultado nenhum — só que o analisador lê o formato que o
    `run_full` escreve. Um analisador que rebenta no artefacto real descobre-se
    depois de pagar a corrida."""
    artefacto = RAIZ / "evals" / "run_compute_adocao.json"
    if not artefacto.exists():
        return
    resultados = json.loads(artefacto.read_text())
    with redirect_stdout(io.StringIO()):
        analisar(resultados)


def test_um_caso_sem_verdade_numerica_nao_conta_como_errado() -> None:
    """O D-03 pergunta pela "última década" — uma janela móvel que o dataset
    não pode fixar, logo `desfecho` é None. Contá-lo no denominador da correcção
    lia 4 passagens como 4 falhas, e foi o que este analisador fez na primeira
    leitura dos resultados reais."""
    resultados = [
        {"id": "D-03", "tools": ["compute"], "desfecho": None, "passou": True} for _ in range(4)
    ]
    saida = io.StringIO()
    with redirect_stdout(saida):
        analisar(resultados)
    texto = saida.getvalue()
    assert "s/verdade" in texto
    # `0/4` sozinho aparece na coluna do `run_analysis`, que e legitimamente
    # zero: a assercao tem de nomear a coluna da correccao.
    assert "correto 0/4" not in texto
    assert "correto 0/0" in texto, "sem nada comparavel, o denominador e zero e diz-se"
