"""
title: ESG-GPT
author: David Miguel Gomes Duarte
version: 0.9.0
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


# O rodapé é lido por quem não conhece o sistema: o júri, um orientador, um
# utilizador. Cada linha diz o que aconteceu aos NÚMEROS, que é a única coisa
# que o sistema promete — não o nome interno do estado (ADR 135).
#
# Segue a língua da RESPOSTA, que o servidor devolve em `locale` e que é
# detetada da pergunta (ADR 139/152). Estava fixo em português e aparecia por
# baixo de respostas inglesas e francesas.
#
# Quatro línguas, não as 47 que o servidor suporta: o catálogo do servidor é
# revisto, e encher isto de tradução automática daria um rodapé mal escrito a
# falar de fiabilidade. Fora destas, inglês.
#
# `completed` só ocorre com VERIFY_NUMBERS_ENABLED=false, que é a condição
# (2) da escada da §7.4. Em uso normal ninguém o vê.
_ETIQUETAS = {
    "en": {
        "verified": (
            "✅ **Numbers confirmed** — every value above came from World Bank data and was "
            "checked against that source."
        ),
        "answered_without_values": (
            "ℹ️ **No numbers** — this answer contains no World Bank values, so there is "
            "nothing confirmed against the source."
        ),
        "completed": (
            "ℹ️ **Checking disabled** — this answer was produced with automatic verification "
            "turned off (test mode). The numbers were not checked."
        ),
        "delivered_low_confidence": (
            "⚠️ **A number is missing** — the system could not retrieve one of the values "
            "from the source and left the gap rather than inventing it."
        ),
        "delivered_unverified_content": (
            "⚠️ **Numbers confirmed, text not** — the values came from World Bank data, but "
            "part of the surrounding explanation is the model's and has no source."
        ),
        "delivered_incomplete": (
            "⚠️ **Incomplete answer** — part of what you asked went unanswered."
        ),
        "pending": "❓ **Waiting for your choice** — answer the question above to continue.",
    },
    "pt": {
        "verified": (
            "✅ **Números confirmados** — todos os valores acima vieram dos dados do "
            "Banco Mundial e foram conferidos contra essa fonte."
        ),
        "answered_without_values": (
            "ℹ️ **Sem números** — esta resposta não contém valores do Banco Mundial, "
            "por isso não há nada confirmado contra a fonte."
        ),
        "completed": (
            "ℹ️ **Confirmação desligada** — esta resposta foi produzida com a verificação "
            "automática desativada (modo de teste). Os números não foram conferidos."
        ),
        "delivered_low_confidence": (
            "⚠️ **Falta um número** — o sistema não conseguiu ir buscar um dos valores à "
            "fonte e deixou o espaço por preencher, em vez de o inventar."
        ),
        "delivered_unverified_content": (
            "⚠️ **Números confirmados, texto não** — os valores vieram do Banco Mundial, "
            "mas parte da explicação à volta é do modelo e não tem fonte."
        ),
        "delivered_incomplete": (
            "⚠️ **Resposta incompleta** — parte do que perguntaste ficou por responder."
        ),
        "pending": "❓ **À espera da tua escolha** — responde à pergunta acima para continuar.",
    },
    "es": {
        "verified": (
            "✅ **Cifras confirmadas** — todos los valores anteriores provienen de datos del "
            "Banco Mundial y fueron cotejados con esa fuente."
        ),
        "answered_without_values": (
            "ℹ️ **Sin cifras** — esta respuesta no contiene valores del Banco Mundial, por lo "
            "que no hay nada cotejado con la fuente."
        ),
        "completed": (
            "ℹ️ **Verificación desactivada** — esta respuesta se generó con la verificación "
            "automática desactivada (modo de prueba). Las cifras no fueron cotejadas."
        ),
        "delivered_low_confidence": (
            "⚠️ **Falta una cifra** — el sistema no pudo obtener uno de los valores de la "
            "fuente y dejó el hueco en lugar de inventarlo."
        ),
        "delivered_unverified_content": (
            "⚠️ **Cifras confirmadas, texto no** — los valores provienen del Banco Mundial, "
            "pero parte de la explicación es del modelo y no tiene fuente."
        ),
        "delivered_incomplete": (
            "⚠️ **Respuesta incompleta** — parte de lo que preguntaste quedó sin responder."
        ),
        "pending": "❓ **Esperando tu elección** — responde a la pregunta anterior para continuar.",
    },
    "fr": {
        "verified": (
            "✅ **Chiffres confirmés** — toutes les valeurs ci-dessus proviennent des données "
            "de la Banque mondiale et ont été vérifiées auprès de cette source."
        ),
        "answered_without_values": (
            "ℹ️ **Aucun chiffre** — cette réponse ne contient aucune valeur de la Banque "
            "mondiale, il n'y a donc rien à vérifier auprès de la source."
        ),
        "completed": (
            "ℹ️ **Vérification désactivée** — cette réponse a été produite avec la "
            "vérification automatique désactivée (mode test). Les chiffres n'ont pas été "
            "vérifiés."
        ),
        "delivered_low_confidence": (
            "⚠️ **Un chiffre manque** — le système n'a pas pu récupérer une des valeurs "
            "auprès de la source et a laissé le vide plutôt que de l'inventer."
        ),
        "delivered_unverified_content": (
            "⚠️ **Chiffres confirmés, texte non** — les valeurs proviennent de la Banque "
            "mondiale, mais une partie de l'explication vient du modèle et n'a pas de source."
        ),
        "delivered_incomplete": (
            "⚠️ **Réponse incomplète** — une partie de votre question est restée sans réponse."
        ),
        "pending": (
            "❓ **En attente de votre choix** — répondez à la question ci-dessus pour continuer."
        ),
    },
}

# Um {vN} que sobra no texto é uma LACUNA deliberada: o modelo endereçou um
# valor, o servidor não o encontrou na fonte, e preferiu-se o espaço em
# branco ao número plausível. Mas "{v2}" não diz isso a ninguém — parece um
# erro de software. Substitui-se pela palavra, sem apagar a lacuna, que é o
# que a ADR 135 recusou fazer (ADR 137), e na língua da resposta (ADR 152).
_MARCADOR = re.compile(r"\{v\d+\}")
_LACUNA = {
    "en": "[value not available]",
    "pt": "[valor não disponível]",
    "es": "[valor no disponible]",
    "fr": "[valeur non disponible]",
}


def _lacuna(locale: str | None) -> str:
    return _LACUNA.get((locale or "en")[:2], _LACUNA["en"])


_SEM_NUMEROS_CHAVE = "answered_without_values"


def _etiqueta(status: str, locale: str | None) -> str:
    """A etiqueta do estado na língua da resposta, com inglês como recurso.

    Um estado desconhecido aparece em bruto, nunca omitido: esconder um
    estado novo esconderia do utilizador que algo mudou (ADR 134)."""
    tabela = _ETIQUETAS.get((locale or "en")[:2], _ETIQUETAS["en"])
    return tabela.get(status) or _ETIQUETAS["en"].get(status) or f"`{status}`"


def _render(data: dict, request_id: str) -> str:
    """A resposta já vem verificada e escrita pelo servidor — aqui só se
    acrescenta o que o utilizador precisa de ver: a clarificação pendente,
    o aviso de modo, e a linhagem por número."""
    status = data.get("status")

    clarification = data.get("clarification")
    if clarification:
        linhas = ["❓ " + (clarification.get("question") or "Preciso de uma clarificação.")]
        for opcao in clarification.get("options") or []:
            etiqueta = opcao.get("label") or opcao.get("value")
            linhas.append(f"- `{opcao.get('value')}` — {etiqueta}")
        linhas.append("")
        linhas.append("_Responde com uma das opções acima._")
        return "\n".join(linhas)

    locale = data.get("locale")
    partes = [_MARCADOR.sub(_lacuna(locale), data.get("answer") or "…")]

    # A linhagem NÃO é mostrada. O <details> que a escondia aparecia em bruto
    # (o OpenWebUI não renderiza HTML), e listá-la aberta enche a resposta de
    # uuids de snapshot que não dizem nada a quem lê. Continua no `lineage`
    # da resposta da API, no `answer_lineage` do checkpoint e no
    # `scripts/show_thread.py` — que é onde a auditoria a procura (ADR 136).
    linhagem = data.get("lineage") or []

    # Rede de segurança da ADR 135: o servidor já devolve
    # `answered_without_values`, mas o Pipe é colado à mão e pode ficar uma
    # versão atrás — e "todos os valores vieram do Banco Mundial" numa
    # resposta sem valores é errado de mais para depender disso.
    if status == "verified" and not linhagem:
        status = _SEM_NUMEROS_CHAVE
    partes.append(f"\n{_etiqueta(status, locale)}")
    return "\n".join(partes)


class Pipe:
    class Valves(BaseModel):
        backend_url: str = Field(
            default="http://host.docker.internal:8000",
            description="URL do FastAPI do ESG-GPT (rede interna do compose).",
        )
        timeout_seconds: float = Field(
            default=180.0,
            description="Uma pergunta derivada pode fazer 12 iterações — não é um lookup.",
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

    async def pipe(self, body: dict, __user__: dict) -> str:
        user_valves = __user__.get("valves") or self.UserValves()
        api_key = getattr(user_valves, "api_key", "")
        if not api_key:
            return (
                "⚠️ Falta configurar a tua API key. Vai a Definições → "
                "Functions → ESG-GPT → e cola a key que te foi dada (ADR 3, "
                "não há login federado — cada papel tem a sua key própria)."
            )

        tarefa = (body.get("metadata") or {}).get("task")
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
        thread_id = str(body.get("chat_id") or uuid.uuid4())[:64]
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
