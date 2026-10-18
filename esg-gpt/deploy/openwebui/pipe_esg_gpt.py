"""
title: ESG-GPT
author: David Miguel Gomes Duarte
version: 1.0.0
requirements: httpx
"""

# Proposta §5.3 e §4 (ADR 3 e ADR 132, docs/decisions.md).
#
# Reencaminha a mensagem EM BRUTO para /v1/chat — o ponto de entrada do
# grafo. A v0.1.0 fazia parsing por regex de "INDICATOR_CODE COUNTRY_CODE
# [ANO]" e falava com /v1/lookup, um endpoint da Fase 1 que recebia códigos
# já resolvidos. Consequência: pela interface, o grafo era inalcançável —
# sem Contextualizador, sem verificação, sem linhagem, sem RAG (ADR 132).
#
# thread_id: o `chat_id` do OpenWebUI, para o checkpoint do LangGraph
# reencontrar a conversa. É o que torna o multi-turno possível: sem ele,
# cada pergunta começaria do zero e o Contextualizador não teria o que
# reescrever.
#
# history_window: os últimos N turnos, limitados por caracteres. Alimenta
# SÓ o Contextualizador (invariante #5) — o ciclo de tool-calling nunca vê
# histórico, só a pergunta autónoma que dele resulta.
#
# Networking: backend_url usa host.docker.internal porque o FastAPI corre
# como processo do host em dev (make dev), não como serviço do compose.
# Três coisas foram precisas, feitas ao nível do compose: uvicorn --host
# 0.0.0.0, extra_hosts fixado no gateway real da rede do compose (não o
# valor mágico "host-gateway", que resolvia para a bridge errada), e uma
# regra ufw a limitar o acesso a essa subnet.
#
# Auth (ADR 3): cada API key é gerada pelo autor e entregue por papel
# (user/jury/reviewer/experimenter) fora de banda. Cada utilizador do
# OpenWebUI cola a sua nas Valves PESSOAIS desta função (Definições →
# Functions → ícone de engrenagem), não nas de administrador — o OpenWebUI
# resolve as UserValves de quem chama automaticamente (verificado contra a
# 0.6.30: open_webui/functions.py, get_function_params →
# Functions.get_user_valves_by_id_and_user_id), pelo que o pipe nunca
# mantém um mapa utilizador→key.

import re
import uuid
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, Field

# O /v1/chat aceita 4000 caracteres por mensagem e valida a janela na
# fronteira; cortar aqui evita um 422 por algo que o utilizador não
# controla (o tamanho do seu próprio histórico).
# O OpenWebUI usa o modelo escolhido para tarefas SUAS — gerar o título do
# chat, etiquetas e sugestões de seguimento — e marca-as em
# metadata.task (verificado na 0.6.30: routers/tasks.py). Medido: por cada
# mensagem do utilizador chegavam QUATRO pedidos ao grafo, três deles
# internos, cada um a atravessar o ciclo completo em ~20s (ADR 148).
#
# Tratadas aqui, sem tocar no backend. Não é só poupança: os prompts
# internos ("### Task: Generate a concise, 3-5 word title...") entravam no
# question_trace e no audit_log como se fossem perguntas de utilizador, e a
# distribuição de estados da §7.2 ficava com três quartos de ruído.
_TAREFAS_LOCAIS = {
    "title_generation": '{"title": "Indicadores ESG"}',
    "tags_generation": '{"tags": ["ESG", "World Bank"]}',
    # Vazio de propósito: sugerir seguimentos exigiria saber o que o sistema
    # pode responder a seguir, e isso é decisão do grafo — que já devolve
    # `suggested_follow_ups` na sua própria resposta.
    "follow_up_generation": '{"follow_ups": []}',
}

MAX_MESSAGE_CHARS = 4000
MAX_HISTORY_TURNS = 6
MAX_HISTORY_CHARS = 6000


