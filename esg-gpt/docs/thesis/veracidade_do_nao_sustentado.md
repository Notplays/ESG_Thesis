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
