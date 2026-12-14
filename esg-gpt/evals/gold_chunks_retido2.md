# Chunks-ouro do conjunto RETIDO 2 — proposta para revisão (2026-11-24)
**Aprovado pelo David a 2026-11-24, sem alterações.** Processo do ADR 364: candidatos de DUAS fontes por pergunta (denso top-12 e híbrido top-12, filtro do país do documento esperado; uma pesquisa por país nas de dois países; `multi` para a síntese), lidos pela ordem da pesquisa, NÃO da nota do reranker, e sem passar pelo agente (`scripts/thesis/propose_gold_chunks_retido.py`). Proposto pelo Claude; a decisão é do David — desmarca o que discordares.
Viés declarado: um excerto que nenhuma das duas pesquisas trouxe não pode ser ouro. HK2-01 (Islândia) e HK2-02 (Japão): sem documento no corpus, sem ouro.

## HI2-01 — Como é que as cheias e os ciclones afetam a economia de Moçambique?

**Porquê:** custos diretos e indiretos dos desastres; ciclones Idai e Kenneth danificam a rede elétrica; país dos mais expostos; choques esvaziam as finanças públicas e a dívida; efeitos no PIB e na banca (crédito malparado depois do Idai)
- [x] `2659ef16-0a95-5f0f-9eef-13ada0daf5e3` — ccdr_mozambique_2023.pdf — 3.2.3. The impact of disasters on the economy (denso:MOZ#1, hibrido:MOZ#2)
  > A climate‑induced natural disaster that damages infrastructure can lead to substantial costs. These include direct costs associated with rehabilitation and reconstruction and indirect economic costs linked to Helsinki: UNU‑WIDER. Deviation from baseline (%)0.5 0 1 5 2 2.5 3 wet-ssp370 wet-ssp119 hot
- [x] `9e4e3ea6-93f6-55a0-ad19-5a003ca39326` — ccdr_mozambique_2023.pdf — 4.2.3. Energy sector vulnerability to climate, Including hydropower (denso:MOZ#2, hibrido:MOZ#5)
  > Recent cyclones Kenneth and Idai affecting Sofala, Manica, Tete, and Quelimane provinces damaged hydropower plants, a transmission line, primary/secondary substations, distribution lines, transformers, and standalone solar PV systems. It is estimated that 570,000 EDM customers were affected. The cos
- [x] `2ac32dcf-ed53-5f13-ad3f-a74937596ae9` — ccdr_mozambique_2023.pdf — 1.2. Climate Change Shocks, Impacts and Future Climate (denso:MOZ#4, hibrido:MOZ#3)
  > 1.2. Climate Change Shocks, Impacts and Future Climate Change Projections Mozambique has long been exposed to extreme climate events. It is among the ten countries most vulnerable globally to the impact of climate change, 29 and the most vulnerable on the African continent. Between 1950 and 2018, Mo
- [x] `e5b5e9b1-9de1-59d3-ba3c-f8a3eda3c293` — ccdr_mozambique_2023.pdf — 1.3. Impacts of Climate Change on Mozambique’s Development (denso:MOZ#6, hibrido:MOZ#11)
  > At the same time, the economic impact of climate shocks crowd‑out already scarce public financing. Contractions in economic activity and disaster‑induced increase in public spending worsen public debt and inhibit private investments. The conflict in the north further exacerbates the impacts from nat
- [x] `8478025d-385c-5bcd-91f4-da5b82bcc573` — ccdr_mozambique_2023.pdf — 3.4.3. Financial sector vulnerabilities to climate‑related and environmental risks (denso:MOZ#7, hibrido:MOZ#8)
  > Finally, the impact of climate risks on macro‑economic conditions can have repercussions on the financial sector. Significant weather events can have wider repercussions for a country’s macro‑economic conditions; for instance, by damaging essential infrastructure and as a result depressing GDP growt
- [x] `ac7b7c8d-62a6-5354-9c52-0e36cf9306d1` — ccdr_mozambique_2023.pdf — 3.4.3. Financial sector vulnerabilities to climate‑related and environmental risks (denso:MOZ#5, hibrido:MOZ#10)
  > Concerns over the indirect impact of physical climate risks on the soundness of banks’ lending portfolios came up in the aftermath of the Idai cyclone, with the BoM monitoring non‑performing loans more closely. 63 The insurance sector is also exposed to underwriting risk related to extreme weather e

## HI2-02 — What are the main climate risks for Guinea-Bissau's coastal areas?

**Porquê:** 80% da população em zonas costeiras baixas; erosão costeira agravada; subida do mar e peixe; cheias em Bissau (30% da população até 2100); salinização e quebras agrícolas
- [x] `fac326d4-1a0a-5811-a5a1-fef86833ecee` — ccdr_guinea_bissau_2024.pdf — 1.2.1 Vulnerability to climate and other shocks (denso:GNB#4, hibrido:GNB#5)
  > However, there is some progress in the initiation of a United Nations Development Programme (UNDP) /Global Environment Facility project aimed at establishing an EWS for the very first time. Most of Guinea-Bissau's population (approximately 80 percent ) lives in low -lying coastal areas that are high
- [x] `d9b10b81-cc9c-5e2c-809f-2b760113f173` — ccdr_guinea_bissau_2024.pdf — 1.2.4 Climate change and fragility (denso:GNB#7, hibrido:GNB#10)
  > This unchecked conversion is intensifying the effects of coastal erosion, jeopardizing socioeconomic development, undermining food security, and threatening the livelihoods of communities in coastal areas, particularly those in the northwestern coastal zones. Additionally, climate shocks are likely 
- [x] `f1cc9dde-6790-569c-8351-e15bf9bf3821` — ccdr_guinea_bissau_2024.pdf — 3.2.2 Promote climate-smart agriculture (denso:GNB#8)
  > Rising sea levels and increasing water temperatures also threaten to diminish fish availability, adding economic pressure on coastal communities. Guinea-Bissau's food system is likely to face increased pressure as the population is expected to double by 2050 and temperatures are projected to rise by
- [x] `da540759-223b-5a77-9082-f5892c293bf5` — ccdr_guinea_bissau_2024.pdf — 3.4.1 Improve urban development (denso:GNB#11, hibrido:GNB#4)
  > During the rainy season, flooding renders many city arteries impassable, leading to community isolation. Projections indicate that by 2100, approximately 30 percent of Bissau's population could face devastating impacts from flooding.51 The increasing flood risks are attributed to several factors, in
- [x] `88eeacbc-a323-5c20-bf83-eea99b85e1ea` — ccdr_guinea_bissau_2024.pdf — 1.2.3 Various sectors of the economy suffer the compound effects of climate change (denso:GNB#1, hibrido:GNB#2)
  > The 2006 National Programme of Action of Adaptation to Climate Changes report anticipates a 20 –30 percent reduction in agricultural yields due to floods, droughts, higher temperatures, land degradation, increased pests, and salinization from rising sea levels.18 Addressing these challenges is diffi

## HI2-03 — ¿Qué amenaza supone la subida del nivel del mar para Santo Tomé y Príncipe?

**Porquê:** degradação costeira, salinização e cheias já em curso; danos ao capital por cheias costeiras; projeções de 0,6–0,7 m até ao fim do século; erosão e pescas
- [x] `4cac562e-2629-51e5-8922-8d574040ceea` — ccdr_sao_tome_principe_2026.pdf — 1.2. Climate Change Poses Significant Challenges for STP’s Transition (denso:STP#1, hibrido:STP#1)
  > Sea level rise is already causing severe coastal degradation and salinization and increasing the incidence of flash floods. Several of the country’s coastal communities experience flooding up to 10 times a year and yearly landslides, causing significant damage to homes and livelihood assets (World B
- [x] `d21ec118-d805-5408-b865-52fbd5cc4129` — ccdr_sao_tome_principe_2026.pdf — 3.1. Fisheries, Coastal Ecosystems, and Tourism: Drivers of STP’s Climate-Resilient Growth (denso:STP#3, hibrido:STP#5)
  > Sea level projections for the country are consistent with predictions in other African coastal nations along the Atlantic coast. For a 100-year event, historical damages amount to 0.37 percent of the country’s capital stock, or about US$14.4 million. In expected annual terms, coastal flooding damage
- [x] `eae6553b-e8ce-5245-aab3-4628b404677a` — ccdr_sao_tome_principe_2026.pdf — 3.1. Fisheries, Coastal Ecosystems, and Tourism: Drivers of STP’s Climate-Resilient Growth (denso:STP#5, hibrido:STP#2)
  > FIGURE 3.2. Gridded Impacts in EEZ, 2041–2050. SSP1−2.6 (Left) and SSP5−8.5 (Right) Source: Industrial Economics (2025). Climate change also poses a significant and growing threat to STP’s coastal areas, with projected increases in sea level rise and associated flooding expected to escalate damages 
- [x] `591040a4-e6c2-5286-985a-eca4465d99a5` — ccdr_sao_tome_principe_2026.pdf — 1.2. Climate Change Poses Significant Challenges for STP’s Transition (denso:STP#6, hibrido:STP#6)
  > Toward the end of the century, more significant increases are anticipated, with median projections indicating a rise of around 0.6 to 0.7 m, and a wider range of uncertainty compared to 2050 estimates (Figure 1.3). Continued sea level rise is likely to exacerbate coastal flooding and elevate storm s
- [x] `388a4897-f104-5e09-86f1-c5364e489829` — ccdr_sao_tome_principe_2026.pdf — 1.2. Climate Change Poses Significant Challenges for STP’s Transition (denso:STP#10, hibrido:STP#9)
  > Climate change also poses risks to the abundance, variability, and spatial distribution of fisheries resources, especially those of species that are more sensitive to the warming of surface temperatures and water acidification. Rapid coastal erosion and warming waters have led to diminishing fish po

## HI2-04 — Que recomendações faz a OCDE a Portugal sobre a gestão da água?

**Porquê:** subir as taxas de captação na agricultura, fiscalizar e limitar licenças em bacias sobre-exploradas; reutilização baixa por licenças fáceis; PAC que apoia culturas intensivas em água; estado das massas de água
- [x] `e9514bbb-1ee5-5eb9-b5a1-885a8f6ad861` — oecd_epr_portugal_2023.pdf — 1. Towards sustainable development (denso:PRT#1, hibrido:PRT#2)
  >  Raise water abstraction charges for agriculture, strengthen capacity to monitor abstractions , enforce water licensing regulations and limit new abstraction permits in over-allocated basins.
- [x] `74452b54-6e03-5571-8185-67ed348e8746` — oecd_epr_portugal_2023.pdf — 1. Towards sustainable development (denso:PRT#2, hibrido:PRT#4)
  > Although they vary with water scarcity, rates are reduced for irrigation. The ease of licensing new water abstractions in water-stressed areas, the limited capacity to monitor and fine illegal abstractions and low water abstraction charges for non -potable uses have kept levels of water reuse low (a
- [x] `a351ec55-dc0e-51ec-8b55-49542234ad21` — oecd_epr_portugal_2023.pdf — 1. Towards sustainable development (hibrido:PRT#11)
  > As in other EU countries, Portugal support s water -intensive crops in water-stressed areas through voluntary coupled support and market measures under Pillar 1 of the common agricultural policy (CAP) (ECA, 2021) . The new CAP 2023 -27 is an opportunity to better mainstream environmental objectives 
- [x] `e26eb9e2-1bfb-5572-8d81-60d09680b2ff` — oecd_epr_portugal_2023.pdf — 1. Towards sustainable development (denso:PRT#4, hibrido:PRT#7)
  > In 2021, less than half of surface water bodies and two-thirds of groundwater bodies achieved good global (ecological and chemica l) status. The most significant pressures on these bodies are diffuse agricultural sources (EC, 2019a). They are followed by other diffuse sources, point sources of pollu

## HI2-05 — How does Vietnam plan to finance its climate investments?

**Porquê:** necessidades de investimento; setor privado como pivô; financiamento público catalisador e eficiência fiscal; finanças climáticas internacionais e blended finance; banca verde (SBV); fundo climático
- [x] `ee6c29ba-55ea-52a1-bc4e-10be962ec1b1` — ccdr_vietnam_2022.pdf — 5.3. International climate finance and FDI are both crucial (denso:VNM#1, hibrido:VNM#1)
  > The Paris Agreement and the recent Glasgow Agreement have generated a major collective boost of climate finance to support green recovery packages and investment needs to deliver on NDCs, but the magnitude and availability of these funds remain uncertain, both globally, and specifically for Vietnam 
- [x] `6a32dd6d-634e-5133-80c9-80bb837005c4` — ccdr_vietnam_2022.pdf — 5.2. Public financing should act as a catalyst (denso:VNM#2, hibrido:VNM#3)
  > Washington, 64 IMF.92 Considerable savings could also be achieved by enhanced fiscal efficiency measures including improvements in the allocation and the financial management of public investments. While some fiscal space is still available, care will need to be taken to avoid crowding out private i
- [x] `9d5f1052-f366-5f3e-9f07-89c7897b925c` — ccdr_vietnam_2022.pdf — 5.1. The private sector will be pivotal (denso:VNM#3, hibrido:VNM#4)
  > It is important for Vietnam to make the most of this tool to maximize financing from other sources. The optimal approach may be to blend concessional financing with commercial financing to ensure that investments are deemed feasible from a private sector perspective.91 5.2. Public financing should a
- [x] `8570eb48-f0dc-565f-b380-a0e7539c2165` — ccdr_vietnam_2022.pdf — 5. Mobilizing Finance (denso:VNM#6, hibrido:VNM#7)
  > As explained in Chapter 3, investments in resilience alone would cost around $254 billion from 2022 to 2040 in order to enable adaptation to past and future climate change.88 The decarbonizing pathway to meet international commitments will require another $114 billion through 2040, including $81 bil
- [x] `cd834694-eb91-56d5-9e6e-248c3e4fff0e` — ccdr_vietnam_2022.pdf — 5.1. The private sector will be pivotal (hibrido:VNM#5)
  > The private sector will be pivotal The private sector will not necessarily need to save more revenue, but instead will need to allocate a quarter of its current savings (3.4 percent of GDP per year) toward resilient and low-carbon investments . Overall, the Vietnamese private sector’s capacity to sa
- [x] `a76db3b0-d25f-5524-8d79-d511626045b2` — ccdr_vietnam_2022.pdf — 5.1. The private sector will be pivotal (denso:VNM#9)
  > The bottlenecks must be tackled through a combination of regulatory reforms and incentives to both credit providers and borrowers. The SBV has issued a framework on greening the banking sector90 to promote green finance and encourage all credit institutions to incorporate environmental and social ri
- [x] `652d56ed-09be-5998-8e89-a04f033ac80d` — ccdr_vietnam_2022.pdf — 12. Macroeconomic Impacts of Climate Change and Mitigation Policies in Vietnam, September (denso:VNM#4, hibrido:VNM#8)
  > Establish new institutional frameworks for implementing regional and national climate programs (Mekong Delta, HCMC, Hanoi agglomeration). Create a climate fund with potential international private and public funders of Vietnam’s COP26 commitments. Link government support to SOEs with actions that ac

## HI2-06 — Comment le Brésil peut-il réduire les émissions de son agriculture ?

**Porquê:** plantio direto e incentivos a práticas de baixo carbono; travar a mudança de uso do solo e subir a produtividade; Plano ABC+ e a sua redução estimada; dietas mais vegetais
- [x] `745506a2-3f99-5774-b51f-9f8808745786` — ccdr_brazil_2023.pdf — 1.3. Brazil is in an exceptional position to benefit from climate action (denso:BRA#1, hibrido:BRA#2)
  > Also, around 50 percent of total croplands in Brazil are under permanent no‑till technology systems. However, in the longer run, stronger economic incentives to scale up the adoption of low‑carbon practices are required to further curb agriculture and livestock emissions, such as improved provision 
- [x] `cf313b39-679a-5a56-9278-34fef2ccc3c5` — ccdr_brazil_2023.pdf — 1.3. Brazil is in an exceptional position to benefit from climate action (denso:BRA#2, hibrido:BRA#1)
  > https:/ /www.climatewatchdata.org/ghg‑emissions. 13 FIGURE 2. Sectoral breakdown of GHG emissions in Brazil Source: World Bank staff calculations, based on SEEG data45 Reducing land use change and boosting agricultural productivity could mitigate climate risks and reduce GHG emissions Brazil has mad
- [x] `81a4e074-174a-5412-a484-f2b4bb4326df` — ccdr_brazil_2023.pdf — 4.1. Curbing illegal deforestation and boosting agricultural productivity (denso:BRA#3, hibrido:BRA#4)
  > Forestry and livestock insurance, which are growing in Brazil, are also helpful to stimulate climate‑informed practices. Scaling up the ABC+ Plan for low‑carbon agriculture presents a substantial potential to lower GHG emission in the AFOLU sectors, but improved incentives to farmers are required.16
- [x] `c4f318db-90d8-5790-9555-e707a08c7a7f` — ccdr_brazil_2023.pdf — 4.1. Curbing illegal deforestation and boosting agricultural productivity (denso:BRA#4, hibrido:BRA#7)
  > 43 TABLE 3. GHG Emission (in MtCO2e) with and without the ABC+ Plan 2020 2030 (BAU) 2030 (ABC+) Change Agriculture, Forestry, and Other Land Use (AFOLU) Agriculture Livestock 345 358 327 –32 –10% Cultivation Systems 145 159 154 –5 –3% Total 490 517 481 –36 Land Use, Land Use Change and Forestry (LUL
- [x] `9952242d-930b-59c0-9507-42fe2b62bc60` — ccdr_brazil_2023.pdf — 2.2. Reforms to trade policy can help capture opportunities in green value chains (denso:BRA#12, hibrido:BRA#12)
  > 89 Rising agricultural demand also emanates from within Brazil. Public health policies could be implemented to encourage a shift towards healthier and more plant‑based diets, which would improve the population’s health and have co‑benefits in terms of emissions reductions. 90 Hertel, Thomas. 2012. “

## HI2-07 — Como é que as alterações climáticas afetam a saúde em Angola?

**Porquê:** choques climáticos já afetam a saúde pública; insegurança alimentar e doenças de vetor (malária); surtos ligados a água insegura depois de secas e cheias; ondas de calor
- [x] `fad23af6-0a61-50db-a1d2-6b8a8224d8c7` — ccdr_angola_2022.pdf — 3.5.1 Social Protection (denso:AGO#1, hibrido:AGO#1)
  > 3.5.2 Health Climate shocks are already affecting public health in Angola, undermining the significant gains made in the past three decades. The life expectancies of both men and women in Angola increased by a third from 1990 to 2017, to 62 and 67 years, respectively.124 Yet, as described in Section
- [x] `5929fb92-e61b-5c8e-9bf6-5bb9ddabf88f` — ccdr_angola_2022.pdf — 3.5.1 Social Protection (denso:AGO#2, hibrido:AGO#2)
  > 3.5.2 Health Climate shocks are already affecting public health in Angola, undermining the significant gains made in the past three decades.
- [x] `b451f1cc-53ad-5afa-a496-a55081830427` — ccdr_angola_2022.pdf — 3.5 Boosting Human Capital and Creating a Culture of Climate- Preparedness (denso:AGO#4, hibrido:AGO#3)
  > Climate change threatens Angola with more food and nutrition insecurity and a higher incidence of vector-borne diseases, such as malaria. Therefore, investments in health and nutrition, especially the most vulnerable and food-insecure Angolans, are a first shield against rising climate shocks, and c
- [x] `5e23958c-2f09-580f-9831-4ec55a24149c` — ccdr_angola_2022.pdf — 3.5 Boosting Human Capital and Creating a Culture of Climate- Preparedness (hibrido:AGO#4)
  > 119 Droughts and floods alike can also lead to disease outbreaks linked to unsafe water. By expanding access to basic services, enhancing safety nets, and investing in public health, Angola can make its people more resilient to climate change and economic shocks alike. 3.5.1 Social Protection Social
- [x] `246649e9-4e1c-5c49-ab5c-cc2c7a818aef` — ccdr_angola_2022.pdf — 1.2 What Climate Change means for Angola (denso:AGO#7, hibrido:AGO#12)
  > This has significant implications for water availability, drought severity, and, in some areas, extreme heat. An additional analysis cited by the IPCC found that even if the global temperature increase is kept below 1.5°C, Angolans born in 2020 will experience 7–8 times more heat waves in their life

## HI2-08 — O que propõem Moçambique e a Guiné-Bissau para proteger as zonas costeiras?

**Porquê:** GNB: mangais como proteção costeira de baixo custo, enquadramento de gestão costeira integrado, programas de proteção de mangais; MOZ: adaptação baseada em ecossistemas, restauro de mangais e áreas marinhas protegidas, carbono azul
- [x] `3d5fe00b-e36d-5fcd-b5f0-a94348c11485` — ccdr_guinea_bissau_2024.pdf — 3.4.3 Support the adaptation of coastal communities (denso:GNB#2, hibrido:GNB#3)
  > For example, mangroves are one of the most cost -effective solutions for reducing coastal disaster risks, while also functioning as a carbon sink. Mangroves cover 9 percent of the territory in Guinea- Bissau, the highest proportion of mangroves of any country in the world. They play a vital role in 
- [x] `1f6ef7e2-dcd9-57b9-9818-c5411cc477a3` — ccdr_guinea_bissau_2024.pdf — 3.5 Protect the population by boosting the disaster risk management system and the human (denso:GNB#11, hibrido:GNB#9)
  > Mangroves are significant for climate change mitigation, with a storage capacity of over 300 million tons of CO2 equivalent, and for climate adaptation as a nature-based solution. They protect against coastal erosion and are essential for the sustainability of fisheries. However, deforestation in re
- [x] `f1c56f13-5052-5a54-b6b9-3a8c4b251f6e` — ccdr_guinea_bissau_2024.pdf — 3.4.3 Support the adaptation of coastal communities (denso:GNB#1, hibrido:GNB#1)
  > 53 The legal, policy, and administrative frameworks in place for coastal zone management are insufficient, lacking an integrated and coordinated approach to effectively manage climate -related risks and impacts. These frameworks do not adequately consider the specific vulnerabilities of the coastal 
- [x] `0bed7c72-e9ac-552f-b84f-3719f889eacf` — ccdr_guinea_bissau_2024.pdf — 5.2.2 Access to carbon financing (denso:GNB#8, hibrido:GNB#5)
  > The plans should include: (i) the expansion of sustainable agriculture and irrigation programs and agriculture sector organization , including strengthening women-led structures; (ii) programs to enhance forest protection, including mangroves, that integrate climate mitigation and adaptation; and (i
- [x] `de20403e-c6f5-5f19-95ba-e39983378277` — ccdr_mozambique_2023.pdf — 4.1.4. Coastal Resilience: opportunities to develop a resilient blue economy (denso:MOZ#1, hibrido:MOZ#1)
  > Many urban centers are located along the coast, including highly populated cities such as Maputo, Matola, Beira, Nacala, and Quelimane. Coastal climate resilience options include ecosystem‑based adaptation and nature‑based solutions, which have been identified as promising strategies to reduce disas
- [x] `7bc0905e-2024-5019-a89a-559158f6a6d7` — ccdr_mozambique_2023.pdf — 4.1.4. Coastal Resilience: opportunities to develop a resilient blue economy (denso:MOZ#4, hibrido:MOZ#2)
  > Restore mangroves and implement protective measures for seaweed and seagrass, corals and other fish breeding and feeding areas. » Develop management and service‑related infrastructure in current and future marine protected areas. 138 Climate refugia refers to areas that remain relatively buffered fr
- [x] `879f4150-3828-507a-a236-4e481c2a8fe3` — ccdr_mozambique_2023.pdf — 4.1.4. Coastal Resilience: opportunities to develop a resilient blue economy (denso:MOZ#2, hibrido:MOZ#3)
  > It is key for Mozambique to seize the opportunities for low‑carbon development arising from the coastal resilience building. Salt marshes, mangroves and seagrass meadows contribute strongly to carbon sequestration and storage in Mozambique. Raising revenue from blue carbon markets would be an import

## HI2-09 — How do Brazil and Poland plan to cut emissions from transport?

**Porquê:** BRA: transferência modal da estrada para ferrovia e hidrovia, medidas contra o automóvel e combustíveis limpos nas cidades, desenvolvimento orientado ao transporte público, eletrificação; POL: gestão da procura e transporte a pedido, −90% até 2050 e autocarro rural, ferrovia e mobilidade elétrica, camiões de emissões zero
- [x] `596bf524-7c65-5023-bc6b-a8dfe958f4c9` — ccdr_brazil_2023.pdf — 4.2. Low‑carbon, more resilient energy and transport systems are within reach (denso:BRA#3, hibrido:BRA#6)
  > However, with the growth of the Brazilian economy, emissions would then resume growing until 2050, but at levels below the peak in 2030.185 Even with a modal shift, road transport will be needed for short‑distance trips from production regions to multimodal terminals, requiring additional action thr
- [x] `e0f5caeb-df0c-56ce-995b-58d483dec960` — ccdr_brazil_2023.pdf — 4.3. As economic and population hubs, cities are critical for climate action (denso:BRA#5, hibrido:BRA#7)
  > The regulatory framework needs to be approved to ensure that the measures to discourage car use are valid in any city in the national territory and confirm that it is consistent with Brazilian laws and its constitution. Cities are also exploring and introducing clean fuel alternatives, especially in
- [x] `c0abdf19-5d51-5eae-833f-3aa99a70a99c` — ccdr_brazil_2023.pdf — 4.3. As economic and population hubs, cities are critical for climate action (denso:BRA#8, hibrido:BRA#3)
  > 201 It shows that many cities have been implementing low‑carbon and resilient urban development policies, including compact development, urban land use mechanisms to address underutilization of land, densification of city centers, transit‑oriented development and incentives for clean public transpor
- [x] `3166f285-87dd-5db7-aebd-e6489002b27f` — ccdr_brazil_2023.pdf — 4. Three Key Sectoral Policies and Investments to Align Development (denso:BRA#11)
  > The decarbonization of auto‑generation and isolated power systems is assumed to generally follow the same path as the national grid. » Emission reductions across sectors, through electrification, fuel‑switching, and modal shifts: Modal shifts from road freight to rail and waterways, and from private
- [x] `c5338bd6-8326-5854-89e8-8530852c8662` — ccdr_poland_2024.pdf — 3.1.3. Taking transport, heating, and industry to net zero (denso:POL#1, hibrido:POL#1)
  > This will require to (a) complement expanding public transport supply with additional demand management measures that internalize the social costs of car use (for example, dynamic congestion charges and parking fees); (b) expand the use of demand responsive transport (DRT) solutions in rural areas, 
- [x] `94ecc1ee-1425-5cbf-8137-099b99936eb1` — ccdr_poland_2024.pdf —  (denso:POL#3, hibrido:POL#6)
  > NZ2050 will require a 90-percent reduction in transport emissions by 2050. For passenger transport, this will require reverting the steady decline of bus transport service provision to rural areas (−35 percent between 2009 and 2019), where 40 percent of the population live—combined with more competi
- [x] `af2019cc-ab7d-53b6-acac-6a8dc0f9800a` — ccdr_poland_2024.pdf — Chapter 5. Recommended Policies and Investments for the Transition (denso:POL#7)
  > Targeted investments in rail infrastructure and enabling investments in multimodal logistic centers. Medium Moderate Moderate B11 Accelerate the uptake of e-mobility for both light- and heavy-duty vehicles (1) Increase penetration of EVs pas - senger cars by 20% by 2030 by target - ing the early ele
- [x] `4a120042-ff4a-508d-96b8-5df0a9e2a6ff` — ccdr_poland_2024.pdf —  (denso:POL#9)
  > As trucking will still account for over three-quarters of inland freight demand, scaling up the transition to zero-emission trucks (ZETs) will call for the introduction of financing and de-risking instruments that help address the barriers posed by high up-front costs, especially for small and mediu

## HI2-10 — Porque é que a perda de natureza agrava a pobreza nos países em desenvolvimento?

**Porquê:** **COBERTURA FRACA**: a síntese liga a natureza ao rendimento (turismo de natureza no Quénia, gestão sustentável do solo, florestas e resiliência), mas nenhum candidato diz diretamente que a perda de natureza agrava a pobreza
- [x] `de209e7d-6f71-5099-a7d2-8e71a2569c01` — ccdr_synthesis_2023.pdf — 5.2. Countries can benefit from more sustainable land management (denso:multi#4, hibrido:multi#1)
  > Recovering natural assets can also increase tourism opportunities: nature-based tourism in Kenya has an estimated value of $1 billion. Having lost 68 percent of its wildlife between 1977 and 2013, largely due to land use change, the country now plans to recover almost 11 million hectares of degraded
- [x] `baba4554-2b73-53b6-a168-c48914c266b3` — ccdr_synthesis_2023.pdf — 5.2. Countries can benefit from more sustainable land management (denso:multi#6, hibrido:multi#6)
  > 5.2. Countries can benefit from more sustainable land management practices Countries that generate a high share of emissions from land use change stand to benefit economically from reducing or eliminating deforestation, mobilizing nature-based solutions, and scaling up sustainable land management pr
- [x] `1dcddb81-7e02-5dbd-b34a-2a11a9587ebf` — ccdr_synthesis_2023.pdf — 5.2. Countries can benefit from more sustainable land management (denso:multi#10)
  > Landscapes with higher forest cover would help increase resilience to changing precipitation both directly, by promoting infiltration and reducing peak flows with their attendant flood risks, and indirectly, by reducing siltation in water storage reservoirs. In the Philippines, which has one of the 

## HQ2-02 — Fala-me da energia em São Tomé e Príncipe.

**Porquê:** **COBERTURA FRACA**: restaurar o setor elétrico e expandir as renováveis (solar), estratégias de energia, escassez de energia e reformas do programa do FMI
- [x] `3865e6d9-51e8-5007-933a-6c35b3f53976` — ccdr_sao_tome_principe_2026.pdf — 5.1 Restore power sector (denso:STP#1, hibrido:STP#1)
  > P, I Short term (Urgent energy reforms are needed to prevent fiscal crisis) Synergetic: water, transport, tourism, agriculture, and fisheries Trade-off: short-term tariff increases and social affordability concerns 5.2 Expand renewable energy generation Utility-scale solar PV; distributed solar for 
- [x] `e516f5fb-bd3a-5694-a0df-9565fd617f62` — ccdr_sao_tome_principe_2026.pdf — 2.1. Legal and Policy Framework for Climate Action (denso:STP#3, hibrido:STP#3)
  > In energy, there has been a proliferation of strategies and action plans during recent years, 11 which aim to increase access to reliable energy supply through expanding the share of 9 For example, National Food Security and Nutrition Program and Investment Plan (2016–2020), Agricultural Sector Deve
- [x] `91cffaf1-ad3d-5b2d-8e6e-608c841cfb13` — ccdr_sao_tome_principe_2026.pdf — 4.2. Development Scenarios (denso:STP#6)
  > However, reforms to strengthen macroeconomic stability and address energy shortages, such as those envisaged in the IMF-supported program approved in December 2024, are expected to improve prospects relative to recent years.16 The BAU scenario for STP anticipates a modest economic recovery, but one 
