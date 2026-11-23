# Revisão dos chunks-ouro das interpretativas (2026-11-23)

Candidatos NÃO marcados como ouro que aparecem à frente dos marcados, com o reranker a ler contexto + excerto (ADR 342). Proposta minha, por decidir pelo David — o conjunto-ouro é a referência da H3 e não se muda sem revisão humana.

Efeito nas métricas (10 perguntas, top-10 do estágio 1):

| | Recall@3 | MRR | perguntas com ≥1 ouro no top-3 |
|---|---|---|---|
| conjunto actual | 0.633 | 0.803 | 9/10 |
| + os FORTES | 0.667 | 0.950 | 10/10 |

O Recall@3 quase não mexe: acrescentar ouro também acrescenta ouro FORA do top-3 (I-05 fica com 5 excertos para 3 lugares). O MRR é o que muda: o melhor excerto passa a estar em 1.º em mais perguntas.

Limite desta revisão: só vê os 10 candidatos do estágio 1. Um excerto relevante que o estágio 1 não traz não aparece aqui — o Recall@10 = 1.0 é sobre o ouro anotado, não sobre o corpus.

## I-03 — Como é que a desflorestação está ligada à economia da Amazónia?

Ouro actual: 188c846a-1744-51f2-a8c0-bc450042be8b, d28e5e6d-c467-59f8-80b9-366c8d9f5a4d

### posição 1 · 0.931 · `0dbbff52-03a4-5558-b653-36e3eb1b4fbd` · ccdr_brazil_2023.pdf

**Veredicto:** FORTE — preços de commodities e câmbio sobre a desflorestação na Amazónia Legal: é a ligação economia–desflorestação

> *Contexto:* From the Brazil Country Climate and Development Report (2023-05-02). In the section discussing a mix of policies to curb deforestation, this passage explains how sectoral policies (e.g., moratoria and the PPCDAm) and macroeconomic conditions (commodity prices, exchange rates) jointly affect total deforestation in the Legal Amazon, summarizing an econometric counterfactual analysis.

> The strength of a mix of sectoral policies in curbing deforestation can be reinforced with certain 
> macroeconomic conditions. An econometric analysis done for the CCDR identifies the impacts of 
> sector policies—such as moratoria on agricultural commodities and the PPCDAm—and the effect 
> of macroeconomic variables (commodity prices, exchange rates) on total deforestation in the Legal 
> Amazon (Figure 13). It used proxies for policies that control for time‑varying influences on deforestation 
> (such as prices, exchange rates, etc.) and estimated what deforestation would have been in the absence 
> of different policies and macroeconomic conditions. For instance, deforestation would have been higher 
> by more than 800,000 square kilometers without the PPCDAm, and by more than 400,000 square 
> kilometers with higher commodity prices. The analysis shows the important role of macroeconomic 
> factors, but also the large role of the sectoral policies and their implementation and enforcement.
> FIGURE 13.  Difference in total deforestation in the legal Amazon, under different policy and macroeconomic 
> counterfactuals for the 2000–2020 period
> Source: Analysis done for CCDR by Cavaglia‑Harris et al., 2022.158
> Note: The analysis simulates deforestation under a BAU scenario and a series of counterfactual scenarios in which certain policies were not 
> implemented or macroeconomic variables take different values.

### posição 2 · 0.909 · `6b109036-a03c-52bb-b3e7-3c40e17e6f0c` · ccdr_brazil_2023.pdf

**Veredicto:** PLAUSÍVEL — economia diversificada baseada na terra como condição para travar a desflorestação

> *Contexto:* From the Brazil Country Climate and Development Report (2023-05-02): discussion of measures to curb deforestation and their economic impacts, including modeling results (Table 2) that internalize ecosystem services.

> It would 
> require a combination of effective forest law enforcement and forest governance (NZD scenario) with the 
> development of diversified land‑based economic activity, including forest‑based economic activities and 
> increased agricultural productivity in the Amazon (DEA scenario). Table 2 presents the modeling results, 
> which internalize the contribution of ecosystem services to the economy.152
> 145 These are lands that are not designated as conservation units, Indigenous lands/territories, private land, or rural settlements at the 
> federal, state, or municipal level.
> https:/ /imazon.org.br/publicacoes/10‑essential‑facts‑about‑land‑tenure‑regularization‑in‑the‑brazilian‑amazon‑2/.
> 147 Brito et al. (2019) estimated, using an average land market price from 2016 per municipality and the four scenarios for paying the VTN, 
> that, by using a VTN significantly lower than market price, the government missed earning between $5 billion to $8 billion. See Brenda 
> Brito et al., 2019, “Stimulus for Land Grabbing and Deforestation in the Brazilian Amazon. ”
> 148 The ABC program is part of a national strategy to reduce GHG emissions from the agricultural sector. At the core of the ABC 
> Plan is a new line of low‑interest rural credit to fund the implementation of agricultural practices or technologies that are likely to 
> contribute to climate change mitigation and/or adaptation.

