# Chunks-ouro — candidatos para anotação

Gerado por `scripts/thesis/propose_gold_chunks.py`. **Não é o conjunto-ouro:**
é a lista de candidatos que a recuperação real trouxe, para revisão.

Condição da recuperação: `{'retrieval_mode': 'hybrid', 'rerank': True, 'hyde': False, 'stage1_top_k': 10}`

Para cada pergunta, marca com `[x]` os excertos que RESPONDEM de facto.
Se nenhum responder, escreve `TROCAR` no lugar — uma pergunta sem
resposta no corpus não deve receber chunks-ouro forçados.

`stage1` é a pontuação do índice (RRF ou cosseno); `rerank` é a do
cross-encoder, em [0,1]. Abaixo de 0.4 em todos = low_context.

---

## I-01 (pt) — Quais são os riscos climáticos mais graves para Cabo Verde?

low_context: **False** | candidatos: 10

### [X] I-01.1  `2903fc7d-545f-5d84-b143-e9e3105ed8e5`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: From the Cabo Verde Country Climate and Development Report (2025-01-15), in the section discussing disaster risks, climate vulnerability, and impacts on development; it addresses Cabo Verde’s exposure
- stage1: 0.5000 | rerank: 0.9997

> World Bank staff estimates. Disaster risks and extreme climate events are additional obstacles hindering Cabo Verde’s sustainable development. Because of its location and geography, Cabo Verde is exposed to a large range of natural hazards, including volcanic eruptions, droughts, landslides, coastal erosion, sea level rise, and floods. These risks are compounded by high rates of rural–urban migration, land degradation, poor inter-island connectivity, persistent poverty, and high indebtedness. Between 1980 and 2020, adverse natural events were associated with a decrease in GDP per capita of almost 1 percentage point, on average, during the year of impact.8 14 Cabo Verde’s disaster risk profil

### [X] I-01.2  `c735ed37-4689-53c5-9959-19570b7b6c65`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — Executive Summary: climate exposure and economic vulnerabilities of Cabo Verde as a small island developing state.
- stage1: 0.2500 | rerank: 0.9995

> Cabo Verde is highly vulnerable to extreme climate events. Some 500 km off the west coast of Africa, it is an archipelago of ten islands with a population of 556,000, half of them on Santiago Island. Because of its location, Cabo Verde is highly vulnerable to natural hazards, including extreme heat, floods, droughts, tropical storms, landslides, volcanic eruptions, coastal erosion and sea level rise. This vulnerability is compounded by its sparse population and archipelagic geography, which make inter-island connectivity and hence service provision challenging, yet increase the population’s dependence on maritime transport. Structural factors such as rapid rural–urban migration and land degr

### [X] I-01.3  `19e694e8-ab76-5bde-9779-972b262e04aa`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: From the Cabo Verde Country Climate and Development Report (2025-01-15): in section 1.2 "Climate risks and socioeconomic impacts of inaction", discussing projected precipitation changes and eight mode
- stage1: 0.2000 | rerank: 0.9335

> However, under the dry scenario, Cabo Verde experiences a 6.6 percent decrease in precipitation relative to the baseline, while the wet scenario projects an 8.9 percent increase in precipitation (figure 1.8). The damage of climate change to the economy is modeled through eight channels that affect output, productivity and physical assets. Over time, Cabo Verde is projected to face an increase in heatwaves and unpredictable rainfall patterns, leading to increased risks of floods and droughts, in addition to rising sea levels, impairing the country’s physical infrastructure. Furthermore, agricultural output is expected to be affected by lower rainfall and higher temperatures, and marine fisher

### [ ] I-01.4  `0629acc5-7b04-59d8-a501-d7b8222840d6`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: From Cabo Verde Country Climate and Development Report (2025-01-15), section 39 discussing forests and coastal risks: this passage addresses the role of forests in arid areas and the threats from sea 
- stage1: 0.3333 | rerank: 0.8993

> Forests in arid areas are similarly important: they protect soil from wind and rain erosion, increase soil fertility through organic matter and nitrogen fixation, absorb CO2 from the atmosphere, and provide fodder for livestock and fuelwood. With rising sea levels, Cabo Verde is likely to experience a higher incidence of saltwater intrusion into its freshwater reserves. Sea level rise poses existential risks to the small island state (figure 3.4). The country’s low-lying islands—Sal, Boa Vista, and Maio—are disproportionately affected by coastal erosion and face an increased risk of coastal inundation. 42 Extreme climatic events, such as storms accompanied Figure 3.1. Koppen-Geiger Climate C

### [ ] I-01.5  `a62b2d5a-2c5c-5bf5-aba7-2330de8d66b9`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: From Cabo Verde Country Climate and Development Report (2025-01-15), in the urbanization and flood risk discussion: estimates of flood-driven economic losses and which islands and cities are most affe
- stage1: 0.2159 | rerank: 0.8976

> 270 (March 2022): 112877, Right: World Bank, Cabo Verde Country Economic Memorandum (Washington, DC: World Bank, 2021) Note: Flood refers to fluvial and pluvial floods. Cabo Verde © Dennis Gross / iStock 44 The most urbanized islands are particularly susceptible to damage and losses resulting from flood events. This report estimates that the annual average losses for Cabo Verde from various climate and disaster risks, including floods, earthquakes, volcanic eruptions, and droughts amount to nearly 1 percent of GDP, equivalent to US$18.2 million. 81 These losses are predominantly driven by flood-related events, which account for nearly 70 percent of the estimated average annual losses. The im

### [ ] I-01.6  `dd857269-5abd-5963-b40a-dcb15f2af24f`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — Transport is vulnerable to increased disruption: discusses inter-island maritime and air connectivity risks, infrastructure maintenance
- stage1: 0.1970 | rerank: 0.7529

> With the increase in the frequency and severity of weather events, well-managed operations and adequate maintenance of infrastructure would minimize service disruptions. Challenges persist in inter-island maritime and air connectivity, including unreliable service in certain lines and insufficient fleet and infrastructure. Efforts to address these challenges represent substantial opportunities for private investment, as illustrated by recent initiatives to run national airports and port terminals operations as concessions. Climate change will exacerbate existing challenges and bring new development threats to the transport sector. Cabo Verde’s geography makes air and maritime transportation 

### [ ] I-01.7  `95b31b42-2942-5dde-a3bd-ef9b1ab3ddb6`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: From the Cabo Verde Country Climate and Development Report (2025-01-15), this is a bibliography/footnotes section citing sources and noting methodological differences in flood exposure definitions and
- stage1: 0.2385 | rerank: 0.6981

