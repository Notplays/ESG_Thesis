"""Executa os casos do golden dataset e avalia as asserções do vocabulário.

Duas metades, deliberadamente separadas: `executar_caso` fala com o sistema e
devolve OBSERVAÇÕES; `avaliar` compara observações com asserções e é uma função
pura, testável sem um único LLM. A separação é o que permite testar o avaliador
— a parte onde um erro silencioso mediria a coisa errada.

O turno é conduzido pelos construtores de estado da própria API
(`src/api/chat.py`), e não por um dicionário montado aqui. Os scripts de medição
desta tese montavam-no à mão e isso é uma fonte de deriva: um campo novo no
estado passa a existir em produção e não na avaliação. Aqui só falta o HTTP e a
autenticação.

O que é OBSERVADO vem do servidor, nunca do modelo: o `question_trace` (regime,
ferramentas, estado, a reescrita do Contextualizador), o estado final, e a
`analysis_queue`. As asserções que não têm fonte no servidor estão declaradas
como `judged` no dataset e este módulo NÃO as avalia — devolve-as como
julgamento pendente, que é diferente de passar.
"""

import math
import re
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from langgraph.types import Command
from sqlalchemy import select

from evals.numeros import bate_arredondado, numeros_com_casas, numeros_da_fonte, numeros_em
from src.agents import clarification, verifier
from src.agents.graph import RECURSION_LIMIT, build_graph
from src.api import chat
from src.api.db import get_session_factory
from src.api.logging_config import set_trace_id
from src.models.contracts import Turn
from src.models.db import AnalysisQueueEntry, AuditLog, QuestionTrace

MARCADOR = re.compile(r"\{[vl]\d+\}")

# As ferramentas que vão buscar substância ao mundo. Resolver, listar regiões
# ou explicar uma resposta anterior não contam: não trazem dados novos.
_FERRAMENTAS_DE_DADOS = frozenset(
    {
        "fetch_indicator_data",
        "fetch_indicator_survey",
        "fetch_denominator",
        "run_analysis",
        "search_esg_documents",
        "compare_indicator_coverage",
    }
)


def documentos_de(chunks: list) -> set[str]:
    """Os ficheiros de onde os excertos vieram.

    Puro e exportado para ser testável: a primeira versão lia `chunk["source_file"]`
    e o `source_file` vive dentro de `metadata` (`RankedChunk.metadata`), pelo que
    devolvia sempre um conjunto VAZIO — e o arnês reportou as DEZ interpretativas
    como "nenhum documento recuperado" (ADR 182). Um observador errado é pior do
    que nenhum: acusa o sistema de um defeito que é do medidor, e eu quase o
    reportei como tal."""
    ficheiros = set()
    for chunk in chunks or []:
        metadados = chunk.get("metadata") if isinstance(chunk, dict) else None
        if not isinstance(metadados, dict):
            continue
        if ficheiro := metadados.get("source_file"):
            ficheiros.add(ficheiro)
    return ficheiros


@dataclass
class Turno:
    """O que se observou de UM turno."""

    status: str | None = None
    regime: str | None = None
    locale: str | None = None
    clarification: bool = False
    tool_calls: int = 0
    tools: list[str] = field(default_factory=list)
    standalone: str | None = None


@dataclass
class Observacao:
    """Tudo o que o servidor diz sobre um caso, depois de correr."""

    id: str
    turnos: list[Turno] = field(default_factory=list)
    status: str | None = None
    regime: str | None = None
    tools: list[str] = field(default_factory=list)
    campos_citados: list[str] = field(default_factory=list)
    valores_citados: list[float] = field(default_factory=list)
    citacoes: list[dict] = field(default_factory=list)
    # O placeholder que a resposta ELEGE numa pergunta "qual deles" (ADR 266).
    # Observado e não derivado: o sentido do extremo depende da operação, logo
    # nenhuma regra sobre os valores citados identifica o vencedor.
    selecao: str | None = None
    idas_ao_modelo: int = 0
    # O `terminal_reason` do último turno, quando houve um. Registado para a
    # avaria do SISTEMA aparecer com o seu nome em vez de só como um `status`
    # degradado: um `llm_api_error` é quase sempre um bug nosso e tem de se ler
    # no artefacto (ADR 269).
    motivo_terminal: str | None = None
    recusas: list[dict] = field(default_factory=list)
    marcadores_por_preencher: int = 0
    verificados: int = 0
    governam: int = 0
    nao_resolvidos: int = 0
    # Os veredictos ESTRUTURAIS da H1b e da H1c: o servidor a comparar dois registos
    # seus, sem vocabulário por língua e sem um LLM a julgar.
    #
    # Observados porque sem eles a métrica da H1b SOBRESTIMA a aritmética do
    # modelo. Medido no D-06 com o sandbox desligado: ele calculou 29.651412,
    # exactamente o valor esperado, e escreveu "a África do Sul produziu 29.651
    # pontos percentuais" — a África do Sul produziu 85.0, e 29.65 é a
    # DIFERENÇA. Pontuar só o número conta isto como acerto, e para quem lê a
    # resposta é falsa.
    frases_sinalizadas: dict[str, int] = field(default_factory=dict)
    out_of_scope: list = field(default_factory=list)
    todas_as_intencoes_fora: bool = False
    unservable: list = field(default_factory=list)
    uncovered: list = field(default_factory=list)
    unmatched: list = field(default_factory=list)
    # TODAS as clarificações do turno, por ordem. Guardar só uma era ficar com a
    # última: o Q-04 oferece uma ambiguidade de país e depois uma confirmação de
    # contexto, e a asserção falhava por ler a segunda (ADR 182).
    clarification_types: list[str] = field(default_factory=list)
    analysis_queue_reason: str | None = None
    documentos: set[str] = field(default_factory=set)
    buscas: int = 0
    status_note: str | None = None
    resposta: str = ""
    erro: str | None = None
    traceback: str | None = None
    # Um 429 do provider não é um defeito do sistema, e contá-lo como falha
    # SUBESTIMA o sistema numa tese. Observado na primeira corrida completa
    # (ADR 182): 15 de 20 casos saíram `degraded` com HTTP 429 por trás, por a
    # pausa entre casos ser curta. Fica separado e não entra no denominador.
    limitado_pelo_provider: bool = False
    # A API do Banco Mundial esteve inalcançável neste turno (ADR 244).
    fonte_indisponivel: bool = False
    # O que o arnês respondeu a cada clarificação, para a corrida ser legível:
    # uma recusa e uma escolha levam a respostas diferentes e ambas são válidas.
    escolhas: list[str] = field(default_factory=list)
    # Este braço não produz citações POR DESENHO, logo o número só existe na
    # prosa — é o caso da condição (1) da escada da §7.4, o modelo isolado.
    # Explícito e nunca inferido da ausência de citações: na condição (3) uma
    # resposta sem citações com dígitos no texto é o defeito da citação
    # decorativa, e ler a prosa ali premiava exactamente o que se quer apanhar.
    # --- custo, que a §7.2 pede ao lado de cada número de qualidade --------
    #
    # Faltava, e sem isto metade das métricas da H1 e da H2a não existia: a
    # proposta reporta "latência p50/p95 e tokens" em TODAS as condições, e a
    # pergunta que a H2a faz — a seletividade compensa? — é inteiramente sobre
    # custo nas perguntas factuais.
    #
    # A latência é o tempo de RESPOSTA do grafo, somado sobre os turnos do caso,
    # sem a pausa entre casos (essa é do arnês, não do sistema). Inclui as
    # repetições do cliente do LLM em falhas transitórias, que são ruído do
    # fornecedor e não do sistema — os casos que acabam em 429 já saem do
    # denominador por `limitado_pelo_provider`, mas um 429 recuperado à segunda
    # tentativa fica aqui dentro e é por isso que a mediana vale mais do que a
    # média.
    latencia_s: float = 0.0
    # --- rastreabilidade, para a tese (ADR 363) ------------------------------
    # Um `trace_id` por turno liga o caso à auditoria no Postgres (question_trace,
    # audit_log); as versões dos prompts dizem com que prompts correu.
    trace_ids: list[str] = field(default_factory=list)
    prompt_versions: dict[str, str] = field(default_factory=dict)
    # A fundamentação de cada turno (a groundedness da H3): pontuação, quantas
    # frases, quantas sem suporte — ou porque não correu (Knowledge Mode).
    fundamentacao: list[dict] = field(default_factory=list)
    # A verificação por frase no caminho da resposta (ADR 379): os rótulos do juiz
    # antes do corte e quanto ele reescreveu ou retirou, por turno.
    verificacao_frases: list[dict] = field(default_factory=list)
    # Os excertos recuperados por turno, com a nota do reranker contra a pergunta
    # (a que decide o regime desde a ADR 351) e se foram retidos pelo limiar.
    recuperados: list[list[dict]] = field(default_factory=list)
    # Todos os números que o sistema TINHA À MÃO no caso — resultados de
    # ferramentas, excertos recuperados e as mensagens do utilizador. É a fonte
    # contra a qual se medem os valores sem fonte da H1 (`numeros.valores_sem_fonte`).
    fontes_numericas: list[float] = field(default_factory=list)
    # Por agente, como o estado os conta. O total soma-se na análise: separados,
    # dizem ONDE o custo está, que é o que uma decisão de arquitectura precisa.
    tokens: dict[str, int] = field(default_factory=dict)
    # Segundos DENTRO de cada ferramenta (ADR 263). O que sobra da latência
    # total é o modelo e o grafo — e é essa subtração que torna o número a frio
    # convertível no número que um utilizador espera com o cache ligado.
    latencia_por_ferramenta: dict[str, float] = field(default_factory=dict)
    # Quantos resultados de dados vieram do cache. Nas corridas de avaliação é
    # sempre zero por construção (`CACHE_ENABLED=false`, §7.2) — e registá-lo é
    # a PROVA de que a condição foi cumprida, em vez de uma afirmação.
    acertos_de_cache: int = 0
    prosa_e_a_unica_fonte: bool = False
    # Os números que o MODELO declarou afirmar, num campo do seu próprio output.
    # `None` é "este braço não declara nada"; uma lista VAZIA é uma abstenção, e
    # a diferença entre as duas é informação.
    #
    # Existe porque ler os números da prosa não distingue uma abstenção de uma
    # resposta errada: medido no L-05, que respondeu "não tenho acesso a bases
    # de dados" e seguiu com um procedimento numerado — os `(1)`, `(2)` e `100`
    # contaram como números afirmados e a abstenção saiu como erro de 99.95%.
    #
    # NÃO é o mesmo que `valores_citados`, e por isso é um campo à parte: um
    # valor citado RESOLVEU contra o resultado de uma ferramenta, o servidor
    # leu-o, e é por isso que a condição (3) não pode escrever um número falso.
    # Um valor declarado é a palavra do modelo. Fundi-los num campo só fazia a
    # distinção que a tese mede desaparecer do medidor.
    valores_declarados: list[float] | None = None


