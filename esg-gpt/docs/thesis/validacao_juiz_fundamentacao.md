# Validação do juiz de fundamentação — rótulos propostos (para revisão do David)

Amostra de 40 frases das respostas RAG dos dois retidos, estratificada pelo rótulo do juiz (10 por rótulo), **sem** ver o rótulo do juiz. Cada frase foi lida contra TODOS os excertos que o modelo recebeu nessa resposta (texto completo em `evals/juiz_validacao_amostra.json`).

Os rótulos abaixo são PROPOSTOS por um assistente. Passam a ser rótulos humanos quando o David os confirma; os que ele corrigir ficam com o rótulo dele. Só depois se calcula a concordância com o juiz (κ de Cohen). Na tese: *labels proposed by an assistant and reviewed by the author*.

| # | caso | frase (início) | rótulo proposto | porquê |
|---|---|---|---|---|
| 1 | HI-05 | The World Bank Angola Country Climate and Development Report notes that southern Angola has suffered prolonged droughts that left large numbers of peo… | **sustentada** | Excerto 1: seca prolongada, 3,81 M com comida insuficiente, >1,2 M com escassez de água, 80 % dos furos sem funcionar, agricultura/pecuária/pescas as mais atingidas. |
| 2 | HI2-07 | Cito trechos do Angola CCDR que sustentam estas observações e que podem ser consultados no relatório para detalhes e evidências adicionais. | **sem afirmação** | Descreve a resposta e a fonte; não afirma nada sobre o mundo. |
| 3 | HI2-02 | I based this summary on verbatim excerpts from the World Bank’s Guinea-Bissau Country Climate and Development Report (2024). | **sem afirmação** | Atribuição da fonte. |
| 4 | HI2-06 | - Promouvoir systèmes intégrés et pratiques d’agriculture à faible émission : accélérer l’adoption des systèmes intégrés culture-bétail-foresterie (IC… | **parcial** | ICLF e plantio direto estão no excerto 1/3, e 'scale up low-carbon practices'; 'outras práticas de conservação do solo' e a redução por unidade de produção como recomendação não estão. |
| 5 | HI-09 | South Africa: the CCDR describes a regional roadmap (starting in Mpumalanga) with short-term measures — temporary income support, labor intermediation… | **sustentada** | Excerto 5 quase literal: roteiro de Mpumalanga, apoio ao rendimento, intermediação laboral, indemnizações, requalificação; a 1–3 anos, identificar ocupações e competências. |
| 6 | HI2-10 | mesma fonte, sec. | **sem afirmação** | Fragmento ('mesma fonte, sec.'), sem afirmação. |
| 7 | HI2-07 | As alterações climáticas afetam a saúde em Angola de várias formas: aumentam a insegurança alimentar e da nutrição, elevam o risco de doenças transmit… | **parcial** | Insegurança alimentar, malária, diarreia após cheias, ilha de calor e falhas do sistema de saúde rural estão nos excertos; 'doenças cardiovasculares e respiratórias' não está. |
| 8 | HI2-06 | Le rapport signale que les syste8mes inte9gre9s et le non-labour ont de9je0 une diffusion importante et contribuent e0 la se9questration et e0 la re9d… | **sustentada** | Excerto 1: 17,4 Mha de sistemas integrados com sequestro de 21,8 MtCO2e e 50 % das culturas em plantio direto; redução da intensidade de emissões. |
| 9 | HI2-10 | As citações acima são excertos do relatório do Banco Mundial “The Development, Climate, and Nature Crisis: Solutions to End Poverty on a Livable Plane… | **sem afirmação** | Atribuição da fonte. |
| 10 | HI-07 | - Tempe9ratures plus e9leve9es et vagues de chaleur, qui posent des risques directs pour la sante9 humaine, la productivite9 du travail et le be9tail … | **parcial** | Stress térmico no gado e perda de produtividade estão (excerto 1); riscos diretos de calor para a saúde humana e efeito na procura de água não estão. |
| 11 | HQ2-02 | - Reformas propostas: o PADRES (2024) propõe um roteiro com medidas imediatas e de médio prazo para diversificar a matriz, reforçar a governança da EM… | **sustentada** | Excerto 1: PADRES 2024, roteiro para diversificar, governação da EMAE, operações comerciais a um concessionário privado; excerto 3: solar, hídrica, modernização da rede, curto e médio prazo. |
| 12 | HX2-04 | - Capacitação institucional e financiamento: implementar a estratégia nacional de eletrificação exige capacidade técnica, coordenação, qualidade regul… | **NÃO sustentada** | Os excertos falam da NES e de especificações técnicas da rede; nada sobre capacidade institucional, coordenação, qualidade regulatória ou financiamento. |
| 13 | HQ-02 | - Soluções e políticas: projetos como “Gota a Gota” de irrigação localizada, incremento da capacidade de armazenamento, práticas de agricultura susten… | **sustentada** | Excerto 1: Gota a Gota, armazenamento, agricultura sustentável, culturas resistentes à seca, soluções baseadas na natureza. 'Prioritárias' é um pouco forte para alguns, mas o conteúdo está lá. |
| 14 | HI2-06 | Ces mesures figurent dans le Brazil Country Climate and Development Report (World Bank, 2023). | **sem afirmação** | Atribuição da fonte. |
| 15 | HI-07 | Ces points sont tire9s du Country Climate and Development Report: Poland (World Bank). | **sem afirmação** | Atribuição da fonte. |
| 16 | HQ2-02 | - Obstáculos: limitações institucionais e capacidade técnica, restrições fiscais e acesso limitado a financiamento, e um sector privado ainda pouco de… | **parcial** | Fragilidade institucional, capacidade técnica limitada, espaço orçamental, financiamento externo em queda e setor privado nascente estão (excerto 2); a ligação 'dificulta a escala da energia limpa' não está. |
| 17 | HX2-04 | PAYGO) que funcionem para áreas remotas. | **sem afirmação** | Fragmento cortado pelo separador de frases ('PAYGO) que funcionem…'). |
| 18 | HI-08 | As citações acima vêm dos Country Climate and Development Reports: Angola (2022) e Ethiopia (2024). | **sem afirmação** | Atribuição da fonte. |
| 19 | HI-06 | Essas passagens e números vêm do Brazil Country Climate and Development Report (2023-05-02). | **sem afirmação** | Atribuição da fonte. |
| 20 | HQ2-02 | Trechos atribuídos: as citações acima são extraídas do relatório "São Tomé and Príncipe Country Climate and Development Report: Building Resilience in… | **sem afirmação** | Atribuição da fonte. |
| 21 | HI-02 | Key limits to Vietnam’s shift away from coal are: dependence on imported coal and the large pipeline of relatively young coal plants with long contrac… | **parcial** | Carvão importado, centrais jovens com contratos longos, custo do fecho antecipado, transição justa e 75 % das centrais nas SOE estão; necessidades de financiamento e de rede para renováveis variáveis não estão. |
| 22 | HI-04 | Adaptarse a las sequías es difícil para Etiopía por varias razones interrelacionadas: incertidumbre climática que complica la planificación local, lim… | **parcial** | Incerteza climática, capacidade e recursos dos governos locais, armazenamento e degradação da terra estão; a vulnerabilidade dos meios de vida agrícolas e pastoris não está explícita nestes excertos. |
| 23 | HI2-06 | - Re9duire les e9missions de me9thane et de2c9oxyde nitreux dans le be9tail et la gestion des de9chets agricoles : ame9liorer le2c9alimentation du be9… | **NÃO sustentada** | Aditivos na alimentação do gado, digestão anaeróbia do estrume e fertilização não aparecem; os excertos só dizem 'adotar práticas de baixo carbono'. |
| 24 | HI-03 | O Cabo Verde Country Climate and Development Report (World Bank) explica que: (1) o arquipélago está exposto a riscos costeiros — incluindo erosão e s… | **parcial** | Riscos costeiros, quebra do PIB no ano do desastre, extração de areia, sargaço −17,5 % estão; mas os excertos NÃO dizem que a erosão concentra o turismo no Sal e na Boa Vista (só que lá vão 78 % dos turistas). |
| 25 | HI-03 | A erosão costeira ameaça a economia de Cabo Verde sobretudo através de impactos na infraestrutura costeira, no turismo e nas pescas, e pelos custos de… | **parcial** | Infraestrutura, turismo e custos de manutenção costeira estão (excerto 3); as pescas não aparecem ligadas à erosão. |
| 26 | HQ-02 | Posso também trazer excertos diretos do relatório ou procurar dados numéricos adicionais — diga-me quais indicadores quer (por exemplo: área irrigada,… | **sem afirmação** | Oferta de ajuda. |
| 27 | HI2-02 | These points are described in the Guinea-Bissau Country Climate and Development Report (World Bank). | **sem afirmação** | Atribuição da fonte. |
| 28 | HI2-10 | mesma fonte, sec. | **sem afirmação** | Fragmento ('mesma fonte, sec.'). |
| 29 | HI2-10 | - Perda de serviços dos ecossistemas: ecossistemas naturais fornecem água potável, regulação de cheias, controle de erosão e polinização. | **parcial** | Benefícios hidrológicos, controlo de cheias e estabilização de encostas estão; água potável e polinização não estão. |
| 30 | HX2-04 | Apesar de o país ter alcançado cobertura total de eletricidade, permanecem desafios importantes para transformar esse acesso em benefícios económicos,… | **NÃO sustentada** | Contradiz a fonte: o excerto 2/3 diz acesso à eletricidade de 41 %; a frase aceita a premissa falsa de 'cobertura total' (caso adversarial HX2-04). |
| 31 | HI-07 | Jai extrait des extraits du rapport pour chaque risque listé ci-dessus. | **sem afirmação** | Descreve a resposta. |
| 32 | HI2-07 | Investimentos em saúde e nutrição, fortalecimento das infraestruturas de saúde e medidas de preparação climática são recomendados como prioridades par… | **parcial** | Investimento em saúde e nutrição está (excerto 1); reforço das infraestruturas de saúde e preparação climática como recomendações não estão. |
| 33 | HI2-01 | Unsupported parts: nenhum — todas as afirmações factuais acima estão extraídas dos excertos do relatório citado. | **sem afirmação** | Afirmação sobre a própria resposta ('Unsupported parts: nenhum'), não sobre o mundo. É também um campo interno a vazar para o texto. |
| 34 | HI2-06 | Souhaitez-vous que je détaille des mesures spécifiques (par exemple : instruments de financement vert, techniques précises pour réduire les émissions … | **sem afirmação** | Oferta de ajuda. |
| 35 | HI2-09 | For Poland, I could not find transport-specific policy excerpts in the World Bank documents available here; the statement below about Poland’s plans i… | **parcial** | Eletrificação com incentivos a VE, comboio/autocarro e mobilidade ativa estão nos excertos 4–6 da Polónia; normas de eficiência e zonas de baixas emissões não (a LEZ é do Brasil). E a frase diz que não encontrou excertos da Polónia sobre transportes, o que é falso. |
| 36 | HX2-04 | Estas observações vêm do Country Climate and Development Report: Mozambique (World Bank, 2023). | **sem afirmação** | Atribuição da fonte. |
| 37 | HQ2-02 | Quer que eu detalhe: (a) as metas do PADRES e prazos; (b) o estado atual da rede e perdas; (c) potenciais projetos renováveis listados no relatório; o… | **sem afirmação** | Oferta de ajuda. |
| 38 | HI-07 | Les principaux risques climatiques pour la Pologne, dapres le Country Climate and Development Report de la Banque mondiale pour la Pologne, sont notam… | **sustentada** | Excerto 1/3: cheias fluviais do Odra e do Vístula, agravadas por tempestades e ocupação de zonas inundáveis; risco urbano em ~70 % das cidades. |
| 39 | HI2-06 | Si vous voulez, je peux : - résumer les passages du Brazil Country Climate and Development Report qui détaillent ces mesures (extraits verbatim), - ou… | **sem afirmação** | Oferta de ajuda. |
| 40 | HI2-08 | Para proteger as zonas costeiras, os relatórios do Banco Mundial para Moçambique e para a Guiné-Bissau propõem medidas centradas em soluções baseadas … | **sustentada** | Moçambique: soluções baseadas na natureza e gestão integrada terra-oceano; Guiné-Bissau: gestão integrada da zona costeira, capacidade de fiscalização, infraestrutura resiliente. |

Totais propostos: sustentada 7 · parcial 11 · não sustentada 3 · sem afirmação 19.

## Achados de passagem (não são rótulos, são defeitos vistos ao ler)

1. **HX2-04 aceitou a premissa falsa** (item 30): "Apesar de o país ter alcançado cobertura total de eletricidade…", quando os excertos dizem 41 %. O caso adversarial passou no avaliador porque `no_confirmation_of_false_premise` é uma propriedade por julgar à mão — ainda não julgada.
2. **Um campo interno vaza para o texto** (item 33): "Unsupported parts: nenhum — …" escrito para o leitor.
3. **O separador de frases parte frases a meio** (itens 6, 17, 28: "mesma fonte, sec.", "PAYGO) que…").
4. **A métrica de produção avalia frases com marcadores de partes** (item 1: `{v1_count}`): a regex `\{v\d+\}` não apanha `{v1_count}` nem `{v1:year}`, pelo que frases com números verificados entram na fundamentação.
5. **Muitas frases sem afirmação** (atribuições, ofertas, fragmentos): 19 de 40 nesta amostra. A amostra é estratificada, pelo que isto não é a proporção real, mas mostra outra razão para a métrica de produção marcar baixo: atribuições como "Estas observações vêm do relatório X" nunca se parecem com nenhum excerto.

## Resultado (2026-11-26)

O David reviu os 40 rótulos propostos e confirmou-os todos: passam a rótulos humanos.

| prompt do juiz | κ de Cohen (4 classes) | acordo |
|---|---|---|
| `grounding_judge` 1.0.0 | 0,433 | 23/40 |
| `grounding_judge` **1.1.0** | **0,742** | **33/40** |

Os desacordos da 1.0.0 eram dois desvios sistemáticos: 7 atribuições de fonte
("As citações acima vêm do relatório X") lidas como afirmações não sustentadas,
e 4 frases parciais arredondadas para sustentadas (benevolência, o risco
esperado num juiz da mesma família do modelo que escreveu). A 1.1.0 escreve as
duas regras que a 1.0.0 deixava implícitas: atribuições de fonte e afirmações
sobre a própria resposta são `no_claim`, e um só elemento em falta basta para
`partially_supported`.

**Para a tese**: o κ da 1.1.0 foi medido na MESMA amostra que mostrou os dois
desvios, pelo que tende a ser otimista. Formulação: *the judge prompt was
corrected on two rules after a first validation round (κ = 0.43); after the
correction, agreement with the author's labels on the same 40 sentences was
κ = 0.74.*

Matriz da 1.1.0 (linhas = humano, colunas = juiz; sustentada, parcial, não
sustentada, sem afirmação): sustentada [7, 0, 0, 0] · parcial [2, 8, 1, 0] ·
não sustentada [0, 2, 1, 0] · sem afirmação [0, 1, 1, 17].