> 15 The exposure to floods defined by Doan et al., Counting People Exposed to, Vulnerable to, or at High Risk from Climate Shocks is more conservative than the one used by the World Bank in Sailing Rough Seas: Accelerating Growth and Fostering Resilience to Climate Change in Cabo Verde, Country Economic Memorandum (Washington, DC: World Bank, 2023). The former defines exposure using a 90-meter radius with a flood depth of 0.5 meters, while the latter uses a 500-meter radius with a flood depth of 0.3 meters. 16 IFRC (International Federation of Red Cross and Red Crescent Societies), Cabo Verde: Drought, Operation Update No. 2, Disaster Response Emergency Fund (DREF) No. MDRCV003 (Geneva: IFRC,

### [ ] I-01.8  `f132194b-a004-5653-be55-994800e71cfd`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — trecho da seção sobre o desenvolvimento do setor elétrico e da integração de energias renováveis; discute os principais desafios para a
- stage1: 0.2500 | rerank: 0.0372

> However, many challenges stand in the way of the development of RE at scale. The main ones include high off-taker risk, especially after the global energy crisis caused by Russia’s invasion of Ukraine, which affected the financial situation of the national utility Electra as off-taker for IPPs; the limited scale of power generation facilities because of the small size of, and low connectivity between, Cabo Verde’s islands; the investment required for grid extensions, reinforcement, and storage capacity to integrate the power generated from VRE into the main system; institutional barriers to scaling up distributed generation; and the limited capacity of the GoCV to procure new renewable energ

### [ ] I-01.9  `a7cbe07f-d395-5904-ac8a-5b647fc170e0`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — trecho da seção sobre cenários climáticos e impactos setoriais, explicando como são selecionados os cenários secos/úmidos e quentes/mor
- stage1: 0.5625 | rerank: 0.0085

> The wet and warm scenarios are selected around the 90th percentile of mean precipitation changes (that is, wet) and the 10th percentile in mean temperature changes (that is, warm), across SSP2-4.5 and SSP3-7.0 GCMs. 10 Impacts modeled on the tourism sector consider only the impact of increased heat on demand, but other factors such as coastal flooding, reduced biodiversity, or frequent extreme climate events could also depress tourism demand. 11 The most impacted crops would be sugarcane, bananas, and other tropical fruits, with the latter two accounting for 21 percent of revenues. Yet revenue losses would be larger for vegetables, which account for 46 percent of revenues. 12 World Bank, Sai

### [ ] I-01.10  `da1b3b64-6b51-5f77-86d6-80fe3be9ea5c`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — trecho da seção 6.5 "Financing the transition" (subseção 6.5.1), discutindo a necessidade de financiamento público e privado para inves
- stage1: 0.3333 | rerank: 0.0003

> Climate action would increase external financing needs initially, but improve the trade balance in the long run Source: Original compilation. Figure 6.4. Climate action financing through debt-financed fiscal deficits would increase fiscal pressure Source: Original compilation Note: Average differentials, in percentage points of GDP. Average of climate scenarios. 6.5. Financing the transition 6.5.1. Leveraging public and private financing In light of existing fiscal constraints, ambitious and cross-cutting climate action policies need to be complemented by a multi-faceted public and private financing strategy. Over the 2024–2050 period, investment needs will amount to US$2.593 billion, which 

---

## I-02 (en) — What is holding back Ethiopia's energy transition?

low_context: **False** | candidatos: 10

### [ ] I-02.1  `0e98c049-b4f3-5093-b180-67ad98d38a4a`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), section 1.3 Challenges and opportunities of a green transition: discussion of climate-driven migration, social tensions, and the 
- stage1: 0.1806 | rerank: 0.6244

> Climate change could lead to increased migration, potentially leading to social friction and increased inter-group competition for resources like water and pastureland, especially in the lowland areas. Addressing these macroeconomic, social, and climate-related challenges requires building resilience at all levels, and utilizing the potential for synergies. Building resilience to these multiple challenges requires restoring macro- and debt-sustainability and addressing policy distortions that have held back structural transformation, productivity, and private sector growth; restoring landscapes and improving access to water resources; closing the deficits with regards to infrastructure and b

### [X] I-02.2  `214504fa-ea76-5f33-b72a-d65192e48080`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), in the section on low‑carbon opportunities and sectoral mitigation: discusses mineral processing potential (tantalum and lithium)
- stage1: 0.3611 | rerank: 0.5806

> And undeveloped tantalum and lithium deposit are said to have total metal content estimated at $32 billion. Mineral processing is very energy-intensive and Ethiopia’s surplus of green energy, together with its excellent geographic location close to the Suez Canal, could be leveraged to import mineral products from other African nations and process energy transition minerals destined for European or Asian markets. 87 However, addressing challenges of infrastructure, tough regulations, regional competition, and water stress is essential. There are significant opportunities to develop low-carbon transport while supporting economic growth and job creation. Although the transport sector currently

### [ ] I-02.3  `ea00bba2-4589-50c3-b556-e17ef7a598c3`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), in the section on mitigation options and LT-LEDS actions discussing land restoration, electrification, waste and industry interve
- stage1: 0.1813 | rerank: 0.3231

> It will therefore be important to ensure that land restoration programs are anchored to promote development outcomes such as agricultural productivity improvements and flood mitigation gains and generate emission reductions as a co-benefit so that the benefits of these programs outweigh the costs. The LT-LEDS also highlights important actions for reaching the net-zero target for the remaining sectors, such as: • The electrification of end-use sectors—such as transport, residential, commercial, and industry—and replacing fossil fuels combined with expanding renewable power production. 85 For these estimates, the mean price of $10 per ton CO2 for standardized carbon credit contracts was taken 

### [ ] I-02.4  `3e729b54-8432-5114-bc60-91be41b68fdf`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), in section 1.3 "Challenges and opportunities of a green transition", figure and accompanying text showing 2020 emissions versus 2
- stage1: 0.3429 | rerank: 0.1245

> Ethiopia – Country Commercial Guide. HERE. Country Climate and Development Report: Ethiopia | 31 Figure 1.3. 2020 emissions versus 2030 baseline (MtCO2e)43 450 5.9 12.7 26.1 11.5 20 140.2 205.8 9.1 10.3 10.7 14.4 125 133.8 152.2 177.6 350 250 150 50 -50 -150 2020 BAU 303 349 404+15% +16% 2025 BAU 2030 BAU +20 Mt (342%) Rise 2020-30 Industry Waste Energy LUCF Agriculture +2 Mt (26%) +9 Mt (87%) +15 Mt (12%) +54 Mt (35%) Source: Staff elaboration based on Updated NDC (2021) Accelerating implementation of development plans will also promote a low-carbon development pathway. The sustainable management of Ethiopia’s land and forest resources not only improves soil productivity and local incomes, 

### [ ] I-02.5  `9c87c225-f4c2-5604-85e0-c830fcea63ea`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), in section 3.3 on making energy, transport, digital, and cities more climate-resilient; discusses projected climate-driven declin
- stage1: 0.1667 | rerank: 0.0980

> Additionally, while most livestock production is found in the Ethiopian highlands, production in lowland areas is expected to experience more significant declines. The Afar region, which contains the northeastern lowlands, is expected to see cattle milk production decreases of between 13 and 25 percent in the 2040s under CG, compared to a projected national decrease of between 6 and 11 percent. Cattle meat is similarly worse off in the lowlands, with decreases of between 4 and 14 percent in the Afar region and just 2 to 5 percent nationally. The Afar region produces the most goat meat in the country, and is expected to see yield declines of between 6 and 21 percent, compared to national decl

### [ ] I-02.6  `063008df-3463-5dce-9869-64c774dba2d4`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), in section 1.3 Challenges and opportunities of a green transition: discussion of Ethiopia's current emissions profile, sources (a
- stage1: 0.4167 | rerank: 0.0810

> 41 Today, more than 90 percent of these emissions are related to agriculture and land use change and forestry (see Figure 1.3), with 147 million tonnes of carbon dioxide equivalent (MtCO 2e) of agriculture-related emissions, the bulk, coming from the livestock sector. Contribution of the energy sector is minimal as, impressively, Ethiopia has one of the greenest electricity mixes globally, with approximately 90 percent of the installed generation capacity from hydropower, while the remaining 8 percent and 2 percent are from wind and thermal sources, respectively.42 Without any policy interventions, emissions are projected to grow up to 2030, with the greatest rise in absolute emissions from 

### [ ] I-02.7  `2f7c6573-52ea-5db1-baf8-b620b41fed0a`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), in the section "Challenges and opportunities of a green transition" discussing low-carbon development opportunities and emissions
- stage1: 0.8333 | rerank: 0.0629

> Building on its vast natural resources and clean energy supply, Ethiopia can position itself as a resilient and green economy, which will help to bring in investments and strengthen international competitiveness. 43 There are evident discrepancies between the CAIT emissions data and the NDC data.

### [X] I-02.8  `e51ea36a-086c-53b6-adaf-6aa7ae3ac512`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), in the section on enabling the private sector: discussion of slow PPP uptake and trade barriers constraining private-sector-led c
- stage1: 0.2000 | rerank: 0.0472

> Slow PPP uptake, including in climate-critical sectors such as renewable energy, is due to investor concerns about exchange rate availability, convertibility, and transferability.99 Recent amendments to the PPP Proclamation allowing for directly negotiated projects have created opportunities for private developers such as MASDAR (solar) and AMEA Power (wind), but come at the cost of undermining competitiveness and transparency. Going forward, it is important that the government maintain transparency and a level playing field in all PPP transactions, monitor and incorporate related contingent liability risks into its fiscal risk statement, and directly address the exchange rate–related bottle

### [ ] I-02.9  `ff969c9d-389b-564a-88a9-a90495f669f6`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: From the Country Climate and Development Report: Poland (2024-11-01), in the section discussing repurposing post-mining lands and opportunities for scaling up renewables in coal regions; it describes 
- stage1: 0.3333 | rerank: 0.0038

> The considerable space challenges involved in scaling up RE capacity to replace coal can be turned into an opportunity for post-mining regions. Finding additional land space to accommodate the expansion of renewables is complicated by physical, regulatory, and legal constraints. While conversion of greenfields would carry significant climate, environmental, and social impacts, post-mining lands hold vast potential spatial resources for RE installations and should be brought back into productive use. This would be a win-win, addressing environmental legacies, easing spatial bottlenecks and also creating space for green economy investments, and generating jobs and alternative revenue sources f

### [ ] I-02.10  `1156e2e9-6632-5065-9757-edc47cd41d1c`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: Ethiopia Country Climate and Development Report (2024-02-02) — section on energy policy: recommends phasing out fossil fuel subsidies and rationalizing electricity tariffs to expand access, improve SO
- stage1: 0.5000 | rerank: 0.0033

> The government should build on existing initiatives of phasing out fossil fuel subsidies and rationalizing electricity tariffs (while expanding access and reliability of supply). This will increase fiscal space, enhance financial sustainability of SOEs, and ease energy shortages for firms.

---

## I-03 (pt) — Como é que a desflorestação está ligada à economia da Amazónia?

low_context: **False** | candidatos: 10

### [ ] I-03.1  `6b109036-a03c-52bb-b3e7-3c40e17e6f0c`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02): discussion of measures to curb deforestation and their economic impacts, including modeling results (Table 2) that internalize ecos
- stage1: 0.5000 | rerank: 0.6547

> It would require a combination of effective forest law enforcement and forest governance (NZD scenario) with the development of diversified land‑based economic activity, including forest‑based economic activities and increased agricultural productivity in the Amazon (DEA scenario). Table 2 presents the modeling results, which internalize the contribution of ecosystem services to the economy.152 145 These are lands that are not designated as conservation units, Indigenous lands/territories, private land, or rural settlements at the federal, state, or municipal level. https:/ /imazon.org.br/publicacoes/10‑essential‑facts‑about‑land‑tenure‑regularization‑in‑the‑brazilian‑amazon‑2/. 147 Brito et

### [X] I-03.2  `188c846a-1744-51f2-a8c0-bc450042be8b`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02), in the section “4.1. Curbing illegal deforestation and boosting agricultural productivity,” discussing drivers of deforestation (il
- stage1: 0.3333 | rerank: 0.2663

> Illegal land‑grabbing—to expand cattle ranching and for land speculation, among other things—is a significant driver of deforestation in the Amazon141 and Cerrado biomes.142 Some of the underlying reasons for this activity include limited collection of issued fines,143 weakening of monitoring and enforcement, and the possibility that revisions to the Forest Code could result in legitimizing illegal deforestation and providing formal land rights over the area. Under these conditions, expected benefits from use of the land 144 and short‑term profits from selling timber exceeded the expected costs. 137 The PPCDAm has been renewed several times, and a related plan has been developed for the Cerr

### [X] I-03.3  `d28e5e6d-c467-59f8-80b9-366c8d9f5a4d`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: Brazil Country Climate and Development Report (2023-05-02) — section on drivers of deforestation and land policy, discussing subsidies, rural credit (Plano Safra), and the rural land tax (ITR).
- stage1: 0.2000 | rerank: 0.1552

> Additional incentives to deforest for agriculture come from subsidies, rural credit policies, and the structure of the rural land tax (Imposto sobre a Propriedade Territorial Rural, ITR). Plano Safra, the main subsidized credit program, supports cattle ranching in the Legal Amazon’s less developed states and crop production in the more advanced states. Since 2008, accessing this source of subsidized credit requires a land title. In 2021–2022, of the R$244 billion (US$48.8 billion) budget of Plano Safra, only R$5 billion (US$1 billion) was allocated to the ABC program, 148 which partly explains why the credit is not resulting in agricultural intensification. Furthermore, tax breaks for agricu

### [ ] I-03.4  `b871b085-c2a0-543c-8b72-5de1572cb166`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02), in the section "4.1. Curbing illegal deforestation and boosting agricultural productivity" discussing Brazil’s reductions in Amazon
- stage1: 0.2500 | rerank: 0.0489

> Global Change Biology 27 (23): 6025–58. doi:10.1111/gcb.15873. Power Buildings Transportation Fuels and other energy use Industrial processes Waste Agriculture Land-use change and forestry Removals 2020 Net greenhouse gas emissions 2022 2024 2026 2028 2030 2032 2036 2038 2040 2042 2044 2046 2048 20502034 Year 2500 Greenhouse Gas Emissions (Mt CO 2 e) 2000 1500 1000 500 0 -500 -1000 38 the Legal Amazon (PPCDAm) 137 of 2004 and other environmental protection policies, and during the commodity boom from 2004 to 2012, Brazil reduced deforestation in the Amazon by about 80 percent. 138 This decreased Brazil’s emissions from land use change by 65 percent. This trend has since reversed due to limit

### [ ] I-03.5  `d5b06e81-e2e3-5575-b768-b8004c2c9655`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02), in the section on policy measures for curbing deforestation and scaling up climate-informed landscape management and agriculture re
- stage1: 0.1667 | rerank: 0.0453

> The Amazon biome (which is larger than the European Union) presents a wide range of realities and challenges on the ground (e.g., accessibility, ecological, demographic, local institutional capacity). In general, however, successful implementation will require linking high‑resolution satellite monitoring of forests with measures that penalize illegal activities and reward climate‑smart and resilient management of natural assets. Implementation will also require strong and continuous political will at the national and subnational levels to stamp out illegal activities and see through the necessary sectoral, credit, and fiscal reforms. Enhancing involvement of the private sector in delivering 

### [ ] I-03.6  `2470851e-a4cd-5bd7-b2d0-72d260deef89`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — Seção 4.1.2: sobre construir resiliência e preservar ganhos de PIB da descarbonização rápida; discute como perdas de capital e choques à p
- stage1: 0.5000 | rerank: 0.0179

> When comparing strictly against the NZ2050 growth dividends, about one-half of the gains from a faster decarbonization are wiped out in the absence of proper investments in resilience up to 2045, declining to one-fourth only by 2050, when NZ2050 dividends are greater. Impacts are mostly driven by losses caused to labor productivity through shocks to the capital stock (for example, roads and bridges) and increased costs of capital repair and renewal due to infrastructure losses. Annual infrastructure damages due to floods have in the past been estimated at 0.04 percent of capital, meaning that on an annual basis, 0.04 percent of national capital is damaged by inland flooding. Under the SSP3-7

### [ ] I-03.7  `e182f4aa-e6cb-5be5-9a6b-bfae6ed56a8e`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: References section of the Brazil Country Climate and Development Report (2023-05-02); bibliographic entries on UNDP, USGS mineral summaries (graphite), and publications on illegal deforestation and ur
- stage1: 0.2500 | rerank: 0.0062

> New York: United Nations Development Programme. http:/ /hdr.undp.org/en/2020‑report. USGS. 2020. “Graphite. ” In Mineral Commodity Summaries 2020, 72–73. Reston, VA: U.S. Geological Survey. http:/ /dx.doi.org/10.3133/mcs2020. “Desmatamento Ilegal a Amazônia e no Matopiba: Falta Transparência e Acesso à Informação. ” Culabá: Instituto Centro de Vida. https:/ /www.icv.org.br/publicacao/desmatamento‑ilegal‑na‑amazonia‑e‑no‑ matopiba‑falta‑transparencia‑e‑acesso‑a‑informacao/. 74 trânsito no Brasil [In search of lost time: An estimate of production losses in traffic congestion in Brazil]. ” Revista de Economia Contemporânea 19 (3): 403–16.

### [ ] I-03.8  `97d0bfca-68b9-5633-b392-534f053413d2`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — na seção sobre transições setoriais e impactos distributivos da descarbonização, apresentando figuras (4.12–4.13) que mostram potencial de
- stage1: 0.2000 | rerank: 0.0025

> FIGURE 4.12. Potential to maintain and accelerate the pace of poverty reduction under more ambitious decarbonization pathway Source: Original estimations using macro-micro simulation framework. FIGURE 4.13. Full decarbonization induces faster sector transitions Agriculture and mining Lower-skill services Construction Manufacturing Higher-skill services 100% 80% 60% 40% 20% 0% Sector shares 2021 2030 2040 2050 Rolnictwo i górnictwo Usługi wymagające niższych kwalifikacji Budownictwo Przemysł wytwórczy Usługi wymagające wyższych kwalifikacji 100% 80% 60% 40% 20% 0% Udział procentowy sektora 2021 2030 2040 2050 Source: Original elaboration. -0.6 -0.4 -0.2 0 0.2 0.4 2025 2030 2035 2040 Social in

### [ ] I-03.9  `ca255638-77be-5052-96be-4ddb79bd86db`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — trecho na secção sobre transição justa e medidas sociais necessárias: discute a necessidade de proteção social direcionada e programas de 
- stage1: 0.1667 | rerank: 0.0014

> The phaseout of coal-fired electricity generation and lignite mining will also require targeted social protection measures for energy-poor households and employment support programs Poland Romania Germany Czechia Serbia Bulgaria Greece Slovenia 2014 <1000 1000-3000 >15000 (up to 41000) 3000-6000 6000-15000 2023 200 160 120 80 40 0 Employment (thousand of workers) 192 104 29 25 33 15 24 14 19 16 12 6 4 2 2 2 Distribution of Europe’s coal employment by country Potential job losses by Polish region, by 2030 200 160 120 80 40 0 192 104 29 25 33 15 24 14 19 16 12 6 4 2 2 2 <1000 1000-3000 >15000 (do 41000) 3000-6000 6000-15000 Polska Zatrudnienie w sektorze węglowym w krajach Europy Potencjalna u

### [ ] I-03.10  `b78cbc2b-280f-52c5-bdff-51d9e6e2c3ca`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: Angola Country Climate and Development Report (2022-11-24) — lista da equipa técnica e agradecimentos, identificando os membros da equipa e os consultores que compuseram a elaboração do relatório.
- stage1: 0.3333 | rerank: 0.0001

> Specialist, co-Task Team Leader) and Roger Coma Cunill (Senior Energy Specialist, co-Task Team Leader). The team was composed of Masami Kojima (Lead Energy Specialist, IEEGK); Tiago Almeida (Senior Investment Officer, CN3S6); Pedro Antmann (Consultant, IAWE4); Zubin Bamji (Program Manager, IEEXI); Mazen Bouri (Lead Financial Sector Specialist); Ruxandra Buderscu (Senior Public Sector Specialist, EAEG2); Alejandra Campero Peredo (Consultant, EFNRF); Jeovani Tome Correia Da Costa (Operations Analyst, CN3UP); Liliana Elisabeta Dragulescu-Benitez (Consultant, IEEES); Nelson Tisso Miezi Eduardo (Economist); Oscar Anil Ishizawa Escudero (Senior Disaster Risk Management, SAWU1); Luisa Texeira De Me

