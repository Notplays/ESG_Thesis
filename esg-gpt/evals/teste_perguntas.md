# Test set: perguntas aprovadas a 2026-12-27

Objetivo: medir H1, H2 e H3 em perguntas não vistas. Corre uma vez, com o sistema congelado, e nada se corrige depois. Reporta-se o que der.

- 55 perguntas: 20 de consulta, 20 de cálculo, 15 interpretativas (21 pt, 25 en, 6 es, 3 fr).
- Escritas a 2026-12-27 por um agente separado, que recebeu só o catálogo, os pares já usados, as interpretativas já feitas e os 12 relatórios. Não abriu ficheiros do projeto, mas o seu contexto trazia instruções e notas curtas sobre o sistema: não foi totalmente cego.
- Nenhum par indicador–país repete os conjuntos anteriores. Dados lidos da API do Banco Mundial e contas refeitas à parte, a 2026-12-27.
- Nas consultas sem ano, a resposta é o ano mais recente na API e pode mudar com uma atualização.
- Entradas completas, citações dos relatórios e pontos-chave: `teste_perguntas.json`. As passagens certas (ouro) propõem-se depois da aprovação.

## Consulta

| id | língua | pergunta | indicador · país | resposta |
|---|---|---|---|---|
| HL4-01 | pt | Quantas camas de hospital por mil habitantes tem a Coreia do Sul? | SH.MED.BEDS.ZS · KOR | 12.81 (2022) |
| HL4-02 | en | What percentage of Namibia's territory, land and sea combined, was under protected status in 2020? | ER.PTD.TOTL.ZS · NAM | 23.2 (2020) |
| HL4-03 | es | ¿Cuál fue la tasa de finalización de la enseñanza primaria en Guatemala en 2019? | SE.PRM.CMPT.ZS · GTM | 85.42 (2019) |
| HL4-04 | pt | Que percentagem da população da Estónia usa a Internet, segundo os dados mais recentes? | IT.NET.USER.ZS · EST | 92.24 (2024) |
| HL4-05 | en | How long could a baby born in Costa Rica in 2015 expect to live? | SP.DYN.LE00.IN · CRI | 80.41 (2015) |
| HL4-06 | en | What's the latest figure for average annual PM2.5 exposure in Pakistan? | EN.ATM.PM25.MC.M3 · PAK | 58.37 (2023) |
| HL4-07 | pt | Qual era a percentagem de lugares ocupados por mulheres no parlamento do Ruanda em 2020? | SG.GEN.PARL.ZS · RWA | 61.25 (2020) |
| HL4-08 | en | What was Botswana's governance estimate for control of corruption in 2020? | GOV_WGI_CC.EST · BWA | 0.7197 (2020) |
| HL4-09 | fr | Quelle part du PIB du Mali provenait de l'agriculture, de la sylviculture et de la pêche en 2019 ? | NV.AGR.TOTL.ZS · MLI | 32.27 (2019) |
| HL4-10 | en | How dependent is Japan on imported energy? I need net imports as a share of its energy use, most recent year available. | EG.IMP.CONS.ZS · JPN | 87.28 (2024) |
| HL4-11 | pt | Em 2016, que proporção dos adultos das Fiji tinha excesso de peso? | SH.STA.OWAD.ZS · FJI | 62.37 (2016) |
| HL4-12 | en | How much does Israel spend on research and development as a percentage of GDP? | GB.XPD.RSDV.GD.ZS · ISR | 6.331 (2023) |
| HL4-13 | es | ¿Qué porcentaje de la población de Haití padece subalimentación actualmente? | SN.ITK.DEFC.ZS · HTI | 51.4 (2024) |
| HL4-14 | pt | Que percentagem da população do Camboja usava serviços de água potável geridos de forma segura em 2020? | SH.H2O.SMDW.ZS · KHM | 27.7 (2020) |
| HL4-15 | en | In 2010, how many children out of every 1,000 born alive in Afghanistan died before turning five? | SH.DYN.MORT · AFG | 88 (2010) |
| HL4-16 | pt | Qual foi o índice de Gini da Eslovénia em 2019? | SI.POV.GINI · SVN | 24.4 (2019) |
| HL4-17 | en | What share of people living in rural Zambia have electricity, going by the latest data? | EG.ELC.ACCS.RU.ZS · ZMB | 31.3 (2024) |
| HL4-18 | pt | Nos Camarões, que percentagem das mortes em 2015 se deveu a doenças transmissíveis e a causas maternas, pré-natais e nutricionais? | SH.DTH.COMM.ZS · CMR | 61.42 (2015) |
| HL4-19 | en | How many mammal species are threatened in Madagascar? | EN.MAM.THRD.NO · MDG | 133 (2022) |
| HL4-20 | pt | Qual é a taxa de alfabetização dos adultos em Timor-Leste? | SE.ADT.LITR.ZS · TLS | 70.17 (2022) |