### posição 4 · 0.760 · `8bc05e13-a63f-5699-9d78-990182ca2ec5` · ccdr_brazil_2023.pdf

**Veredicto:** PLAUSÍVEL — subsídios e crédito que promovem a agricultura extensiva; enforcement enfraquecido

> *Contexto:* From the Brazil Country Climate and Development Report (2023-05-02), in section discussing political economy constraints and reforms (around Section 4.1 and the start of 1.5), addressing weakening enforcement, influence of special interest groups, and policy instruments to make forest protection compatible with development.

> 1 ed. São Paulo: Oficina Municipal; Fundação Konrad Adenauer, 
> 2018, v.1, p. 91‑110.
> 21
> and other special interest groups (see Section 4.1). The weakening of monitoring and enforcement (due 
> to budget cuts, freezes in employment, and obstructions to decision making) constrains the feasibility 
> of much‑needed reforms related to land titling, and to taxes, subsidies, and credit schemes that now 
> promote extensive agriculture and carbon‑intensive practices.
> Countervailing the power of such special interest groups is difficult and requires multiple 
> instruments. These include ensuring that autonomous institutions (e.g., the General Accounting Office, 
> the Judiciary) hold public and private entities accountable when they do not comply with the law. It is also 
> important to forge partnerships focused on greater transparency and access to data and information, 
> and to strengthen private sector initiatives (from companies, financial agents, and investors) focused 
> on traceability and preference for sustainable production and purchasing. 85 Making forest protection 
> compatible with economic development requires a recognition of the public‑goods nature of natural 
> forests, where the value of ecosystem services considerably exceeds the private exploitation values.
> Policy thus needs to be attuned to political economy challenges. For example, performance‑based 
> financing can help generate a political economy more conducive to forest protection. The forthcoming 
> World Bank report on the Amazonia and Section 4.1 of this CCDR suggest how climate finance and 
> carbon trading can be leveraged to incentivize governments and individuals to protect forests by linking 
> financing to verifiable reductions in deforestation.
> 1.5.

## I-05 — What are the employment effects of a just transition in South Africa?

Ouro actual: 0ddfc01c-4e94-5259-88d4-bfcc646a7ccd, 6aa15af2-dbbd-54bd-ab99-fd2bce27d93b, 81a340cd-7882-5693-b15e-196257563d4a

### posição 2 · 0.997 · `8d0c09a5-8a2b-57b4-9875-94e1bcabd103` · ccdr_south_africa_2022.pdf

**Veredicto:** FORTE — mercados de trabalho rígidos, absorção de trabalhadores, competências

> *Contexto:* From the Country Climate and Development Report: South Africa (2022-10-01). In the labour and just-transition recommendations section discussing how to ensure employment gains from the low-carbon transition materialize in the private sector and measures to support displaced workers.

> First, it should ensure that the employment 
> gains obtained from the low-carbon transition materialize in the private sector. Efforts could include leveling 
> the playing field between startups and existing firms, implementing measures to enhance competitiveness, 
> improving the business climate, and facilitating access to finance and other inputs for both startups and growing 
> firms. SA’s rigid labor markets will make it difficult to absorb new workers and to facilitate movement across 
> sectors and locations. While significant reforms are needed such as improving collective bargaining processes 
> and reducing hiring costs, enhancing labor market mobility through better labor market intermediation services 
> would magnify the positive impacts of the low-carbon transition on the composition of the labor force. 56
> Special emphasis should be placed on developing new skills as workers will need the right set of skills 
> to take advantage of the low-carbon transition . SA’s education, and technical and vocational education and 
> training systems are not yet providing the skills needed for individuals, who are ill-prepared. Those inefficiencies 
> should be urgently addressed by the private sector and the government.  
> The second front is to minimize the economic losses of the transition on affected workers . The government 
> will need to facilitate the adjustment of the labor market through measures such as reskilling and retraining 
> programs and intermediation and job placement programs. Some workers might be unable to find a new 
> occupation quickly, so safety nets such as temporary income support, unemployment insurance, or early-
> retirement benefits will be needed. If displaced workers cannot move quickly into new jobs, the welfare impacts 
> of the transition will be more severe.

