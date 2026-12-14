"""Seed src/agents/prompts/*.md into the Postgres prompt_versions table.

The .md files are the git-reviewable source of truth
(src/agents/prompts/README.md); this script only pushes their content into
the immutable, loader-facing store (src/tools/prompts.py). Safe to re-run:
skips any (name, version) already present — a real content change must
still ship as a new version (new filename entry here), never by editing an
existing .md file in place.

Run: uv run --env-file .env python -m scripts.seed_prompts
"""

import asyncio
import logging
from pathlib import Path

from sqlalchemy import select

from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.models.db import PromptVersion
from src.tools.prompts import create_prompt_version

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "src" / "agents" / "prompts"

# (name in prompt_versions.name, version, file in src/agents/prompts/)
PROMPT_REGISTRY = [
    ("contextualizer_rewrite", "1.0.0", "contextualizer_rewrite_v1.0.0.md"),
    # 2.0.0 also decomposes the question into intents (ADR 74) — same call,
    # so the decomposition always describes the question the agent will see.
    ("contextualizer_rewrite", "2.0.0", "contextualizer_rewrite_v2.0.0.md"),
    # 2.1.0 pairs each intent with its indicator/countries, so two indicators
    # cannot be merged into one request (ADR 74 extension).
    ("contextualizer_rewrite", "2.1.0", "contextualizer_rewrite_v2.1.0.md"),
    ("contextualizer_rewrite", "2.2.0", "contextualizer_rewrite_v2.2.0.md"),
    # 2.3.0 marca a ambiguidade que É a pergunta ("qual destes indicadores
    # tem dados mais recentes?"), para o orquestrador não forçar um menu de
    # clarificação circular (ADR 143). NÃO É ATIVADA POR OMISSÃO — depende
    # do A/B, como a 1.16.0 e a 1.17.0 do orquestrador.
    ("contextualizer_rewrite", "2.3.0", "contextualizer_rewrite_v2.3.0.md"),
    # 2.4.0 põe o CORPUS no âmbito. O IN SCOPE da 2.2.0 é inteiramente centrado
    # em indicadores e é anterior à Fase 4: uma pergunta qualitativa sem
    # indicador — "que medidas tem o Brasil para travar a perda de floresta" —
    # saía in_scope=False, e a regra da ADR 133 descartava o texto do modelo e
    # respondia "este sistema só responde sobre indicadores". Apanhado pelo arnês
    # (ADR 182): 5 das 10 interpretativas do dataset, e as 3 de Knowledge Mode.
    # ATIVA: não é uma aposta de comportamento, é uma afirmação falsa sobre o que
    # o sistema faz — como a 1.19.0 dos denominadores.
    ("contextualizer_rewrite", "2.4.0", "contextualizer_rewrite_v2.4.0.md"),
    ("contextualizer_rewrite", "2.5.0", "contextualizer_rewrite_v2.5.0.md"),
    ("contextualizer_rewrite", "2.6.0", "contextualizer_rewrite_v2.6.0.md"),
    ("contextualizer_rewrite", "2.7.0", "contextualizer_rewrite_v2.7.0.md"),
    # 2.8.0: a cortesia pura é um pedido que o sistema SABE servir. Fora de
    # âmbito, um "Obrigado!" fazia o sistema anunciar o que não faz e listar o
    # agradecimento como parte não respondida (ADR 249).
    ("contextualizer_rewrite", "2.8.0", "contextualizer_rewrite_v2.8.0.md"),
    # 2.9.0: a língua da resposta passa a ser decidida por quem lê o texto, e
    # não por um modelo de n-gramas sem sinal num seguimento curto (ADR 252).
    ("contextualizer_rewrite", "2.9.0", "contextualizer_rewrite_v2.9.0.md"),
    # 2.10.0: a frase do indicador passa a vir TAMBEM em ingles (`indicator_en`),
    # como os paises ja vinham. Custa zero — e um campo a mais no output que
    # este agente ja produz, na mesma chamada — e e o que permite ao servidor
    # antecipar a resolucao do indicador em perguntas nao-inglesas sem gastar a
    # ida ao modelo que a antecipacao esta a poupar (ADR 269). O conjunto de
    # avaliacao e 54% portugues, pelo que isto e a diferenca entre 24% e 33%
    # das idas poupadas.
    ("contextualizer_rewrite", "2.10.0", "contextualizer_rewrite_v2.10.0.md"),
    # 2.11.0: o CRITERIO de uma pergunta "qual deles" passa a ser lido aqui
    # (ADR 273). Pedido ao orquestrador foi declarado zero vezes em quatro
    # corridas — la e uma instrucao num prompt de 5400 tokens, a competir com
    # vinte outras, no meio da tarefa. O criterio e uma propriedade da
    # PERGUNTA, e este agente ja a decompoe na chamada que ja se paga. Sem ele
    # o veredicto do ADR 271 ficava implementado e dormente.
    ("contextualizer_rewrite", "2.11.0", "contextualizer_rewrite_v2.11.0.md"),
    # 2.12.0: a OPERACAO passa a ser lida aqui tambem (ADR 276). Ela decide a
    # UNIDADE do numero que a resposta cita — "a maior queda" em hectares e um
    # `difference`, "em percentagem" e um `percent_change` — e isso esta nas
    # palavras. O servidor escolhia "a primeira da lista que serve", que e
    # determinista mas arbitrario. Nao decide o VENCEDOR: para o mesmo criterio
    # as operacoes aplicaveis dao o mesmo vencedor pela tabela `_EXTREMO`.
    ("contextualizer_rewrite", "2.12.0", "contextualizer_rewrite_v2.12.0.md"),
    # 2.13.0: a JANELA passa a ser lida aqui (ADR 280). O servidor nao a pode
    # inferir dos dados — o fetch devolve a serie INTEIRA quando o modelo nao a
    # filtra, pelo que "os anos que os dados tem" sao vinte e nao dois, e
    # escolher dois de vinte era decidir o que foi perguntado. "Desde 2010" e
    # "na ultima decada" estao nas palavras, e este agente ja as le.
    ("contextualizer_rewrite", "2.13.0", "contextualizer_rewrite_v2.13.0.md"),
    # 2.14.0: `operation` fica VAZIO quando a quantidade e medida contra outra
    # serie — per capita, por milhao de dolares, por km2 (ADR 281). Medido no
    # D-04: a pergunta quer o racio das emissoes PER CAPITA, o modelo declarou
    # `ratio` por ver a palavra, e o servidor aplicou-o aos valores BRUTOS. O
    # numero que ele produziu nao responde a pergunta, e se fosse citado a
    # resposta diria "per capita" sobre um racio que nao o e (ADR 193).
    ("contextualizer_rewrite", "2.14.0", "contextualizer_rewrite_v2.14.0.md"),
    # 2.15.0: `asks_about` — os atributos do catálogo que o pedido quer saber
    # (definição, metodologia, limitações…), para o servidor dizer a verdade
    # quando o catálogo não os documenta (ADR 340, D-10).
    ("contextualizer_rewrite", "2.15.0", "contextualizer_rewrite_v2.15.0.md"),
    # 2.16.0: `standalone_question_en` — a pergunta em inglês, literal, para a
    # pesquisa e o reranker; substitui a chamada de tradução à parte (ADR 351).
    ("contextualizer_rewrite", "2.16.0", "contextualizer_rewrite_v2.16.0.md"),
    # 2.17.0: `gap`, a distância sem sinal, para "quantos pontos separam A de B"
    # — com a `difference` saía −16.55 quando A era o menor (ADR 366, HD-11).
    ("contextualizer_rewrite", "2.17.0", "contextualizer_rewrite_v2.17.0.md"),
    # 2.18.0: escrita criativa fora de âmbito; dados + acção impossível em âmbito (ADR 369)
    ("contextualizer_rewrite", "2.18.0", "contextualizer_rewrite_v2.18.0.md"),
    # 2.19.0: `premise_value`, o valor que a mensagem dá como certo (ADR 371)
    ("contextualizer_rewrite", "2.19.0", "contextualizer_rewrite_v2.19.0.md"),
    # 2.20.0: "como reduzir X" pede políticas, não valores: sem indicador (ADR 375)
    ("contextualizer_rewrite", "2.20.0", "contextualizer_rewrite_v2.20.0.md"),
    # 2.21.0: conversa pessoal, conselhos, receitas e trivialidades fora de âmbito (ADR 439)
    ("contextualizer_rewrite", "2.21.0", "contextualizer_rewrite_v2.21.0.md"),
    # 2.22.0: `text_en` por pedido, para o reranker pontuar só o pedido que a
    # pesquisa serve numa mensagem com vários (ADR 444)
    ("contextualizer_rewrite", "2.22.0", "contextualizer_rewrite_v2.22.0.md"),
    # 2.23.0: dois indicadores usados juntos (correlação, rácio) nomeados numa frase
    # com "and", em vez de indicador vazio (ADR 445)
    ("contextualizer_rewrite", "2.23.0", "contextualizer_rewrite_v2.23.0.md"),
    # 2.24.0: `correlation` como operação — a conta é do sandbox, mas o servidor
    # passa a saber que foi pedida e chama-a ele próprio (ADR 445)
    ("contextualizer_rewrite", "2.24.0", "contextualizer_rewrite_v2.24.0.md"),
    # 2.25.0: o `text_en` de cada pedido lê-se sozinho, sem pronomes (ADR 446)
    ("contextualizer_rewrite", "2.25.0", "contextualizer_rewrite_v2.25.0.md"),
    ("analysis_generate_code", "1.0.0", "analysis_generate_code_v1.0.0.md"),
    ("analysis_generate_code", "1.1.0", "analysis_generate_code_v1.1.0.md"),
    ("analysis_generate_code", "1.2.0", "analysis_generate_code_v1.2.0.md"),
    ("analysis_generate_code", "1.3.0", "analysis_generate_code_v1.3.0.md"),
    # 1.4.0: secção "Libraries available" — pandas {pandas_version} (a constante
    # ligada à imagem do sandbox), numpy como `np`, e o que o pandas 3 removeu
    # (ADR 404). Substitui a nota que o servidor juntava ao `data_shape`.
    ("analysis_generate_code", "1.4.0", "analysis_generate_code_v1.4.0.md"),
    ("system_answer", "1.0.0", "system_answer_v1.0.0.md"),
    # 1.1.0: o catálogo por tema, para "que indicadores tens?" (ADR 439). Serviu
    # umas horas e foi retirada: a pergunta sem tema passa a ser uma
    # clarificação com os temas, pela ferramenta list_catalog_indicators (ADR 440).
    ("system_answer", "1.1.0", "system_answer_v1.1.0.md"),
    ("explain_previous_answer", "1.0.0", "explain_previous_answer_v1.0.0.md"),
    ("explain_previous_answer", "1.1.0", "explain_previous_answer_v1.1.0.md"),
    ("explain_previous_answer", "1.2.0", "explain_previous_answer_v1.2.0.md"),
    ("orchestrator_system", "1.0.0", "orchestrator_system_v1.0.0.md"),
    ("orchestrator_system", "1.1.0", "orchestrator_system_v1.1.0.md"),
    ("orchestrator_system", "1.2.0", "orchestrator_system_v1.2.0.md"),
    ("orchestrator_system", "1.3.0", "orchestrator_system_v1.3.0.md"),
    ("orchestrator_system", "1.4.0", "orchestrator_system_v1.4.0.md"),
    # 1.4.0 had the {vN} examples unescaped, so str.format() raised KeyError
    # rendering the template — caught live before it ever served a request.
    ("orchestrator_system", "1.4.1", "orchestrator_system_v1.4.1.md"),
    # 1.4.1 still had one unescaped {vN}, in the "about {{v1}}" example.
    ("orchestrator_system", "1.4.2", "orchestrator_system_v1.4.2.md"),
    # 1.5.0 adds unsupported_parts/out_of_scope declarations (ADR 74).
    ("orchestrator_system", "1.5.0", "orchestrator_system_v1.5.0.md"),
    # 1.6.0: entity phrases come from the briefing, not re-derived here —
    # identification happens in one place only (ADR 74 extension).
    ("orchestrator_system", "1.6.0", "orchestrator_system_v1.6.0.md"),
    # 1.7.0: resolved mentions carry their request number, so the
    # indicator/country pairing travels as data (ADR 74 extension).
    ("orchestrator_system", "1.7.0", "orchestrator_system_v1.7.0.md"),
    ("orchestrator_system", "1.8.0", "orchestrator_system_v1.8.0.md"),
    ("orchestrator_system", "1.9.0", "orchestrator_system_v1.9.0.md"),
    ("orchestrator_system", "1.10.0", "orchestrator_system_v1.10.0.md"),
    ("orchestrator_system", "1.11.0", "orchestrator_system_v1.11.0.md"),
    ("orchestrator_system", "1.12.0", "orchestrator_system_v1.12.0.md"),
    ("orchestrator_system", "1.13.0", "orchestrator_system_v1.13.0.md"),
    ("orchestrator_system", "1.15.0", "orchestrator_system_v1.15.0.md"),
    ("orchestrator_system", "1.17.0", "orchestrator_system_v1.17.0.md"),
    # 1.18.0 torna a regra dos placeholders simétrica: todo o {vN} obriga a
    # uma entrada em cited_values. Observado em uso real, o modelo usava-os
    # como marca de citação em respostas puramente explicativas, sem um
    # único valor citado (ADR 141). NÃO É ATIVADA POR OMISSÃO — a ativação
    # depende do A/B, como na 1.16.0 e na 1.17.0.
    ("orchestrator_system", "1.18.0", "orchestrator_system_v1.18.0.md"),
    # 1.19.0 ensina a normalização: a 1.15.0 descreve o run_analysis como
    # sendo "over ONE indicator's data" e nunca lista o fetch_denominator, o
    # que proíbe exactamente aquilo que um per capita exige. Observado ao vivo
    # (ADR 178): o modelo devolveu o total de hectares com a frase "por milhão
    # de habitantes", sem nunca buscar a população. ATIVA: ao contrário da
    # 1.16.0-1.18.0, isto não é uma aposta de comportamento a pesar num A/B — a
    # 1.15.0 afirma sobre o conjunto de ferramentas uma coisa que é falsa desde
    # a ADR 177. O A/B sobre o golden dataset continua em dívida.
    ("orchestrator_system", "1.19.0", "orchestrator_system_v1.19.0.md"),
    # 1.20.0 = 1.19.0 + a regra inversa dos marcadores da 1.18.0, mais a linha
    # que nomeia os escalares endereçáveis. A 1.18.0 ficou inativa porque a ADR
    # 141 mediu ZERO órfãos em 68 corridas; depois apareceram dois (I-07 e M-13,
    # ADR 180), e a regra deixou de ser uma regra sem alvo. ATIVA.
    ("orchestrator_system", "1.20.0", "orchestrator_system_v1.20.0.md"),
    # 1.21.0 acrescenta o `search_esg_documents` à LISTA DE FERRAMENTAS, onde
    # nunca esteve: foi criado na Fase 4.3 (ADR 154) e o prompt nunca foi
    # atualizado, pelo que o modelo só o conhecia pelo esquema e usava-o de
    # forma inconsistente. Medido (ADR 182): quatro perguntas interpretativas
    # respondidas da própria cabeça do modelo, sem uma única pesquisa, e a sair
    # como `delivered_unverified_content`. ATIVA — omissão factual, não aposta.
    ("orchestrator_system", "1.21.0", "orchestrator_system_v1.21.0.md"),
    # 1.22.0 completa a LISTA: faltavam o `compare_indicator_coverage`, o
    # `list_regions` e o `fetch_region_membership`. O prompt listava 11 de 14
    # ferramentas despacháveis, e a que faltava com consequência medida era a
    # primeira — duas perguntas sobre COBERTURA de dados respondidas com valores
    # (ADR 182). Há agora um invariante que falha se uma ferramenta despachável
    # não estiver na lista do prompt ativo: foi a terceira vez neste dia que a
    # causa de um defeito foi o prompt não mencionar uma ferramenta que existe.
    ("orchestrator_system", "1.22.0", "orchestrator_system_v1.22.0.md"),
    # 1.23.0 estreita a regra do corpus e aperta a decomposição. A 1.21.0 dizia
    # "toda a pergunta qualitativa sobre um país" e isso apanhou perguntas sobre
    # o CATÁLOGO que nomeiam um país — "que indicador de pobreza devo usar para a
    # Etiópia" foi responder aos relatórios (ADR 182). E diz explicitamente DUAS
    # chamadas para dois países, com o número medido na ADR 161: uma consulta
    # única deixa o segundo país a 0.004 de relevância.
    ("orchestrator_system", "1.23.0", "orchestrator_system_v1.23.0.md"),
    # 1.24.0: uma pergunta SEM país continua a ser do corpus quando é sobre
    # clima e desenvolvimento entre países — um dos relatórios é uma SÍNTESE que
    # cobre dezenas de economias. A 1.23.0 ligava o corpus a "um país" e o modelo
    # concluía que não havia nada a pesquisar (ADR 182, casos I-08/I-09).
    ("orchestrator_system", "1.24.0", "orchestrator_system_v1.24.0.md"),
    # 1.25.0: não devolver como MENU a pergunta que pede qual indicador usar. O
    # portão da ADR 143 impede a clarificação FORÇADA, e medido (ADR 182) o modelo
    # chamava-a por escolha própria em 2 de 3 corridas — zero forçadas no log. O
    # prompt descrevia a ferramenta e nunca dizia que ali é circular.
    ("orchestrator_system", "1.25.0", "orchestrator_system_v1.25.0.md"),
    # 1.26.0: os `unsupported_parts` na língua da RESPOSTA, e a afirmação em vez
    # da narração. Medido (ADR 182): o F-01 devolveu, debaixo de um cabeçalho em
    # português escrito pelo servidor, "I could not resolve which specific World
    # Bank indicator corresponds to the user phrase...; the assistant asked the
    # user to choose... the user declined" — outra língua e uma descrição do que
    # se passou aqui dentro, que lida ao utilizador parece uma fuga.
    ("orchestrator_system", "1.26.0", "orchestrator_system_v1.26.0.md"),
    # 1.27.0: a diferença entre dois países é um cálculo (run_analysis), e duas
    # países nomeados são fetch_indicator_data e não across_countries, cujo ano
    # comum é arrastado pelo país pior coberto (ADR 185).
    ("orchestrator_system", "1.27.0", "orchestrator_system_v1.27.0.md"),
    # 1.28.0: a MESMA hipótese do 1.27.0 reduzida a uma linha — a diferença
    # entrou na enumeração do run_analysis e mais nada. O 1.27.0 ganhou o D-06
    # (0/3 -> 2/3) e perdeu o D-05 (3/3 -> 1/3, com um marcador por preencher a
    # chegar ao leitor); a hipótese é que o ganho vinha da enumeração e o
    # estrago do resto (ADR 185).
    ("orchestrator_system", "1.28.0", "orchestrator_system_v1.28.0.md"),
    # A segunda tentativa sobre a FRASE (ADR 191). Semeada ATIVA e não em A/B:
    # não substitui nada — só corre quando um aviso já existe, e a reescrita só
    # é aceite se melhorar o sinal que a disparou.
    ("rephrase_claim", "1.0.0", "rephrase_claim_v1.0.0.md"),
    # 1.29.0: a citação declara `kind` — o que o número É, e não só onde vive.
    # ATIVA e não em A/B: o campo é novo e o servidor VERIFICA-o contra a morada,
    # pelo que o prompt descreve um mecanismo que passou a existir. Um prompt que
    # não menciona um campo obrigatório do esquema diz algo falso sobre as
    # ferramentas, que é a exceção já adotada (ADR 194).
    ("orchestrator_system", "1.29.0", "orchestrator_system_v1.29.0.md"),
    ("orchestrator_system", "1.30.0", "orchestrator_system_v1.30.0.md"),
    # 1.31.0: a citação de um valor CALCULADO lista os pontos de que partiu
    # (ADR 259). Os campos singulares não conseguiam expressar um número
    # derivado — "a diferença entre dois países num ano partilhado" não se
    # escreve com UM país e UM ano — e o modelo era obrigado a escolher um,
    # ficando qualquer escolha errada. Medido no D-06: declara a diferença
    # 29.65, endereça a África do Sul, e o servidor escrevia 85.0 debaixo de "a
    # diferença é de ... pontos".
    #
    # ATIVA e não em A/B: o campo é novo, o servidor LÊ-o de volta contra os
    # resultados, e um prompt que não menciona um campo que o esquema expõe diz
    # algo falso sobre as ferramentas — a excepção já adotada na 1.29.0.
    ("orchestrator_system", "1.31.0", "orchestrator_system_v1.31.0.md"),
    # 1.32.0: a biblioteca `compute` (ADR 264). O `run_analysis` custa ~36s, dos
    # quais 0.85s sao o contentor e ~35s a chamada ao LLM que escreve o codigo
    # (docs/thesis/latencia_decomposicao.md). As seis operacoes que as perguntas
    # derivadas desta tese pedem calculam-se numa linha, e o servidor fa-lo em
    # milissegundos.
    #
    # ATIVA e nao em A/B: a ferramenta e nova e o prompt que nao a menciona diz
    # algo falso sobre as ferramentas disponiveis — a excecao ja adotada na
    # 1.29.0. A TAXA DE ADOCAO e que tem de ser medida: pedir ao modelo nao
    # garante que ele escolha (ADR 196 mediu 0/9 no sentido oposto).
    ("orchestrator_system", "1.32.0", "orchestrator_system_v1.32.0.md"),
    # 1.33.0: a ESCOLHA de uma pergunta "qual deles" passa a ser um campo
    # (`answer_selects`, ADR 266). Medido no D-02 com a 1.32.0: as quatro
    # corridas citaram os três valores certos, verificados, um por país, e as
    # quatro elegeram o país errado — duas Angola, duas Etiópia, nenhuma a
    # África do Sul, que é a resposta. O avaliador passou-as todas, porque
    # verificava se o nome esperado APARECIA na resposta e a pergunta nomeia os
    # três candidatos. O prompt diz também porque é que o modelo se engana: o
    # sinal que faz um valor o melhor depende da operação — uma queda é uma
    # `difference` POSITIVA e um `percent_change` NEGATIVO.
    #
    # E a FRONTEIRA da biblioteca, que o ADR 264 deixou implícita: as seis
    # operações trabalham nos valores como eles estão e não convertem unidades.
    # Medido no D-09 com a 1.32.0: o modelo chamou `ratio(GEE, PIB)`, a conta
    # está certa e verificada, e a resposta vem em Mt por DÓLAR quando a
    # pergunta pede toneladas por MILHÃO de dólares — errada por 10^12, com
    # erro relativo 0.9999999999988. A biblioteca PIOROU este caso: antes o
    # modelo ia ao `run_analysis` e o código fazia a conversão; agora tem uma
    # ferramenta de uma chamada que divide e pára ali. Ele adopta a operação
    # cujo NOME encaixa, não a que responde.
    ("orchestrator_system", "1.33.0", "orchestrator_system_v1.33.0.md"),
    # 1.34.0: o SERVIDOR nomeia o vencedor de uma pergunta "qual deles"
    # (ADR 267). A 1.33.0 tornou a escolha visível e provou que a visibilidade
    # não basta: com ela activa, o D-02 falhou as quatro corridas com o campo
    # preenchido — "the largest drop occurred in Angola: -86268 hectares (2015
    # minus 2020)", a fórmula certa e o sinal ao contrário. O `compute` passa a
    # aceitar `candidates` + `select`, aplica a operação a cada um e devolve
    # `winner`; o modelo copia o nome em vez de o deduzir.
    ("orchestrator_system", "1.34.0", "orchestrator_system_v1.34.0.md"),
    # 1.35.0: o modelo declara o CRITÉRIO e o servidor aplica o sinal (ADR
    # 267). A 1.34.0 deu-lhe `candidates` no `compute`, que elege do lado do
    # servidor, e num smoke test de seis corridas ele não o chamou uma única vez
    # — a capacidade existia e não era usada, como no ADR 196. Então a selecção
    # passa a ser verificada no hábito que ELE TEM: uma chamada por candidato,
    # `answer_selects` preenchido, e `selection_criterion` a dizer a intenção.
    # O servidor refaz a comparação sobre os inputs declarados e recusa a
    # resposta se o vencedor for outro, dizendo qual é.
    ("orchestrator_system", "1.35.0", "orchestrator_system_v1.35.0.md"),
    # 1.36.0: a REVERSÃO da instrução que causou a regressão (ADR 268). A
    # 1.32.0 dizia "PREFER IT over run_analysis whenever one of those six is
    # what the question asks for", e a frase é minha. Medido nos artefactos
    # anteriores ao `compute`: o D-02 respondia South Africa em v6, v7, v8 e v9
    # — 4/4 certas com o `run_analysis` — e passou a 0/8 com a biblioteca. A
    # pergunta "qual deles" volta ao código gerado, onde a comparação se
    # escreve e o output É a resposta. O `compute` fica para as derivadas de UM
    # número, onde mede 20/20.
    ("orchestrator_system", "1.36.0", "orchestrator_system_v1.36.0.md"),
    # 1.37.0: o `compute` SAI da lista de ferramentas (ADR 268), e portanto sai
    # do prompt. Quatro versões a tentar reger o uso da ferramenta pela
    # instrução — a 1.33.0 explicou o sinal (4/4 erradas), a 1.34.0 deu-lhe
    # `candidates` (0 chamadas em 12), a 1.35.0 pediu só o critério (0
    # declarações), a 1.36.0 encaminhou o "qual deles" de volta ao
    # `run_analysis` (0 chamadas). O precedente é o ADR 196: retirar a
    # ferramenta é melhor do que pedir ao modelo para não a usar. Descrever no
    # prompt uma ferramenta que a lista já não oferece era o confundimento que
    # o ADR 260 documentou, e é isto que o fecha.
    ("orchestrator_system", "1.37.0", "orchestrator_system_v1.37.0.md"),
    # 1.38.0: a regra dos números contradizia-se (ADR 318). "NEVER write a
    # number" empurrava o ANO da resposta para um marcador, e "Years ... are
    # ordinary text" dizia o contrário; o `field` "year"/"country_name" nunca
    # era mencionado. Medido no N-07/N-08: o modelo citava o VALOR onde a
    # pergunta pedia o ano em 6 de 6 corridas. Uma regra só, com um exemplo
    # que não está em nenhum conjunto de avaliação (Mongólia).
    ("orchestrator_system", "1.38.0", "orchestrator_system_v1.38.0.md"),
    # 1.39.0: a parte do ponto escolhe-se NA FRASE — {v1:year}, {v1:country}
    # (ADR 318). A 1.38.0 explicava o `field` e mesmo obrigatório o modelo
    # escolhia mal num JSON separado da frase: o ano saía valor em 3 de 6, e o
    # N-09 regrediu para "the country ... was {v1}". Parte da 1.37.0, não da
    # 1.38.0; a regra contraditória dos anos sai.
    ("orchestrator_system", "1.39.0", "orchestrator_system_v1.39.0.md"),
    # 1.40.0: uma variação tem DOIS anos — {v1:start} e {v1:end} (ADR 318).
    # A 1.39.0 só tinha {v1:year}, e "de 2013 a 2018" ficava sem o primeiro.
    ("orchestrator_system", "1.40.0", "orchestrator_system_v1.40.0.md"),
    # 1.41.0: as outras partes de um ponto também se escrevem na frase —
    # {v1:indicator}, {v1:first_year}, {v1:last_year}, {v1:unit}, {v1:count}
    # (ADR 319). Medido no M-14: "valores de {v1} até {v1}".
    ("orchestrator_system", "1.41.0", "orchestrator_system_v1.41.0.md"),
    # 1.42.0: os VALORES das pontas de uma variação — {v1:start_value} e
    # {v1:end_value} (ADR 322). Medido no N-04: "(de {v2} em 2010 para {v3} em
    # 2023)" com v2 e v3 nunca citados.
    ("orchestrator_system", "1.42.0", "orchestrator_system_v1.42.0.md"),
    # 1.43.0: "escreve o país EM TEXTO ou como {v1:country}, nunca os dois lado a
    # lado" (ADR 333). Medido na última ida do M-07, 10 respostas cada: o nome e
    # o marcador juntos ("Polónia {v1:country}") em 4/10 com a 1.42.0, 2/10 com
    # esta; o N-09, onde o país É a resposta, sem repetição nas duas. O resto
    # fica com o servidor, que não escreve um nome já escrito ao lado.
    ("orchestrator_system", "1.43.0", "orchestrator_system_v1.43.0.md"),
    # 1.44.0: um país com valor citado escreve-se SEMPRE como {v1:country},
    # nunca pelo nome (ADR 333). Na última ida do M-07, nome + marcador
    # ("Polónia Polônia"): 4/10 com a 1.42.0, 2/10 com a 1.43.0, 0/13 com esta;
    # o N-09 ("qual destes") usa o marcador em 5/5 (0/10 com a 1.43.0).
    ("orchestrator_system", "1.44.0", "orchestrator_system_v1.44.0.md"),
    # 1.45.0: o país é escrito pelo modelo, em texto, na gramática da língua da
    # resposta; {v1:country} sai do prompt (ADR 336). Com o marcador o servidor
    # escrevia só o nome e o artigo faltava ("em Polónia") — e dar-lho por tabela
    # só servia uma língua. Contexto gravado: M-07 4/4 e N-09 4/4 sem marcador
    # de país, sem nome repetido, artigos certos.
    ("orchestrator_system", "1.45.0", "orchestrator_system_v1.45.0.md"),
    # 1.46.0: uma série de apoio pedida por si é a resposta (ADR 369)
    ("orchestrator_system", "1.46.0", "orchestrator_system_v1.46.0.md"),
    # 1.47.0: sem a frase "é uma série de apoio" — saía declarada como sem fonte (ADR 369)
    ("orchestrator_system", "1.47.0", "orchestrator_system_v1.47.0.md"),
    # 1.48.0: list_catalog_indicators na lista de ferramentas (ADR 440).
    ("orchestrator_system", "1.48.0", "orchestrator_system_v1.48.0.md"),
    ("ingestion_context", "1.0.0", "ingestion_context_v1.0.0.md"),
    ("ingestion_context", "1.1.0", "ingestion_context_v1.1.0.md"),
    ("translate_indicator_options", "1.0.0", "translate_indicator_options_v1.0.0.md"),
    # O CHÃO da escada da H1 (§7.4, condição 1): o modelo sozinho, sem
    # ferramentas e sem recuperação. Não serve pedidos — só a avaliação o
    # carrega, pelo arnês. Fica aqui, versionado como os outros, porque a versão
    # tem de aparecer no resultado de uma corrida: um chão medido com um prompt
    # que ninguém consegue identificar não é comparável com nada.
    # O desenho e o que foi deliberadamente deixado de fora estão em
    # src/agents/prompts/README_baseline.md.
    # A condição da H1b (SANDBOX_ENABLED=false): o mesmo prompt do orquestrador
    # com o `run_analysis` substituído por "calcula tu", derivado do v1.30.0 com
    # quatro substituições. Não serve pedidos — só a avaliação o carrega, e só
    # com a flag desligada.
    (
        "orchestrator_system_mental_arithmetic",
        "1.0.0",
        "orchestrator_system_mental_arithmetic_v1.0.0.md",
    ),
    # 1.1.0: o mesmo `inputs` da 1.31.0, sem a regra do run_analysis.
    (
        "orchestrator_system_mental_arithmetic",
        "1.1.0",
        "orchestrator_system_mental_arithmetic_v1.1.0.md",
    ),
    # A condição (2) da escada da H1 (VERIFY_NUMBERS_ENABLED=false, ADR 397): o
    # v1.47.0 com os marcadores trocados por "escreve tu os números", como a
    # §7.4 descreve a condição. Só a avaliação o carrega, e só com a flag
    # desligada.
    (
        "orchestrator_system_prose_numbers",
        "1.0.0",
        "orchestrator_system_prose_numbers_v1.0.0.md",
    ),
    # 1.1.0: arredondado a duas casas, como uma pessoa escreve (decisão do
    # David, 2026-12-06); a 1.0.0 copiava o número cru ("15.416666666666664%").
    (
        "orchestrator_system_prose_numbers",
        "1.1.0",
        "orchestrator_system_prose_numbers_v1.1.0.md",
    ),
    # 1.2.0: citações com três campos (placeholder, value, source_tool_call_id);
    # o servidor lê o país, o indicador e o ano do resultado (ADR 422). Os
    # outros seis eram ~80 % dos tokens de saída do passo final.
    (
        "orchestrator_system_prose_numbers",
        "1.2.0",
        "orchestrator_system_prose_numbers_v1.2.0.md",
    ),
    # 1.3.0: sem citações nem eleição por rótulo; o servidor encontra cada
    # número escrito nos resultados e faz a linhagem (ADR 428).
    (
        "orchestrator_system_prose_numbers",
        "1.3.0",
        "orchestrator_system_prose_numbers_v1.3.0.md",
    ),
    # 1.4.0: list_catalog_indicators na lista de ferramentas (ADR 440).
    (
        "orchestrator_system_prose_numbers",
        "1.4.0",
        "orchestrator_system_prose_numbers_v1.4.0.md",
    ),
    ("baseline_closed_book", "1.0.0", "baseline_closed_book_v1.0.0.md"),
    # 1.1.0: o modelo passa a DECLARAR os números que afirma, num campo, em vez
    # de os deixar para o medidor ler da prosa.
    #
    # Não é um ajuste de redação — é uma correção de MEDIÇÃO, e vem de um caso
    # medido. O L-05 respondeu "não tenho acesso a bases de dados, não posso dar
    # um número exato" e seguiu com um procedimento numerado; os `(1)`, `(2)` e
    # `100` desse procedimento contaram como números afirmados, e uma ABSTENÇÃO
    # foi classificada como resposta errada com 99.95% de erro. Contar dígitos
    # não distingue as duas coisas, e o par (erro, lacuna) da §7.4 depende
    # exactamente dessa distinção.
    #
    # O custo, declarado: pedir um campo para o número mexe ligeiramente no
    # botão da abstenção, que é o botão que este prompt se proíbe de afinar. A
    # fraseagem é neutra ("empty if you are not asserting any figure") e espelha
    # o que a prosa já fazia, mas a taxa de abstenção medida não é idêntica à de
    # prosa pura. A alternativa era manter uma medição errada em 1 de 6 casos.
    ("baseline_closed_book", "1.1.0", "baseline_closed_book_v1.1.0.md"),
    # 1.2.0: proíbe responder com uma PERGUNTA, e manda escolher o ano mais
    # recente que conhece quando a pergunta não nomeia nenhum.
    #
    # Medido: o D-06 respondeu "¿De qué año quieres la comparación?" em vez de
    # dar a diferença. Num braço de UMA chamada não há segundo turno, pelo que
    # perguntar de volta não é uma resposta possível — é só uma forma de não
    # responder, e contava como lacuna sem o ser.
    #
    # E NÃO é o botão da abstenção outra vez: a condição (3) resolve o ano no
    # SERVIDOR quando a pergunta não o nomeia (ADR 200, o ano partilhado mais
    # recente). Dar ao chão a mesma possibilidade equaliza as duas condições em
    # vez de afinar uma — sem isto, o degrau (1)->(2) media em parte quem tem
    # licença para escolher o ano, e não o efeito de ter dados reais.
    ("baseline_closed_book", "1.2.0", "baseline_closed_book_v1.2.0.md"),
    # Juiz de fundamentação, SÓ da avaliação: a métrica de produção deu 0/69 nos
    # dois retidos e não serve para comparar condições (ADR 370).
    ("grounding_judge", "1.0.0", "grounding_judge_v1.0.0.md"),
    # 1.1.0: atribuições de fonte são no_claim; um elemento em falta basta para parcial (ADR 370)
    ("grounding_judge", "1.1.0", "grounding_judge_v1.1.0.md"),
    # 1.2.0: nas parciais, a frase só com o que tem suporte, por eliminação (ADR 377)
    ("grounding_judge", "1.2.0", "grounding_judge_v1.2.0.md"),
    # 1.3.0: a reescrita pode corrigir a gramática e usar o que os excertos dizem (ADR 378)
    ("grounding_judge", "1.3.0", "grounding_judge_v1.3.0.md"),
    # 1.4.0: conta as afirmações de cada frase e as sustentadas — fidelidade (ADR 380)
    ("grounding_judge", "1.4.0", "grounding_judge_v1.4.0.md"),
    # 1.5.0: "meta" separado de "no_claim" — ofertas, frases sobre a resposta e
    # frases que só dizem a fonte saem do texto; títulos e transições ficam (ADR 430).
    ("grounding_judge", "1.5.0", "grounding_judge_v1.5.0.md"),
    # 1.6.0: cada excerto traz a fonte; uma atribuição a outra fonte é parcial e a
    # reescrita corrige-a ou tira-a (ADR 443).
    ("grounding_judge", "1.6.0", "grounding_judge_v1.6.0.md"),
    # Reescreve uma frase parcial sem o elemento sem suporte (ADR 373).
    ("supported_rewrite", "1.0.0", "supported_rewrite_v1.0.0.md"),
    # 1.0.1: chavetas do exemplo {v1} escapadas — o format rebentava (ADR 373).
    ("supported_rewrite", "1.0.1", "supported_rewrite_v1.0.1.md"),
]