---

## I-04 (pt) — O que torna difícil à Polónia abandonar o carvão?

low_context: **False** | candidatos: 10

### [X] I-04.1  `e0526326-03d3-5589-9f82-42caba5bffa0`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: From the Country Climate and Development Report: Poland (2024-11-01), in the section on climate proofing Poland’s economy and society discussing labor markets, coal transition, and energy poverty.
- stage1: 0.5000 | rerank: 0.8914

> The transition out of coal in Poland started in the 1990s. Poland still employs about 88,000 workers directly in the mines, down from 444,000 in 1989, and about 150,000 workers in coal-related jobs (including hard and lignite jobs), representing half of the European coal employment. While the impact of total job losses from coal mine closure will be limited at national level, local economies will see important effects from direct and indirect job losses. Energy poverty in Poland—which affects 11 percent of the population in 2021, or 1.5 million households—is a reflection both of low income and high energy costs and the poor technical condition of buildings. Uninsulated and energy-inefficient

### [ ] I-04.2  `b8cd7581-8f91-5cc1-837d-0ea4a41b2e49`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — section on coal production, costs and policy support discussing the decline of hard coal and lignite, competitiveness, emissions costs, su
- stage1: 0.1667 | rerank: 0.6225

> Both hard coal and lignite production, however, have recently dropped to World War I levels. Under both current policies and the NZ2050 pathway, coal’s decline will continue due to high domestic mining costs driven by geology and technology factors already pushing coal companies below breakeven, evidenced by the increasing lack of competitiveness of domestic coal compared to world markets (Figure 3.5), and the increasing costs of carbon and methane emissions (Box 3.1) will only add to already existing pressures. Maintaining coal in the power mix beyond 2040 would come at a cost. Poland’s coal industry benefits from various support channels along its entire value chain [A9]. Officially, coal 

### [ ] I-04.3  `9615f2a9-ec19-5fc8-aadc-bd10e5d7dc7c`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: From the Country Climate and Development Report: Poland (2024-11-01), in the section on limited grid connection opportunities for renewables and the resulting continued reliance on coal generation; di
- stage1: 0.2000 | rerank: 0.1435

> Limited opportunities for RES to secure grid connections implicitly extend the reliance on coal generation. FIGURE 3.4. Phasing out coal by 2040 is a prerequisite to achieving NZ2050 Poland’s coal balance, sources (+) and uses (-) under reference (left) and NZ2050 (right), 2019–2050 Source: Original elaboration. FIGURE 3.5. Domestic coal is increasingly uncompetitive compared to world markets Coal price index in Poland (PSCMI 1) in comparison to the international reference (ARA) price, 2011–2024 [US$/t] Source: Original elaboration. Notes: PSCMI – Polish Steam Coal Market Index. ARA – Amsterdam Rotterdam Antwerp trading Area Negative figures indicate uncompetitive Polish coal. -2000 -1500 -1

### [ ] I-04.4  `ce14950f-8ff4-51a9-8605-54bcfd52e5f1`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — trecho da seção sobre emissões, intensidade de emissões e dependência energética (discussão sobre ETS e importações de energia/combustívei
- stage1: 0.2500 | rerank: 0.1277

> c. Emisje g.c. (kilotony ekw. CO 2) Emisyjność (kilotony ekw. CO 2 na 1000 euro PKB) Emisyjność (kilotony ekw. CO 2 na 1000 euro PKB) Emisyjność Emisyjność UE-27 Polska UE-27 4 while Polish firms purchased EU emissions trading system (ETS) allowances for approximately 72 percent of their verified emissions (after accounting for free allocations), the EU average was just 55 percent, providing firms outside of Poland with a significant comparative advantage. 35 Without a rapid acceleration in the pace of domestic decar-bonization, higher energy and EU carbon prices as well as supply chain shifts will further affect competitiveness. While guaranteeing neither energy security nor shelter from co

### [ ] I-04.5  `4851b5b0-c0b0-55ed-ab3e-f5b28db49e1d`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: From the Country Climate and Development Report: Poland (2024-11-01), in section 2 (Achieving NZ2050) discussing decarbonizing Poland’s power sector and objectives for faster coal phaseout and renewab
- stage1: 0.3333 | rerank: 0.0905

> Decarbonizing Poland’s power sector requires pursuing complementary objectives (Figure ES8): A) Inducing faster-than-planned coal phaseout . With half of Europe’s coal-related workers and a per capita use higher than China’s (in 2020), 6 Poland is the 9 th largest coal user in the world and the 2 nd largest in Europe and Central Asia (ECA) (2022). Although high domestic mining costs and increasing carbon FIGURE ES6. Current policies will not deliver on the EU 2050 target Power sector emissions reductions targets, relative to 2015 levels (%) -25% -50% -57% -66% -79% -100% -71% -58% -80% -90% -100% 2040 target2030 target -96% PEP2040 World Bank CAKE Instrat EU Ember Net Zero -25% -50% -57% -66

### [ ] I-04.6  `ca255638-77be-5052-96be-4ddb79bd86db`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — trecho na secção sobre transição justa e medidas sociais necessárias: discute a necessidade de proteção social direcionada e programas de 
- stage1: 0.5769 | rerank: 0.0064

> The phaseout of coal-fired electricity generation and lignite mining will also require targeted social protection measures for energy-poor households and employment support programs Poland Romania Germany Czechia Serbia Bulgaria Greece Slovenia 2014 <1000 1000-3000 >15000 (up to 41000) 3000-6000 6000-15000 2023 200 160 120 80 40 0 Employment (thousand of workers) 192 104 29 25 33 15 24 14 19 16 12 6 4 2 2 2 Distribution of Europe’s coal employment by country Potential job losses by Polish region, by 2030 200 160 120 80 40 0 192 104 29 25 33 15 24 14 19 16 12 6 4 2 2 2 <1000 1000-3000 >15000 (do 41000) 3000-6000 6000-15000 Polska Zatrudnienie w sektorze węglowym w krajach Europy Potencjalna u

### [ ] I-04.7  `471b4afc-dd10-5ba6-80f4-ba141689f9f1`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — trecho inserido na seção sobre métodos/avaliação de indicadores, indicando que 71% dos indicadores avaliados são qualitativos e baseiam
- stage1: 0.2500 | rerank: 0.0005

> The remaining 71 percent of indicators evaluated for the assessment contain qualitative information collected through consultations with sectoral and country experts as well as expert judgement based on review of relevant and publicly available legislative and executive documents, including strategies, regulations, plans and other policy documents. 38 Original elaboration.

### [ ] I-04.8  `e182f4aa-e6cb-5be5-9a6b-bfae6ed56a8e`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: References section of the Brazil Country Climate and Development Report (2023-05-02); bibliographic entries on UNDP, USGS mineral summaries (graphite), and publications on illegal deforestation and ur
- stage1: 0.2000 | rerank: 0.0004

> New York: United Nations Development Programme. http:/ /hdr.undp.org/en/2020‑report. USGS. 2020. “Graphite. ” In Mineral Commodity Summaries 2020, 72–73. Reston, VA: U.S. Geological Survey. http:/ /dx.doi.org/10.3133/mcs2020. “Desmatamento Ilegal a Amazônia e no Matopiba: Falta Transparência e Acesso à Informação. ” Culabá: Instituto Centro de Vida. https:/ /www.icv.org.br/publicacao/desmatamento‑ilegal‑na‑amazonia‑e‑no‑ matopiba‑falta‑transparencia‑e‑acesso‑a‑informacao/. 74 trânsito no Brasil [In search of lost time: An estimate of production losses in traffic congestion in Brazil]. ” Revista de Economia Contemporânea 19 (3): 403–16.

### [ ] I-04.9  `b8ba0087-05ed-5fdc-bd7d-659a3f98033e`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: Country Climate and Development Report: South Africa (2022-10-01). Trecho do índice: início do Capítulo 6 "Making It All Happen", incluindo a secção 6.1 sobre financiamento das três transições e subse
- stage1: 0.1667 | rerank: 0.0001

> 38 5.2.2 How to protect the most affected by shocks 39 CHAPTER 6: MAKING IT ALL HAPPEN 41 6.1 Financing the three transitions by mobilizing private, public, and external resources 41 6.1.1 Determining the financing requirements 41 6.1.2 Mobilizing private savings through complementary financial instruments 42 6.1.3 Public financing should act as a catalyst 44 6.1.4 Tapping funds from development partners and institutional investors and (re)directing FDI inflows 44 6.2 Prioritization is key 45 6.

### [ ] I-04.10  `ab965292-fb0e-58c4-b8fa-43fd081e97f5`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: No documento Angola Country Climate and Development Report (2022-11-24), esta referência aparece na secção de bibliografia/recursos relacionados que cita o INE 2020 sobre o Inquérito de Despesas, Rece
- stage1: 0.3333 | rerank: 0.0000

> See also INE. 2020. “Inquérito de Despesas, Receitas e Emprego Em Angola (IDREA) 2018 -2019 Quadros de Resultados [Expenditure, Revenue and Employment Survey in Angola 2018-2019 Results Tables] Volume II.”

---

## I-05 (en) — What are the employment effects of a just transition in South Africa?

low_context: **False** | candidatos: 10

### [X] I-05.1  `6aa15af2-dbbd-54bd-ab99-fd2bce27d93b`

- documento: **The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet** (`ccdr_synthesis_2023.pdf`)
- onde: From the report "The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet" (2023-11-30), in the section discussing the vulnerability of communities dependent on coal a
- stage1: 0.1825 | rerank: 0.9964

> Communities and workers that depend on coal mining or coal power plants will be particularly vulnerable. Despite representing a small share of population and employment in most countries, several CCDRs show that these communities’ vulnerabilities require specific approaches to ensure a just transition. Even in Indonesia, the world’s second-largest coal exporter, the coal industry’s share of the economy is less than 2 percent and it employs only 0.2 percent of the workforce. However, local impacts can be large. In South Africa, the province of Mpumalanga will be most affected by the low-carbon transition, as it is home to over 80 percent of the country’s coal- fired power plants and coal mine

### [ ] I-05.2  `b136cf40-7ae8-5601-8952-d177a4200760`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From the Country Climate and Development Report: South Africa (2022-10-01), section 5.1 "Managing the social impacts of the low-carbon transition": discusses how inclusive development and measures lik
- stage1: 0.5769 | rerank: 0.8737

> It is based on the principle that inclusive development is good for the climate change agenda, and vice-versa. For example, expediting land reform and securing land rights and equitable access to finance and water for irrigation will help both to increase yields (and earnings) and build climate resilience of the agricultural sector. In the urban space, the spatial exclusion legacy of apartheid has relegated the poor and vulnerable to live on the periphery in informal settlements far away from jobs and other municipal amenities. More affordable housing, water and sanitation, and electricity, as well as better access to good-quality education, skills training, and health services are important

### [X] I-05.3  `81a340cd-7882-5693-b15e-196257563d4a`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From the Country Climate and Development Report: South Africa (2022-10-01), in section 3.2 “The economic impacts of the low-carbon transition” discussing growth impacts of the net-zero scenario and se
- stage1: 0.3604 | rerank: 0.6893

> Concurrently, GDP could almost double between 2022 and 2050, which would be equivalent to average growth per year of about 2.3 percent during this period, or double the rate achieved between 2009 and 2019 (see supplementary notes for further details). This positive impact on growth is mainly explained by the resolution of the energy crisis, productivity gains and an increase in employment that will generate higher income for the labor force. It would, however, remain short of the government’s ambitions, which will require further and broader policy reforms to accelerate the rate of economic growth in South Africa. The sensitivity analysis described in section 3.1.1, conducted around the net-

### [ ] I-05.4  `b0729217-1a23-5183-be35-cd0490507554`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: Country Climate and Development Report: South Africa (2022-10-01) — Box 11 in the section on managing the energy and mining transition in Mpumalanga, discussing risks to jobs, municipal revenues, and 
- stage1: 0.2429 | rerank: 0.4625

> 2016. Shock Waves: Managing the Impacts of Climate Change on Poverty. Climate Change and Development Series. Washington, DC: World Bank. 59 For details on the scenario and model used for the projections see: https://climateknowledgeportal.worldbank.org/country/south-africa/climate-data-projections-expert . Box 11: Managing the energy and mining transition in Mpumalanga The province of Mpumalanga will be the most affected by the low-carbon transition as it is home to over 80 percent of the country’s coal-fired power plants and coal mines, as well as Sasol’s coal-to-liquid industrial complex. It is estimated that between 150,000 and 200,000 jobs (about 18 percent of the employed provincial lab