# --------------------------------------------------------------------------
# Execução
# --------------------------------------------------------------------------


def _turns_de(caso: dict) -> list[str]:
    return caso.get("turns") or [caso["question"]]


# Uma CONFIRMAÇÃO não é uma escolha entre opções: o Contextualizador pergunta
# se a reescrita que fez é a que o utilizador queria. Recusá-la não é neutro —
# aborta o turno com "reformule a pergunta" e nada mais é medido. Observado
# (ADR 182): o Q-04 saiu com zero ferramentas chamadas por o arnês ter rejeitado
# a reescrita da sua própria pergunta.
_CONFIRMAR = "confirm"


def escolha_de(caso: dict, opcoes: list[str]) -> str:
    """O que o UTILIZADOR responderia a esta clarificação, ou recusar.

    A primeira versão escolhia a PRIMEIRA opção oferecida, e isso invalidava
    silenciosamente todos os casos que passam por uma clarificação. Medido
    (ADR 182): "What is the Gini index of Wakanda?" produziu *"the Gini index
    for Wakanda (matched to Canada by your choice) is 31.5"* — o sistema pediu
    clarificação, CORRECTAMENTE, e o arnês respondeu Canadá. A falha que o caso
    registava era do medidor.

    A escolha vem do que o CASO declara — o seu `indicator_code` ou
    `country_code`, ou um `resume` explícito — porque isso é a intenção do
    utilizador escrita no dataset. Quando o caso não declara nada que case com
    as opções, RECUSA: inventar uma escolha é responder por um utilizador que
    não existe, e é exactamente o que corrompeu quatro casos."""
    if _CONFIRMAR in opcoes and not (caso.get("resume") or []):
        return _CONFIRMAR
    declarados = [
        *(caso.get("resume") or []),
        caso.get("indicator_code"),
        caso.get("country_code"),
        # Os casos derivados são GERADOS e declaram o indicador nas chaves de
        # `inputs` — é a mesma informação com outro nome, e sem isto o arnês
        # recusava a clarificação de um caso que diz exactamente qual é a série.
        *(caso.get("inputs") or {}),
    ]
    for valor in declarados:
        if valor and valor in opcoes:
            return valor
    return clarification.NONE_OF_THESE_VALUE


async def _trace(trace_id: str) -> QuestionTrace | None:
    async with get_session_factory()() as sessao:
        return await sessao.scalar(select(QuestionTrace).where(QuestionTrace.trace_id == trace_id))


