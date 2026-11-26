# Veracidade do que o juiz dá como não sustentado — piloto (2026-11-26)

Pergunta: quando o juiz diz que uma frase é **parcial** (tem um elemento que os
excertos não sustentam), esse elemento é **verdadeiro** ou o modelo inventou-o?

Análise offline, para a tese. O sistema não usa nada disto: a web foi usada só aqui
(o sistema continua sem acesso à web, ADR 109b).

## Método

Sobre as 14 frases parciais do piloto com citações (22 respostas RAG, ADR 372):

1. **Corpus completo.** A frase é pesquisada em todo o corpus do Banco Mundial (com
   o filtro do país do caso, top-8 híbrido) e o juiz 1.1 julga-a outra vez contra
   esses trechos. Se passa a sustentada, o elemento é verdadeiro segundo o Banco
   Mundial — o que falhou foi a recuperação, não o modelo.
2. **Fontes externas**, para o que o corpus não confirma: pesquisa web contra
   fontes de autoridade (Banco Mundial, agências da ONU, ONG com relatórios
   publicados, dados nacionais).

## Resultado

| caso | elemento que faltava nos excertos | corpus completo | fontes externas | veredicto |
|---|---|---|---|---|
| HI-03 | cadeias de abastecimento / segurança alimentar | ✅ sustentado | — | **verdadeiro (corpus)** |
| HQ-02 | melhorias e reúso de água num só excerto | ✅ | — | **verdadeiro (corpus)** |
| HI2-06 | fertilização e gestão de pastagens (Brasil) | ✅ | — | **verdadeiro (corpus)** |
| HI2-09 | financiamento privado nos transportes (Brasil) | ✅ | — | **verdadeiro (corpus)** |
| HQ2-02 | cobertura incompleta do serviço de energia (STP) | ✅ | — | **verdadeiro (corpus)** |
| HI-05 | falhas de furos em secas anteriores (Angola) | ✗ na pesquisa de verificação | o próprio CCDR: "80 percent of existing boreholes were nonfunctional" (2015–16), visto na validação | **verdadeiro (corpus, não recuperado)** |
| HI-01 | custos financeiros / ativos de carvão ao fechar (África do Sul) | ✗ | risco de transição > US$120 mil milhões (CPI/AFD, citado pela Brookings) | **verdadeiro** |
| HI2-01 | deslocação de populações (Moçambique, cheias e ciclones) | ✗ | ~400 000 deslocados pelo Idai (OCHA/USAID) | **verdadeiro** |
| HI2-03 | efeitos na pesca da subida do mar (STP) | ✗ | o CCDR de STP liga o aquecimento do oceano à pressão sobre as pescas; ~20 % da força de trabalho na pesca artesanal (GFDRR) | **verdadeiro** |
| HI-05 | migração por causa da seca (Angola); culturas menos nutritivas | ✗ | > 7 000 angolanos para a Namíbia em 2021 (Amnistia); a parte das culturas não confirmada | **parcialmente verdadeiro** |
| HI-03 | restauro de dunas, infraestrutura verde, gestão do sargaço como medidas do relatório | ✗ | o CCDR recomenda proteger ecossistemas costeiros; restauro de dunas existe (ONG local); sargaço não encontrado | **parcialmente verdadeiro (atribuição ao relatório não confirmada)** |
| HI2-06 | o arroz como fonte importante de metano no Brasil | ✗ | o arroz é ~2 % das emissões agrícolas; a pecuária ~92 % (Climate Bonds, SEEG) | **falso / exagerado** |
| HI2-06 | incentivos fiscais e monitorização "garantem" a escala | ✗ (o corpus tem instrumentos fiscais e MRV) | — | **inferência, não verificável** (o tom de garantia) |
| HI2-10 | as intervenções "podem proteger meios de subsistência e reduzir pobreza" | ✗ | — | **inferência, não verificável** |

**Totais (14):** 9 verdadeiros — 6 no próprio corpus, 3 confirmados fora —, 2
parcialmente verdadeiros, 1 falso/exagerado, 2 inferências não verificáveis.

