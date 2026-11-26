# Fundamentação do texto: citação por frase, juiz fora do caminho da resposta (ADRs 370–373)

Nota de decisão para a escrita da tese (§5.2 regimes, §5.7 RAG, §5.11 tecnologias
consideradas e excluídas, §7 avaliação, §11 limitações). Pós-avaliação: nada
aqui altera os números dos retidos (ADRs 365, 368).

## 1. O problema

O sistema tem duas classes de conteúdo numa resposta RAG, com garantias diferentes:

- **números** — vêm sempre da API do Banco Mundial, pela morada que o modelo
  declara; o servidor lê-os e verifica-os (invariante #1). Garantia dura.
- **texto** — a síntese dos excertos dos relatórios. Até aqui, a única verificação
  era a métrica de fundamentação da proposta (0,5 × cosseno + 0,5 × palavras em
  comum, limiar 0,75), que deu **0 de 69** respostas RAG acima do limiar nos dois
  retidos: mede semelhança de palavras, e uma tradução fiel fica perto de 0,4. O
  aviso de baixa confiança, desenhado como excepção, saía em 100 % das respostas
  e por isso não informava nada.

## 2. A régua: um juiz validado (ADR 370)

Para comparar soluções foi preciso primeiro uma régua que funcionasse. Juiz LLM
(gpt-5-mini, prompt `grounding_judge`), frase a frase, contra os excertos que o
modelo recebeu: `supported` / `partially_supported` / `not_supported` / `no_claim`.

| prompt | κ de Cohen contra os rótulos do autor (40 frases) |
|---|---|
| 1.0.0 | 0,43 — atribuições de fonte lidas como afirmações; parciais arredondadas |
| **1.1.0** | **0,74** — as duas regras escritas (na mesma amostra: optimista) |

Nos retidos, com a 1.1.0: 80,3 % e 64,8 % das frases sustentadas, 0 % na métrica
de produção. As frases não totalmente sustentadas são quase sempre **uma lista
certa com um item a mais**, vindo do conhecimento do modelo ("…e a pesca",
"…e habitação"), não invenções de raiz.

## 3. As três camadas que a indústria usa

| camada | o quê | exemplos |
|---|---|---|
| 1. citação por afirmação | cada frase liga-se ao excerto de onde vem | Citations API (Anthropic), Cohere RAG, Vertex grounding, Perplexity |
| 2. verificação antes de sair | um classificador/juiz bloqueia, reescreve ou marca o que não tem suporte | Bedrock contextual grounding, Azure groundedness detection, NeMo Guardrails, HHEM, Lynx |
| 3. monitorização offline | amostras julgadas por um juiz, painéis, revisão humana | RAGAS, TruLens |

A camada 2 é a mais cara (uma chamada por resposta) e é sobretudo usada em
setores regulados; o comum é 1 + 3.

## 4. O que foi construído e medido (piloto: 22 perguntas RAG dos dois retidos, 1 passagem)

**Camada 1 — citação por frase (ADR 372).** Cada excerto chega ao modelo com um id
(`e1`, `e2`…); o modelo termina cada frase que usa um excerto com o id ("… [e2].");
o servidor transforma os ids em números de fonte, pela ordem do texto, e a nota de
fontes lista-os com o mesmo número; um id inventado sai do texto. Interruptor
`TEXT_CITATIONS_ENABLED`.

| | sem citações | com citações |
|---|---|---|
| frases sustentadas (juiz) | 80,3 % | 80,6 % |
| frases com afirmação que citam | — | 76 % |
| das citadas, sustentadas | — | 86 % |
| ids inventados | — | 0 |
| latência média RAG | 16,1 s | 15,3 s |

A citação **não torna o texto mais fundamentado** (empate), e era o esperado: torna
visível de onde vem cada frase, não muda o que o modelo escreve. O ganho é a
**verificabilidade** — o leitor pode conferir cada frase contra a fonte.

**Camada 2 — só sai o que tem suporte (ADR 373).** O juiz no caminho da resposta:
frases não sustentadas saem; parciais são reescritas sem o elemento apontado e
julgadas outra vez (ficam se passarem a sustentadas); o que o modelo declarou como
conhecimento próprio sai. Interruptor `SENTENCE_CHECK_ENABLED`.

| | citações, sem filtro | citações + filtro com juiz |
|---|---|---|
| latência média RAG | 15,3 s | **24,8 s (+9,5 s)** |
| latência p50 RAG | 13,9 s | 21,2 s (+7,3 s) |
| frases parciais (de 106) | chegam ao leitor | 16: 10 reescritas e confirmadas, 6 retiradas |
| frases não sustentadas | 0 | 0 |

Dois defeitos vistos nos exemplos: uma reescrita acrescentou conteúdo do excerto
em vez de só apagar (HI-01), e uma ficou gramaticalmente partida (HI2-10).

**Alternativa sem juiz — a regra da citação** (simulada sobre o piloto): toda a
frase sem citação sai. Custo zero, mas falha nos dois sentidos: deixa passar 8 de
55 frases citadas que o juiz dá como parciais (confia na citação do modelo) e tira
11 frases sustentadas que não citavam, mais 13 frases de ligação.

## 5. A decisão (do autor, 2026-11-26)

**Dois níveis de garantia, cada um justificado pelo custo:**

- **números: verificados à força.** Um número errado engana, e verificá-lo é
  gratuito (a morada).
- **texto: proveniência visível, auditada fora do caminho da resposta.** Cada
  frase com fonte leva o seu número; uma frase sem número não o tem, e a resposta
  diz, numa linha, "As frases sem número de fonte não vêm dos documentos
  consultados." Não se repetem as frases numa lista (ficava feio e redundante), e
  não se cala o facto.
- **o juiz não corre em produção**, pelo custo e pela latência (+7 a 10 s por
  resposta RAG, medido), que o ganho medido — retirar acrescentos pequenos, sem
  invenções de raiz — não paga. Corre em testes e na análise de **amostras
  aleatórias de respostas reais** (`AMOSTRA=N python -m evals.juiz_fundamentacao`),
  que estão fora de qualquer conjunto sobre o qual se iterou.
- **o filtro com o juiz fica no código, desligado**, como condição avaliada — na
  tese entra como "medido e rejeitado pelo custo", como o HyDE (ADR 351).
- **Knowledge Mode inalterado**: sem excertos, a resposta sai do conhecimento do
  modelo com o aviso obrigatório (§5.2).

## 6. Limitações a declarar (§11)

- O juiz é da mesma família do modelo que escreve; κ = 0,74 medido na amostra que
  mostrou os desvios da versão anterior.
- A citação é do modelo: 14 % das frases citadas não são totalmente sustentadas
  pelo excerto citado. A linha "frases sem número…" diz de onde o texto NÃO vem;
  uma frase COM número não fica, por isso, garantida.
- A verificação do texto é por amostragem, não por resposta: uma resposta
  concreta pode chegar ao leitor com um acrescento sem fonte numa frase citada.

## 7. Texto de partida (inglês, para rever)

> *§5.7* — Each retrieved excerpt reaches the agent with a short id, and every
> sentence drawn from an excerpt ends with that id; the server turns ids into
> numbered sources, in order of first use, and drops ids that were not delivered
> in the turn. Sentences without a source number are stated as not coming from
> the consulted documents, in one line rather than by repeating them.

> *§5.11* — A per-sentence support check in the response path (an LLM judge that
> removes unsupported sentences and rewrites partially supported ones) was built,
> measured and left disabled: on 22 grounded questions it added 9.5 s to the mean
> latency (p50 +7.3 s), while the content it removed consisted of small unsourced
> additions to otherwise supported sentences — none of the sentences was
> unsupported outright. The judge is used offline, on test runs and on random
> samples of real answers.

> *§7* — Text groundedness is measured with an LLM judge validated against the
> author's labels (κ = 0.74 on 40 sentences), because the proposal's
> similarity-based metric placed every grounded answer below its threshold.

## 8. O que os números do piloto medem (para não os ler mal)

Sobre as 72 frases COM afirmação do piloto com citações (as de ligação, ofertas e
atribuições ficam de fora):

- **55 citam pelo menos um excerto; 17 não citam nenhum (24 %).** Das 17, 11 estão
  sustentadas — quase todas frases de abertura ou de fecho que resumem o resto
  ("Taken together, these risks threaten housing, transport, fisheries…") — e 6
  são parciais. Uma regra "sem citação, sai" cortaria sobretudo a estrutura da
  resposta, e quase sempre certa.
- **86 % das citadas estão sustentadas** (47 de 55) pelos excertos do turno — o
  juiz vê TODOS os excertos, não só o citado. Para a precisão da citação em si:
  nas 47 sustentadas, o excerto que o juiz aponta como melhor suporte está entre
  os citados em 46 (~98 %).
- **O juiz mede fidelidade aos excertos recuperados, não verdade.** Uma frase
  verdadeira que não está em nenhum excerto sai parcial ou não sustentada; os
  números dependem da recuperação (medida à parte, na H3). Em Knowledge Mode (zero
  excertos) o juiz não corre e a resposta fica fora da métrica.

> *Groundedness here means support by the excerpts delivered to the agent in that
> turn, not factual correctness; it is conditional on retrieval, which H3 measures
> separately.*

Ver também o ADR 374: numa resposta com citações, o aviso da métrica de semelhança
deixou de aparecer ao leitor.


## 9. A apresentação final (ADR 376, opção A)

O que o leitor vê numa resposta RAG: o texto, sem números de citação; uma linha
fixa — "Resposta baseada nos documentos listados abaixo; pode incluir contexto
geral que não consta deles." — e a lista de todos os documentos que o modelo
recebeu. Os ids das citações continuam a existir por dentro: ordenam a lista e
servem as métricas offline.

Porque não se marca "documentado / não documentado" frase a frase: sem o juiz
não há sinal fiável. O modelo não marca o que é seu (0 frases em 6 respostas,
mesmo com a regra obrigatória), e marcar pela falta de citação erraria 2 em cada
3 marcas (11 das 17 frases sem citação estão nos documentos). Uma marca errada
numa frase certa é pior do que nenhuma; a linha fixa não afirma nada que o
sistema não saiba. A distinção mede-se por amostragem, com o juiz.

> *§5.7 (rev.)* — Grounded answers list every document the agent received and
> state, in one fixed line, that they may include general context not found in
> those documents. Per-sentence provenance is kept internally (excerpt ids) and
> used for the source ordering and for offline evaluation, but not shown: without
> a per-answer judge, neither the model's self-marking (never used in practice)
> nor the absence of a citation (wrong for two thirds of uncited sentences) is a
> reliable signal of what is not in the documents.