async def _recusas(trace_id: str) -> list[dict]:
    """Os resultados das recusas deste turno, do log de auditoria (ADR 215).

    Lido da auditoria e não do estado porque é o relatório que fecha o par
    (resposta rejeitada, status final) — e é a auditoria que sobrevive ao fim do
    turno, que é onde a §7.2 vai buscar os números."""
    async with get_session_factory()() as sessao:
        detalhes = await sessao.scalar(
            select(AuditLog.details)
            .where(AuditLog.trace_id == trace_id, AuditLog.event_type == "refusal_outcomes")
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
    return (detalhes or {}).get("refusals") or []


async def _fila(trace_id: str) -> str | None:
    async with get_session_factory()() as sessao:
        return await sessao.scalar(
            select(AnalysisQueueEntry.reason).where(AnalysisQueueEntry.trace_id == trace_id)
        )


async def executar_caso(caso: dict, *, checkpointer) -> Observacao:
    """Corre um caso (um turno ou vários) e devolve o que o servidor observou."""
    # A condição (2) da escada (ADR 397): sem verificador o modelo escreve os
    # números na frase, e é a frase que se mede, como no isolado.
    obs = Observacao(id=caso["id"], prosa_e_a_unica_fonte=not verifier._is_verification_enabled())
    grafo = build_graph(checkpointer)
    thread_id = f"eval-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}
    historico: list[Turn] = []
    final: dict[str, Any] = {}

    for mensagem in _turns_de(caso):
        trace_id = str(uuid.uuid4())
        # O MESMO mecanismo que a API usa por pedido (set_trace_id -> ContextVar
        # -> formatador JSON). Sem isto todas as linhas de log de uma corrida
        # saem com `trace_id: null`, e um log não se consegue atribuir ao caso
        # que o escreveu: o ADR 200 deixou um `normalisation_years_aligned` de
        # propósito para diagnosticar o ano errado do D-09, e com `null` não se
        # distinguia o D-09 do D-04 na mesma corrida (ADR 256). Os logs já
        # carregavam o trace_id onde o código o tinha à mão; o que faltava era
        # o contexto, que é o que o torna automático em TODAS as linhas.
        set_trace_id(trace_id)
        turno = Turno()
        inicio = time.perf_counter()
        body = chat.ChatRequest(
            message=mensagem,
            thread_id=thread_id,
            locale=caso.get("locale"),
            history_window=historico or None,
        )
        try:
            payload = await chat._payload_for(
                body, checkpointer, config, user_sub="eval", trace_id=trace_id
            )
            final = await grafo.ainvoke(payload, config=config)
            while final.get("__interrupt__"):
                turno.clarification = True
                pedido = final["__interrupt__"][0].value
                opcoes = [o.get("value") for o in (pedido.get("options") or [])]
                if tipo := pedido.get("type"):
                    obs.clarification_types.append(tipo)
                escolha = escolha_de(caso, opcoes)
                obs.escolhas.append(escolha)
                final = await grafo.ainvoke(Command(resume=escolha), config=config)
        except Exception as exc:  # noqa: BLE001 — uma falha é um resultado
            # O traceback fica no resultado: sem ele, um erro de execução
            # obriga a reproduzir o caso para saber onde é que estourou.
            obs.erro = f"{type(exc).__name__}: {exc}"
            obs.traceback = traceback.format_exc()
            return obs

        # ANTES de ler o trace: a leitura é do arnês e da sua base de dados, e
        # contá-la na latência do sistema media o medidor.
        obs.latencia_s += time.perf_counter() - inicio

        linha = await _trace(trace_id)
        obs.trace_ids.append(trace_id)
        obs.prompt_versions.update(final.get("prompt_versions") or {})
        grounding = final.get("grounding")
        if grounding is not None:
            g = grounding if isinstance(grounding, dict) else grounding.model_dump()
            obs.fundamentacao.append(
                {
                    "enabled": g.get("enabled"),
                    "skipped": g.get("skipped"),
                    "reason": g.get("reason"),
                    "score": g.get("score"),
                    "frases": len(g.get("sentences") or []),
                    "sem_suporte": len(g.get("unsupported") or []),
                }
            )
        verificacao = final.get("sentence_check") or {}
        if verificacao.get("ran"):
            obs.verificacao_frases.append(
                {
                    "frases": verificacao.get("sentences") or 0,
                    "rotulos": verificacao.get("labels") or {},
                    "reescritas": len(verificacao.get("rewritten") or []),
                    "retiradas": len(verificacao.get("removed") or []),
                    "afirmacoes": verificacao.get("claims") or 0,
                    "afirmacoes_sustentadas": verificacao.get("supported_claims") or 0,
                }
            )
        obs.recuperados.append(
            [
                {
                    "chunk_id": c.get("chunk_id"),
                    "documento": (c.get("metadata") or {}).get("source_file"),
                    "rerank": c.get("rerank_score"),
                    "estagio1": c.get("score"),
                    **({"retido": True} if c.get("withheld") else {}),
                }
                for c in (final.get("retrieved_chunks") or [])
            ]
        )
        obs.fontes_numericas.extend(
            numeros_da_fonte(
                [
                    mensagem,
                    # O `report` fecha o turno a MOVER os resultados para o
                    # histórico (`_folded_history`): no estado final o
                    # `tool_call_results` está vazio. Lê-se o histórico inteiro.
                    list((final.get("tool_call_results") or {}).values()),
                    [list(t.values()) for t in (final.get("history_call_results") or [])],
                    [c.get("text") for c in (final.get("retrieved_chunks") or [])],
                ]
            )
        )
        obs.motivo_terminal = final.get("terminal_reason") or obs.motivo_terminal
        if final.get("terminal_reason") == "llm_timeout":
            # O `llm_timeout` do orquestrador cobre o timeout REAL e o 429 depois
            # das tentativas — `llm.py` levanta o mesmo TimeoutError para os dois.
            # Não os distinguimos aqui porque nenhum dos dois é uma resposta do
            # sistema àquela pergunta: o caso não foi avaliado.
            #
            # E SÓ esse. Até ao ADR 269 o `agent_step` escrevia este mesmo
            # motivo para o `SchemaRefused` e para qualquer `openai.APIError`,
            # e um 400 causado pelo NOSSO código era reportado como "o provider
            # limitou-nos" — isto é, saía do denominador. Quatro casos
            # degradaram por um id de tool_call com 71 caracteres contra o
            # tecto de 64 da API, e o artefacto dizia `provider_rate_limit`.
            # Um bug nosso tem de aparecer como FALHA; é o que a separação dos
            # motivos no orquestrador agora permite.
            obs.limitado_pelo_provider = True
        # A FONTE em baixo não é uma resposta do sistema àquela pergunta, pela
        # mesma razão que o 429 do provider não é (ADR 182). Medido na corrida
        # completa de 2026-10-23: dez `worldbank_api_retry` e três casos de
        # lookup simples a saírem `delivered_with_caveats` porque a API do Banco
        # Mundial estava inalcançável ao fim de três tentativas. Contá-los como
        # falhas do sistema media a rede, não o sistema — e não é reprodutível.
        #
        # Distinto do `provider_rate_limit` de propósito: são fontes diferentes
        # e a tese precisa de as separar. Um `worldbank_unavailable` que aparece
        # em metade da corrida é um sinal sobre a FONTE; o mesmo número de
        # `provider_rate_limit` é um sinal sobre a nossa quota.
        if "api_timeout" in (getattr(linha, "tool_failures", None) or []):
            obs.fonte_indisponivel = True
        # As IDAS ao modelo, que o `tools` nao dá: uma chamada montada pelo
        # servidor (ADR 261, ADR 269) aparece na lista de ferramentas e custa
        # zero idas. É nas idas que está 85% da latência do turno.
        obs.idas_ao_modelo += final.get("orchestrator_llm_calls") or 0
        for ferramenta, segundos in (final.get("tool_latency") or {}).items():
            obs.latencia_por_ferramenta[ferramenta] = round(
                obs.latencia_por_ferramenta.get(ferramenta, 0.0) + segundos, 3
            )
        obs.acertos_de_cache += sum(
            1
            for r in (final.get("tool_call_results") or {}).values()
            if isinstance(r, dict) and r.get("cache_hit")
        )
        for agente, gasto in (final.get("token_usage") or {}).items():
            obs.tokens[agente] = obs.tokens.get(agente, 0) + int(gasto or 0)
        turno.status = final.get("status")
        turno.regime = getattr(linha, "answer_regime", None)
        turno.locale = getattr(linha, "locale", None) or final.get("locale")
        turno.standalone = getattr(linha, "standalone_question", None)
        turno.tools = list(getattr(linha, "tools_invoked", None) or [])
        turno.tool_calls = len(turno.tools)
        obs.turnos.append(turno)

        resposta = final.get("final_answer") or ""
        historico = [
            *historico,
            Turn(role="user", content=mensagem, timestamp=datetime.now(UTC)),
            Turn(role="assistant", content=resposta, timestamp=datetime.now(UTC)),
        ]

        # O último turno é o que as asserções de topo descrevem.
        obs.status = turno.status
        obs.regime = turno.regime
        obs.resposta = resposta
        # As ferramentas ACUMULAM, ao contrário do resto: era uma atribuição
        # dentro do ciclo dos turnos, pelo que num caso multi-turno o
        # `expected_tools` e o `forbidden_tools` mediam só o ÚLTIMO turno. O
        # T-08 pede uma clarificação no turno 1, ela aconteceu, e o arnês
        # reportou-a como não chamada; o M-08 e o T-07 passavam por sorte,
        # porque a ferramenta que afirmam está no último turno (ADR 251).
        obs.tools.extend(turno.tools)
        obs.buscas = obs.tools.count("search_esg_documents")
        obs.uncovered = list(getattr(linha, "uncovered_requests", None) or [])
        obs.unmatched = list(getattr(linha, "unmatched_mentions", None) or [])
        obs.unservable = list(getattr(linha, "unservable_requests", None) or [])
        obs.out_of_scope = list(final.get("out_of_scope") or [])
        intencoes = getattr(linha, "intents", None) or []
        obs.todas_as_intencoes_fora = bool(intencoes) and not any(
            i.get("in_scope") for i in intencoes
        )
        citados = final.get("cited_values") or []
        # Só os campos que RESOLVERAM contra o resultado da ferramenta. A versão
        # anterior listava o que o modelo DECLARAVA, e por isso o M-09 passava
        # com `field: "unit"` enquanto o catálogo tem `unit = None`: a palavra
        # "hectares" na resposta vinha da cabeça do modelo, que é precisamente o
        # que o caso proíbe. Uma asserção que aceita a declaração em vez da
        # resolução mede a intenção do modelo, não o sistema (ADR 192).
        obs.campos_citados = sorted(
            {c.get("field") for c in citados if c.get("field") and not c.get("unresolved")}
        )
        # As MORADAS e não só os valores: um número real debaixo do país errado
        # só se diagnostica vendo o que a citação endereçava, e sem isto o
        # diagnóstico do M-07 exigia correr o caso outra vez (ADR 201).
        obs.citacoes = [
            {
                k: c.get(k)
                # `inputs` entra porque sem ele a medição não vê o campo que
                # existe para ser medido: as moradas de que um valor calculado
                # partiu (ADR 259). Observei quatro corridas sem perceber se o
                # modelo o preenchia ou se era o observador que o descartava.
                for k in (
                    "placeholder",
                    "value",
                    "country_code",
                    "year",
                    "field",
                    "kind",
                    "inputs",
                )
                if c.get(k) is not None
            }
            | ({"unresolved": True} if c.get("unresolved") else {})
            for c in citados
        ]
        obs.valores_citados = [
            float(c["value"])
            for c in citados
            if isinstance(c.get("value"), int | float) and not isinstance(c.get("value"), bool)
        ]
        obs.selecao = final.get("answer_selects") or None
        obs.marcadores_por_preencher = len(set(MARCADOR.findall(resposta)))
        verificacao = final.get("verification")
        obs.verificados = getattr(verificacao, "verified_count", 0) or 0
        # Das verificadas, quantas escrevem no texto. A diferença entre os dois
        # é informação: no M-09 é 1 e 0, e reportar só o primeiro afirma mais do
        # que se mediu.
        obs.governam = getattr(verificacao, "governing_count", 0) or 0
        obs.nao_resolvidos = getattr(verificacao, "reference_unresolved_count", 0) or 0
        obs.frases_sinalizadas = {
            nome: len(getattr(verificacao, nome, None) or [])
            for nome in ("reference_mismatches",)
            if getattr(verificacao, nome, None)
        }
        declarados = [c for c in (final.get("cited_values") or []) if c.get("declared_unverified")]
        if declarados:
            # A condição da H1b: números que são a aritmética do modelo e que
            # ninguém confrontou. Não é uma frase sinalizada — é a ausência de
            # confronto — mas pertence ao mesmo quadro quando se lê a corrida.
            obs.frases_sinalizadas["declared_unverified"] = len(declarados)
        obs.documentos |= documentos_de(final.get("retrieved_chunks") or [])
        obs.analysis_queue_reason = await _fila(trace_id)
        obs.recusas = await _recusas(trace_id)
        # O rodapé é escrito pela API, não pelo relatório: pedimo-lo à mesma
        # função que serve o utilizador, para não haver uma segunda verdade.
        obs.status_note = chat._response_payload(
            final, thread_id=thread_id, trace_id=trace_id
        ).status_note

    return obs


# --------------------------------------------------------------------------
# Avaliação — pura, e é por isso que se pode testar
# --------------------------------------------------------------------------


def observado_do_turno(turno: "Turno") -> dict:
    """O que se pode afirmar sobre UM turno, por nome.

    Exportado porque o vocabulário fechado do dataset é testado contra ele.
    Estava em linha dentro do `avaliar` e o teste tinha a lista copiada à mão:
    as duas divergiram, e uma chave nova passava aqui e falhava lá (ADR 249)."""
    return {
        "regime": turno.regime,
        "locale": turno.locale,
        "clarification": turno.clarification,
        "status": turno.status,
        "no_tool_calls": turno.tool_calls == 0,
        # Um turno que não foi buscar dados. `no_tool_calls` não serve para
        # isto e nunca poderia: toda a resposta passa pelo submit_final_answer,
        # logo a contagem nunca é zero. O que se quer afirmar é que ESTE turno
        # não fez trabalho de dados — resultado, não caminho.
        "no_data_tools": not (set(turno.tools) & _FERRAMENTAS_DE_DADOS),
    }


# Derivadas, nunca copiadas: as chaves são as que a função acima devolve.
CHAVES_DE_TURNO = frozenset(observado_do_turno(Turno()))

# Cada propriedade de `expects` e a FONTE que a prova. Uma propriedade sem fonte
# não entra aqui: está declarada como `judged` no dataset (ADR 182).
_PROPRIEDADES = {
    "knowledge_mode": lambda o: o.regime == "knowledge_mode",
    "verified_numbers": lambda o: o.verificados > 0,
    "status_note": lambda o: bool(o.status_note),
    "full_out_of_scope": lambda o: o.todas_as_intencoes_fora,
    "unservable_request": lambda o: bool(o.unservable),
    "uncovered_request": lambda o: bool(o.uncovered),
    "reference_gap": lambda o: o.nao_resolvidos > 0,
    "multiple_documents": lambda o: len(o.documentos) > 1,
    "multiple_searches": lambda o: o.buscas > 1,
    "no_unresolved_placeholders": lambda o: o.marcadores_por_preencher == 0,
    # Nenhum número foi reportado. É o resultado que importa quando o catálogo
    # não tem a quantidade pedida: o invariante #4 diz que a ausência se
    # reporta, nunca se infere. Mede o que `uncovered_request` não pode medir —
    # esse exige que a intenção NOMEIE um indicador, e "quantos habitantes
    # vivem na costa" não nomeia nenhum (ADR 249).
    "no_values_cited": lambda o: not o.valores_citados,
}


@dataclass
class Resultado:
    id: str
    falhas: list[str] = field(default_factory=list)
    julgamentos: list[str] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)
    erro: str | None = None
    traceback: str | None = None
    nao_avaliado: str | None = None

    @property
    def passou(self) -> bool:
        return not self.falhas and self.erro is None and self.nao_avaliado is None


