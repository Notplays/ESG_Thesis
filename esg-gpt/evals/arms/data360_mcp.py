"""Braço 'estilo Data360 Chat': gpt-5-mini + o MCP oficial do Data360 + o prompt do próprio MCP.

O modelo decide as ferramentas, faz as contas que a pergunta pedir e escreve a resposta.
Nenhum cálculo, verificação ou resolução no servidor. Uma corrida por caso.

Exploratório, fora das hipóteses (resultados da tese em 1a5247d); leitura em
docs/thesis/resultados_fase7_H1.md. Corre num venv próprio, porque o data360-mcp (ramo dev 355e8a7,
fastmcp>=3.4.3,<4) não entra no uv.lock. Saídas em evals/runs/fase7/data360/ (ignorado pelo git).

    EMPURRAO=1 SO_IDS=HD-04,HD-07 <venv>/bin/python evals/arms/data360_mcp.py <saida.json>
"""

import asyncio
import json
import os
import pathlib
import sys
import time

import dotenv
import openai
import yaml

os.environ.setdefault("DATA360_API_BASE_URL", "https://data360api.worldbank.org")
from data360.mcp_server import mcp
from data360.mcp_server.prompts import SYSTEM_PROMPT
from fastmcp import Client

ROOT = pathlib.Path(__file__).resolve().parents[2]  # raiz do esg-gpt
dotenv.load_dotenv(ROOT / ".env")
OA = openai.AsyncOpenAI(
    base_url=os.environ["AZURE_FOUNDRY_ENDPOINT"],
    api_key=os.environ["AZURE_FOUNDRY_API_KEY"],
    max_retries=4,
)
MODEL = os.environ["AZURE_FOUNDRY_EVAL_DEPLOYMENT"]
MAX_ITER, MAX_TOOL_CHARS = 16, 40000
SYSTEM = SYSTEM_PROMPT + "\n\nToday's date is 2026-12-10."


def casos():
    sub = yaml.safe_load((ROOT / "evals/subconjuntos_fase7.yaml").read_text())["derivadas_H1b"]
    out = []
    for ds, ids in sub.items():
        por_id = {
            c["id"]: c
            for c in yaml.safe_load((ROOT / f"evals/{ds}_dataset.yaml").read_text())["cases"]
        }
        out += [(ds, por_id[i]) for i in ids]
    return out


EMPURRAO = os.environ.get("EMPURRAO") == "1"
SO_IDS = set(filter(None, os.environ.get("SO_IDS", "").split(",")))
DADOS = {
    "data360_get_data",
    "data360_summarize_data",
    "data360_compare_countries",
    "data360_rank_countries",
}


def nomes_dos_indicadores(caso):
    import httpx

    codigos = [caso.get("indicator_code"), *(caso.get("inputs") or {})]
    nomes = []
    for c in [x for x in codigos if x]:
        try:
            r = httpx.get(
                f"https://api.worldbank.org/v2/indicator/{c}?format=json", timeout=20
            ).json()
            nomes.append(r[1][0]["name"])
        except Exception as e:  # noqa: BLE001 — sem nome, a clarificação recusa ("None of these")
            print(f"nome do indicador {c} indisponível: {e}", file=sys.stderr)
    return nomes


def escolher(opcoes, nomes):
    """Como o arnês do ESG-GPT (ADR 182): a opção do indicador declarado no caso, ou recusa."""
    import difflib

    melhor, nota = None, 0.0
    for o in opcoes or []:
        if any(k in o.lower() for k in ("specify", "custom", "other")):
            continue
        for n in nomes:
            r = difflib.SequenceMatcher(None, o.lower(), n.lower()).ratio()
            if r > nota:
                melhor, nota = o, r
    return (
        (melhor, round(nota, 2)) if melhor and nota >= 0.45 else ("None of these", round(nota, 2))
    )


