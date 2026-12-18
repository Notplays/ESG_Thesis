# Tabelas do Capítulo 3 (geradas por `scripts/thesis/tabelas_cap3.py`)

## 1. Composição dos conjuntos (família e língua)

| Conjunto | n | adversarial | derived_analysis | interpretive | lookup | metadata | mixed | multi_turn | out_of_scope | system | en | es | fr | pt |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Desenvolvimento (golden) | 86 | 9 | 11 | 16 | 20 | 14 | 3 | 12 | 0 | 1 | 19 | 3 | 2 | 62 |
| Retido 1 (desenvolvimento desde a ADR 367) | 83 | 5 | 20 | 13 | 31 | 11 | 1 | 0 | 2 | 0 | 29 | 6 | 3 | 45 |
| Retido 2 (teste) | 83 | 5 | 20 | 13 | 31 | 11 | 1 | 0 | 2 | 0 | 29 | 9 | 5 | 40 |

## 2. Cobertura por país, indicador e ano

**Desenvolvimento (golden)**: 22 casos numéricos, 7 países, 15 indicadores, anos 2000–2025.

Países (casos): BRA (6), POL (6), ETH (5), ZAF (4), VNM (3), AGO (2), CPV (2)

**Retido 1 (desenvolvimento desde a ADR 367)**: 40 casos numéricos, 21 países, 31 indicadores, anos 1992–2025.

Países (casos): IDN (5), CHL (3), EGY (3), GHA (3), KEN (3), MAR (3), MEX (3), NGA (3), PER (3), SEN (3), TUR (3), BGD (2), PHL (2), ROU (2), ALB (1), BGR (1), GEO (1), JOR (1), LKA (1), THA (1), URY (1)

**Retido 2 (teste)**: 40 casos numéricos, 31 países, 36 indicadores, anos 1991–2025.

Países (casos): ARG (4), COL (4), EGY (3), KEN (3), MAR (3), PER (3), CHL (2), TUR (2), VNM (2), AUS (1), BGD (1), BOL (1), BRA (1), DZA (1), ETH (1), GHA (1), JPN (1), KOR (1), MOZ (1), NER (1), NGA (1), NPL (1), NZL (1), POL (1), PRT (1), PRY (1), ROU (1), SEN (1), THA (1), TUN (1), TZA (1)

## 3. Prompts usados em cada condição (lidos dos registos das corridas)

| Condição | Corrida | Agente: prompt:versão (respostas) |
|---|---|---|
| C0 | `isolado_397/` | nenhum prompt do sistema (o LLM sozinho) |
| C1 | `C1_revisao/` | contextualizer: `contextualizer_rewrite:2.25.0` (240); orchestrator_system: `orchestrator_system_mental_arithmetic:1.1.0` (240) |
| C1b | `C1b_revisao/` | calculate: `calculator_llm:1.0.0` (88); contextualizer: `contextualizer_rewrite:2.25.0` (120); orchestrator_system: `orchestrator_system_llm_calculator:1.0.0` (120) |
| C2 | `sem_verificador_final/` | contextualizer: `contextualizer_rewrite:2.20.0` (204); orchestrator_system: `orchestrator_system_prose_numbers:1.1.0` (204); run_analysis: `analysis_generate_code:1.3.0` (26) |
| C3 | `completo_final/` | answer_system_question: `system_answer:1.0.0` (3); contextualizer: `contextualizer_rewrite:2.20.0` (372); explain_previous_answer: `explain_previous_answer:1.2.0` (3); orchestrator_system: `orchestrator_system:1.47.0` (372); run_analysis: `analysis_generate_code:1.3.0` (29) |

## 4. Indicadores usados nos conjuntos (51)