def _history_window(messages: list[dict], *, agora: datetime | None = None) -> list[dict]:
    """Os últimos turnos completos, do mais recente para trás, dentro do
    limite de caracteres. Exclui a mensagem atual, que vai em `message`.

    Cada turno leva `timestamp` porque o contrato `Turn` (ADR 113) o exige e
    a fronteira devolve 422 sem ele. O OpenWebUI não expõe a hora por
    mensagem no corpo do pedido, por isso usa-se a hora do pedido: serve para
    ordenar, que é para o que o Contextualizador o usa, e não se inventa uma
    precisão que não existe."""
    carimbo = (agora or datetime.now(UTC)).isoformat()
    janela: list[dict] = []
    total = 0
    for m in reversed(messages[:-1]):
        papel, conteudo = m.get("role"), (m.get("content") or "")
        if papel not in ("user", "assistant") or not conteudo:
            continue
        if total + len(conteudo) > MAX_HISTORY_CHARS or len(janela) >= MAX_HISTORY_TURNS:
            break
        janela.append({"role": papel, "content": conteudo, "timestamp": carimbo})
        total += len(conteudo)
    return list(reversed(janela))


# O rodapé e o rótulo de lacuna vêm JÁ TRADUZIDOS do servidor
# (`status_note`, `gap_label`), na língua da pergunta. Estiveram fixos em
# português e depois em quatro línguas escritas aqui; agora são as 47 do
# catálogo, que é revisto e testado — este ficheiro é colado à mão numa base
# de dados e não é sítio para uma tabela de traduções (ADR 153).
# TEM de casar com `value_refs.MARCADOR_NA_RESPOSTA` do servidor (ADR 240).
# Era `\{v\d+\}`, mais estreita, e um `{v_year}` que o modelo escrevesse e não
# citasse chegava LITERAL ao ecrã — observado em uso real. Este ficheiro é
# colado à mão numa base de dados e não pode importar do servidor; a duplicação
# é consciente, e é por isso que está escrita aqui.
_MARCADOR = re.compile(r"\{[A-Za-z][A-Za-z0-9_]*\}")


def _render(data: dict, request_id: str) -> str:
    """A resposta já vem verificada e escrita pelo servidor — aqui só se
    acrescenta o que o utilizador precisa de ver: a clarificação pendente,
    o aviso de modo, e a linhagem por número."""
    status = data.get("status")

    clarification = data.get("clarification")
    if clarification:
        # `prompt` e `hint` vêm traduzidos do servidor, como o rodapé: estiveram
        # fixos em português e uma clarificação noutra língua saía com as opções
        # traduzidas e a moldura não (ADR 226).
        linhas = ["❓ " + (clarification.get("prompt") or "Preciso de esclarecer uma coisa.")]
        for opcao in clarification.get("options") or []:
            etiqueta = opcao.get("label") or opcao.get("value")
            linhas.append(f"- `{opcao.get('value')}` — {etiqueta}")
        linhas.append("")
        linhas.append(f"_{clarification.get('hint') or 'Responde com uma das opções acima.'}_")
        return "\n".join(linhas)

    # Um {vN} que sobra é uma LACUNA deliberada: o servidor preferiu o espaço
    # em branco ao número plausível. Mas "{v2}" parece um erro de software a
    # quem lê, e apagá-lo seria o oposto do princípio (ADR 137).
    partes = [_MARCADOR.sub(data.get("gap_label") or "[—]", data.get("answer") or "…")]

    # A linhagem NÃO é mostrada. O <details> que a escondia aparecia em bruto
    # (o OpenWebUI não renderiza HTML), e listá-la aberta enche a resposta de
    # uuids de snapshot que não dizem nada a quem lê. Continua no `lineage`
    # da resposta da API, no `answer_lineage` do checkpoint e no
    # `scripts/show_thread.py` — que é onde a auditoria a procura (ADR 136).

    # Um estado sem frase no catálogo aparece em bruto, nunca omitido:
    # esconder um estado novo esconderia do utilizador que algo mudou.
    partes.append(f"\n{data.get('status_note') or f'`{status}`'}")
    return "\n".join(partes)