## Leitura

- **Quase metade do "não sustentado" (6 de 14) estava no corpus.** Não foi o modelo
  a inventar: foi a recuperação a não trazer o trecho. É uma medida directa do
  tecto da recuperação (H3).
- **Quando o modelo acrescenta, acrescenta quase sempre coisas certas** (3 de 3 dos
  confirmados fora do corpus, mais 2 parcialmente). É conhecimento geral correcto,
  não invenção.
- **O defeito real é raro e de tipo específico:** uma ênfase errada (o arroz como
  fonte importante de metano no Brasil) e duas inferências apresentadas como
  constatações. Nenhum número inventado.

Limite: 14 frases, um piloto. As fontes externas foram escolhidas por mim, um
assistente; o David deve rever pelo menos os casos marcados como falso,
parcialmente verdadeiro e não verificável.

## Fontes externas consultadas

- [ReliefWeb — Tropical Cyclone Idai](https://webarchive.archive.unhcr.org/20230326213626mp_/https://reliefweb.int/disaster/tc-2019-000021-moz); [USAID fact sheet, 2019](https://www.usaid.gov/sites/default/files/2022-05/mozambique_cyclone_idai_fs02_03-25-2019.pdf)
- [Amnesty International — Angola, drought, 2021](https://www.amnesty.org/en/latest/news/2021/07/angola-millions-facing-hunger-as-thousands-flee-their-homes-as-drought-ravages-the-south-of-angola-2/)
- [Climate Bonds — Brazil methane briefing](https://www.climatebonds.net/files/reports/cbi_brazil_methane_briefing_25_04_25.pdf); [SEEG — methane](https://seeg.eco.br/wp-content/uploads/2024/07/SEEG-METHANE.pdf)
- [Brookings — South Africa's just transition](https://www.brookings.edu/wp-content/uploads/2023/10/Chapter-7.-South-Africas-Just-transition-A-whole-economy-transformation.pdf)
- [World Bank blog — São Tomé and Príncipe](https://blogs.worldbank.org/en/africacan/How-small-African-island-fighting-afe-1123-climate-change-impacts); [GFDRR — São Tomé-et-Principe](https://www.gfdrr.org/fr/sao-tome-et-principe)
- [World Bank — Cabo Verde CCDR, 2025](https://www.worldbank.org/en/country/caboverde/publication/ambitious-climate-action-will-reap-large-dividends-for-cabo-verde); [Projeto Biodiversidade — dunas](https://www.projectbiodiversity.org/_files/ugd/4cf219_dfcf8bf281e44f77bfa03be3a8eb0128.pdf)

---

# Retido 2: as 56 frases parciais ou não sustentadas (juiz 1.1)

Mesmo método. Passo 1 automático (`evals/veracidade_retido2_passo1.json`); passo 2
por pesquisa web, só para o que o corpus não confirma.

## Passo 1 — corpus completo

| | frases |
|---|---|
| sustentadas pelo corpus completo (o trecho existe, não veio nos excertos) | **24** (43 %) |
| passam a "sem afirmação" | 1 |
| continuam sem suporte no corpus | 31 (27 parciais, 4 não sustentadas) |

## Passo 2 — as 31 que o corpus não confirma

| classe | n | casos | evidência |
|---|---|---|---|
| **falso — afirmação sobre a própria resposta ou sobre a pergunta** | **4** | HI2-01 "todas as afirmações vêm dos excertos" (o `unsupported_parts` vazado, corrigido no ADR 371); HI2-09 ×2 "não encontrei excertos de transportes da Polónia" (estavam lá); HX2-04 "cobertura total de eletricidade" (premissa falsa, corrigida no ADR 371) | contraditas pelos próprios excertos |
| **verdadeiro, com fonte** | **8** | deslocados pelas cheias (MOZ); efeitos na pesca (MOZ); perda de mangais → proteção costeira e pescas (GNB); aditivos alimentares para o gado e gestão do rebanho (BRA ×2); apoio aos biocombustíveis (BRA, RenovaBio); perdas da rede e capacidade de pagamento (MOZ); concessão comercial privada (STP — no corpus, não recuperado) | OCHA/USAID; Muhala et al. 2021 (590 embarcações perdidas em Sofala); Wetlands International; aprovação do Bovaer no Brasil (2021); ICCT; AFD (perdas de 31 % em 2020); CCDR de STP |
| **plausível — conhecimento geral, não confirmado caso a caso** | **16** | medidas genéricas de política agrícola e de financiamento (BRA, VNM), serviços dos ecossistemas (polinização, fertilidade do solo, água potável), doenças cardiovasculares e respiratórias com o calor (AGO), conectividade digital (MOZ) | consenso da literatura; não verificadas uma a uma |
| **inferência do modelo apresentada como constatação** | **3** | comparações de ênfase entre relatórios (BRA/POL); "custos mais altos para os pobres restaurarem serviços"; "a eletrificação sozinha não basta" | — |

## Totais (56) e leitura

| | n | % |
|---|---|---|
| verdadeiro no corpus (falha de recuperação) | 25 | 45 % |
| verdadeiro com fonte externa | 7 | 12 % |
| plausível, conhecimento geral | 16 | 29 % |
| inferência apresentada como facto | 3 | 5 % |
| **falso** | **4** | **7 %** |
| sem afirmação | 1 | 2 % |

- **O "não sustentado" é sobretudo falha de recuperação (45 %), não do modelo.**
- **Nenhuma afirmação falsa sobre o mundo** nas 31 verificadas. As 4 falsas são todas
  do modelo **sobre a própria resposta ou sobre a pergunta** ("tudo vem dos
  excertos", "não encontrei excertos", aceitar uma premissa falsa). Duas das três
  causas já foram corrigidas no servidor (ADR 371: o campo interno vazado e a
  premissa falsa); "não encontrei excertos" quando os havia continua possível.
- No piloto houve 1 falso sobre o mundo (o arroz como fonte importante de metano no
  Brasil). Somando: **1 falso sobre o mundo em 70 frases verificadas.**

**Para a tese:**

> *Of the 56 held-out sentences the judge rated partially or not supported, 45 %
> were supported elsewhere in the corpus (a retrieval gap rather than a
> generation error), 12 % were confirmed by external sources and 29 % were
> plausible general knowledge; 5 % were inferences presented as findings. The 4
> false sentences (7 %) were all claims about the answer or the question itself —
> asserting that every statement came from the excerpts, that no relevant
> excerpts existed, or accepting a false premise — not false claims about the
> world.*

**Limites:** os 16 "plausíveis" não foram verificados um a um; as fontes externas
foram escolhidas por um assistente; o David deve rever uma amostra, a começar pelos
falsos e pelas inferências.

### Fontes externas (retido 2)

- [Muhala et al. 2021, Frontiers in Sustainable Food Systems](https://frontiersin.org/articles/10.3389/fsufs.2021.714187/full); [FAO — Cyclone Idai, livestock and fisheries](https://www.fao.org/newsroom/detail/Cyclone-Idai-Immediate-help-for-Mozambique's-livestock-and-fisheries-sectors/en)
- [Wetlands International — mangroves in Guinea-Bissau](https://www.wetlands.org/case-study/mangrove-restoration-in-guinea-bissau-to-plant-or-not-to-plant-phase-2/)
- [ICCT — Brazil fuels policy update](https://theicct.org/publication/mapeamento-das-politicas-mais-recentes-para-combustiveis-no-brasil-feb26/)
- [AFD — reducing non-technical losses, Mozambique](https://www.afd.fr/en/projects/supporting-grid-operator-reducing-non-technical-losses-mozambique)
- [Bloomberg — Brazil approves methane-busting cow feed (2021)](https://www.bloomberg.com/news/articles/2021-09-09/world-s-top-beef-supplier-approves-methane-busting-cow-feed)
