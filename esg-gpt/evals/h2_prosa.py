"""H2a, prose arm: the same injected defects, checked by the prose rule instead of the verifier.

H1c found no accuracy difference between the model writing each number (C2) and the
server inserting it from a cited address (C3). Natural runs rarely produce the errors
that would separate the two, so H2a injects them in both arms. This script is the
prose arm; `evals/h2_defeitos.py` is the address arm.

Paired design. The bases are the same verified answers captured by
`evals/h2_captura.py`, with the same tool results. In prose mode the reader sees the
numbers written in the sentence, so each defect is applied to the delivered text
(the numbers as served) and the result goes through the deterministic prose check of
the system under test (`verifier._conferir_a_prosa`, ADR 406): every number written
must be a value of the tool results, the retrieved passages or the question,
rounded. A defect counts as detected when the check reports a number without a
source. The unchanged text is the control.

Mapping of the address-arm defects (same names, so the two tables line up):
- D3 value: one written number is 10% above its source value (the model misread it);
- D6 typed number: in prose every number is typed, so it is the same as D3 and is
  not repeated;
- D4 / D5 / D9 referential: one written number is replaced by the value of another
  year / country / indicator that the same tool results hold (the model read the
  wrong cell);
- D7: a year in the sentence is changed;
- D1, D2, D8 structural: they are defects of placeholders and citations, which prose
  answers do not have; reported as not applicable.

Run from a checkout of the system under test (1a5247d), as for the address arm:

    cd <worktree> && python /path/to/evals/h2_prosa.py estados.jsonl [...] --out h2a_prosa.json
"""

import argparse
import importlib.util
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, os.getcwd())  # the worktree's src, not this file's checkout

_spec = importlib.util.spec_from_file_location(
    "h2_defeitos", Path(__file__).with_name("h2_defeitos.py")
)
h2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(h2)  # type: ignore[union-attr]

TIPOS = {
    "D3_valor_declarado_diferente": "value",
    "D4_ano_errado_morada_valida": "referential",
    "D5_pais_errado_morada_valida": "referential",
    "D7_ano_errado_na_frase": "referential",
    "D9_indicador_errado_morada_valida": "referential",
}
NAO_APLICAVEIS = [
    "D1_citacao_em_falta",
    "D2_morada_inexistente",
    "D6_numero_escrito_a_mao",
    "D8_marcador_com_duas_moradas",
]

NUMERO = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])-?\d+(?:\.\d+)?")


def _casas(token: str) -> int:
    return len(token.split(".")[1]) if "." in token else 0


def _formatar(valor: float, modelo: str) -> str:
    """`valor` written like `modelo`: same decimals, thousands separators if it had them."""
    casas = _casas(modelo)
    return f"{valor:,.{casas}f}" if "," in modelo else f"{valor:.{casas}f}"


def localizar(texto: str, valor: float) -> re.Match | None:
    """The first number in the text that is `valor` rounded to the decimals written.

    Years are skipped: a year is an address, not the value."""
    for m in NUMERO.finditer(texto):
        tok = m.group(0)
        try:
            x = float(tok.replace(",", ""))
        except ValueError:
            continue
        if h2.ANO.fullmatch(tok) and float(tok) != valor:
            continue
        if round(float(valor), _casas(tok)) == x or round(abs(float(valor)), _casas(tok)) == x:
            return m
    return None


def _trocar(texto: str, m: re.Match, novo: float) -> str:
    return texto[: m.start()] + _formatar(novo, m.group(0)) + texto[m.end() :]


def variantes(texto: str, cited: list[dict], res: dict) -> list[tuple[str, str, str]]:
    """(defect, prose variant, description), one per defect where it applies."""
    todos = h2.pontos(res)
    saida: list[tuple[str, str, str]] = []
    medidas = [cited[i] for i in h2._medidas(cited)]
    escrito = [(c, localizar(texto, float(c["value"]))) for c in medidas]
    escrito = [(c, m) for c, m in escrito if m is not None]

    if escrito:
        c, m = escrito[0]
        saida.append(
            (
                "D3_valor_declarado_diferente",
                _trocar(texto, m, float(c["value"]) * 1.1),
                f"{m.group(0)} -> 10% above",
            )
        )
    for nome, chave in (
        ("D4_ano_errado_morada_valida", "ano"),
        ("D5_pais_errado_morada_valida", "pais"),
        ("D9_indicador_errado_morada_valida", "indicador"),
    ):
        for c, m in escrito:
            ind, pais, ano = c.get("indicator_code"), c["country_code"], str(c["year"])
            if chave == "ano":
                alt = sorted({a for (_, i, p, a, _) in todos if (i, p) == (ind, pais)} - {ano})
                ponto = (ind, pais, alt[0]) if alt else None
            elif chave == "pais":
                alt = sorted({p for (_, i, p, a, _) in todos if (i, a) == (ind, ano)} - {pais})
                ponto = (ind, alt[0], ano) if alt else None
            else:
                alt = sorted({i for (_, i, p, a, _) in todos if (p, a) == (pais, ano)} - {ind})
                ponto = (alt[0], pais, ano) if alt else None
            if ponto is None:
                continue
            valor = h2._valor(todos, *ponto)
            if valor is None:
                continue
            saida.append(
                (nome, _trocar(texto, m, float(valor)), f"{m.group(0)} -> value of {ponto}")
            )
            break
    anos_citados = {str(c.get("year")) for c in cited if c.get("year")}
    for m in h2.ANO.finditer(texto):
        if m.group(1) in anos_citados:
            errado = str(int(m.group(1)) - 1)
            saida.append(
                (
                    "D7_ano_errado_na_frase",
                    texto[: m.start()] + errado + texto[m.end() :],
                    f"prose year {m.group(1)} -> {errado}",
                )
            )
            break
    return saida