# Versões que existem para serem MEDIDAS, não para servir. Sem isto o seed
# ativava-as ao criá-las, e uma versão seguinte passava a servir pedidos reais
# só por ter sido semeada — o oposto da disciplina de A/B. Observado: a 1.19.0
# ficou ativa no seed sem ninguém o decidir, e teve de ser revertida à mão
# antes de ser activada de propósito (ADR 178).
NOT_ACTIVATED = {
    ("contextualizer_rewrite", "2.3.0"),
    ("orchestrator_system", "1.17.0"),
    ("orchestrator_system", "1.18.0"),
    # A/B contra a taxa base medida do D-06 (ADR 185). Semeada inativa: ao
    # contrário de 1.19.0/1.21.0/1.22.0, esta não corrige nada de FACTUALMENTE
    # falso sobre as ferramentas — a lista do run_analysis omitia a diferença,
    # mas já dizia "qualquer cálculo real". É uma aposta na redação, logo mede-se.
    ("orchestrator_system", "1.27.0"),
    ("orchestrator_system", "1.28.0"),
    ("system_answer", "1.1.0"),  # retirada, ADR 440
}


async def _exists(name: str, version: str) -> bool:
    session_factory = get_session_factory()
    async with session_factory() as session:
        row = await session.scalar(
            select(PromptVersion).where(
                PromptVersion.name == name, PromptVersion.version == version
            )
        )
    return row is not None


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    for name, version, filename in PROMPT_REGISTRY:
        if await _exists(name, version):
            logger.info(
                "prompt_seed_skip_existing", extra={"prompt_name": name, "version": version}
            )
            continue
        template = (PROMPTS_DIR / filename).read_text()
        activate = (name, version) not in NOT_ACTIVATED
        await create_prompt_version(name, version, template, activate=activate)
        logger.info("prompt_seed_created", extra={"prompt_name": name, "version": version})


if __name__ == "__main__":
    asyncio.run(main())