### posição 4 · 0.986 · `eb8fa5f7-2fee-5c52-b983-4430a3ecb2a2` · ccdr_south_africa_2022.pdf

**Veredicto:** FORTE — calendário das perdas e criações de emprego (2030s vs 2040s), assimetria

> *Contexto:* Country Climate and Development Report: South Africa (2022-10-01) — discussion of labour impacts of the energy transition, projecting job creation and losses as low‑carbon shifts and plant closures occur.

> The pace of job creation and loss should be monitored carefully as it is projected to vary over the period 
> (Figure 16). The magnitude of job creation is expected to gradually increase as the economy moves toward 
> low-carbon emissions, with the greatest positive impact during the 2040s. However, the bulk of job losses is 
> projected to occur during the 2030s when SASOL is projected to close its coal-to-liquid operations and Eskom 
> should decommission several of its fuel/coal plants. This asymmetry will make it difficult for dismissed workers 
> to find immediate new opportunities.
> 53 Globally, the International Labour Organization estimates that moving to a renewables-dominated energy sector will generate nearly 25 million jobs, with the largest growth in 
> construction and the manufacture of electric machinery.

### posição 5 · 0.969 · `a3260487-b596-59b3-bc39-f9e42e2b6473` · ccdr_south_africa_2022.pdf

**Veredicto:** FORTE — perdas por setor, trabalhadores pouco qualificados, diferenças de género

> *Contexto:* From Country Climate and Development Report: South Africa (2022-10-01), in section 5.1.2 Supporting the transition to a low-carbon economy through labor mobility, skills development, and MSME support; discussing expected job losses and sectoral impacts of the low-carbon transition.

> • Job losses are expected in all sectors, but the biggest losses would be in high-emitting sectors, including 
> petroleum and coal, which will employ almost no workers by 2050. Other jobs at risk are in chemicals, 
> transport, and, to a lesser extent, steel and other metals.
> The cost of the adjustment in the labor market will be magnified because the job losses are expected in 
> sectors with large proportions of unskilled or low-skilled employees . For example, over 90 percent of coal 
> workers were low- or semi-skilled in 2021, making it more difficult for them to find other jobs. 55 There are also 
> gender differences in the types of vulnerability experienced by workers and therefore the types of support 
> that they will require during the transition. For example, because women generally work in indirect jobs, such 
> as services provided by small firms to workers and firms in coal-related industries, they may not have access 
> to severance payments provided by employers. The job losses will also be concentrated in locations that are 
> heavily dependent on fossil fuel and coal activities such as the province of Mpumalanga. 
> The pace of job creation and loss should be monitored carefully as it is projected to vary over the period 
> (Figure 16).

## I-09 — Que papel tem o setor privado no financiamento climático dos países em desenvolvimento?

Ouro actual: 439e3cfa-06ef-5c6d-b5fb-0b34efde36b2, e77ab2f2-c1c3-53a7-92f5-c70398f31976

### posição 1 · 1.000 · `288cacc3-a228-5093-9b4e-d5b0981994a8` · ccdr_synthesis_2023.pdf

**Veredicto:** FORTE — secção 4.2 'The private sector has a key role to play in meeting investment needs'

> *Contexto:* From The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet (2023-11-30) — section on climate-development financing needs and the role of the private sector in meeting investment needs for resilient low-emission development.

> Climate-development financing needs are larger as a percentage of GDP in countries that have 
> contributed least to global warming, and where access to capital markets and private capital 
> is more limited. Figure 13 suggests that, due to larger investment needs for resilience and the 
> urgency of closing existing infrastructure and development gaps that magnify climate vulnerability, 
> LICs and LMICs require larger upfront investments (relative to their GDP) than UMICs. As LICs 
> and LMICs are historically least responsible for climate change, hold relatively low levels of 
> domestic resources and have limited access to capital markets and private capital, international 
> concessional climate finance will be vital in addressing their climate and development challenges. 
> 4.2. The private sector has a key role to play in meeting investment 
> needs for resilient low-emission development 
> The private sector can undertake a major part of the investments and financing for climate 
> adaptation and mitigation, if the policy, regulatory and, where appropriate, blended finance 
> conditions are in place to provide attractive combinations of risk and return.  Figure 14 shows 
> that, in a subset of countries and sectors, the private sector could provide a majority of financing 
> across multiple sectors, although the expected share of private sector participation varies widely 
> between countries and sectors.