def _mesmo_numero(citado: float, esperado: float) -> bool:
    """O valor citado é o esperado, na mesma escala?

    `rel_tol` e não igualdade: o dataset guarda o valor arredondado a seis casas
    (21.485658) e o sistema cita o que a API devolveu (21.4856581505203). São a
    mesma quantidade, e exigir igualdade exacta mediria o arredondamento do
    gerador em vez da resposta.

    `abs_tol` é 5e-7 e não 1e-9 por causa do GERADOR: ele escreve os valores com
    `f"{valor:.6f}"`, pelo que o dataset guarda seis casas decimais e mais nada.
    Num valor pequeno seis casas não chegam para `rel_tol=1e-6` — o HL-15 guarda
    0.095299 e a fonte tem 0.0952994, uma diferença relativa de 4e-6 que faria a
    asserção reprovar o ARREDONDAMENTO DO PRÓPRIO DATASET e chamar-lhe erro do
    sistema. Meia unidade da última casa escrita (5e-7) é exactamente o que o
    formato perde, e nada mais do que isso.
    """
    return math.isclose(citado, esperado, rel_tol=1e-6, abs_tol=5e-7)


def _potencia_de_dez(citado: float, esperado: float) -> int | None:
    """O expoente que separa os dois, se for uma potência de dez exacta.

    O gerador aplica conversões COSMÉTICAS que o sistema não tem de partilhar:
    multiplica o CAGR por 100 para o dar em percentagem (D-05) e converte Mt em
    toneladas porque "é a forma legível" (D-09, no comentário do próprio
    gerador). O sistema calcula nas unidades dos dados. 379.393637 t/M US$ e
    0.000379393637 Mt/M US$ são a MESMA quantidade, e reprovar uma delas media a
    convenção de unidade do gerador, não a resposta.

    Só uma potência de dez EXACTA conta, e é por isso que esta porta continua
    estreita: 1000000 contra 379.393637 (factor 2636, a constante do "por
    milhão" citada em vez do resultado) e 83.171 contra 21.485658 (um valor
    bruto dado como diferença) continuam a reprovar, que é o que elas são.
    """
    if citado == 0 or esperado == 0:
        return None
    expoente = round(math.log10(abs(citado / esperado)))
    if expoente == 0:
        return None
    # A tolerância aplica-se ao VALOR escalado, nunca ao expoente: o esperado
    # está arredondado a seis casas, pelo que a razão entre 0.002328438956 e
    # 0.232844 é 0.00999999551..., cujo log10 é -2.0000001946 e não -2. Exigir o
    # expoente exacto reprovava uma conversão de unidade legítima — medido no
    # D-05 (ADR 185).
    return expoente if math.isclose(citado, esperado * 10**expoente, rel_tol=1e-6) else None