## Cálculo

| id | língua | pergunta | indicador · país | resposta |
|---|---|---|---|---|
| HD4-01 | en | By what percentage did the United Kingdom's total greenhouse gas emissions, not counting land use and forestry, change between 1990 and 2020? | EN.GHG.ALL.MT.CE.AR5 · GBR | -45.83 (%) |
| HD4-02 | pt | Qual foi a variação percentual das emissões totais de CO2 da Ucrânia, sem contar com o uso do solo e florestas, entre 2010 e 2020? | EN.GHG.CO2.MT.CE.AR5 · UKR | -37.04 (%) |
| HD4-03 | pt | Em média, qual foi a taxa de desemprego na Grécia entre 2010 e 2015, inclusive? | SL.UEM.TOTL.ZS · GRC | 22.47 (% of total labour force) |
| HD4-04 | en | Averaged over 2015 to 2019 inclusive, what share of Finland's final energy consumption was renewable? | EG.FEC.RNEW.ZS · FIN | 43.92 (% of total final energy consumption) |
| HD4-05 | en | How many times higher was the fertility rate in Niger than in South Korea in 2022? | SP.DYN.TFRT.IN · NER, KOR | 7.886 (times) |
| HD4-06 | es | ¿Cuántas veces mayor era en 2019 la exposición media anual a partículas PM2.5 en China que en Suecia? | EN.ATM.PM25.MC.M3 · CHN, SWE | 6.21 (times) |
| HD4-07 | en | What was the average annual growth rate (compound) of Bangladesh's total CO2 emissions, excluding land use and forestry, from 2000 to 2020? | EN.GHG.CO2.MT.CE.AR5 · BGD | 6.986 (% per year) |
| HD4-08 | pt | A que taxa média anual composta cresceram as emissões de metano da Mongólia, excluindo o uso do solo e florestas, entre 2005 e 2020? | EN.GHG.CH4.MT.CE.AR5 · MNG | 8.607 (% per year) |
| HD4-09 | en | How many percentage points did access to clean cooking fuels and technologies in India gain between 2010 and 2020? | EG.CFT.ACCS.ZS · IND | 34 (percentage points) |
| HD4-10 | fr | De combien de points de pourcentage la part du charbon dans la production d'électricité de la Grèce a-t-elle varié entre 2005 et 2020 ? | EG.ELC.COAL.ZS · GRC | -45.53 (percentage points) |
| HD4-11 | en | In which year between 2005 and 2015 did unemployment in Ireland peak? | SL.UEM.TOTL.ZS · IRL | 2012 (year) |
| HD4-12 | pt | Entre 1990 e 2010, em que ano foi mais baixa a esperança de vida à nascença na Rússia? | SP.DYN.LE00.IN · RUS | 1994 (year) |
| HD4-13 | en | How many scientific and technical journal articles did Switzerland publish per million inhabitants in 2020? | IP.JRN.ARTC.SC ÷ SP.POP.TOTL · CHE | 2,686 (articles per million inhabitants) |
| HD4-14 | pt | Quantos quilogramas de CO2 emitiu o Cazaquistão por cada dólar de PIB (a preços correntes) em 2021, sem contar com o uso do solo e florestas? | EN.GHG.CO2.MT.CE.AR5 ÷ NY.GDP.MKTP.CD · KAZ | 1.227 (kg CO2 per current US$) |
| HD4-15 | en | How many tonnes of greenhouse gases (CO2 equivalent, land use and forestry excluded) did the Netherlands emit per square kilometre of land in 2019? | EN.GHG.ALL.MT.CE.AR5 ÷ AG.LND.TOTL.K2 · NLD | 5,545 (t CO2e per km2 of land) |
| HD4-16 | en | For every 100,000 people in its labour force, how many patent applications did residents of Finland file in 2021? | IP.PAT.RESD ÷ SL.TLF.TOTL.IN · FIN | 55.61 (applications per 100,000 people in the labour force) |
| HD4-17 | es | Entre Túnez, Jordania, España y Argelia, ¿qué país tenía el mayor nivel de estrés hídrico en 2020? | ER.H2O.FWST.ZS · TUN, JOR, ESP, DZA | DZA (ISO3) |
| HD4-18 | pt | México, Japão, Brasil ou Hungria: qual destes países tinha a menor percentagem de mulheres no parlamento nacional em 2022? | SG.GEN.PARL.ZS · MEX, JPN, BRA, HUN | JPN (ISO3) |
| HD4-19 | pt | Em 2020, quantos pontos percentuais separavam a Dinamarca da Eslováquia no peso das renováveis na produção de eletricidade? | EG.ELC.RNEW.ZS · DNK, SVK | 56.86 (percentage points) |
| HD4-20 | en | Which had the most unequal income distribution in 2019 according to the Gini index: Costa Rica, Panama or El Salvador? | SI.POV.GINI · CRI, PAN, SLV | PAN (ISO3) |