def _fontes(state: dict) -> list:
    """What a prose number may come from: the same sources as the server rule (ADR 406)."""
    return [
        state.get("tool_call_results") or {},
        state.get("history_call_results") or [],
        [c.get("text") for c in (state.get("retrieved_chunks") or [])],
        state.get("raw_message") or "",
        getattr(state.get("rewritten"), "standalone_question", "") or "",
    ]


def conferir(antes: dict, texto: str, regua: str) -> dict:
    """The deterministic prose check on one text.

    `avaliacao`: the rule of the system under test as it measured C2 in H1c
    (`evals/numeros.py`, ADR 397; at 1a5247d it was not yet in the server).
    `servidor`: the server's own prose check (`verifier._conferir_a_prosa`, ADR 406
    and later), for the checkout it runs from.
    `inferida`: `avaliacao` plus the inferred-address check (ADR 450)."""
    if regua == "servidor":
        from src.agents import verifier

        rep = verifier._conferir_a_prosa({**antes, "final_answer": texto}, checked_count=0)
        sem = rep.prose_unsourced
    else:
        from evals import numeros

        sem = numeros.valores_sem_fonte(texto, numeros.numeros_da_fonte(_fontes(antes)))
    morada: list[str] = []
    if regua == "inferida":
        from src.agents import morada_inferida

        morada = morada_inferida.problemas(antes, texto)
    return {"detetado": bool(sem or morada), "sem_fonte": sem, "morada": morada}


def correr(caminhos: list[str], regua: str) -> dict:
    casos = []
    sem_texto = []
    for caminho in caminhos:
        with open(caminho, encoding="utf-8") as f:
            for linha in f:
                registo = json.loads(linha)
                if not h2.base_valida(registo):
                    continue
                capturado = registo["state"]
                sub = h2.submissao(capturado)
                texto = capturado.get("final_answer")
                if sub is None or not texto:
                    sem_texto.append(registo["id"])
                    continue
                antes = h2._antes_da_submissao(capturado)
                # The served values, as the reader saw them: the final state's citations.
                cited = capturado.get("cited_values") or sub.get("cited_values") or []
                res = antes["tool_call_results"]
                lista = [("OK0_sem_defeito", texto, "unchanged"), *variantes(texto, cited, res)]
                for nome, t, descricao in lista:
                    casos.append(
                        {"caso": registo["id"], "defeito": nome, "descricao": descricao, "texto": t}
                        | conferir(antes, t, regua)
                    )
    return {
        "casos": casos,
        "bases_sem_texto": sem_texto,
        "nao_aplicaveis": NAO_APLICAVEIS,
        "resumo": resumir(casos),
    }


def resumir(casos: list[dict]) -> dict:
    por_defeito: dict[str, Counter] = defaultdict(Counter)
    por_familia: dict[str, Counter] = defaultdict(Counter)
    for c in casos:
        por_defeito[c["defeito"]]["n"] += 1
        por_defeito[c["defeito"]]["detetados"] += c["detetado"]
        if c["defeito"] in TIPOS:
            por_familia[TIPOS[c["defeito"]]]["n"] += 1
            por_familia[TIPOS[c["defeito"]]]["detetados"] += c["detetado"]
    limpos = [c for c in casos if c["defeito"] == "OK0_sem_defeito"]
    defeituosos = [c for c in casos if c["defeito"] != "OK0_sem_defeito"]
    tp = sum(c["detetado"] for c in defeituosos)
    fp = sum(c["detetado"] for c in limpos)
    return {
        "por_defeito": {k: dict(v) for k, v in sorted(por_defeito.items())},
        "por_familia": {k: dict(v) for k, v in sorted(por_familia.items())},
        "tp": tp,
        "fn": len(defeituosos) - tp,
        "fp": fp,
        "tn": len(limpos) - fp,
        "precisao": tp / (tp + fp) if tp + fp else None,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("estados", nargs="+", help="JSONL files from h2_captura.py")
    p.add_argument("--out", required=True)
    p.add_argument("--regua", choices=["avaliacao", "servidor", "inferida"], default="avaliacao")
    args = p.parse_args()
    resultado = correr(args.estados, args.regua)
    resultado["regua"] = args.regua
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2)
    print(json.dumps(resultado["resumo"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