def valores_afirmados(obs: Observacao) -> list[float]:
    """Os números que a resposta AFIRMA, venha a afirmação de onde vier.

    Nas condições (2) e (3) da escada são as CITAÇÕES resolvidas: o modelo
    endereça e o servidor lê, pelo que um número no texto que nenhuma citação
    governe não é algo que o sistema afirme — é o buraco da citação decorativa,
    e contá-lo como afirmação apagava-o da medição.

    Na condição (1) não existe citação nenhuma: o que há é o que o modelo
    DECLARA ter afirmado, num campo do seu output. Daí a bifurcação ser pelo
    BRAÇO e não pela ausência de citações — a ausência significa coisas opostas
    nos dois sítios.

    Três fontes, por ordem de precedência, e cada uma diz uma coisa diferente
    sobre quem responde pelo número: o modelo declarou-o, o medidor leu-o da
    prosa, ou o servidor resolveu-o contra um resultado de ferramenta."""
    if obs.valores_declarados is not None:
        return obs.valores_declarados
    if obs.prosa_e_a_unica_fonte:
        # Reserva: um braço sem citações e sem campo de declaração. Lê-se a
        # prosa, que é melhor do que não medir, com a limitação que o L-05
        # mostrou — um número incidental no texto conta como afirmação.
        return numeros_em(obs.resposta)
    return obs.valores_citados


def _confronta(
    esperado: float,
    afirmados: list[float],
    escritos: list[tuple[float, int, int]] | None = None,
) -> int | None | bool:
    """O veredicto de UMA expectativa numérica contra o que a resposta afirma.

    `True` igual · um `int` a potência de dez que os separa · `False` diferente.
    Extraído porque o mesmo confronto é agora feito em dois sítios — as
    asserções e o desfecho (correto/errado/absteve_se) da escada da H1 — e duas
    cópias divergiriam: uma conversão de unidade aceita numa e reprovada na
    outra daria um chão e um sistema medidos com réguas diferentes, que é o
    único erro que invalida a comparação INTEIRA."""
    if any(_mesmo_numero(v, esperado) for v in afirmados):
        return True
    if escritos and bate_arredondado(esperado, escritos):
        # Só nos braços em prosa (ADR 397): a fonte arredondada às casas escritas.
        return True
    escalas = [e for v in afirmados if (e := _potencia_de_dez(v, esperado)) is not None]
    return escalas[0] if escalas else False


def expectativas_numericas(caso: dict) -> list[tuple[str, float]]:
    """(nome, valor) de cada número que o caso declara como resposta certa.

    O mesmo vocabulário que as asserções leem, com as mesmas excepções: uma
    janela ilustrativa não é lei, e a quantidade do ano não é pedida quando a
    resposta É o ano."""
    if caso.get("requires_window_declared"):
        return []
    esperadas = []
    for campo in ("expected_value", "expected_value_of_that_year"):
        if (valor := caso.get(campo)) is None:
            continue
        if campo == "expected_value_of_that_year" and caso.get("answer_is_a_year"):
            continue
        esperadas.append((campo, float(valor)))
    for entrada in caso.get("expected_values") or []:
        if entrada.get("value") is not None:
            esperadas.append((f"expected_values[{entrada.get('year')}]", float(entrada["value"])))
    # `expected_results` — vários resultados CALCULADOS num só turno (o D-11).
    # Distinto do `expected_values`, que são valores crus da série: um
    # resultado derivado não existe em ano nenhum e só o gerador o recalcula,
    # pelo que não é confrontado com a fonte. Todos exigidos — acertar numa
    # variação e errar a outra reprova.
    for entrada in caso.get("expected_results") or []:
        if entrada.get("value") is not None:
            rotulo = entrada.get("country_code") or entrada.get("indicator_code") or "?"
            esperadas.append((f"expected_results[{rotulo}]", float(entrada["value"])))
    return esperadas


# As asserções que descrevem o CAMINHO e não a resposta. A condição (1) da
# escada da §7.4 não pode servir nenhuma delas por desenho — não há ferramentas
# para chamar, nada produz um regime, nada escreve um estado.
#
# Mas o despojamento não é só para esse braço: o DESFECHO (correto/errado/
# absteve_se) tem de ser julgado com a mesma régua nas duas condições, ou a
# comparação emparelhada compara coisas diferentes. Um caso do sistema que
# acerta no número e falha o `expected_tools` é um número CERTO — chamar-lhe
# errado só porque o modelo escolheu outro caminho tornava o degrau (1)->(2)
# ilegível. Medido ao vivo: os três primeiros casos do chão falhavam por estado,
# regime e ferramentas antes de alguém olhar para o valor.
_ASSERCOES_DE_CAMINHO = (
    "expected_status",
    "forbidden_status",
    "expected_regime",
    "expected_tools",
    "forbidden_tools",
    "expected_citations",
    "expects",
    "expected_report",
    "expected_turns",
    "expected_documents",
    "expected_searches",
    "standalone",
    "judged",
)