## Interpretativas

| id | língua | pergunta | relatórios |
|---|---|---|---|
| HI4-01 | en | Why can't Angola count on oil to carry its economy in the long run? | ccdr_angola_2022 |
| HI4-02 | pt | O que falta ao Brasil para ter um mercado regulado de carbono e por que setor faria mais sentido começar? | ccdr_brazil_2023 |
| HI4-03 | pt | Que fragilidades tem o modelo de turismo de Cabo Verde e como poderia o país torná-lo mais resistente? | ccdr_cabo_verde_2025 |
| HI4-04 | en | What would Ethiopia gain from restoring degraded land, and where should it focus those efforts? | ccdr_ethiopia_2024 |
| HI4-05 | en | Why is it risky for Guinea-Bissau to depend so much on cashew nuts, and what could farmers do instead? | ccdr_guinea_bissau_2024 |
| HI4-06 | pt | Porque é que Moçambique está a perder as suas florestas e o que se propõe para inverter essa tendência? | ccdr_mozambique_2023 |
| HI4-07 | es | ¿Por qué a los hogares pobres de Polonia les cuesta tanto cambiar a una calefacción más limpia? | ccdr_poland_2024 |
| HI4-08 | fr | Qu'est-ce qui freine le développement de la pêche à São Tomé-et-Príncipe, et comment le changement climatique aggrave-t-il la situation ? | ccdr_sao_tome_principe_2026 |
| HI4-09 | en | How could South Africa's dependence on coal end up hurting its exports? | ccdr_south_africa_2022 |
| HI4-10 | en | Why do subsidies for energy, water and farming often backfire in developing countries, and how could that money be put to better use? | ccdr_synthesis_2023 |
| HI4-11 | pt | Porque é que os países mais pobres precisam de apoio internacional em condições favoráveis para investir no clima? | ccdr_synthesis_2023 |
| HI4-12 | pt | De onde vem a poluição do ar em Hanói e o que se pode fazer para a reduzir? | ccdr_vietnam_2022 |
| HI4-13 | pt | O que explica que os incêndios rurais em Portugal sejam tão intensos, para além do clima quente e seco? | oecd_epr_portugal_2023 |
| HI4-14 | en | If South Africa and Vietnam tax carbon more heavily, who stands to lose, and how could the revenue be used to soften the blow? | ccdr_south_africa_2022, ccdr_vietnam_2022 |
| HI4-15 | es | ¿Cómo afecta el cambio climático a la producción hidroeléctrica en Angola y Mozambique, y qué pueden hacer para protegerse? | ccdr_angola_2022, ccdr_mozambique_2023 |