### [X] I-05.5  `0ddfc01c-4e94-5259-88d4-bfcc646a7ccd`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: Country Climate and Development Report: South Africa (2022-10-01) — In the labor market and just transition discussion, following analysis of job losses and gains, this passage outlines costs and poli
- stage1: 0.6667 | rerank: 0.3530

> If displaced workers cannot move quickly into new jobs, the welfare impacts of the transition will be more severe. The cost of the measures required to support a just transition of the labor market is estimated at about 0.3 percent of GDP per year or R581 billion in net present value from 2022 to 2050 .57 Such costs will raise the total financing requirements of the transition, but they could be partially leveraged from efficiency gains within current social and labor programs. Recommendations • Strengthen support to workers exiting the labor market involuntarily . Measures could include the following: (i) scaling up transition services provided by public and private employment services, whi

### [X] I-05.6  `8d0c09a5-8a2b-57b4-9875-94e1bcabd103`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From the Country Climate and Development Report: South Africa (2022-10-01). In the labour and just-transition recommendations section discussing how to ensure employment gains from the low-carbon tran
- stage1: 0.4103 | rerank: 0.2566

> First, it should ensure that the employment gains obtained from the low-carbon transition materialize in the private sector. Efforts could include leveling the playing field between startups and existing firms, implementing measures to enhance competitiveness, improving the business climate, and facilitating access to finance and other inputs for both startups and growing firms. SA’s rigid labor markets will make it difficult to absorb new workers and to facilitate movement across sectors and locations. While significant reforms are needed such as improving collective bargaining processes and reducing hiring costs, enhancing labor market mobility through better labor market intermediation se

### [X] I-05.7  `a3260487-b596-59b3-bc39-f9e42e2b6473`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From Country Climate and Development Report: South Africa (2022-10-01), in section 5.1.2 Supporting the transition to a low-carbon economy through labor mobility, skills development, and MSME support;
- stage1: 0.2909 | rerank: 0.0505

> • Job losses are expected in all sectors, but the biggest losses would be in high-emitting sectors, including petroleum and coal, which will employ almost no workers by 2050. Other jobs at risk are in chemicals, transport, and, to a lesser extent, steel and other metals. The cost of the adjustment in the labor market will be magnified because the job losses are expected in sectors with large proportions of unskilled or low-skilled employees . For example, over 90 percent of coal workers were low- or semi-skilled in 2021, making it more difficult for them to find other jobs. 55 There are also gender differences in the types of vulnerability experienced by workers and therefore the types of su

### [ ] I-05.8  `25b5f6c0-b4df-5e2c-9c65-a25437b84a4e`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: Country Climate and Development Report: South Africa (2022-10-01) — Section 5.1.2: Supporting the transition to a low-carbon economy through labor mobility, skills development, and MSME support; discu
- stage1: 0.4167 | rerank: 0.0497

> 52 See, Fankhauser, Samuel, Sehlleier, Friedel, and Stern, Nicholas. 2008. “Climate Change, Innovation and Jobs.” Climate Policy , Earthscan ISSN. 80513. 5.1.2 Supporting the transition to a low-carbon economy through labor mobility, skills development, and MSME support The low-carbon transition is expected to have a modest effect on the net number of jobs in SA over the period 2022–2050. Using the SAGE model, about 500,000 (net) direct jobs could be created in climate-related sectors, which would be a small share of the 16 million (net) jobs that are expected to be created in SA over the period. This small but positive result on jobs is similar to what has been found in the literature in ot

### [X] I-05.9  `eb8fa5f7-2fee-5c52-b983-4430a3ecb2a2`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: Country Climate and Development Report: South Africa (2022-10-01) — discussion of labour impacts of the energy transition, projecting job creation and losses as low‑carbon shifts and plant closures oc
- stage1: 0.2500 | rerank: 0.0049

> The pace of job creation and loss should be monitored carefully as it is projected to vary over the period (Figure 16). The magnitude of job creation is expected to gradually increase as the economy moves toward low-carbon emissions, with the greatest positive impact during the 2040s. However, the bulk of job losses is projected to occur during the 2030s when SASOL is projected to close its coal-to-liquid operations and Eskom should decommission several of its fuel/coal plants. This asymmetry will make it difficult for dismissed workers to find immediate new opportunities. 53 Globally, the International Labour Organization estimates that moving to a renewables-dominated energy sector will ge

### [ ] I-05.10  `573a20fd-25d4-563b-aa4c-a8dd6b453832`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From the Country Climate and Development Report: South Africa (2022-10-01). Excerpt from Chapter 6 on implementation, around sections 6.2 "Prioritization is key" and 6.3 "A new governance framework fo
- stage1: 0.2000 | rerank: 0.0022

> 2 Prioritization is key 45 6.3 A new governance framework for effective implementation 48 Boxes Box 1: Areas for future analytical work on climate change 2 Box 2: South Africa’s updated Nationally Determined Contribution (NDC) 7 Box 3: Existing fiscal initiatives to support the green transition 7 Box 4: The central role of SOEs in the climate agenda 9 Box 5: Urban form and transportation in SA 16 Box 6: Opportunities for SA’s mineral industry during the transition to a low-carbon economy 18 Box 7: Water crisis in the Western Cape province 22 Box 8: Agriculture’s vulnerability to rising temperatures and droughts—recent episodes 25 Box 9: The political economy of carbon taxes 34 Box 10: Boosti

---

## I-06 (pt) — Que medidas de adaptação fazem sentido para o delta do Mekong?

low_context: **False** | candidatos: 10

### [X] I-06.1  `fb792942-fef2-563f-8764-8ec0059b6f2d`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: From the Vietnam Country Climate and Development Report (2022-07-01), in the Recommendations section for the Mekong Delta describing measures and a coordinated regional investment program to reduce su
- stage1: 0.4167 | rerank: 0.9963

> Recommendations yy Implement and enforce conservatory measures. The list includes curtailing sandmining and groundwater extraction that cause land subsidence, which is currently a more significant factor of inundation of the Delta than sea-level rise; widening the adoption of farming practices that are better adapted to increasing salinization (e.g., mixed rice and shrimp farming); increasing freshwater 48 These estimates (Kulp and Strauss, 2019), are based on a new approach called CoastalDEM, that was used to correct for possible errors in a satellite-based approach that calculates land elevations based partly on the height of trees, and where dense fauna conceal the actual level of the lan

### [ ] I-06.2  `ab297b81-a6d3-5419-9c4d-f9c76f2d0f99`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: From Vietnam Country Climate and Development Report (2022-07-01), section 3.3.4 Resilient Mekong Delta: discussion of climate risks, impacts on livelihoods and infrastructure, and policy responses inc
- stage1: 0.3214 | rerank: 0.9879

> These have caused human and property losses, damaged socioeconomic and cultural infrastructure, and negatively impacted living conditions (as evidenced by the fast and accelerating out- migration from the Delta region). In 2017, the Prime Minister issued the resolution on “Sustainable and Climate-Resilient Development of the Mekong Delta of Vietnam” (Resolution No. 120/NQ-CP) that could be considered the most important and transformative political initiative movement towards an integrated and adaptive approach to delta management. It particularly focused on (i) establishing ecological subregions and developing land use plans in accordance with natural characteristics; (ii) developing an inte

### [ ] I-06.3  `64c3481b-4567-5655-a3e9-c95ae61a85b5`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: From the Vietnam Country Climate and Development Report (2022-07-01), in section 3.3.4 "Resilient Mekong Delta" discussing the environmental degradation and climate risks (sea-level rise, salinization
- stage1: 0.5909 | rerank: 0.9477

> Policy Research Working Paper No. 9352. Washington, DC: World Bank. http://hdl.handle.net/10986/34284. 27 huge cost. Rice intensification and the necessary massive water regulation infrastructure systems have exhausted the delta’s natural systems and created a whole host of issues including: increased inundation in the downstream provinces in the flood season and increased salinization in the coastal provinces in the dry season; declining fishery resources; degradation of surface water quality; overexploitation and pollution of groundwater resource; land subsidence induced by excessive groundwater extraction, sand mining in waterways and reduced sedimentation due to impoundment in dams highe

### [X] I-06.4  `8593568e-46f7-5e06-90af-1bd91120def0`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: From the Vietnam Country Climate and Development Report (2022-07-01): discussion of adaptation investment priorities for agriculture, focusing on operations and maintenance and rehabilitation of irrig
- stage1: 0.2323 | rerank: 0.9350

> Increasing the share of public expenditure for operations and maintenance of irrigation and flood- control infrastructure can ensure their durability and reduce the frequency and cost of rehabilitation. The focus of these adaptation measures should be on the most productive agricultural landscapes, particularly coastal low-lying areas such as the Mekong Delta, which are particularly vulnerable to the effects of climate change.39 yy Rehabilitate and upgrade and make irrigation infrastructure and make it more resilient to climate change to reduce system losses and expand irrigation infrastructure in selected areas : Rainfed agriculture is highly vulnerable to droughts and increasingly unreliab

### [ ] I-06.5  `fde546df-655c-5ac4-b7e5-e9f565fb236f`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: Annex 4. Impact-Urgency Priority Matrix (Vietnam Country Climate and Development Report, 2022-07-01): recommended high- and medium-priority resilience investments and policy actions for coastal urban 
- stage1: 0.2051 | rerank: 0.8879

> Develop an integrated coastal resilience investment program for main urban centers and connecting infrastructure. Rehabilitate or upgrade irrigation infrastructure. Invest in afforestation and reforestation, with a focus on mangroves. Implement a modernized, scaled-up adaptive social safety net program. Restrict overly risky new development, including in buffer zones, by amending the land law. Upgrade road and power assets to higher climate-resilient design standards. Correct the deficit in public investment that has built up in recent years in the Mekong Delta. Repurpose agricultural subsidies on inputs (water, fertilizer, etc.) towards adoption of resilient agriculture production practices

### [ ] I-06.6  `2beb46af-3939-5474-91e9-aed40c472a8f`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: Vietnam Country Climate and Development Report (2022-07-01) — seção 3.3 Proteção de ativos vulneráveis e gestão do risco de desastres; aborda a necessidade de priorizar respostas e investimentos em se
- stage1: 0.6250 | rerank: 0.0651

> These include agriculture, transport, and the trade/industry sectors, and the Mekong Delta region. Since climate risks disproportionally affect the poor, specific pro-poor remedial actions are also necessary. 3.3.1. Resilient agriculture and forestry Climate change poses an increasingly severe threat to Vietnam’s agriculture, forestry, and fisheries. Rising temperatures are likely to shorten plant growth cycles in the North, and severe water shortages could lead to significant reductions in annual yields. The most productive agricultural area of the country, the Mekong Delta, faces growing threats from sea-level rise and associated saltwater intrusion, which could render the production of so

### [ ] I-06.7  `8d58b9d3-f43b-55f7-a6b1-d3adaf924f9d`

- documento: **The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet** (`ccdr_synthesis_2023.pdf`)
- onde: Trecho do relatório "The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet" (2023-11-30), na seção que discute riscos de pontos de inflexão ecológicos e impactos ma
- stage1: 0.2500 | rerank: 0.0018

> Reaching a tipping point in the Amazon biome would not only irreversibly damage the structure of the biome and its ecosystem services; it would also mean a major change in the climate and water availability across the whole continent. For Brazil alone, the economic impacts of reaching such a tipping point could amount to $184 billion (about 10 percent of 2022 GDP) by 2050. FIGURE 3: Estimated impacts on GDP in pessimistic climate scenarios, by 2050 0 1 2 3 4 5 6 7 8 9 10 11 12 -12 -10 -8 -6 -4 -2 0 South Africa Romania Nepal Mozambique Malawi Kazakhstan Congo, Dem. Rep.

### [ ] I-06.8  `850f08f4-e464-529d-ba35-6bf04504dd44`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — seção sobre transição justa e medidas de proteção social: recomendações para eliminar subsídios aos combustíveis fósseis, reforçar apoio a
- stage1: 0.3333 | rerank: 0.0015

> The timely phaseout of fossil fuel subsides can not only enhance the viability of decarbonization technologies and investments but also open up fiscal space for strengthening support to vulnerable consumers [B8] and affected workers [B7]. In light of an aging and a shrinking working-age population, investments in education, skills development, and R&D need to complement policies to address labor shortages. The education and training systems must prepare a sufficient number of specialists with adequate foundational, digital, technical, and nontechnical skills—at all levels—to develop and implement greener technologies and infrastructure.

### [ ] I-06.9  `523c2e07-a748-592e-96fe-3388de891075`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Referências / documentos oficiais citados sobre políticas e planos nacionais (leis, plano estratégico, comunicação nacional, plano de adaptação) no Cabo Verde Country Climate and Development Report, 2
- stage1: 0.2000 | rerank: 0.0009

> Praia: Government of the Republic of Cabo Verde, 2022. Republic of Cabo Verde. Decree-Law no. 4/2018, reforming the Territorial Planning Law (LBOTPU), promulgated on July 6, 2018. Republic of Cabo Verde. Fourth National Communication and First Biennial Update Report for the Republic of Cabo Verde under the United Nations Framework Convention on Climate Change (UNFCCC). Praia: Government of the Republic of Cabo Verde, 2023. Republic of Cabo Verde. National Adaptation Plan. Praia: Government of the Republic of Cabo Verde, 2021. Republic of Cabo Verde. Plano Estrategico de Desenvolvimento Sustentavel. Praia: Government of the Republic of Cabo Verde, 2022. Republic of Cabo Verde. Programa de Eme

