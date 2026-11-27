# Fundamentação do texto: citação, juiz e o que chega ao leitor (ADRs 370–377)

> **Decisão final: secção 10.** As secções 5 a 9 registam o percurso — as
> alternativas medidas e porque foram deixadas — e continuam válidas como
> resultados; a decisão de produção é a da secção 10 (ADR 377).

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

## 5. Primeira decisão (substituída pela secção 10)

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


## 9. A apresentação sem juiz (ADR 376, opção A — substituída pela secção 10)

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


## 10. Decisão final: o juiz no caminho da resposta (ADR 377, 2026-11-26)

**Decisão do autor:** o objectivo do sistema é que **todas as respostas do chat
estejam certas e verificadas**. Os números já o estavam (invariante #1); o texto
passa a estar também, pelo juiz validado no caminho da resposta. O custo em
latência é aceite.

### Como funciona

Numa resposta RAG (com excertos entregues; nunca em Knowledge Mode), antes de sair:

1. **Uma chamada ao juiz** (`grounding_judge` 1.3.0) julga cada frase contra os
   excertos que o modelo recebeu e, nas parciais, devolve na mesma chamada a frase
   reescrita só com o que os excertos sustentam, com a gramática corrigida.
2. O servidor aceita essa versão se não for mais de 50 % mais longa do que a frase
   (`reescrita_aceitavel`); senão, a frase sai. (A guarda de 2.0, "só eliminação",
   ADR 377, deixava frases partidas e foi trocada por esta no ADR 378.)
3. Saem as frases **não sustentadas**, as parciais cuja versão não é uma
   eliminação, e as que o modelo declarou como conhecimento próprio.
4. O leitor vê o texto verificado, a lista dos documentos e, se houve cortes, uma
   linha: "Foram retiradas N afirmação(ões) que as fontes consultadas não
   sustentam."

### Porque é uma chamada e não três

A primeira versão (secção 4, ADR 373) julgava, reescrevia numa chamada à parte e
julgava outra vez: **+9,5 s** na latência média RAG. A versão final faz o juiz dar a
reescrita na mesma chamada e troca o segundo julgamento por uma verificação
determinística (só eliminação). Medido em 8 perguntas RAG do retido 1, contra as
mesmas sem filtro: **+7,3 s** (15,1 → 22,5 s). De 40 frases, 3 retiradas e 3
reescritas.

### O juiz que decide

| prompt | κ contra os 40 rótulos do autor |
|---|---|
| 1.0.0 | 0,43 |
| 1.1.0 | 0,74 |
| 1.2.0 (versão só por eliminação) | 0,64 |
| 1.3.0 (reescrita com a gramática corrigida e o que os excertos dizem) | 0,71 |
| **1.4.0** (mais a contagem de afirmações por frase, ADR 380) | **0,65** |

A 1.2.0 tinha a regra "só eliminação" (ADR 377), que deixava frases partidas
("…dependentes da natureza; e dos recursos hídricos"). A 1.3.0 (ADR 378, decisão
do autor) deixa o juiz reescrever com o mínimo de mudanças, corrigir a gramática e
usar o que os excertos dizem, sem acrescentar o que não dizem; o servidor só
rejeita uma versão mais de 50 % mais longa do que a frase. Quem confirma que o
conteúdo novo está nos excertos é o próprio juiz — o servidor não o consegue
palavra a palavra, porque as respostas e os excertos estão em línguas diferentes.
Teste rápido (4 respostas, 38 frases): 13 reescritas, das quais 11 limpas, 2 com
conteúdo novo do excerto que muda o que a frase diz, 1 gramaticalmente partida. A
taxa de parciais nos retidos não muda (66 com a 1.1.0, 71 com a 1.3.0, em 350).

### O que se ganha e o que se paga — e porque a tese o deve dizer assim

- **Ganho**: o que chega ao leitor é sustentado pelos excertos que o sistema leu,
  frase a frase, como os números o são pela API. A resposta inteira passa a ser
  "informação verificada", que é o tema da tese.
- **Preço em latência**: ~+7 s por resposta RAG (cerca de 15 % das perguntas).
- **Preço em conteúdo, medido** (`veracidade_do_nao_sustentado.md`): do que o juiz
  dá como não sustentado, 45 % estava no corpus mas não nos excertos (falha de
  recuperação) e outros ~41 % é verdadeiro ou plausível; só 1 afirmação falsa sobre
  o mundo em 70 frases verificadas. **O filtro retira sobretudo informação
  verdadeira que o sistema não consegue provar.** É a escolha certa para um
  sistema de informação verificada — "verificado" quer dizer "sustentado pelas
  fontes que o sistema consultou", não "verdadeiro" — e é o argumento para melhorar
  a recuperação (H3): cada trecho que a pesquisa não traz é conteúdo certo que o
  filtro corta.
- **Preço do erro do juiz**: com κ = 0,64, algumas frases certas saem e algumas
  parciais ficam.
- **A medição muda** (ADR 379): ver a secção 11.

### O que fica do percurso, para a tese

- **Citação por frase (ADR 372)**: continua por dentro — os ids ordenam a lista de
  fontes e servem as métricas —, mas o leitor não os vê (ADR 376).
- **Marcar "documentado / não documentado" sem juiz é impossível**: o modelo não
  marca o que é seu (0 em 6) e a falta de citação erra 2 em cada 3 marcas.
- **Os números de relatórios** são conferidos pelo servidor no texto do excerto
  (unidade incluída) e escritos por ele com a citação.
- **Juiz fora do caminho (ADR 373)** — rejeitado pelo objectivo, não pelos números:
  a medição do custo (+9,5 s → +7,3 s) é o que a secção 10 reporta.

### Texto de partida (inglês, para rever)

> *§5.2/§5.7* — Grounded answers pass a per-sentence support check before
> release. A validated LLM judge (κ = 0.71 against the author's labels on 40
> sentences) rates each sentence against the excerpts delivered to the agent and,
> for partially supported sentences, returns in the same call a minimally edited
> version that keeps only what the excerpts support; the server rejects versions
> more than 50 % longer than the original, and removes unsupported sentences,
> rejected rewrites and sentences the agent declared as its own knowledge. The reader is
> told how many statements were removed. On eight grounded questions the check
> added 7.3 s to mean latency (15.1 → 22.5 s), down from 9.5 s for a first design
> that rewrote and re-judged in separate calls.

> *§11* — The check enforces support by the retrieved excerpts, not truth: in an
> offline verification of 70 sentences the judge rated unsupported, 45 % were
> supported elsewhere in the corpus and most of the rest were true or plausible
> general knowledge; only one false claim about the world was found. The filter
> therefore removes mostly true content the system cannot prove, which makes
> retrieval recall (H3) a direct determinant of answer completeness.


## 11. Como se mede, com o juiz no caminho da resposta (ADR 379)

**Um só juiz.** O juiz que decide o que sai julga todas as frases antes de cortar
ou reescrever; esses veredictos são a medida da fundamentação do texto que o modelo
escreveu. Não há segundo juiz offline nas corridas.

**Métricas do texto do modelo** (bloco `intervencao_do_juiz` no resumo de cada
corrida), sobre as frases das respostas RAG:

| métrica | o que conta | o que diz |
|---|---|---|
| frases intactas | o juiz deixou como estavam | quanto o modelo já escreve sustentado pelos excertos |
| frases reescritas | tinham um acrescento sem fonte, corrigido | quanto o modelo acrescenta às fontes |
| frases retiradas | sem fonte nenhuma | quanto o modelo inventa por inteiro |
| respostas com intervenção | ≥ 1 reescrita ou retirada | quantas respostas não sairiam verificadas sem o juiz |

São estas que comparam condições (p.ex. H2b: se a recuperação forçada faz o modelo
acrescentar menos, as reescritas descem). Exemplo, teste rápido de 4 respostas (38
frases): 66 % intactas, 34 % reescritas, 0 % retiradas, 4/4 com intervenção.

**O κ não é uma métrica do sistema.** É a calibração do instrumento, medida uma vez
(κ = 0,71 contra os 40 rótulos do autor, juiz 1.3.0): é o que permite ler "o juiz
reescreveu 34 %" como "34 % das frases tinham um acrescento que o autor também
cortaria". Não se mede por corrida.

**A resposta final não se mede pela fundamentação**: depois do juiz, ela está
sustentada pelos excertos por construção. A sua qualidade mede-se por:
1. **se ainda responde à pergunta** — as asserções de cada caso (passou/falhou),
   que apanham um juiz que corta demais;
2. **quanto se perdeu** — a taxa de frases retiradas;
3. **quanto custou** — a latência a mais.

> *§7.2* — With the support check in the response path, text groundedness is
> measured by the judge's own interventions on the agent's draft: the share of
> sentences it left intact, rewrote or removed, and the share of answers it had to
> modify. The judge was validated once against the author's labels (κ = 0.71); the
> final answer is supported by construction, so its quality is measured instead by
> the per-case assertions, by how much content was removed, and by the added
> latency.


## 12. Fidelidade por afirmação (ADR 380)

**Inspirada no RAGAS faithfulness** (Es et al., 2023: afirmações da resposta
sustentadas pelo contexto recuperado / afirmações) e no argumento do **FActScore**
(Min et al., EMNLP 2023: uma frase mistura muitas vezes factos certos e errados —
~40 % das frases do ChatGPT no artigo —, e contar por frase esconde isso).

O juiz (1.4.0), na MESMA chamada, conta por frase as afirmações e as sustentadas:
"As cheias afectam escolas, estradas e a pesca" são 3 afirmações; com escolas e
estradas nos excertos, 2 sustentadas.

| métrica | definição |
|---|---|
| **fidelidade** | afirmações sustentadas pelos excertos / afirmações, no texto do modelo antes do corte |
| fidelidade média por resposta | a mesma razão por resposta, em média (cada resposta pesa o mesmo) |
| respostas fundamentadas | respostas com todas as afirmações sustentadas |

Teste rápido (3 respostas, 96 afirmações): fidelidade **0,865**; por resposta 0,89
(HI2-01), 0,72 (HI2-06), 0,97 (HI2-10); 0 de 3 inteiramente fundamentadas. Por
frase as três seriam iguais ("tiveram intervenção"); por afirmação, a HI2-10 está
quase toda certa e a HI2-06 tem um quarto das afirmações sem fonte.

**Diferenças face aos originais, a declarar:**
- o RAGAS decompõe e verifica em duas chamadas; aqui é uma só (o juiz faz as duas),
  para não acrescentar latência — mais barato, decomposição menos controlada;
- a verificação é contra os excertos que o modelo recebeu (como o RAGAS), não contra
  uma fonte de conhecimento completa (como o FActScore). O corpus do Banco Mundial
  é tomado como certo (decisão do autor), pelo que "sustentado pelos excertos"
  conta como verificado; a precisão contra o corpus inteiro não é medida;
- o κ valida os rótulos das frases, não as contagens de afirmações.

> *§7.2* — Following RAGAS faithfulness, text groundedness is also reported at the
> claim level: the judge counts, in the same call, the claims each sentence makes
> and how many the delivered excerpts support. Faithfulness is supported claims
> over claims in the agent's draft. Unlike RAGAS, decomposition and verification
> share one call; unlike FActScore, claims are checked against the delivered
> excerpts rather than a full knowledge source, the World Bank corpus being taken
> as correct.
