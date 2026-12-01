"""Condição (1) da escada da H1: o modelo sozinho, de memória paramétrica.

§7.4 — "LLM isolado, sem ferramentas, chão/baseline mínima". É o degrau contra o
qual a H1a mede o efeito de ter dados reais, e não existia: nem flag, nem
caminho, nem prompt.

FORA DO GRAFO, e essa é a decisão de desenho que importa. A alternativa era uma
flag `TOOLS_ENABLED=false` a desligar as ferramentas dentro do grafo, e produz
uma medição falsa: a resposta da condição (3) sai pelo `submit_final_answer`,
cujos `cited_values` endereçam resultados de ferramentas. Sem ferramentas não há
moradas, o `placeholder_retry` dispara, o verificador não resolve nada e o
relatório troca cada marcador por um travessão. O resultado não é "o modelo
sozinho" — é o modelo amordaçado, com zero números por construção, e o degrau
(1)->(2) sairia inflacionado por um artefacto do medidor em vez de medido.

O que este braço é, então: uma chamada, um prompt, e o texto que voltar. Os
números que ele escreve são dele — é precisamente isso que a condição (1)
significa, e é a razão pela qual o `avaliar` tem de ler a PROSA aqui
(`prosa_e_a_unica_fonte`) em vez das citações que não existem.

Sem contextualizador. Os casos numéricos das duas metades — vinte no
desenvolvimento, quarenta no retido — são todos de turno único, pelo que não há
histórico para tornar autónomo. Se este braço for alguma vez estendido aos casos
de comportamento, o histórico entra como conversa e não pela nossa reescrita: o
chão é "perguntar ao modelo", e um modelo sozinho recebe os turnos nativamente.
"""

import logging
import time

from pydantic import BaseModel, Field

from evals.numeros import numeros_em
from evals.runner import Observacao, Turno
from src.api.logging_config import set_trace_id
from src.tools import llm, prompts

PROMPT_NAME = "baseline_closed_book"

logger = logging.getLogger(__name__)


class RespostaDeMemoria(BaseModel):
    """Um campo só, e vive aqui e não em `src/models/contracts.py`: é um tipo da
    AVALIAÇÃO, e os contratos de produção não devem ganhar uma forma que nenhum
    agente usa.

    Porque é que passa por um esquema em vez de texto cru: `llm.complete` traz as
    repetições em falhas transitórias, a contagem de tokens e o `model_version`
    no resultado — e perder isso obrigava a reescrever os três aqui. Há também um
    argumento de comparabilidade: na condição (3) o texto chega igualmente num
    campo (o `answer_text` do `submit_final_answer`), pelo que um invólucro de um
    campo aproxima os dois canais em vez de os afastar."""

    answer_text: str = Field(description="The answer, in the question's language.")
    values: list[float] = Field(
        default_factory=list,
        description=(
            "Every indicator figure asserted in answer_text, in the same order "
            "and units. Empty when no figure is asserted."
        ),
    )


async def responder(caso: dict, *, checkpointer=None) -> Observacao:
    """Corre um caso neste braço e devolve o que se observou.

    A MESMA assinatura do `runner.executar_caso` (o `checkpointer` é aceito e
    ignorado — não há grafo nem estado para persistir), para o `run_full.py`
    poder trocar um pelo outro sem um segundo ciclo de corrida. Devolve uma
    `Observacao`, pelo que o `avaliar` serve as duas condições sem saber qual
    correu.
    """
    obs = Observacao(id=caso["id"], prosa_e_a_unica_fonte=True)
    trace_id = caso.get("id", "closed-book")
    set_trace_id(trace_id)

    pergunta = (caso.get("turns") or [caso["question"]])[-1]
    carregado = await prompts.get_active_prompt(PROMPT_NAME)
    inicio = time.perf_counter()
    try:
        completion = await llm.complete(
            carregado.template.format(question=pergunta),
            response_model=RespostaDeMemoria,
            prompt_version=f"{carregado.name}:{carregado.version}",
        )
    except (TimeoutError, llm.SchemaRefused) as exc:  # noqa: F841 — no log
        # A MESMA regra do arnês para o sistema: um 429 ou um timeout do
        # provider não é uma resposta àquela pergunta, e contá-lo como falha
        # mediria a quota em vez do chão (ADR 182).
        logger.error("closed_book_llm_timeout", extra={"trace_id": trace_id, "error": str(exc)})
        obs.limitado_pelo_provider = True
        return obs

    # O CUSTO do chão, que a H1 compara com o do sistema (§7.2). Sem isto o
    # braço gravava latência 0 e 0 tokens, e a diferença de custo era o custo
    # inteiro do sistema — medido no smoke da ADR 382.
    obs.latencia_s = time.perf_counter() - inicio
    obs.tokens = {"closed_book": int(completion.token_usage["total_tokens"])}
    obs.idas_ao_modelo = 1
    obs.resposta = completion.parsed.answer_text
    # A única fonte deste braço é a pergunta: a mesma régua dos valores sem
    # fonte que as condições (2) e (3) usam, sem ferramentas nem excertos.
    obs.fontes_numericas = numeros_em(pergunta)
    # DECLARADOS pelo modelo, e não lidos da prosa: uma lista vazia é uma
    # abstenção explícita, que é a distinção de que o par (erro, lacuna) vive.
    obs.valores_declarados = list(completion.parsed.values)
    # Um turno, sem ferramentas e sem regime: não houve recuperação, nem
    # verificação, nem nada que produzisse um. Declarar `status: "verified"`
    # aqui seria mentir sobre o que correu — e um caso que afirme estado ou
    # regime é um caso que este braço não pode servir, o que é informação e não
    # um defeito.
    obs.turnos.append(Turno(status=None, regime=None, locale=caso.get("locale"), tools=[]))
    return obs