### [ ] I-06.10  `545d32cf-7eba-5fc7-af78-6c6993b67e13`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Do relatório Country Climate and Development Report: Poland (2024-11-01), trecho da seção que discute energia e intensidade de carbono, mostrando gráficos comparativos de intensidade de carbono e cons
- stage1: 0.1667 | rerank: 0.0001

> 7 kg 0.6 kg 0.5 kg 0.4 kg 0.3 kg 0.2 kg 0.1 kg 0 kg Carbon intensity $1.000 $2.000 $5.000 $10.000 GDP Per Capita $20.000 $50.000 $100.000 Poland High- income countries European Union (27) 100 80 60 40 20 0 2000 2005 2010 2015 2020 2023 100 80 60 40 20 0 2000 2005 2010 2015 2020 2023 Coal Gas Other Fossil Other Renewables Solar Wind Gaz Węgiel Pozostałe paliwa kopalne Pozostałe odnawialne źródła energii Słońce Wiatr Biofuels Biomass Coal Gas Geothermal Electricity Heat Green Hydrogen Oil Products Solar 0 500 1000 1500 2000 2500 3000 3500 2019 2020 2025 2030 2035 2040 2045 2050 0 500 1000 1500 2000 2500 3000 3500 2019 2020 2025 2030 2035 2040 2045 2050 Biopaliwa Biomasa Węgiel Gaz Geotermia En

---

## I-07 (pt) — Como é que a seca afeta a segurança hídrica em Angola?

low_context: **False** | candidatos: 10

### [X] I-07.1  `c6bb8c56-8b4f-53d5-ad06-51b887971c41`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: From the Angola Country Climate and Development Report (2022-11-24): situates in a section on climate impacts and risks, describing severe drought and flood impacts in southern Angola and coastal citi
- stage1: 0.3333 | rerank: 0.8780

> Southern Angola has experienced a severe and protracted drought over the past decade, with conditions now described as the worst in 40 years.12 In 2021, an estimated 3.81 million people in the six southern provinces were reported to have insufficient food, and 1.32 million faced high levels of acute food insecurity. Over 1.2 million people continue to face water scarcity because of the drought, with precarious water access, sanitation, and hygiene conditions. 13 During the previous severe drought in the South, in 2015–2016, 80 percent of existing boreholes were nonfunctional due to water scarcity and disrepair. Overall economic impacts in 2016 across all sectors were estimated at over $749 m

### [X] I-07.2  `372e1664-f204-5d58-843b-52bd6704a58c`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: From the Angola Country Climate and Development Report (2022-11-24), in the agriculture and water security risks discussion: Table 1 and accompanying text summarizing climate variables (likelihood and
- stage1: 0.2500 | rerank: 0.8733

> 17 Table 1. Climate variables that pose significant risks to agriculture and water security in Angola, based on potential impact and likelihood in 2050IMPACT High Increase in drought frequency Increase in dry spells and dry days Increase in extent of drought Increase in wet extremes Reduction in March–May rainfall Reduction in September– November rainfall Increase in maximum temperatures Reduction in water availability Increase in drought magnitude Medium Increase in December–February rainfall Decrease in total annual rainfall Increase in mean annual temperatures Low Increase in days with high temperature exceeding 30°C Low Medium High LIKELIHOOD Source: Authors, synthesizing multiple source

### [ ] I-07.3  `30909a8a-fca6-5c9c-be2b-f8fbf3422373`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: From the Angola Country Climate and Development Report (2022-11-24), in the section on projected changes in extremes and 1.2.1 Impacts on Key Economic Sectors: discussion of drought exposure, trends, 
- stage1: 0.5000 | rerank: 0.7972

> A recent United Nations analysis found that while in 1979–2018, an average of 7.5 percent of Angola’s population was affected by droughts, in the second half of this century, the share could rise to 13 percent—some 8 million people per year. The area affected by droughts is also expected to expand from the southern provinces (Huila, Cunene, Namibe) northward and eastward.32 15 Figure 3. Projected future change in extremes in Angola: consecutive dry-day index (left) and maximum five-day precipitation (right) 1.2.1 Impacts on Key Economic Sectors A warming trend and more frequent extreme climate events have significant implications for water availability, hydropower, agriculture, livelihoods, 

### [ ] I-07.4  `114aa281-de10-55c0-bf4a-1d13fe0f5609`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: From the Angola Country Climate and Development Report (2022-11-24), in the section on climate impacts and sectoral vulnerabilities: this passage summarizes observed and projected warming, drought imp
- stage1: 0.2000 | rerank: 0.4984

> A state-of-the-art climate impact assessment conducted for this CCDR confirmed that warming has accelerated significantly in recent years. The annual mean temperature has increased by 1.4.°C since 1951 and is expected to keep rising. Southern Angola has been the hardest hit, and experienced a severe and protracted drought over the past decade, with conditions described as the worst in 40 years. In 2021, an estimated 3.81 million people in the six southern provinces were reported to have insufficient food, and over 1.2 million people continue to face water scarcity because of the drought. By 2040–2060, most of the country is projected to be 1.5–2.5°C warmer, except near the coast, with signif

### [ ] I-07.5  `e2814eda-10de-5e49-b308-ae159127f87f`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: From the Angola Country Climate and Development Report (2022-11-24), in section 3.1 "Managing Water Resources for Climate Resilience": discussing disparities in water, sanitation, and hygiene access a
- stage1: 0.1667 | rerank: 0.4501

> 83 However, there are large disparities between urban and rural residents and across income groups; while 95 percent of urban residents in the top income quintile had at least basic drinking water access in 2020, only 14 percent of rural residents in the poorest quintile did— and clean water access has actually declined at all income levels in rural areas. 84 The lack of safe water, sanitation, and handwashing facilities is closely linked to disease outbreaks during climate-related disasters and to widespread diarrheal disease, which killed more than 10,000 Angolan children under age 5 in 2017 alone, and also exacerbates undernutrition. Traditional Village, Angola © Nuno Almeida/iStock.com 3

### [ ] I-07.6  `8660e716-ce20-5410-a97c-44fe7764f47b`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: Bibliografia / notas e referências do relatório Angola Country Climate and Development Report (2022-11-24), listando fontes sobre secas, inundações, perfis de risco climático e estimativas de emissões
- stage1: 0.3611 | rerank: 0.0047

> Washington, DC: World Bank. http://hdl.handle. net/10986/37189. ec.europa.eu/fpi/system/files/2021-05/pdna_-_angola_2016_-_report_1.pdf news/2021/4/22/angola-flood-death-toll-rises-to-24-thousands-displaced. document/2018_USAID-CCIS-Project_Climate-Risk-Profile-Angola.pdf. 17 Republic of Angola, 2021, “Nationally Determined Contribution of Angola.” This is the most recent official estimate, based on a national emissions inventory completed in November 2020, and includes land use, land use change, and forests (LULUCF); see the NDC for a detailed description of the methodology used. The NDC notes that in 2020, emissions are projected to be 103.9 Mt CO 2e. Climate Watch estimates Angola’s emiss

### [ ] I-07.7  `8c979c02-b42e-5d6f-a654-3af7605d5c0d`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — seção 3.2.2 Água e segurança hídrica e impactos na agricultura; descreve como medidas de adaptação podem melhorar a resiliência e produtiv
- stage1: 0.3333 | rerank: 0.0043

> -5% -4% -3% -2% -1% 0% 0% -16% -15% -10% -5% -0% 0% 2020 2025 2030 2035 2040 2045 2050 2020 2025 2030 2035 2040 2045 2050 2020 2025 2030 2035 2040 2045 2050 2020 2025 2030 2035 2040 2045 2050 0.02% 0.00% -0.02% 0% -1% -2% -3% Baseline Adaptation - High Baseline Adaptation 2020 2025 2030 2035 2040 2045 2050 2020 2025 2030 2035 2040 2045 2050 2020 2025 2030 2035 2040 2045 2050 2020 2025 2030 2035 2040 2045 2050 0,02% 0,00% -0,02% 0% -1% -2% -3% Linia bazowa Adaptacja – wysoka Linia bazowa Adaptacja 40 The introduction of targeted measures can improve the resilience of the agriculture sector. Adaptation measures can lead to marked improvements to agriculture and livestock productivity already b

### [ ] I-07.8  `471b4afc-dd10-5ba6-80f4-ba141689f9f1`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — trecho inserido na seção sobre métodos/avaliação de indicadores, indicando que 71% dos indicadores avaliados são qualitativos e baseiam
- stage1: 0.2000 | rerank: 0.0025

> The remaining 71 percent of indicators evaluated for the assessment contain qualitative information collected through consultations with sectoral and country experts as well as expert judgement based on review of relevant and publicly available legislative and executive documents, including strategies, regulations, plans and other policy documents. 38 Original elaboration.

### [ ] I-07.9  `a2f0e7af-b0db-51c9-9ba7-76adc4cef850`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: From the Angola Country Climate and Development Report (2022-11-24): a references and notes section discussing calculations and household survey findings on spending for refined fuel products and citi
- stage1: 0.1667 | rerank: 0.0001

> 142 Authors’ calculation based on data from https://www.globalpetrolprices.com. 143 The 2018–2019 household survey by the National Statistics Institute found that the non-poor in Angola spent about 1 percent of their income on 76 refined products (gasoline, kerosene, diesel, and LPG for cooking), while the poor spent about 0.5 percent. See INE, 2020, “Inquérito de Despesas, Receitas e Emprego Em Angola (IDREA) 2018-2019 Quadros de Resultados [Expenditure, Revenue and Employment Survey in Angola 2018-2019 Results Tables] - Volume II.” 145 WB staff analysis based on budget and public expenditure data through the BOOST program. Details on BOOST available here https://www. worldbank.org/en/progr

### [ ] I-07.10  `ab965292-fb0e-58c4-b8fa-43fd081e97f5`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: No documento Angola Country Climate and Development Report (2022-11-24), esta referência aparece na secção de bibliografia/recursos relacionados que cita o INE 2020 sobre o Inquérito de Despesas, Rece
- stage1: 0.5000 | rerank: 0.0000

> See also INE. 2020. “Inquérito de Despesas, Receitas e Emprego Em Angola (IDREA) 2018 -2019 Quadros de Resultados [Expenditure, Revenue and Employment Survey in Angola 2018-2019 Results Tables] Volume II.”

---

## I-08 (en) — What does inaction on climate cost developing economies?

low_context: **False** | candidatos: 10

### [X] I-08.1  `7c70d2cf-012b-5d7f-8668-29d5c0831fa0`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From Country Climate and Development Report: South Africa (2022-10-01), section 2.2 "Why climate action matters for SA’s development–the cost of inaction": argues that without mitigation and adaptatio
- stage1: 1.0000 | rerank: 0.9642

> The ERRP also emphasized the pivotal role of climate action for the country to achieve a more inclusive, sustainable, and resilient economy . Without mitigation and adaptation measures, SA is expected to face not only a decline in economic growth but also rising poverty and inequality. 1 See World Bank. 2018. “Systemic Country Diagnostic: An Incomplete Transition: Overcoming the Legacy of Exclusion in South Africa” or Hausmann, Ricardo, et al. 2022. “Macroeconomic Risks After a Decade of Microeconomic Turbulence, South Africa 2007–2020.” WIDER Working Paper 2022/3. 2 Government of South Africa. 2020. Building a New Economy, Highlights of the Reconstruction and Recovery Plan , p. 8. 4 2.2 Why

### [ ] I-08.2  `198932e3-8be8-5c28-99e6-54c8f8d102d3`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: Country Climate and Development Report: South Africa (2022-10-01). Section discussing private sector response and barriers to climate action, including firm commitments, startups, and institutional an
- stage1: 0.2500 | rerank: 0.5882

> For example, Vodacom has committed to halving its environmental footprint by 2025. Sasol, one of the largest energy and chemicals companies, aims to achieve net-zero emissions by 2050, including switching grey hydrogen production to green H2 produced from RE. Other initiatives can be found in the mining, real estate, and logistics sectors. Several startups have emerged in response to the low-carbon agenda, such as Mellowcabs, Green Scooter, and EWIZZ. Yet many businesses in SA have not started to adjust to climate risks . Based on the above-mentioned IFC firm survey, about 60 percent of businesses have no development plans to take climate actions in the future. For many, such inaction is exp

### [ ] I-08.3  `f0aeb487-4bda-50c6-a76b-cb6c1c7cecb8`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From the Country Climate and Development Report: South Africa (2022-10-01), in the section on the economy’s vulnerability to the physical impacts of global climate change; discusses observed and proje
- stage1: 0.1923 | rerank: 0.4734

> 6 The South African economy is also vulnerable to the physical impacts of global climate change. The country is already warming at twice the global average and ranks 96 th of 182 countries in the latest Notre Dame Global Adaptation Index.7 Mean monthly temperatures are projected to rise by 2°C by the 2050s and by 4.2°C by the 2090s under a high-emissions global scenario. 8 Aridity and drought risks in the country are expected to continue to increase this century, with most models pointing to the likelihood of severe annual droughts increasing by 39 percent by the 2050s, as well as greater probability of extreme storms and other climate-related hazards near the Indian Ocean. These risks are a