### posição 2 · 1.000 · `795928a2-99e5-5d4f-a034-3f70c3f95a0f` · ccdr_synthesis_2023.pdf

**Veredicto:** FORTE — secção 4.3, participação privada na energia e IDE como fonte de financiamento

> *Contexto:* From The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet (2023-11-30), section 4.3 on the role of the private sector and foreign direct investment: discussion of private participation in energy systems, regulatory clarity, and the role of FDI in financing and technical transfer.

> The private sector needs to be allowed to participate in energy generation, transmission, and 
> distribution. Regulatory policies such as building codes, as highlighted in the Nepal CCDR, or 
> energy performance standards, as seen in the Philippines, Cambodia, and many other countries, 
> 32
> should give clarity to private firms and investors and reassure them that long-run returns will not 
> be disrupted by excessive mid-course changes in the rules of the game. 
> FDI and other cross-border capital flows will also play a key role in meeting infrastructure 
> investment needs and providing the green solutions and new business models needed to align 
> development with climate objectives. They can be a source of financing, especially in countries 
> where domestic credit and equity markets are shallow and unprepared to provide the required 
> long-term investments. And they can also be a source of technical expertise. To attract long-
> term foreign capital, countries will need to start purposeful public-private sector dialogue and 
> consolidate and enhance the enabling environment. For example, in the Republic of Congo , 
> FDI has a significant role to play in the climate change agenda as a source of private capital to 
> many sectors affected by or affecting climate change, including agriculture, food and forestry, 
> energy, and infrastructure. Progress could also be accelerated by increased support from HICs 
> for countries and firms to adopt green technologies and practices, adapt them to their needs, or 
> develop new ones that are adapted to their context.
> 33
> 5.

### posição 5 · 0.999 · `17cf0ee9-16a0-5b11-9e87-912a3bba969f` · ccdr_synthesis_2023.pdf

**Veredicto:** FORTE — secção 4.3 'goes beyond providing capital'

> *Contexto:* From The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Planet (2023-11-30) — Section 4.3: the role of the private sector and foreign direct investment beyond providing capital, discussing how firms and FDI can support green technologies, business models, and climate resilience.

> 4.3. The role of the private sector and foreign direct investment goes 
> beyond providing capital
> To align development with climate objectives, the role of the private sector must go beyond 
> private capital to include efforts to develop new business models, improve green technologies, 
> and build climate resilience into all investments and operations.  Firm surveys show that, while 
> foreign-owned and large firms increasingly include climate change in their planning, very few small 
> or medium-sized enterprises are able to do so. In Côte d’Ivoire, a firm-level survey shows that 80 
> percent of companies believe that climate change has already had an impact on their revenues, 
> but only a small percentage have adopted climate risk management measures, such as risk 
> insurance, and few see growth opportunities in adaptation investments. The private sector often 
> lacks financial instruments to manage shocks; access to finance is an important, but not the only, 
> barrier. Approximately 40 percent of Indonesian firms surveyed for the CCDR reported having a 
> green strategy, 58 percent having dedicated energy teams or personnel, and only 15 percent set 
> energy and emissions targets. 
> Private firms are often best placed to bring innovation, create and operate projects, and develop 
> new business models.  Governments need to do their part to unlock these opportunities. For 
> example, in Angola and Bangladesh, lower fossil fuel subsidies and stronger carbon price 
> signals give incentives for the private sector to conserve energy and shift to greener sources. 
> The private sector needs to be allowed to participate in energy generation, transmission, and 
> distribution.

## I-10 — Que medidas têm o Brasil e o Vietname para travar a perda de floresta?

Ouro actual: 691c6c85-9c1e-55cb-9f26-04d04c530ba3, 702bc3d8-8af1-54ee-8fe1-537816a07874, 95330ed8-dbf0-5424-b158-8701d4bbf28f, ac43d828-1b8a-5b77-b625-d27f583792c7

