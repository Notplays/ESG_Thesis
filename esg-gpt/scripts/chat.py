"""Cliente de terminal para o /v1/chat — testar o sistema sem browser.

PORQUE EXISTE. A interface do OpenWebUI carrega 79MB em 420 ficheiros, e por um
túnel SSH isso leva minutos. Mas quase nada do que há para testar é da interface:
o que interessa é o que o grafo faz, e isso vê-se melhor aqui — com o
`thread_id`, o estado e a linhagem à vista, que a interface esconde.

E exercita o caminho que a interface não estava a exercitar: mantém o MESMO
`thread_id` entre mensagens, pelo que uma clarificação é retomada de verdade
(ADR 223) em vez de começar uma conversa nova a cada pergunta.

    uv run --env-file .env python scripts/chat.py
    uv run --env-file .env python scripts/chat.py --thread <id>   # continuar
    uv run --env-file .env python scripts/chat.py -q "pergunta"   # uma só

Dentro da sessão: Ctrl-D ou `/sair` termina, `/novo` começa outra conversa.
"""

import argparse
import asyncio
import os
import sys
import uuid

import httpx

# The API container is published on the compose bridge gateway (ADR 401), not localhost.
BACKEND = os.environ.get("ESG_GPT_URL", "http://172.28.0.1:8000")
TIMEOUT = 180.0


def _mostrar(dados: dict) -> bool:
    """Escreve a resposta. Devolve True se ficou uma clarificação pendente."""
    if clarificacao := dados.get("clarification"):
        print(f"\n  ❓ {clarificacao.get('question') or 'Preciso de uma clarificação.'}")
        for opcao in clarificacao.get("options") or []:
            print(f"     {opcao.get('value'):<24} {opcao.get('label') or ''}")
        print("\n  (responde com o VALOR exacto — é comparação literal, não interpretação)")
        return True

    print(f"\n  {dados.get('answer') or '(sem resposta)'}")
    if nota := dados.get("status_note"):
        print(f"\n  {nota}")
    print(f"\n  estado: {dados.get('status')}", end="")
    if linhagem := dados.get("lineage"):
        print(f" · {len(linhagem)} número(s) com proveniência:")
        for entrada in linhagem:
            # A linhagem NÃO carrega país nem ano: identifica a ORIGEM do número
            # (que ferramenta, que snapshot) e não o ponto de dados. O endereço
            # do ponto está em `cited_values`, do lado do servidor.
            marca = "✓" if entrada.get("verified") else "·"
            calculado = f" ← {entrada['computed_by']}" if entrada.get("computed_by") else ""
            print(
                f"     {marca} {entrada.get('value')} · {entrada.get('tool_name') or '—'}"
                f" · {entrada.get('role') or 'esg'}{calculado}"
            )
    else:
        print()
    return False


async def _enviar(cliente: httpx.AsyncClient, chave: str, corpo: dict) -> dict | None:
    try:
        resposta = await cliente.post(
            f"{BACKEND}/v1/chat",
            json=corpo,
            headers={"Authorization": f"Bearer {chave}", "X-Request-ID": str(uuid.uuid4())},
        )
    except httpx.TimeoutException:
        print(f"\n  ⏳ sem resposta em {TIMEOUT:.0f}s")
        return None
    except httpx.RequestError as exc:
        print(f"\n  ❌ backend inalcançável em {BACKEND}: {exc}")
        print("     (a API corre fora do compose — `make dev` numa outra consola)")
        return None
    if resposta.status_code != 200:
        print(f"\n  ❌ {resposta.status_code}: {resposta.text[:300]}")
        return None
    return resposta.json()


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", help="continuar uma conversa existente")
    parser.add_argument("-q", "--question", help="uma pergunta só, sem sessão interativa")
    args = parser.parse_args()

    chave = os.environ.get("API_KEY_USER")
    if not chave:
        print("falta API_KEY_USER — corre com `uv run --env-file .env`", file=sys.stderr)
        return 1

    thread_id = args.thread or str(uuid.uuid4())
    # A pendência é do CLIENTE, como no Pipe: o /v1/chat exige `message` OU
    # `resume`, e só quem viu a resposta anterior sabe qual é o caso.
    pendente = False
    print(f"ESG-GPT · {BACKEND} · thread {thread_id}")

    async with httpx.AsyncClient(timeout=TIMEOUT) as cliente:
        while True:
            if args.question:
                pergunta = args.question
            else:
                try:
                    pergunta = input("\n> ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return 0
                if not pergunta:
                    continue
                if pergunta in ("/sair", "/quit"):
                    return 0
                if pergunta == "/novo":
                    thread_id, pendente = str(uuid.uuid4()), False
                    print(f"  thread {thread_id}")
                    continue

            corpo = (
                {"thread_id": thread_id, "resume": pergunta[:256]}
                if pendente
                else {"thread_id": thread_id, "message": pergunta}
            )
            print("  ...", end="", flush=True)
            dados = await _enviar(cliente, chave, corpo)
            print("\r   \r", end="")
            if dados is not None:
                pendente = _mostrar(dados)
            if args.question:
                return 0 if dados is not None else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