### [ ] I-08.4  `ddd9a569-e578-5e1f-9895-fe331fbd0422`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02): in the section on additional investment needs and economic costs for resilient and low-carbon development, discussing total investm
- stage1: 0.2000 | rerank: 0.1899

> 6 (-0.4% of GDP) -1,065.6 (-0.7% of GDP) Total 286.4 (0.5% of GDP) 715.8 (0.5% of GDP) Investment needs for climate action represent about 1.2 percent of GDP over the 2022–2050 period, including about 0.8 percent of GDP in 2022–2030. They also represent around 22 percent of the investment needs estimated over the same period to close the infrastructure gap and achieve the country’s development goals. These investment needs are largely driven by investment in the transport system, to finance the infrastructure needed for modal shift toward non‑road transportation. These large investment needs are partly compensated by economic savings, in the form of avoided energy spending in transport or in

### [ ] I-08.5  `e9ea8a23-c8ab-5a5b-8ce0-98f579a9901a`

- documento: **The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet** (`ccdr_synthesis_2023.pdf`)
- onde: From the report "The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet" (2023-11-30), in the section discussing impacts of low-carbon/low-emission development pathw
- stage1: 0.1429 | rerank: 0.0809

> Because low-emission development scenarios systematically require higher investments and lower operational costs, the short-term impact on household consumptions is larger than on GDP. This impact on consumption highlights the importance of how countries mobilize financial resources, with different sources of finance creating different trade-offs, opportunities, and challenges. It also shows importance of appropriate compensation and social interventions to protect poor people’s consumption and facilitate a just transition for the workers and communities affected by climate policies. Longer-term impacts are more uncertain, as they depend on technological development, socioeconomic changes, a

### [ ] I-08.6  `61d2b543-c33b-5051-a10b-f698f4cfcb7c`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: From Cabo Verde Country Climate and Development Report (2025-01-15), section 6.2: climate adaptation and mitigation investments and estimated costs and benefits, including totals for adaptation, green
- stage1: 0.3333 | rerank: 0.0382

> 96.5 254.1 Offsetting of “sea and sun” tourism losses by “nature and culture” tourism gains Fisheries Monitoring and management of fish stock, communication, enforcement. 5.2 13.7 Offset losses in landed value and income Coastal Protection Risk-informed planning and regulations. 32.4 85.7 Avoided disaster risk damage Risk Prevention Improved early warning systems 11.9 31.5 Avoided disaster risk damage Roads New and climate-resilient roads. 12.5 22.1 Slower depreciation of road capital Total for adaptation policies 275.9 722.6 Power Net zero in the sector (cost-effective solution), relative to baseline. 154.0 405.2 Lower fuel imports and air pollution Total green investment 416.7 1,281.1 Tran

### [X] I-08.7  `13249a08-42cc-5189-8f75-78d1328b50f7`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: From the Ethiopia Country Climate and Development Report (2024-02-02), in the Key Findings section under "Climate change will impose large, and spatially varied, costs on the economy and people"; summ
- stage1: 0.1435 | rerank: 0.0267

> Figure ES-1. Annual average deviations from CG and REF baselines Climate change will impose large, and spatially varied, costs on the economy and people The modeling analysis done for the CCDR establishes that climate change will impost large costs on the economy and costs will increase rapidly after 2030. The analysis establishes the first set of quantitative estimates of the impact of climate change on Ethiopia’s economy and shows that adverse impacts of climate change will materialize through several channels: more frequent and severe flooding; reduced crop and livestock yields; more variable hydropower production; infrastructure damage; and losses in human health and productivity. If cur

### [ ] I-08.8  `634f915a-0d71-5bfa-9430-40b9c362d1d0`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — section on market-based instruments for climate finance and debt-for-development swaps, discussing escrow collateral, debt swaps (inclu
- stage1: 0.2000 | rerank: 0.0074

> To enhance the credibility of its bond, the bank funded an escrow account of US$10 million to be used as collateral in the event of a default and to be invested into risk-free Rwandan government bonds to reduce the overall cost of borrowing.123 Cabo Verde is a good candidate for debt‑for‑development swaps, despite the high transaction costs. Debt-for- development swaps can reduce debt obligations and channel the savings toward specific climate and nature 89 purposes. Debt swaps with multilateral, bilateral, and private creditors would generate benefits, but they would need to overcome the challenges of high transaction costs, coordination among stakeholders, and good capacity in debt managem

### [ ] I-08.9  `1d375718-43d6-5a60-acf3-943e4050b037`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From the Country Climate and Development Report: South Africa (2022-10-01), section 2.2 "Why climate action matters for SA’s development–the cost of inaction" — discussing pollution, health and econom
- stage1: 0.1961 | rerank: 0.0021

> SA’s old and poorly maintained coal-based power fleet is one of the most polluting globally, with negative impacts on its people. The high level of toxic emissions has lowered air quality, which in turn has led to higher morbidity and a decline in labor productivity.3 Overall, air pollution is estimated to cause the premature deaths of over 20,000 South Africans every year. 4 The impact is most visible in the eastern coal belt region of the Highveld, home to the country’s coal mining and coal-fired power stations. Heavy dependency on coal and related activities also causes water and soil pollution, undermining food and water security and the overall health of the ecosystem. For example, the 

### [ ] I-08.10  `e12b3879-a071-57a6-a552-f2d7a95b0e1e`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: From the Country Climate and Development Report: South Africa (2022-10-01), in section 2.2 "Why climate action matters for SA’s development–the cost of inaction", discussing trade exposure risks and t
- stage1: 0.5833 | rerank: 0.0017

> By 2030, SA could lose about 1 percent of its GDP because of this kind of trade exposure. 5 Shifting to least-cost RE options will help to address SA’s longstanding energy crisis while while achieving a low-carbon pathway for the economy . As discussed in Chapter 3, this shift is a rational economic decision, as RE (complemented by storage and natural gas) represents the least-cost and fastest-to-implement power Figure 2: Per capita income contraction since 2014 Figure 3: Highest inequality in the worldGini coefficient, most recent year0 10 20 30 40 50 60 70 South Africa Paraguay Costa Rica Nicaragua Peru Turkey Israel Lithuania Estonia Mauritania Luxembourg Mongolia Cyprus Malta Sweden Bela

---

## I-09 (pt) — Que papel tem o setor privado no financiamento climático dos países em desenvolvimento?

low_context: **False** | candidatos: 10

### [X] I-09.1  `288cacc3-a228-5093-9b4e-d5b0981994a8`

- documento: **The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet** (`ccdr_synthesis_2023.pdf`)
- onde: From The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet (2023-11-30) — section on climate-development financing needs and the role of the private sector in meeti
- stage1: 0.5000 | rerank: 1.0000

> Climate-development financing needs are larger as a percentage of GDP in countries that have contributed least to global warming, and where access to capital markets and private capital is more limited. Figure 13 suggests that, due to larger investment needs for resilience and the urgency of closing existing infrastructure and development gaps that magnify climate vulnerability, LICs and LMICs require larger upfront investments (relative to their GDP) than UMICs. As LICs and LMICs are historically least responsible for climate change, hold relatively low levels of domestic resources and have limited access to capital markets and private capital, international concessional climate finance wil

### [X] I-09.2  `e77ab2f2-c1c3-53a7-92f5-c70398f31976`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — Section on creating fiscal space and private sector participation in climate finance, discussing opportunities for private investment b
- stage1: 0.1667 | rerank: 0.9936

> baseline. 86 Although generating fiscal space for climate action remains a priority, opportunities to maximize private sector participation should be sought. In several areas—for example, roads, waste management, and coastal protection—public spending will have to remain the main or only source of finance. Generating fiscal space for climate spending therefore remains a priority. In other sectors—such as energy, agriculture or tourism—participation could provide significant financing in support of the transition. Drawing on the sectoral recommendations presented in sections 3.5 and 4.5, table 6.2 presents a selection of areas with potential for private sector participation. Public sector pol

### [X] I-09.3  `439e3cfa-06ef-5c6d-b5fb-0b34efde36b2`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02), in the section on private sector investment and climate finance: notes roles for private agricultural investments (agroforestry, pa
- stage1: 0.2500 | rerank: 0.9799

> In agriculture, the private sector is well positioned to invest in activities that result in removals of emissions (e.g., agroforestry, restoration of pastureland), implement climate‑smart agriculture, boost agricultural productivity, and support biomass and second‑generation biofuels. The World Bank Group is conducting studies to assess the financial viability of supporting restoration of degraded pastures with agroforestry systems. Climate finance will continue to play a key role in Brazil Brazil could continue to access a mix of available climate financing. This includes dedicated climate finance, financing from the domestic and international private sector, climate markets and offsets, m

### [ ] I-09.4  `3676cf36-ba55-5abe-900e-1c82fbe959a4`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — Secção 5.4: recomendações de política para construir resiliência a nível de empresas e agregados familiares, incluindo a Tabela 5.1 com
- stage1: 0.2625 | rerank: 0.8553

> 78 5.4. Policy recommendations to build firm-level and household-level resilience Table 5.1. Policy recommendations for a resilient development pathway Sector Action Priority/ Timeline Key Barriers Lead Actors Indicators Financing Sources High-level Objective 7: Support households and firms to build resilience Private Sector Enhance MSMEs’ access to climate finance Priority: High Timeline: Long term Affordability: Limited fiscal space Financing: Unavailability of financial instruments Institutional capacity and readiness: Inadequate capacity building Central Bank/ Commercial Banks/ Chambers of Commerce Pro Garante/ Pro Capital Public budget/ concessional resources Private sector participatio

### [ ] I-09.5  `93b9c170-a691-5d69-baf5-0ad6d860931e`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02), in section 5.2 on multiple sources to finance climate resilience and reach net-zero emissions: discussion of climate finance option
- stage1: 0.2000 | rerank: 0.8191

> The latter allows countries to voluntarily cooperate with each other to achieve emission reduction targets set out in their NDCs. There are also investments and specialized companies in the voluntary market for the commercialization of forest carbon credits and REDD+ in Brazil. There are also subnational efforts to mobilize financing for climate action. Sixteen FUs have created “state funds” aimed at financing environmental actions, including mitigation and adaptation measures. The amounts available for financing also greatly vary among states, ranging from a few thousand reais to R$492 million in the case of the Rio de Janeiro State Fund for Environmental Conservation and Urban Development 

### [ ] I-09.6  `da1b3b64-6b51-5f77-86d6-80fe3be9ea5c`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — trecho da seção 6.5 "Financing the transition" (subseção 6.5.1), discutindo a necessidade de financiamento público e privado para inves
- stage1: 0.4333 | rerank: 0.4699

> Climate action would increase external financing needs initially, but improve the trade balance in the long run Source: Original compilation. Figure 6.4. Climate action financing through debt-financed fiscal deficits would increase fiscal pressure Source: Original compilation Note: Average differentials, in percentage points of GDP. Average of climate scenarios. 6.5. Financing the transition 6.5.1. Leveraging public and private financing In light of existing fiscal constraints, ambitious and cross-cutting climate action policies need to be complemented by a multi-faceted public and private financing strategy. Over the 2024–2050 period, investment needs will amount to US$2.593 billion, which 

### [ ] I-09.7  `84aac3cf-9f0a-5d57-b463-bad2bd3c2587`

- documento: **Country Climate and Development Report: South Africa** (`ccdr_south_africa_2022.pdf`)
- onde: Country Climate and Development Report: South Africa (2022-10-01) — Lista de colaboradores da secção que descreve contribuições por tema, incluindo desenvolvimento humano, financiamento climático, cid
- stage1: 0.2500 | rerank: 0.2204

> The key section contributors are: Elizabeth Ninan, Rudraksh Mitra, Wendy Cunningham, Victoria Monchuk, Thomas Vaughan Bowen, and Jessica Leete Werner Flannery on human development (education, health, social protection and jobs); Marc Schrijver, Reshma Sheoraj, Martijn Regelink, Henk Jan Reinders, Emma Dalhuijsen, Abhishek Saurav, Swee Ee Ang, Catiana Garcia Kilroy, Gonzalo Martinez Torres, Barry Patrick Maher, Rachel Chi Kiu Mok, Aijaz Ahmed, Nathan Rono Tuimising, Rupi Rai, Phillipe Neves, James Seward, Helena Christina Dill, Farah Imrana Hussain, Laurent Damblat, Malango Atupele Mughogho (IFC), Quyen Thuc Nguyen (IFC), Rajeev Gopal (IFC), and Kalina Miller (IFC) on climate finance; Eric Di

### [ ] I-09.8  `71c2a456-ee4d-5021-b785-c6dc89e68d79`

- documento: **Angola Country Climate and Development Report** (`ccdr_angola_2022.pdf`)
- onde: Angola Country Climate and Development Report (2022-11-24) — Seção 4.5, sobre desenvolvimento de instrumentos de financiamento de risco de desastres relacionados ao clima; descreve o estado atual dos 
- stage1: 0.5000 | rerank: 0.1376

