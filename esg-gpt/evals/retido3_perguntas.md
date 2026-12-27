# Retido 3 — perguntas (por aprovar)

Objetivo: testar em dados não vistos a extensão do verificador da prosa aos valores calculados (R4, ADR 452).

Construção (fixada antes de correr):
- Escritas por um subagente sem contexto do sistema nem da regra, a partir só das 20 formas do retido 2
  (mesma operação e mesma língua em cada posição) e da lista dos 99 pares (indicador, país) já usados.
- Nenhum par repete os retidos 1 e 2 nem o desenvolvimento (verificado); dados confirmados na API a 2026-12-24.
- Valores de referência lidos da API e calculados fora do sistema, com as regras do `build_retido2_dataset.py`.
- O verificador e o R4 ficam registados por sha256 antes da corrida; o conjunto fixado por sha256; corre uma vez.
- Pipeline H2 igual ao dos retidos 1 e 2: `h2_captura.py` no sistema entregue → bases `verified` →
  `h2_defeitos.py` / `h2_prosa.py` (mesmos defeitos e mesmo controlo intacto) → antes/depois do R4.

| id | língua | pergunta | indicador · país | operação |
|---|---|---|---|---|
| HD3-01 | pt | Quanto variou, em percentagem, a população do Paquistão entre 2014 e 2024? | SP.POP.TOTL · PAK | variação % |
| HD3-02 | en | By what percentage did access to electricity in Uganda change between 2010 and 2020? | EG.ELC.ACCS.ZS · UGA | variação % |
| HD3-03 | es | ¿Cuánto variaron, en porcentaje, las emisiones de metano de México entre 2012 y 2022? | EN.GHG.CH4.MT.CE.AR5 · MEX | variação % |
| HD3-04 | pt | Qual é a média da taxa de desemprego da África do Sul na última década? | SL.UEM.TOTL.ZS · ZAF | média |
| HD3-05 | en | What is India's average PM2.5 exposure over the last decade? | EN.ATM.PM25.MC.M3 · IND | média |
| HD3-06 | en | What is the ratio between Australia's and Canada's greenhouse gas emissions per capita in the most recent common year? | EN.GHG.ALL.PC.CE.AR5 · AUS, CAN | razão |
| HD3-07 | pt | Qual é a razão entre o consumo de energia per capita de Espanha e de Itália? | EG.USE.PCAP.KG.OE · ESP, ITA | razão |
| HD3-08 | pt | De quanto foi o crescimento anual médio da eletricidade renovável na Alemanha desde 2010? | EG.ELC.RNEW.ZS · DEU (série acaba em 2021) | crescimento anual |
| HD3-09 | en | What has been the average annual growth in scientific journal articles in Indonesia since 2010? | IP.JRN.ARTC.SC · IDN | crescimento anual |
| HD3-10 | en | How many percentage points separate Ecuador from Bolivia in forest area? | AG.LND.FRST.ZS · ECU, BOL | pontos percentuais |
| HD3-11 | pt | Quantos pontos percentuais separam o Gana da Nigéria no acesso a combustíveis limpos para cozinhar? | EG.CFT.ACCS.ZS · GHA, NGA | pontos percentuais |
| HD3-12 | es | ¿Cuántos puntos porcentuales separan a Ecuador de Uruguay en participación en la fuerza laboral? | SL.TLF.ACTI.ZS · ECU, URY | pontos percentuais |
| HD3-13 | pt | Qual foi o ano com maior perda de cobertura arbórea na Bolívia? | AG.LND.FRLS.HA · BOL | ano extremo |
| HD3-14 | en | In which year was Spain's unemployment rate lowest? | SL.UEM.TOTL.ZS · ESP | ano extremo |
| HD3-15 | pt | Quanto metano emite o Uruguai por habitante? | CH4 ÷ SP.POP.TOTL · URY | por habitante |
| HD3-16 | en | How much CO2 does South Africa emit per million dollars of GDP? | CO2 ÷ NY.GDP.MKTP.CD · ZAF | por PIB |
| HD3-17 | pt | Quanto óxido nitroso emite a Irlanda por habitante? | N2O ÷ SP.POP.TOTL · IRL | por habitante |
| HD3-18 | en | What are Thailand's greenhouse gas emissions per member of the labour force? | GHG ÷ SL.TLF.TOTL.IN · THA | por trabalhador |
| HD3-19 | pt | Entre a Jordânia, o Iraque, a Arábia Saudita e Omã, qual tem a taxa de fertilidade mais alta? | SP.DYN.TFRT.IN · JOR, IRQ, SAU, OMN | seleção |
| HD3-20 | es | ¿En qué año fue mayor la producción de electricidad a partir de carbón en Colombia? | EG.ELC.COAL.ZS · COL | ano extremo |