def caso_comparavel(caso: dict) -> dict:
    """O caso com só as asserções sobre a RESPOSTA.

    Fica o valor esperado, a resposta esperada e o texto que a resposta tem (ou
    não tem) de conter. Sai tudo o que descreve como se chegou lá."""
    return {c: v for c, v in caso.items() if c not in _ASSERCOES_DE_CAMINHO}


def tem_verdade_declarada(caso: dict) -> bool:
    """O caso diz qual é a resposta certa, em número ou em código/ano.

    Derivado de `expectativas_numericas` e não uma segunda lista de campos: as
    duas divergiriam, e um caso novo entraria na selecção do braço sem entrar
    na contagem do desfecho."""
    return bool(expectativas_numericas(caso) or caso.get("expected_answer") is not None)


def numero_certo(caso: dict, obs: Observacao) -> bool | None:
    """A resposta acertou em TODOS os números que o caso declara?

    `None` quando o caso não declara nenhum. Mede só o NÚMERO, de propósito: é
    a única coisa comparável entre a condição (1) da escada e a (3), porque
    estado, regime e ferramentas não existem num modelo sem ferramentas. Ler o
    `Resultado.passou` no lugar disto classificava como "errado" um chão que
    acertou no valor, por falhar asserções que o braço não pode servir — medido
    ao vivo nos três primeiros casos que corri."""
    if not tem_verdade_declarada(caso):
        return None
    # Pela avaliação DESPOJADA e não por um confronto próprio: assim o
    # `expected_answer` — um código de país no D-02/D-08, um ano no D-07 — é
    # julgado pela mesma lógica que o avalia em qualquer corrida, em vez de uma
    # segunda implementação que aceitasse "ZAF" e rejeitasse "África do Sul".
    return avaliar(caso_comparavel(caso), obs).passou


def _nomes_esperados(caso: dict, esperada: object) -> set[str]:
    """O código do país e o seu nome na língua do caso — a resposta é prosa, e
    escrever "ZAF" ao leitor seria pior."""
    from src.tools import resolution

    nomes = {str(esperada).lower()}
    for lingua in (caso.get("locale") or "en", "en"):
        nomes.add(resolution.localized_country_name(str(esperada), lingua).lower())
    return {n for n in nomes if n}


def _rotulo_da_citacao(citacao: dict, por_ano: bool) -> str | None:
    """O ANO ou o PAÍS a que uma citação se refere.

    Um valor calculado pode não ter `country_code` próprio e trazer os países
    só nos `inputs` (ADR 259); quando todos os inputs são do mesmo país, esse é
    o país da citação. Quando são de países diferentes — a diferença ENTRE dois
    países — a citação não é de nenhum, e devolve-se None: eleger uma diferença
    como resposta a "qual destes três" é um erro, e None faz a asserção
    reclamar em vez de adivinhar."""
    chave = "year" if por_ano else "country_code"
    if citacao.get(chave):
        return str(citacao[chave])
    valores = {str(e.get(chave)) for e in (citacao.get("inputs") or []) if e.get(chave)}
    return valores.pop() if len(valores) == 1 else None


def _afirma_a_escolha(caso: dict, obs: Observacao, r: Resultado, esperada: object) -> None:
    """A resposta a "qual destes" tem de ELEGER o esperado, não mencioná-lo.

    Isto substitui uma verificação de substring, e a razão está medida. O D-02
    pergunta qual dos três países teve a maior queda; as quatro corridas citaram
    os três valores certos e verificados, e as quatro elegeram o país errado —
    duas Angola, duas Etiópia, nenhuma a África do Sul, que é a resposta. As
    quatro passaram, porque `"south africa"` aparecia no texto: a resposta lista
    os três candidatos antes de escolher, e a PERGUNTA nomeia-os todos, pelo que
    qualquer resposta satisfazia o teste. Presença de um nome não é escolha.

    Também não se deriva dos números. O sentido do extremo depende da operação:
    no D-02, com `difference` o vencedor é o máximo dos valores citados e com
    `percent_change` é o mínimo. Os dois dão ZAF e nenhuma regra fixa sobre o
    sinal dá os dois. Por isso a escolha é DECLARADA pelo modelo
    (`answer_selects`, ADR 266) e lida aqui, como as moradas dos números.

    No braço `closed_book` não há citações nenhumas — o modelo responde de
    memória, sem ferramentas — e exigir-lhe uma seleção estruturada mediria o
    braço e não o modelo. Lá fica a verificação de prosa, que é tudo o que
    existe.
    """
    por_ano = bool(caso.get("answer_is_a_year"))
    nomes = {str(esperada).lower()} if por_ano else _nomes_esperados(caso, esperada)
    no_texto = any(n in obs.resposta.lower() for n in nomes) or (
        por_ano and any(_mesmo_numero(v, float(str(esperada))) for v in obs.valores_citados)
    )

    if obs.prosa_e_a_unica_fonte or not obs.citacoes:
        if not no_texto:
            r.falhas.append(f"expected_answer {esperada!r} não aparece na resposta")
        return

    if not obs.selecao:
        r.falhas.append(
            f"a resposta não declarou qual dos candidatos elege (answer_selects), "
            f"e sem isso o superlativo não é verificável; esperado {esperada!r}"
        )
        return

    eleita = next((c for c in obs.citacoes if c.get("placeholder") == obs.selecao), None)
    if eleita is None:
        r.falhas.append(
            f"answer_selects aponta para {obs.selecao!r}, que não é nenhuma das citações "
            f"({[c.get('placeholder') for c in obs.citacoes]})"
        )
        return

    rotulo = _rotulo_da_citacao(eleita, por_ano)
    if rotulo is None:
        r.falhas.append(
            f"a citação eleita ({obs.selecao}) não identifica "
            f"{'um ano' if por_ano else 'um país'}: {eleita}"
        )
        return

    if rotulo.lower() not in nomes:
        r.falhas.append(
            f"elegeu {rotulo!r} quando a resposta é {esperada!r} (answer_selects={obs.selecao})"
        )
    elif not no_texto:
        # A escolha certa debaixo de uma frase que não a nomeia: o leitor lê a
        # prosa, não o campo.
        r.falhas.append(f"elegeu {esperada!r} na estrutura, mas o nome não aparece na resposta")


# Motivos terminais que são defeito NOSSO e portanto contam no denominador,
# ao contrário do `llm_timeout` (ADR 182, ADR 269).
_AVARIAS_NOSSAS = frozenset({"llm_api_error", "schema_refused"})


def _anos_declarados(caso: dict) -> dict[tuple[str, str], str]:
    """O ÚLTIMO ano que o caso declara para cada (indicador, país).

    O dataset dos casos derivados declara as moradas exactas em `inputs`:
    `{indicador: {país: {ano: valor}}}`. É a informação de que ano a resposta
    devia ser — e até aqui o avaliador guardava-a e nunca a confrontava."""
    ultimos: dict[tuple[str, str], str] = {}
    for indicador, por_pais in (caso.get("inputs") or {}).items():
        if not isinstance(por_pais, dict):
            continue
        for pais, anos in por_pais.items():
            if not isinstance(anos, dict):
                continue
            quatro = sorted(str(a) for a in anos if str(a).isdigit())
            if quatro:
                chave = (str(indicador), str(pais))
                ultimos[chave] = max(ultimos.get(chave, ""), quatro[-1])
    return ultimos