| Código | Nome | Unidade (do nome) | Fonte | Periodicidade |
|---|---|---|---|---|
| `AG.LND.AGRI.ZS` | Agricultural land (% of land area) | % of land area | FAO electronic files and web site, Food and Agriculture Organization of the United Nati… | Annual |
| `AG.LND.FRLS.HA` | Tree Cover Loss (hectares) | hectares | Global Forest Watch. Tree Cover Loss (Hansen/UMD/Google/USGS/NASA). | Annual |
| `AG.LND.FRST.ZS` | Forest area (% of land area) | % of land area | FAOSTAT, Food and Agriculture Organization of the United Nations (FAO), uri: https://ww… | Annual |
| `AG.LND.PFLS.HA` | Primary Forest Loss | — | — | Annual |
| `AG.LND.TOTL.K2` | Land area (sq. km) | sq. km | FAOSTAT, Food and Agriculture Organization of the United Nations (FAO), uri: https://ww… | Annual |
| `EG.CFT.ACCS.ZS` | Access to clean fuels and technologies for cooking (% of population) | % of population | Tracking SDG 7: The Energy Progress Report, ACRA Europe, uri: https://trackingsdg7.esma… | Annual |
| `EG.ELC.ACCS.RU.ZS` | Access to electricity, rural (% of rural population) | % of rural population | SDG 7.1.1 Electrification Dataset, World Bank (WB), uri: https://trackingsdg7.esmap.org… | Annual |
| `EG.ELC.ACCS.ZS` | Access to electricity (% of population) | % of population | SDG 7.1.1 Electrification Dataset, World Bank (WB), uri: https://trackingsdg7.esmap.org… | Annual |
| `EG.ELC.COAL.ZS` | Electricity production from coal sources (% of total) | % of total | IEA Energy Statistics Data Browser, International Energy Agency (IEA), uri: https://www… | Annual |
| `EG.ELC.RNEW.ZS` | Renewable electricity output (% of total electricity output) | % of total electricity output | IEA Energy Statistics Data Browser, International Energy Agency (IEA), uri: https://www… | Annual |
| `EG.FEC.RNEW.ZS` | Renewable energy consumption (% of total final energy consumption) | % of total final energy consumption | IEA Energy Statistics Data Browser, International Energy Agency (IEA), uri: https://www… | Annual |
| `EG.USE.COMM.FO.ZS` | Fossil fuel energy consumption (% of total) | % of total | IEA Energy Statistics Data Browser, International Energy Agency (IEA), uri: https://www… | Annual |
| `EG.USE.PCAP.KG.OE` | Energy use (kg of oil equivalent per capita) | kg of oil equivalent per capita | IEA Energy Statistics Data Browser, International Energy Agency (IEA), uri: https://www… | Annual |
| `EN.ATM.PM25.MC.M3` | PM2.5 air pollution, mean annual exposure (micrograms per cubic meter) | micrograms per cubic meter | Global Burden of Disease Study 2023 (GBD 2023) Air Pollution Exposure Estimates and Ris… | Annual |
| `EN.GHG.ALL.MT.CE.AR5` | Total greenhouse gas emissions excluding LULUCF (Mt CO2e) | Mt CO2e | EDGAR (Emissions Database for Global Atmospheric Research) Community GHG Database, Join… | Annual |
| `EN.GHG.ALL.PC.CE.AR5` | Total greenhouse gas emissions excluding LULUCF per capita (t CO2e/capita) | t CO2e/capita | EDGAR (Emissions Database for Global Atmospheric Research) Community GHG Database, Join… | Annual |
| `EN.GHG.CH4.MT.CE.AR5` | Methane (CH4) emissions (total) excluding LULUCF (Mt CO2e) | Mt CO2e | EDGAR (Emissions Database for Global Atmospheric Research) Community GHG Database, Join… | Annual |
| `EN.GHG.CO2.MT.CE.AR5` | Carbon dioxide (CO2) emissions (total) excluding LULUCF (Mt CO2e) | Mt CO2e | EDGAR (Emissions Database for Global Atmospheric Research) Community GHG Database, Join… | Annual |
| `EN.GHG.N2O.MT.CE.AR5` | Nitrous oxide (N2O) emissions (total) excluding LULUCF (Mt CO2e) | Mt CO2e | EDGAR (Emissions Database for Global Atmospheric Research) Community GHG Database, Join… | Annual |
| `EN.MAM.THRD.NO` | Mammal species, threatened | — | The IUCN Red List of Threatened Species, UN Environment Programme World Conservation Mo… | Annual |
| `EN.POP.DNST` | Population density (people per sq. km of land area) | people per sq. km of land area | FAO population estimates, Food and Agriculture Organization of the United Nations (FAO)… | Annual |
| `ER.H2O.FWST.ZS` | Level of water stress: freshwater withdrawal as a proportion of available freshwater resources | — | AQUASTAT - FAO's Global Information System on Water and Agriculture, Food and Agricultu… | Annual |
| `ER.PTD.TOTL.ZS` | Terrestrial and marine protected areas (% of total territorial area) | % of total territorial area | Protected Planet: The World Database on Protected Areas (WDPA) and World Database on Ot… | Annual |
| `GB.XPD.RSDV.GD.ZS` | Research and development expenditure (% of GDP) | % of GDP | Stat Bulk Data Download Service, UN Educational, Scientific and Cultural Organization (… | Annual |
| `GOV_WGI_CC.EST` | Control of Corruption - Governance estimate (approx. -2.5 to +2.5) | approx. -2.5 to +2.5 | — | Annual |
| `GOV_WGI_RL.EST` | Rule of Law - Governance estimate (approx. -2.5 to +2.5) | approx. -2.5 to +2.5 | — | Annual |
| `IP.JRN.ARTC.SC` | Scientific and technical journal articles | — | Science and Engineering Indicators, National Science Foundation (NSF), uri: https://ncs… | Annual |
| `IP.PAT.RESD` | Patent applications, residents | — | WIPO Patent Report: Statistics on Worldwide Patent Activity, World Intellectual Propert… | Annual |
| `IT.NET.USER.ZS` | Individuals using the Internet (% of population) | % of population | World Telecommunication/ICT Indicators Database, International Telecommunication Union … | Annual |
| `NV.AGR.TOTL.ZS` | Agriculture, forestry, and fishing, value added (% of GDP) | % of GDP | Country official statistics, National Statistical Organizations and/or Central Banks; N… | Annual |
| `NY.GDP.MKTP.CD` | GDP (current US$) | current US$ | Country official statistics, National Statistical Organizations and/or Central Banks; N… | Annual |
| `SE.ADT.LITR.ZS` | Literacy rate, adult total (% of people ages 15 and above) | % of people ages 15 and above | Data API, UN Educational, Scientific and Cultural Organization (UNESCO), uri: https://d… | Annual |
| `SE.PRM.CMPT.ZS` | Primary completion rate, total (% of relevant age group) | % of relevant age group | Data API, UN Educational, Scientific and Cultural Organization (UNESCO), uri: https://d… | Annual |
| `SG.GEN.PARL.ZS` | Proportion of seats held by women in national parliaments (%) | % | Monthly ranking of women in national parliaments, Inter-Parliamentary Union (IPU), uri:… | Annual |
| `SH.DYN.MORT` | Mortality rate, under-5 (per 1,000 live births) | per 1,000 live births | UN Inter-agency Group for Child Mortality Estimation, UN Children's Fund (UNICEF), uri:… | Annual |
| `SH.H2O.SMDW.ZS` | People using safely managed drinking water services (% of population) | % of population | WHO/UNICEF Joint Monitoring Programme (JMP) for Water Supply, Sanitation and Hygiene, W… | Annual |
| `SH.MED.BEDS.ZS` | Hospital beds (per 1,000 people) | per 1,000 people | WHO data, supplemented by country data, World Health Organization (WHO) | Annual |
| `SH.STA.SMSS.ZS` | People using safely managed sanitation services (% of population) | % of population | WHO/UNICEF Joint Monitoring Programme (JMP) for Water Supply, Sanitation and Hygiene, W… | Annual |
| `SI.POV.DDAY` | Poverty headcount ratio at $3.00 a day (2021 PPP) (% of population) | % of population | World Bank, Poverty and Inequality Platform. Data are based on primary household survey… | Annual |
| `SI.POV.GINI` | Gini index | — | World Bank, Poverty and Inequality Platform. Data are based on primary household survey… | Annual |
| `SL.TLF.ACTI.ZS` | Labor force participation rate, total (% of total population ages 15-64) (modeled ILO estimate) | modeled ILO estimate | ILO Modelled Estimates database (ILOEST), International Labour Organization (ILO), uri:… | Annual |
| `SL.TLF.CACT.FM.ZS` | Ratio of female to male labor force participation rate (%) (modeled ILO estimate) | modeled ILO estimate | ILO Modelled Estimates database (ILOEST), International Labour Organization (ILO), uri:… | Annual |
| `SL.TLF.TOTL.IN` | Labor force, total | — | International Labour Organization (ILO), type: estimates based on external database; Un… | Annual |
| `SL.UEM.NEET.ME.ZS` | Share of youth not in education, employment or training, total (% of youth population)  (modeled ILO estimate) | modeled ILO estimate | ILO Modelled Estimates database (ILOEST), International Labour Organization (ILO), uri:… | Annual |
| `SL.UEM.TOTL.ZS` | Unemployment, total (% of total labor force) (modeled ILO estimate) | modeled ILO estimate | ILO Modelled Estimates database (ILOEST), International Labour Organization (ILO), uri:… | Annual |
| `SM.POP.NETM` | Net migration | — | World Population Prospects, United Nations (UN), publisher: UN Population Division | Annual |
| `SN.ITK.DEFC.ZS` | Prevalence of undernourishment (% of population) | % of population | Food and Agriculture Organization of the United Nations (FAO), uri: http://www.fao.org/… | Annual |
| `SP.DYN.LE00.IN` | Life expectancy at birth, total (years) | years | World Population Prospects, United Nations (UN), uri: UN Population Division; Statistic… | Annual |
| `SP.DYN.TFRT.IN` | Fertility rate, total (births per woman) | births per woman | World Population Prospects, United Nations (UN), publisher: UN Population Division; Sta… | Annual |
| `SP.POP.65UP.TO.ZS` | Population ages 65 and above (% of total population) | % of total population | World Population Prospects, United Nations (UN), publisher: UN Population Division | Annual |
| `SP.POP.TOTL` | Population, total | — | World Population Prospects, United Nations (UN), uri: https://population.un.org/wpp/, p… | Annual |
