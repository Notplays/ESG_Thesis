"""O subconjunto de CI é verificável SEM tocar no modelo.

Estes testes correm em `make test` e custam zero: apanham um id renomeado ou um
caso que ganhou uma asserção `judged` — duas formas de o CI passar a proteger
menos do que diz, em silêncio.
"""

import pathlib

import yaml

from evals.ci.subset import CASOS, IDS

with pathlib.Path("evals/golden_dataset.yaml").open() as _f:
    CASOS_DO_DATASET = {c["id"]: c for c in yaml.safe_load(_f)["cases"]}


def test_every_ci_case_exists_in_the_dataset():
    """Um id renomeado no dataset fazia o CI estourar com KeyError em vez de
    dizer o que se passou."""
    assert [i for i in IDS if i not in CASOS_DO_DATASET] == []


def test_no_ci_case_needs_human_judgement():
    """Um caso `judged` exige inspeção e não pode decidir um build. Se um dos
    doze ganhar essa asserção, isto falha antes de o CI começar a mentir."""
    julgados = [i for i in IDS if CASOS_DO_DATASET[i].get("judged")]

    assert julgados == [], f"casos com `judged` no subconjunto de CI: {julgados}"


def test_every_ci_case_asserts_something():
    """Um caso sem asserções passa por VAZIO (ADR 195) — no CI isso é um teste
    que nunca falha a fingir que protege."""
    prefixos = ("expected", "forbidden", "must", "expects")
    sem = [i for i in IDS if not any(k.startswith(prefixos) for k in CASOS_DO_DATASET[i])]

    assert sem == [], f"casos sem asserção no subconjunto de CI: {sem}"


def test_the_rationale_is_written_for_every_case():
    """A razão de cada caso não é decoração: é o que diz a quem vê o build
    vermelho QUAL mecanismo está em risco."""
    assert all(mecanismo.strip() and estab.strip() for _, mecanismo, estab in CASOS)
    assert len(IDS) == len(set(IDS))
    assert 10 <= len(IDS) <= 15, "a proposta §7.1 diz 10-15 casos"