> Figure 15 shows the disaster risk finance (DRF) instruments that are now available, and to what extent. It is expected that the current fiscal risk management practices will be strengthened as part of ongoing public financial management reforms (see Section 2). Streamlining climate-related fiscal risk assessments as part of these efforts would help increase the public sector’s resilience to shocks. Currently, post-disaster interventions in Angola are mainly financed through risk retention budgetary instruments after disasters occur. However, the annual budget is often insufficient to meet disaster response needs. The Government mainly relies on budget reallocations and supplementation with e

### [ ] I-09.9  `bf41cdea-f44c-51f0-a56a-51b2ae91da91`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — seção sobre proteção social e adaptação: discute que os programas sociais atuais não promovem resiliência a desastres climáticos e recomen
- stage1: 0.1667 | rerank: 0.0295

> None of these programs is designed to foster people’s resilience before and after climate-induced disasters. Investing in ‘adaptive’ social protection for timely and inclusive income support to respond to climate risks involves strengthening the information systems to identify climate-vulnerable people, expanding the social registry (used to administer social benefits) and connecting it with early warning data systems, securing financing and defining emergency budget procedures to expand social assistance, strengthening interagency emergency response arrangements across relevant state actors, and adapting programming procedures and social 50-60 60-70 70-80 80-90 90-100 100-125 125-150 150-20

### [ ] I-09.10  `471b4afc-dd10-5ba6-80f4-ba141689f9f1`

- documento: **Cabo Verde Country Climate and Development Report** (`ccdr_cabo_verde_2025.pdf`)
- onde: Cabo Verde Country Climate and Development Report (2025-01-15) — trecho inserido na seção sobre métodos/avaliação de indicadores, indicando que 71% dos indicadores avaliados são qualitativos e baseiam
- stage1: 0.3333 | rerank: 0.0094

> The remaining 71 percent of indicators evaluated for the assessment contain qualitative information collected through consultations with sectoral and country experts as well as expert judgement based on review of relevant and publicly available legislative and executive documents, including strategies, regulations, plans and other policy documents. 38 Original elaboration.

---

## I-10 (pt) — Que medidas têm o Brasil e o Vietname para travar a perda de floresta?

low_context: **False** | candidatos: 16

Pesquisado com UMA consulta por país: uma consulta combinada cai na vizinhança de um deles e nunca chega ao outro (ADR 161). É também o que o agente tem de fazer, e o que este caso mede.