async def correr(cli, tools, pergunta, nomes=()):
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": pergunta}]
    chamadas, clarificacoes, textos, tok_in, tok_out = [], [], [], 0, 0
    empurrado = False
    desde = 0  # índice da primeira chamada depois da última fala do utilizador
    for _ in range(MAX_ITER):
        r = await OA.chat.completions.create(
            model=MODEL, messages=msgs, tools=tools, reasoning_effort="minimal"
        )
        tok_in += r.usage.prompt_tokens
        tok_out += r.usage.completion_tokens
        m = r.choices[0].message
        if m.content:
            textos.append(m.content)
        if not m.tool_calls:
            recentes = chamadas[desde:]
            pedidos = [c for c in recentes if c["tool"] == "data360_interactive_choices"]
            tem_dados = any(
                c["tool"] in DADOS and not c["output"].startswith("error") for c in recentes
            )
            if pedidos and not tem_dados and len(clarificacoes) < 2:
                args = pedidos[-1]["args"] if isinstance(pedidos[-1]["args"], dict) else {}
                escolha, nota = escolher(args.get("options"), nomes)
                clarificacoes.append(
                    {
                        "prompt": args.get("prompt"),
                        "options": args.get("options"),
                        "escolha": escolha,
                        "nota": nota,
                    }
                )
                msgs.append({"role": "assistant", "content": m.content or ""})
                msgs.append({"role": "user", "content": escolha})
                textos, desde = [], len(chamadas)
                continue
            if not chamadas and EMPURRAO and not empurrado:
                empurrado = True
                msgs.append({"role": "assistant", "content": m.content or ""})
                msgs.append({"role": "user", "content": "Continue."})
                textos = []
                continue
            return "\n\n".join(textos), chamadas, clarificacoes, tok_in, tok_out, False
        msgs.append(
            {
                "role": "assistant",
                "content": m.content,
                "tool_calls": [tc.model_dump() for tc in m.tool_calls],
            }
        )
        for tc in m.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
                res = await cli.call_tool(tc.function.name, args, raise_on_error=False)
                txt = "\n".join(getattr(c, "text", "") for c in res.content)
            except Exception as e:  # noqa: BLE001
                args, txt = tc.function.arguments, f"error: {e}"
            chamadas.append(
                {"tool": tc.function.name, "args": args, "output": txt[:MAX_TOOL_CHARS]}
            )
            msgs.append({"role": "tool", "tool_call_id": tc.id, "content": txt[:MAX_TOOL_CHARS]})
    return "\n\n".join(textos), chamadas, clarificacoes, tok_in, tok_out, True


async def main(out):
    res = []
    async with Client(mcp) as cli:
        tools = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": (t.description or "")[:1024],
                    "parameters": t.inputSchema,
                },
            }
            for t in await cli.list_tools()
        ]
        print("tools", [t["function"]["name"] for t in tools], flush=True)
        for ds, c in casos():
            if SO_IDS and c["id"] not in SO_IDS:
                continue
            t0 = time.time()
            try:
                resp, chamadas, clar, ti, to, esgotou = await correr(
                    cli, tools, c["question"], nomes_dos_indicadores(c)
                )
                erro = None
            except Exception as e:  # noqa: BLE001
                resp, chamadas, clar, ti, to, esgotou, erro = "", [], [], 0, 0, False, repr(e)[:300]
            res.append(
                {
                    "dataset": ds,
                    "id": c["id"],
                    "pergunta": c["question"],
                    "resposta": resp,
                    "chamadas": chamadas,
                    "clarificacoes": clar,
                    "tokens_in": ti,
                    "tokens_out": to,
                    "segundos": round(time.time() - t0, 1),
                    "esgotou": esgotou,
                    "erro": erro,
                }
            )
            out.write_text(json.dumps(res, ensure_ascii=False, indent=1))
            print(
                c["id"],
                f"{time.time() - t0:.0f}s",
                len(chamadas),
                "chamadas",
                len(clar),
                "clarif",
                "ERRO" if erro else "",
                (resp or "")[:90].replace("\n", " "),
                flush=True,
            )


if __name__ == "__main__":
    asyncio.run(main(pathlib.Path(sys.argv[1])))