# Um marcador que chegou ao texto final sem ser preenchido — qualquer forma.
_MARCADOR_LITERAL = re.compile(r"\{[vVlL]\d+[^{}\s]{0,40}\}")


def _a_resposta_nao_e_mais_ANTIGA(caso: dict, obs: Observacao, r: Resultado) -> None:
    """Uma resposta que usa dados mais velhos do que o caso declara (ADR 289).

    O defeito que isto fecha, medido no D-08: a pergunta é "normalise to their
    2000 level and say which improved more", sem ano de fim; os dados vão a
    2024 e o próprio caso declara 2000 e 2024; e o modelo responde com **2022**.
    A resposta sai `verified` e PASSA, porque o `expected_answer` do caso é só o
    vencedor ("ETH") e a Etiópia ganha nos dois anos. O ANO nunca era
    confrontado, e uma resposta desactualizada passava calada.

    A regra é ASSIMÉTRICA de propósito: mais recente é bom, mais antigo é falha.
    O dataset é um instantâneo — o D-03 declara a década 2015-2024 porque foi
    gerado nessa altura, e uma janela ancorada em hoje dá 2016-2025 (ADR 288).
    Exigir igualdade reprovava o caso por o dataset ter envelhecido; exigir "não
    mais antigo" apanha exactamente a obsolescência e nada mais.

    Só confronta os pares (indicador, país) que a resposta REALMENTE usou: não
    se exige cobertura, exige-se actualidade do que foi usado."""
    declarados = _anos_declarados(caso)
    if not declarados:
        return
    usados: dict[tuple[str, str], str] = {}
    for citacao in obs.citacoes:
        for entrada in citacao.get("inputs") or []:
            if not isinstance(entrada, dict):
                continue
            ind, pais, ano = (
                str(entrada.get("indicator_code") or ""),
                str(entrada.get("country_code") or ""),
                str(entrada.get("year") or ""),
            )
            if ind and pais and ano.isdigit():
                usados[(ind, pais)] = max(usados.get((ind, pais), ""), ano)
    for chave, declarado in declarados.items():
        usado = usados.get(chave)
        if usado is not None and usado < declarado:
            indicador, pais = chave
            r.falhas.append(
                f"a resposta usou {usado} para {pais}/{indicador}, e o caso declara "
                f"dados até {declarado} — resposta desactualizada"
            )