### [X] I-10.1  `ac43d828-1b8a-5b77-b625-d27f583792c7`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02): in the section discussing a mix of sectoral policies to curb deforestation, and how those policies interact with enforcement, prote
- stage1: 0.1667 | rerank: 0.9667
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> Bank’s Country Climate and Development Report for Brazil. Mimeo Water runoff compared to BASE more than 1% less 0.5% to 1% less up to 0.05% less similar to BASE 0.1% – 1% more >1% more NDZ scenario DEA scenario NDZ + DEA scenario 41 A mix of policies will be necessary Analyses have shown that a mix of sectoral policies that reinforce forest law enforcement and promote conservation play a key role in curbing deforestation. A policy mix is necessary because the effectiveness of any one measure can depend on the presence of others: for example, improving forest law enforcement by adequately resourcing satellite monitoring of forests (e.g., the satellite monitoring of clear‑cut deforestation and

### [X] I-10.2  `691c6c85-9c1e-55cb-9f26-04d04c530ba3`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02), section 4.1 Curbing illegal deforestation and boosting agricultural productivity — about Brazil’s potential to stop illegal defores
- stage1: 0.2500 | rerank: 0.9610
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> Brazil GHG emissions and removals by sector, 2020–2050 Source: World Bank analysis done for CCDR. 4.1. Curbing illegal deforestation and boosting agricultural productivity Brazil can stop illegal deforestation by 2028, as it pledged at COP26, and reap large GHG emission reduction benefits at a manageable cost. A 2021 study found that Brazil has the highest total cost‑effective mitigation potential from land‑based measures of any country in the world, 1.7 ± 0.5 GtCO2e per year. 136 By far the largest share of that potential is in protecting forests (Figure 11). Already, the vast majority of deforestation in Brazil is considered illegal (as per the 2012 Forest Code), so meeting the 2028 commit

### [X] I-10.3  `702bc3d8-8af1-54ee-8fe1-537816a07874`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: From the Vietnam Country Climate and Development Report (2022-07-01): passage in section 4.3.4 on "Decarbonizing trade and investing in new technologies," discussing nature-based measures (reforestati
- stage1: 0.2000 | rerank: 0.9354
- consulta: _Que medidas o Vietname tem para travar a perda de floresta?_

> Some measures, such as reforestation, forest conservation, and sustainable soil management, are considered win- win solutions, with broad climate, ecological, and development benefits. In addition, activities in conservation, protection and sustainable management of existing forest areas can potentially benefit from carbon payments under Reducing Emissions from Deforestation and Forest Degradation (REDD+) programs. 4.3.4. Decarbonizing trade and investing in new technologies Given the relatively large carbon footprint of international trade activities in Vietnam, technological shifts toward low-emitting activities will be required to achieve the net-zero target. These shifts could be partly 

### [X] I-10.4  `95330ed8-dbf0-5424-b158-8701d4bbf28f`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: From the Vietnam Country Climate and Development Report (2022-07-01), in the section on resilient infrastructure (3.3.2) discussing risks from flooding and landslides and recommending investment in af
- stage1: 0.2500 | rerank: 0.9213
- consulta: _Que medidas o Vietname tem para travar a perda de floresta?_

> Removing many of these restrictions would allow capital to flow more freely into the sector. yy Invest in afforestation and reforestation, with a focus on mangroves: Vietnam joined more than 100 countries at COP26 in pledging to stop and reverse forest loss and degradation by 2030.41 After a string of deadly typhoons in late 2020, Vietnam’s Prime Minister also called for the country to plant 1 billion trees nationwide by 2025 to reduce the risk of landslides and flooding. More broadly, managing and expanding tree cover could deliver a range of livelihood and environmental benefits that help people and ecosystems adapt to climate change. 3.3.2. Resilient infrastructure Flooding and subsequent

### [ ] I-10.5  `1c16aa7c-54e9-5b11-bf83-13ef2a3184a7`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: Vietnam Country Climate and Development Report (2022-07-01) — section on forests and coastal protection: discusses the role of forests and mangroves in watershed and coastline protection, carbon stora
- stage1: 0.5000 | rerank: 0.8349
- consulta: _Que medidas o Vietname tem para travar a perda de floresta?_

> Through the hydrological cycle, forests help protect watersheds and their vegetation, water flows, and soils, and store vast amounts of genetic information. Mangrove forests are particularly important 35 For details on the calculation, see World Bank, 2021, “Accelerating Clean, Green, and Climate-Resilient Growth.” The costs were computed based on the welfare concept of costs and using a market value-based concept. 36 RCP 8.5 represents a “high emission” or “worst-case” scenario. 22 in protecting coastlines by reducing exposure to flooding and erosion. They are also some of the most carbon-rich forests in the tropics, contributing to climate change mitigation.37 Conversely, when forests and 

### [ ] I-10.6  `fd7137fa-fe75-5aee-97ce-029fefa1678a`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: Vietnam Country Climate and Development Report (2022-07-01) — section on forests and agriculture discussing projected agricultural losses by mid-century under different RCPs, the role of forests (incl
- stage1: 0.3333 | rerank: 0.6856
- consulta: _Que medidas o Vietname tem para travar a perda de floresta?_

> For the period around 2050, the losses are 7.6 percent (RCP 2.6), 7.9 percent (RCP 4.5) and 10.6 percent (RCP 8.5). Notably, without climate change, Vietnam’s overall agricultural output would be projected to increase by 25 percent from 2010 to 2030, and by 36 percent by 2050. Climate change impacts would thus deprive Vietnam of a large share of its agricultural productivity gains. Reduced crop yields could also lead to higher food prices, with particular impacts on low-income people. The forest sector contributes significantly to the country’s economy. Vietnam was one of the first countries in the world, and the first in Asia, to institute a system of payments for forest environmental servi

### [ ] I-10.7  `7929bb5a-46e6-5c3a-8f49-f8eb9640e9b5`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02), in the section discussing deforestation drivers and land policy: text on land‑grabbing, the 2017 land law (13.465), tenure processe
- stage1: 0.3333 | rerank: 0.3035
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> Environment and Development Economics 20 (6): 697–722. doi:10.1017/S1355770X15000078. 0 Brazil China Indonesia EU India Russia Mexico US Australia 500 1000 1500 2000 2500 3000 Mitigation potential (MtCO 2 e yr -1 ) Enteric fermentation Manure management Synthetic fertilizer Rice cultivation Agriculture Afforestation/reforestation Forest management Peatland restoration Agriculture soil carbon sequestration Carbon sink enhancement Reduced deforestation Reduced peatland conversion Reduced coastal conversion Land-use change 39 Deforestation is most prevalent in undesignated lands, where it is illegal. 145 In July 2017, the new land law (13.465) put in place a process whereby those occupying unde

### [ ] I-10.8  `d28e5e6d-c467-59f8-80b9-366c8d9f5a4d`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: Brazil Country Climate and Development Report (2023-05-02) — section on drivers of deforestation and land policy, discussing subsidies, rural credit (Plano Safra), and the rural land tax (ITR).
- stage1: 0.2000 | rerank: 0.2717
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> Additional incentives to deforest for agriculture come from subsidies, rural credit policies, and the structure of the rural land tax (Imposto sobre a Propriedade Territorial Rural, ITR). Plano Safra, the main subsidized credit program, supports cattle ranching in the Legal Amazon’s less developed states and crop production in the more advanced states. Since 2008, accessing this source of subsidized credit requires a land title. In 2021–2022, of the R$244 billion (US$48.8 billion) budget of Plano Safra, only R$5 billion (US$1 billion) was allocated to the ABC program, 148 which partly explains why the credit is not resulting in agricultural intensification. Furthermore, tax breaks for agricu

### [ ] I-10.9  `6b109036-a03c-52bb-b3e7-3c40e17e6f0c`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02): discussion of measures to curb deforestation and their economic impacts, including modeling results (Table 2) that internalize ecos
- stage1: 0.5000 | rerank: 0.2379
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> It would require a combination of effective forest law enforcement and forest governance (NZD scenario) with the development of diversified land‑based economic activity, including forest‑based economic activities and increased agricultural productivity in the Amazon (DEA scenario). Table 2 presents the modeling results, which internalize the contribution of ecosystem services to the economy.152 145 These are lands that are not designated as conservation units, Indigenous lands/territories, private land, or rural settlements at the federal, state, or municipal level. https:/ /imazon.org.br/publicacoes/10‑essential‑facts‑about‑land‑tenure‑regularization‑in‑the‑brazilian‑amazon‑2/. 147 Brito et

### [ ] I-10.10  `2beb46af-3939-5474-91e9-aed40c472a8f`

- documento: **Vietnam Country Climate and Development Report** (`ccdr_vietnam_2022.pdf`)
- onde: Vietnam Country Climate and Development Report (2022-07-01) — seção 3.3 Proteção de ativos vulneráveis e gestão do risco de desastres; aborda a necessidade de priorizar respostas e investimentos em se
- stage1: 0.5000 | rerank: 0.2265
- consulta: _Que medidas o Vietname tem para travar a perda de floresta?_

> These include agriculture, transport, and the trade/industry sectors, and the Mekong Delta region. Since climate risks disproportionally affect the poor, specific pro-poor remedial actions are also necessary. 3.3.1. Resilient agriculture and forestry Climate change poses an increasingly severe threat to Vietnam’s agriculture, forestry, and fisheries. Rising temperatures are likely to shorten plant growth cycles in the North, and severe water shortages could lead to significant reductions in annual yields. The most productive agricultural area of the country, the Mekong Delta, faces growing threats from sea-level rise and associated saltwater intrusion, which could render the production of so

### [ ] I-10.11  `08a7d8d6-9bf3-52d7-a49a-e768dd52cc6b`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: References section of the Brazil Country Climate and Development Report (2023-05-02), listing cited publications on water crisis, adaptation, finance, and green hydrogen.
- stage1: 0.3333 | rerank: 0.0699
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> “Brazil Is in Water Crisis — It Needs a Drought Plan. ” Nature 600 (7888): 218–20. doi:10.1038/d41586‑021‑03625‑w. Global Commission on Adaptation. 2019. “Adapt Now: A Global Call for Leadership on Climate Resilience. ” Rotterdam and Washington, DC: Global Center on Adaptation and World Resources Institute. https:/ /gca.org/global‑commission‑on‑adaptation/report. Goldman Sachs. 2021. “Top Projects 2021: A Tale of Shrinking Reserves and Rising Profits. ” Equity Research. de Riqueza com Sustentabilidade, para o Brasil e o Mundo. ” McKinsey & Company – Our Insights (blog). November 25, 2021. https:/ /www.mckinsey.com/br/our‑insights/hidrogenio‑verde‑uma‑oportunidade‑de‑ geracao‑de‑riqueza‑com‑s

### [ ] I-10.12  `8d58b9d3-f43b-55f7-a6b1-d3adaf924f9d`

- documento: **The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet** (`ccdr_synthesis_2023.pdf`)
- onde: Trecho do relatório "The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet" (2023-11-30), na seção que discute riscos de pontos de inflexão ecológicos e impactos ma
- stage1: 0.5000 | rerank: 0.0058
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> Reaching a tipping point in the Amazon biome would not only irreversibly damage the structure of the biome and its ecosystem services; it would also mean a major change in the climate and water availability across the whole continent. For Brazil alone, the economic impacts of reaching such a tipping point could amount to $184 billion (about 10 percent of 2022 GDP) by 2050. FIGURE 3: Estimated impacts on GDP in pessimistic climate scenarios, by 2050 0 1 2 3 4 5 6 7 8 9 10 11 12 -12 -10 -8 -6 -4 -2 0 South Africa Romania Nepal Mozambique Malawi Kazakhstan Congo, Dem. Rep.

### [ ] I-10.13  `850f08f4-e464-529d-ba35-6bf04504dd44`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — seção sobre transição justa e medidas de proteção social: recomendações para eliminar subsídios aos combustíveis fósseis, reforçar apoio a
- stage1: 0.2500 | rerank: 0.0030
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> The timely phaseout of fossil fuel subsides can not only enhance the viability of decarbonization technologies and investments but also open up fiscal space for strengthening support to vulnerable consumers [B8] and affected workers [B7]. In light of an aging and a shrinking working-age population, investments in education, skills development, and R&D need to complement policies to address labor shortages. The education and training systems must prepare a sufficient number of specialists with adequate foundational, digital, technical, and nontechnical skills—at all levels—to develop and implement greener technologies and infrastructure.

### [ ] I-10.14  `98fa60b1-ce12-5662-9bd7-255936548847`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- onde: Da secção sobre impactos diferenciados por região no Country Climate and Development Report: Ethiopia (2024-02-02), sobre perdas na produção de caprinos na região de Afar e figura ES-2 que mostra perd
- stage1: 0.2000 | rerank: 0.0013
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> For goat meat, of which the Afar region is the largest producer in the country, declines of between 6 and 21 percent are likely, compared to declines nationally of between 5 and 13 percent. Figure ES-2. Cumulative economic losses by impact channel Source: World Bank MANAGE simulations. Note: The chart shows the loss from 6 different channels of climate impact relative to CG and REF baselines. The losses are cumulated by decade over the periods 2023-30, 2031-40, and 2041-50 and shown as percent of GDP in 2022, average GDP during the 2030s, and average GDP during the 2040s respectively. A discount rate of 6 percent was used to discount future losses. Wet-warm climateDry-Hot climate Crop yield 

### [ ] I-10.15  `545d32cf-7eba-5fc7-af78-6c6993b67e13`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Do relatório Country Climate and Development Report: Poland (2024-11-01), trecho da seção que discute energia e intensidade de carbono, mostrando gráficos comparativos de intensidade de carbono e cons
- stage1: 0.1667 | rerank: 0.0006
- consulta: _Que medidas o Brasil tem para travar a perda de floresta?_

> 7 kg 0.6 kg 0.5 kg 0.4 kg 0.3 kg 0.2 kg 0.1 kg 0 kg Carbon intensity $1.000 $2.000 $5.000 $10.000 GDP Per Capita $20.000 $50.000 $100.000 Poland High- income countries European Union (27) 100 80 60 40 20 0 2000 2005 2010 2015 2020 2023 100 80 60 40 20 0 2000 2005 2010 2015 2020 2023 Coal Gas Other Fossil Other Renewables Solar Wind Gaz Węgiel Pozostałe paliwa kopalne Pozostałe odnawialne źródła energii Słońce Wiatr Biofuels Biomass Coal Gas Geothermal Electricity Heat Green Hydrogen Oil Products Solar 0 500 1000 1500 2000 2500 3000 3500 2019 2020 2025 2030 2035 2040 2045 2050 0 500 1000 1500 2000 2500 3000 3500 2019 2020 2025 2030 2035 2040 2045 2050 Biopaliwa Biomasa Węgiel Gaz Geotermia En

### [ ] I-10.16  `040222b6-4897-5b88-ad61-bc8764fea57d`

- documento: **Country Climate and Development Report: Poland** (`ccdr_poland_2024.pdf`)
- onde: Country Climate and Development Report: Poland (2024-11-01) — seção que discute rendimento disponível per capita, medidas de pobreza e indicadores de PIB real (Figura 1.2).
- stage1: 0.1429 | rerank: 0.0002
- consulta: _Que medidas o Vietname tem para travar a perda de floresta?_

> using different povery thresholds Disposable income per capita, 2017 in Polish Zloty (PLN) (monthly) Real GDP per capita, share of EU15 50 40 30 20 10 0 40 30 20 10 0 2000 1500 1000 500 0 2005 2007 2009 2011 2013 2015 2017 2019 2021 2000 2001 2002 2003 2004 2005 2006 2007 2008 2009 2010 2011 2012 2013 2014 2015 2016 2017 2018 2019 2020 2021 Bułgaria Chorwacja Polska Czechy Łotwa Rumunia Estonia Ubodzy, krajowa miara skrajnego ubóstwa (minimum egzystencji) Ubodzy, 6,85 dol. PNS (BBGD) Zagrożeni ubóstwem (na podst. 2017 r., BBGD) Mediana dochodów Węgry Słowacja Liczba osób, według różnych miar ubóstwa Dochód do dyspozycji na mieszkańca, w zł w 2017 r. (miesięcznie) Realny PKB na mieszkańca, ud

---

## Adenda 2026-11-23 — chunks-ouro acrescentados na revisão

Excertos que a recuperação com o reranker sobre contexto + excerto (ADR 342) pôs à frente do ouro
anotado e que respondem à pergunta. Revistos em `evals/gold_chunks_revisao_2026-11-23.md` e
aceites pelo David. Não estavam nesta folha: ela foi gerada com o reranker antigo.

### [X] I-03+  `0dbbff52-03a4-5558-b653-36e3eb1b4fbd`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02). In the section discussing a mix of policies to curb deforestation, this passage explains how sectoral policies (e.g., moratoria and
- rerank (contexto + excerto): 0.9310

> The strength of a mix of sectoral policies in curbing deforestation can be reinforced with certain macroeconomic conditions. An econometric analysis done for the CCDR identifies the impacts of sector policies—such as moratoria on agricultural commodities and the PPCDAm—and the effect of macroeconomic variables (commodity prices, exchange rates) on total deforestation in the Legal Amazon (Figure 13). It used proxies for policies that control for time‑varying influences on deforestation (such as prices, exchange rates, etc.) and estimated what deforestation would have been in the absence of different policies and macroeconomic conditions. For instance, deforestation would have been higher by m

### [X] I-09+  `795928a2-99e5-5d4f-a034-3f70c3f95a0f`

- documento: **The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet** (`ccdr_synthesis_2023.pdf`)
- onde: From The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet (2023-11-30), section 4.3 on the role of the private sector and foreign direct investment: discussion of 
- rerank (contexto + excerto): 1.0000

> The private sector needs to be allowed to participate in energy generation, transmission, and distribution. Regulatory policies such as building codes, as highlighted in the Nepal CCDR, or energy performance standards, as seen in the Philippines, Cambodia, and many other countries, 32 should give clarity to private firms and investors and reassure them that long-run returns will not be disrupted by excessive mid-course changes in the rules of the game. FDI and other cross-border capital flows will also play a key role in meeting infrastructure investment needs and providing the green solutions and new business models needed to align development with climate objectives. They can be a source o

### [X] I-09+  `17cf0ee9-16a0-5b11-9e87-912a3bba969f`

- documento: **The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet** (`ccdr_synthesis_2023.pdf`)
- onde: From The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet (2023-11-30) — Section 4.3: the role of the private sector and foreign direct investment beyond providing
- rerank (contexto + excerto): 0.9990

> 4.3. The role of the private sector and foreign direct investment goes beyond providing capital To align development with climate objectives, the role of the private sector must go beyond private capital to include efforts to develop new business models, improve green technologies, and build climate resilience into all investments and operations. Firm surveys show that, while foreign-owned and large firms increasingly include climate change in their planning, very few small or medium-sized enterprises are able to do so. In Côte d’Ivoire, a firm-level survey shows that 80 percent of companies believe that climate change has already had an impact on their revenues, but only a small percentage 

### [X] I-10+  `81a4e074-174a-5412-a484-f2b4bb4326df`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- onde: From the Brazil Country Climate and Development Report (2023-05-02), in the section on land regularization and measures to reduce deforestation: discusses accelerating validation of the Rural Environm
- rerank (contexto + excerto): 0.9820

> 159 Support to accelerate validation of the Rural Environmental Registry (CAR) would help reinforce this effort. The latter would enable the use of incentives and instruments in the current Forest Code, including the mechanism involving trading forest certificates (CRAs). CRAs allow landowners to offset their restoration obligations by paying to protect native vegetation elsewhere, including on other private property where the landowner has maintained more native forest area within the Legal Forest Reserves than obliged by the 2012 Forest Code.160 Another key complementary measure is changing the parameters of the land tax (ITR). The latter could reward adoption of good practices and efficie


---

## Adenda 2026-11-23 (2) — remapeamento para a v4

O pypdf 6.21 mudou o texto de algumas posições (ADR 346). Estes ids são os excertos da v4
que cobrem o texto dos chunks-ouro anotados; texto abaixo tal como está na v4.

### [X] I-02~  `12089e5c-311a-5df2-b344-931af3497774`

- documento: **Ethiopia Country Climate and Development Report** (`ccdr_ethiopia_2024.pdf`)
- secção: 4.2.2 Enabling the private sector

> Slow PPP uptake, including in climate-critical sectors such as renewable energy, is due to investor concerns about exchange rate availability, convertibility, and transferability.99 Recent amendments to the PPP Proclamation allowing for directly negotiated projects have created opportunities for private developers such as MASDAR (solar) and AMEA Power (wind), but come at the cost of undermining competitiveness and transparency. Going forward, it is important that the government maintain transparency and a level playing field in all PPP transactions, monitor and incorporate related contingent l

### [X] I-03~  `a4225706-6e92-5e35-aaad-146b1cf4d0a6`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- secção: 4.1. Curbing illegal deforestation and boosting agricultural productivity

> Under the law, the Government could approve their claim, and they had to pay the Government the bare land value (VTN). The VTN was often below market value in some areas by as much as 82 percent.146 In 2019, there were 32,490 parcels of land, accounting for 8.6 million hectares in the Brazilian Amazon, that were being processed for land titles to the occupants.147 The new law effectively encourages clearing native forests to acquire land rights, a historical practice. Further enabling land‑grabbing is the slowdown in the demarcation of Indigenous lands and in the creation of conservation units

### [X] I-09~  `d3790e2c-0eaf-51bc-94d6-45e92d81134e`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- secção: 5.2. Multiple sources to finance climate resilience and reach net‑zero emissions

> Climate finance will continue to play a key role in Brazil Brazil could continue to access a mix of available climate financing. This includes dedicated climate finance, financing from the domestic and international private sector, climate markets and offsets, multilateral development bank (MDB) lending, and government spending. Brazil is currently tapping into more than R$500 million (US$100 million) in targeted finance from the Climate Investment Funds. 230 Brazil also received more than R$480 million (US$96 million) from the Green Climate Fund for Reducing Emissions from Deforestation and F

### [X] I-09~  `33cc9e4b-8642-587c-9979-61e4ff3bd086`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- secção: 5.2. Multiple sources to finance climate resilience and reach net‑zero emissions

> A few industries in Brazil in which private sector companies have led innovation include agribusiness, forestry, 228 renewable energy,229 public transportation arrangements with electric vehicles, green buildings, green retrofitting, and waste‑to‑energy plants. Sanitation services are expected to also go through an important disruption by developing performance‑based contracts and the local treatment of sewage. The consolidation of a solid concession and PPP framework and a clear indication by the government of the priority projects provide an enabling environment for private investment. Recen

### [X] I-10~  `3166f285-87dd-5db7-aebd-e6489002b27f`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- secção: 4. Three Key Sectoral Policies and Investments to Align Development

> The decarbonization of auto‑generation and isolated power systems is assumed to generally follow the same path as the national grid. » Emission reductions across sectors, through electrification, fuel‑switching, and modal shifts: Modal shifts from road freight to rail and waterways, and from private vehicles to public transit in urban areas, help reduce transport emissions. Ministry of Science and Technology assumptions of emission reductions from 2020 to 2050 were used for waste (16 percent), energy use in industry and agriculture (10 to 20 percent), fuel production (23.5 percent), buildings 

### [X] I-10~  `ac5e255e-0a13-508a-ba0d-d2c38b581589`

- documento: **Brazil Country Climate and Development Report** (`ccdr_brazil_2023.pdf`)
- secção: 4.1. Curbing illegal deforestation and boosting agricultural productivity

> The latter would enable the use of incentives and instruments in the current Forest Code, including the mechanism involving trading forest certificates (CRAs). CRAs allow landowners to offset their restoration obligations by paying to protect native vegetation elsewhere, including on other private property where the landowner has maintained more native forest area within the Legal Forest Reserves than obliged by the 2012 Forest Code.160 Another key complementary measure is changing the parameters of the land tax (ITR). The latter could reward adoption of good practices and efficient use of are