class Pipe:
    class Valves(BaseModel):
        backend_url: str = Field(
            default="http://host.docker.internal:8000",
            description="URL do FastAPI do ESG-GPT (rede interna do compose).",
        )
        timeout_seconds: float = Field(
            default=420.0,
            description=(
                "Uma pergunta com vários pedidos pode fazer 40 iterações, cada uma "
                "uma chamada ao modelo — não é um lookup. Era 180s, e o cliente "
                "deitava fora turnos que o servidor tinha terminado (ADR 236)."
            ),
        )

    class UserValves(BaseModel):
        api_key: str = Field(
            default="",
            description="A tua API key do ESG-GPT (pedida ao autor da tese — ADR 3).",
        )

    def __init__(self):
        self.valves = self.Valves()
        # Threads à espera de resposta a uma clarificação. O /v1/chat exige
        # que um pedido traga `message` OU `resume`, nunca os dois, e é o
        # cliente que sabe qual é o caso. Em memória de propósito: se se
        # perder num reinício, a mensagem seguinte vai como `message` e
        # começa um turno novo — o utilizador repete a pergunta, não fica
        # preso.
        self._awaiting: set[str] = set()

    # `__chat_id__` e `__task__` vêm como PARÂMETROS, não dentro do `body`:
    # o OpenWebUI faz `metadata = form_data.pop("metadata", {})` antes de chamar
    # o pipe, e só depois distribui os seus campos como argumentos nomeados
    # (open_webui/functions.py). Ler `body["chat_id"]` e `body["metadata"]`
    # devolvia sempre vazio, com duas consequências medidas em uso real a
    # 2026-10-12:
    #
    # - cada mensagem gerava um `thread_id` novo pelo `uuid4()` de reserva, pelo
    #   que NENHUMA clarificação foi alguma vez retomada — o grafo interrompido
    #   ficava órfão no checkpointer até ao TTL, e a conversa continuava só
    #   porque a janela de histórico viaja à parte;
    # - a deteção de tarefas internas nunca disparava: 46 corridas completas do
    #   grafo gastas a responder a pedidos de título e de seguimentos do próprio
    #   OpenWebUI.
    async def pipe(
        self,
        body: dict,
        __user__: dict,
        __chat_id__: str | None = None,
        __task__: str | None = None,
    ) -> str:
        user_valves = __user__.get("valves") or self.UserValves()
        api_key = getattr(user_valves, "api_key", "")
        if not api_key:
            return (
                "⚠️ Falta configurar a tua API key. Vai a Definições → "
                "Functions → ESG-GPT → e cola a key que te foi dada (ADR 3, "
                "não há login federado — cada papel tem a sua key própria)."
            )

        tarefa = __task__ or (body.get("metadata") or {}).get("task")
        if tarefa:
            # Uma tarefa interna do OpenWebUI, não uma pergunta. Responder
            # localmente evita três turnos do grafo por mensagem.
            return _TAREFAS_LOCAIS.get(str(tarefa), "")

        mensagens = body.get("messages") or []
        if not mensagens:
            return "⚠️ Mensagem vazia."
        pergunta = (mensagens[-1].get("content") or "").strip()[:MAX_MESSAGE_CHARS]
        if not pergunta:
            return "⚠️ Mensagem vazia."

        # O chat_id do OpenWebUI é o que liga os turnos ao checkpoint. Sem
        # ele cada pergunta seria uma conversa nova.
        thread_id = str(__chat_id__ or body.get("chat_id") or uuid.uuid4())[:64]
        request_id = str(uuid.uuid4())

        if thread_id in self._awaiting:
            payload = {"thread_id": thread_id, "resume": pergunta[:256]}
        else:
            payload = {
                "thread_id": thread_id,
                "message": pergunta,
                "history_window": _history_window(mensagens) or None,
            }

        try:
            async with httpx.AsyncClient(timeout=self.valves.timeout_seconds) as client:
                resp = await client.post(
                    f"{self.valves.backend_url}/v1/chat",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "X-Request-ID": request_id,
                    },
                )
        except httpx.TimeoutException:
            return (
                "⏳ O backend demorou demasiado. Uma pergunta derivada pode "
                "precisar de várias iterações — tenta reformular de forma mais simples."
            )
        except httpx.RequestError as exc:
            return f"❌ Não consegui alcançar o backend ESG-GPT ({self.valves.backend_url}): {exc}"

        if resp.status_code == 401:
            return (
                "❌ API key inválida — confirma o valor nas tuas Definições → Functions → ESG-GPT."
            )
        if resp.status_code == 429:
            return "⏳ Demasiados pedidos — espera um pouco (rate limit, §5.3)."
        if resp.status_code != 200:
            return f"❌ Erro do backend ({resp.status_code}): {resp.text[:400]}"

        data = resp.json()
        if data.get("clarification"):
            self._awaiting.add(thread_id)
        else:
            self._awaiting.discard(thread_id)
        return _render(data, request_id)