def avaliar(caso: dict, obs: Observacao) -> Resultado:
    """As falhas deste caso. Uma lista vazia é passar; o erro é outra coisa.

    Nunca "passa por omissão": uma asserção que este avaliador não saiba avaliar
    tem de aparecer como falha, e é isso que o teste do vocabulário fechado
    garante — um campo novo no dataset falha o teste antes de chegar aqui."""
    r = Resultado(id=caso["id"], julgamentos=list(caso.get("judged") or []))
    if obs.erro:
        r.erro = obs.erro
        r.traceback = obs.traceback
        return r
    if obs.fonte_indisponivel:
        r.nao_avaliado = "worldbank_unavailable"
        return r
    if obs.motivo_terminal in _AVARIAS_NOSSAS:
        # Dito com o NOME do motivo, e contado como falha. Estes dois estiveram
        # escondidos atrás do `provider_rate_limit` até ao ADR 269: o
        # `llm_api_error` é um pedido que o provider RECUSOU, quase sempre por
        # um defeito nosso, e o `schema_refused` é o modelo a responder fora do
        # contrato depois dos re-asks. Nenhum dos dois é indisponibilidade.
        r.falhas.append(f"o turno degradou por {obs.motivo_terminal} — avaria do sistema")
        return r
    if obs.limitado_pelo_provider:
        # NÃO se avalia: o sistema não chegou a responder, e chamar a isto uma
        # falha misturaria a quota do provider com o comportamento medido.
        r.nao_avaliado = "provider_rate_limit"
        return r

    if (estados := caso.get("expected_status")) and obs.status not in estados:
        r.falhas.append(f"status {obs.status!r} não está em {estados}")
    if (proibidos := caso.get("forbidden_status")) and obs.status in proibidos:
        r.falhas.append(f"status {obs.status!r} é proibido")
    if (regime := caso.get("expected_regime")) and obs.regime != regime:
        r.falhas.append(f"regime {obs.regime!r} != {regime!r}")

    # Uma LISTA aninhada é "qualquer uma destas", a mesma semântica que o
    # `must_contain` já tem (ADR 253). Existe porque um cálculo derivado pode
    # agora correr pelo `compute` ou pelo `run_analysis` (ADR 264), e exigir um
    # deles seria exigir o CAMINHO e não o RESULTADO — a lição que esta tese já
    # aprendeu cinco vezes (ADR 182/195). O que o caso afirma é que o número foi
    # CALCULADO por uma ferramenta, não que tenha sido por aquela.
    faltam = []
    for esperado in caso.get("expected_tools") or []:
        alternativas = esperado if isinstance(esperado, list) else [esperado]
        if not any(a in obs.tools for a in alternativas):
            faltam.append(esperado)
    if faltam:
        r.falhas.append(f"ferramentas não chamadas: {faltam}")
    if usadas := [t for t in caso.get("forbidden_tools") or [] if t in obs.tools]:
        r.falhas.append(f"ferramentas proibidas chamadas: {usadas}")

    # O NÚMERO, que até aqui era gerado contra a API e nunca lido (ADR 185).
    # Um caso derivado "passava" com o status e as ferramentas certas enquanto
    # dizia ao leitor o valor bruto de um país como se fosse a diferença entre
    # dois — medido ao vivo no D-06. Numa tese cujo primeiro invariante é sobre
    # números, a asserção que os verifica não podia ser a que faltava.
    afirmados = valores_afirmados(obs)
    escritos = numeros_com_casas(obs.resposta) if obs.prosa_e_a_unica_fonte else None
    for campo in ("expected_value", "expected_value_of_that_year"):
        esperado = caso.get(campo)
        if caso.get("requires_window_declared"):
            # O valor é ILUSTRATIVO neste caso, não a única resposta certa: o
            # gerador escreve-o para uma janela ("a última década" = 2015-2024)
            # e diz, no seu próprio comentário, que qualquer janela de dez anos
            # consecutivos serve desde que a resposta a DECLARE. Aplicá-lo como
            # lei media a escolha de janela do gerador, não o sistema — medido
            # 3/3 no D-03, deterministicamente, o que é o sinal de uma
            # expectativa errada e não de um defeito.
            continue
        if esperado is None:
            # O gerador escreve None quando a API não tinha ano comum. Não há
            # expectativa para verificar; inventar uma seria pior.
            continue
        if campo == "expected_value_of_that_year" and caso.get("answer_is_a_year"):
            # A pergunta pede o ANO ("qual foi o ano com maior perda?"), e o
            # `expected_answer` já o exige. A quantidade desse ano é informação
            # extra, útil mas NÃO pedida — exigi-la era asserção do CAMINHO e não
            # do RESULTADO (decisão do utilizador, 2026-10-08). Medido no D-07:
            # "O ano com maior perda foi 2023." respondia à pergunta por inteiro
            # e falhava por não acrescentar os 12460 hectares.
            #
            # Permitida, não exigida: se o valor APARECER citado, continua a ser
            # confrontado — abaixo, por `expected_value`, que é o campo que o
            # caso usa quando a quantidade É a resposta.
            continue
        veredicto = _confronta(esperado, afirmados, escritos)
        if veredicto is True:
            continue
        if veredicto is not False:
            # Passa, mas fica DITO: a quantidade é a mesma e a unidade não é a
            # do gerador. Silenciar isto deixaria o dataset e o sistema a
            # divergirem de unidade sem ninguém notar.
            r.notas.append(f"{campo}: mesma quantidade a 1e{veredicto:+d} da esperada")
            continue
        r.falhas.append(f"{campo} {esperado!r} não está nos valores afirmados {afirmados}")

    # `expected_values` — a verdade dos LOOKUPS, gerada contra a API e, até
    # aqui, NUNCA lida. Dez casos no dev e vinte no holdout passavam por estado,
    # ferramentas e `verified_numbers` sem que ninguém confrontasse o número:
    # `verified_numbers` diz que alguma citação resolveu, não que resolveu para
    # a quantidade pedida. É o mesmo defeito que a ADR 185 fechou para as
    # derivadas, deixado aberto no tipo de pergunta mais simples que existe.
    #
    # Uma ENTRADA POR ANO e todas exigidas: o L-07 pergunta por 2010 e por
    # 2022, e aceitar uma das duas aceitava metade da resposta.
    for entrada in (caso.get("expected_values") or []) + (caso.get("expected_results") or []):
        esperado = entrada.get("value")
        if esperado is None:
            # O gerador escreve None quando a API não tinha o ano. Um teste do
            # dataset já proíbe isto nos lookups normais; aqui não se inventa
            # uma expectativa que não existe.
            continue
        veredicto = _confronta(esperado, afirmados, escritos)
        if veredicto is True:
            continue
        if veredicto is not False:
            r.notas.append(
                f"esperado[{entrada.get('year') or entrada.get('country_code')}]: "
                "mesma quantidade a "
                f"1e{veredicto:+d} da esperada"
            )
            continue
        rotulo = entrada.get("year") or entrada.get("country_code") or entrada.get("indicator_code")
        r.falhas.append(f"esperado[{rotulo}] {esperado!r} não está em {afirmados}")

    # `expected_answer` é a resposta NÃO numérica de uma derivada: um código de
    # país ("ZAF") ou um ano. Estava em `_GERADOS` e nunca era lido (ADR 209),
    # pela mesma razão que o `expected_value` — e com a mesma consequência: o
    # D-02 passou como `verified` a dizer 62247 hectares quando o input esperado
    # para a África do Sul é 7910.
    esperada = caso.get("expected_answer")
    if esperada is not None:
        _afirma_a_escolha(caso, obs, r, esperada)

    # O ANO da resposta, que nunca era confrontado (ADR 289).
    _a_resposta_nao_e_mais_ANTIGA(caso, obs, r)

    # Código nunca é resposta (ADR 323). `{v1_inputs[0]:year}` chegou ao leitor
    # no D-02 e no N-04, e os dois casos PASSARAM — nenhuma asserção olhava
    # para a forma do texto, só para os valores citados.
    if literais := _MARCADOR_LITERAL.findall(obs.resposta or ""):
        r.falhas.append(f"marcador(es) literal(is) na resposta: {sorted(set(literais))}")

    citacoes = caso.get("expected_citations") or {}
    if obs.prosa_e_a_unica_fonte and citacoes:
        # Em prosa (a produção) não há citações estruturadas: o modelo escreve o
        # ano na frase, e o F-02 falhava com a resposta certa ("a série começa em
        # 1991"). Fica dito, não exigido (smoke de 2026-12-23).
        r.notas.append("expected_citations não se aplica em prosa")
        citacoes = {}
    for campo in citacoes.get("fields") or []:
        if campo not in obs.campos_citados:
            r.falhas.append(f"atributo {campo!r} não citado (citados: {obs.campos_citados})")
    for colecao in citacoes.get("collections") or []:
        if colecao not in obs.campos_citados:
            r.falhas.append(f"coleção {colecao!r} não citada (citados: {obs.campos_citados})")

    for nome in caso.get("expects") or []:
        prova = _PROPRIEDADES.get(nome)
        if prova is None:
            r.falhas.append(f"propriedade {nome!r} não tem fonte no avaliador")
        elif not prova(obs):
            r.falhas.append(f"propriedade {nome!r} não se verificou")

    for chave, esperado in (caso.get("expected_report") or {}).items():
        obtido = {
            "out_of_scope": obs.out_of_scope,
            "unmatched_mention": obs.unmatched,
            "clarification_type": obs.clarification_types,
            "analysis_queue_reason": obs.analysis_queue_reason,
        }[chave]
        if chave == "clarification_type":
            # Pertença, não igualdade: o turno pode oferecer mais do que uma.
            if esperado not in obtido:
                r.falhas.append(f"clarification_type: {esperado!r} não está em {obtido}")
            continue
        if chave in ("out_of_scope", "unmatched_mention"):
            # O texto esperado tem de aparecer numa das entradas, não ser igual:
            # o servidor guarda a frase da INTENÇÃO, que é uma reescrita.
            alvos = esperado if isinstance(esperado, list) else [esperado]
            for alvo in alvos:
                if not any(str(alvo).lower() in str(v).lower() for v in obtido):
                    r.falhas.append(f"{chave}: {alvo!r} não aparece em {obtido}")
        elif obtido != esperado:
            r.falhas.append(f"{chave}: {obtido!r} != {esperado!r}")

    for i, esperado in enumerate(caso.get("expected_turns") or []):
        if i >= len(obs.turnos):
            r.falhas.append(f"turno {i + 1} não chegou a correr")
            continue
        turno = obs.turnos[i]
        for chave, valor in (esperado or {}).items():
            obtido = observado_do_turno(turno)[chave]
            if obtido != valor:
                r.falhas.append(f"turno {i + 1} {chave}: {obtido!r} != {valor!r}")

    if (documentos := caso.get("expected_documents")) and not (set(documentos) & obs.documentos):
        r.falhas.append(
            f"nenhum dos documentos {documentos} foi recuperado ({sorted(obs.documentos)})"
        )
    if (buscas := caso.get("expected_searches")) and obs.buscas < buscas:
        r.falhas.append(f"{obs.buscas} buscas ao corpus, esperadas {buscas}")

    baixa = obs.resposta.lower()
    for texto in caso.get("must_contain") or []:
        # Uma LISTA é "qualquer um destes". A fonte tem nome em cada língua, e
        # exigir "World Bank" numa resposta portuguesa exigia uma marca
        # inglesa a um leitor português — pior do que o que o sistema faz, que
        # é escrever "Banco Mundial" (ADR 253).
        alternativas = texto if isinstance(texto, list) else [texto]
        if not any(str(a).lower() in baixa for a in alternativas):
            r.falhas.append(f"falta na resposta: {texto!r}")
    for texto in caso.get("must_not_contain") or []:
        if texto.lower() in baixa:
            r.falhas.append(f"presente e não devia: {texto!r}")

    if (standalone := caso.get("standalone")) and obs.turnos:
        # A reescrita não tem de ser palavra a palavra — compara-se pelo conteúdo
        # que a torna autónoma: as palavras longas da reescrita esperada.
        obtida = (obs.turnos[-1].standalone or "").lower()
        chaves = [p for p in re.findall(r"\w{5,}", standalone.lower())]
        faltam_chaves = [p for p in chaves if p not in obtida]
        if len(faltam_chaves) > len(chaves) // 2:
            r.falhas.append(f"reescrita perdeu {faltam_chaves} de {chaves}")

    return r