### posição 4 · 0.982 · `81a4e074-174a-5412-a484-f2b4bb4326df` · ccdr_brazil_2023.pdf

**Veredicto:** FORTE — medidas do Brasil: CAR, Código Florestal, CRAs, imposto ITR

> *Contexto:* From the Brazil Country Climate and Development Report (2023-05-02), in the section on land regularization and measures to reduce deforestation: discusses accelerating validation of the Rural Environmental Registry (CAR), use of forest certificates (CRAs), land tax (ITR) changes, and measures to increase agricultural productivity and resilience.

> 159 Support to accelerate validation of the Rural Environmental Registry 
> (CAR) would help reinforce this effort. The latter would enable the use of incentives and instruments 
> in the current Forest Code, including the mechanism involving trading forest certificates (CRAs). CRAs 
> allow landowners to offset their restoration obligations by paying to protect native vegetation elsewhere, 
> including on other private property where the landowner has maintained more native forest area within 
> the Legal Forest Reserves than obliged by the 2012 Forest Code.160 Another key complementary measure 
> is changing the parameters of the land tax (ITR). The latter could reward adoption of good practices and 
> efficient use of areas that can be farmed or ranched, helping reduce illegal deforestation.
> Increasing agricultural productivity will boost resilience and lower GHG emissions
> Bolstering the resilience of agriculture will also be important for lowering the sector’s exposure to 
> climate risks and augmenting productivity. Brazil’s agricultural sector loses, on average, the equivalent 
> of 1 percent of its annual gross production value due to extreme weather events. 161 Scaling up irrigated 
> agriculture beyond the current irrigated area of  8.2 million hectares, 162 in a manner that recognizes 
> regional differences, could also boost productivity. Irrigated farming is, on average, 2.51 percent more 
> efficient than rainfed farms. Expanding irrigation does entail high investment costs, but it also offers 
> resilience to variable precipitation. Precision irrigation systems would increase efficiency and reduce 
> competition over water resources. Increasing the use of climate‑sensitive insurance instruments in 
> agriculture can catalyze the adoption of these practices. Forestry and livestock insurance, which are 
> growing in Brazil, are also helpful to stimulate climate‑informed practices.

## I-04 — O que torna difícil à Polónia abandonar o carvão?

Ouro actual: e0526326-03d3-5589-9f82-42caba5bffa0

### posição 2 · 0.679 · `d61ea871-0352-547c-a8a2-8c3e2dbda1e6` · ccdr_poland_2024.pdf

**Veredicto:** PLAUSÍVEL — o custo orçamental de manter o carvão (1,2% do PIB/ano); é mais 'porque convém sair' do que 'o que torna difícil'

> *Contexto:* Country Climate and Development Report: Poland (2024-11-01), section on coal sector fiscal and air pollution impacts: discussion of fiscal support to coal, health and economic costs from ambient air pollution, and distributional impacts.

> 37 Keeping an uncompetitive 
> coal sector afloat has come with the fiscal burden due to spending on various forms of support to the sector. 
> Between 2017 and 2021, transfers and tax credits reached 1.2 percent of annual GDP, 38 and in 2022 the 
> government approved further support of PLN 29 billion until end-2039. Given the continued challenges in the 
> sector’s financial viability, delaying coal phaseout will equate to diverting fiscal resources toward further state 
> support to the sector. 39 
> Exposure to some of the highest levels of air pollution in the EU adds to the cost of coal-fueled growth. 
> Polish cities recurringly rank among the most polluted towns in Europe in terms of air quality, with high costs 
> in terms of people’s health, mortality, and economic consequences. Poland has the highest number of deaths 
> attributable to ambient air pollution (AAP) and is the only country in Europe where AAP mortality increased 
> between 2015 and 2021, with ambient concentrations of PM 2.5 leading to over 40,000 premature deaths per 
> year nationwide, 40 23 and 33 percent of the annual burden of bronchitis in children and adults respectively, 
> as well as 8 percent of total lost workdays per year. Evidence shows that pollution has considerable short-
> term impacts on student learning, which translate into productivity gains in the long term. 41 Forests and other 
> natural ecosystems in Poland also suffer from air pollution and its side effects. In addition to children, the AAP-
> induced morbidity and mortality burden is highest for vulnerable groups such as the elderly and the poor and 
> concentrated in the voivodeships with higher prevalence of outdated coal-fueled residential heating systems.
