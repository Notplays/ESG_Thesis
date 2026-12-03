"""O que foi REALMENTE enviado ao modelo num turno, a partir do checkpoint.

Olhar para as tabelas `checkpoints`/`checkpoint_blobs` não responde à
pergunta "o que é que o modelo viu": a maior parte do que lá está é
contabilidade do LangGraph (`versions_seen`, `channel_versions`), e o único
canal cujo conteúdo chega ao modelo — `messages` — está serializado em
msgpack num blob à parte.

Este script lê o checkpoint pela API do próprio checkpointer e imprime a
conversa como a API do modelo a recebeu, mais os campos que ficaram só do
lado do servidor. É a ferramenta que faltava para auditar um turno sem o
repetir (ADR 131).

Uso: uv run --env-file .env python -m scripts.show_thread <thread_id> [--full]
"""

import argparse
import asyncio
import json

from src.tools.checkpointer import get_checkpointer

# Estes nunca saem do servidor: o modelo recebe uma cópia podada dos
# resultados (orchestrator._without_server_only_keys) e não vê mais nada.
SERVER_SIDE = (
    "tool_call_results",
    "cited_values",
    "verification",
    "answer_lineage",
    "resolved_indicator_codes",
    "tool_call_signatures",
    "status",
    "fallback_level",
    "terminal_reason",
    "iteration_count",
)


def _corta(valor, n: int, completo: bool) -> str:
    texto = valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False, default=str)
    if completo or len(texto) <= n:
        return texto
    return texto[:n] + f"… (+{len(texto) - n} chars)"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("thread_id", help="the checkpoint key: <user_id>:<thread_id> (ADR 393)")
    parser.add_argument("--full", action="store_true", help="Sem truncar.")
    args = parser.parse_args()

    checkpointer = await get_checkpointer()
    tupla = await checkpointer.aget_tuple({"configurable": {"thread_id": args.thread_id}})
    if tupla is None:
        print(f"Sem checkpoint para thread_id={args.thread_id!r}")
        return

    estado = tupla.checkpoint["channel_values"]
    n = 10_000 if args.full else 200

    print("=" * 78)
    print("O QUE O MODELO RECEBEU  (canal `messages`, formato da API de chat)")
    print("=" * 78)
    for i, m in enumerate(estado.get("messages") or []):
        papel = m.get("role", "?")
        if m.get("tool_calls"):
            for tc in m["tool_calls"]:
                fn = tc["function"]
                print(f"[{i}] assistant -> {fn['name']}({_corta(fn['arguments'], n, args.full)})")
        else:
            print(f"[{i}] {papel:9s} :: {_corta(m.get('content') or '', n, args.full)}")

    print()
    print("=" * 78)
    print("O QUE FICOU SÓ NO SERVIDOR  (o modelo nunca viu isto)")
    print("=" * 78)
    for campo in SERVER_SIDE:
        if campo in estado and estado[campo] not in (None, [], {}, ""):
            print(f"{campo:26s}: {_corta(estado[campo], n, args.full)}")

    print()
    print(f"(checkpoint {tupla.config['configurable'].get('checkpoint_id')})")


if __name__ == "__main__":
    asyncio.run(main())
