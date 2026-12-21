# Pesquisa de literatura focada (revisão da orientadora, 2026-12)

Resposta ao comentário da orientadora no Capítulo 2: "Confirme a lacuna científica com uma pesquisa focada em
DataGemma, Data360, statistical question answering, table fact verification e numeric grounding [...] Especifique
também datas/limites da pesquisa bibliográfica e confirme a interpretação das novas fontes." Inclui também o pedido
"reforce a ligação da investigação a Risk Management".

Forma: revisão **integrativa**. A revisão narrativa do Capítulo 2 mantém-se. Este ficheiro junta-lhe uma pesquisa
documentada sobre os cinco temas pedidos e sobre Model Risk Management.

## 1. Protocolo de pesquisa

| Item | Valor |
|---|---|
| Data da pesquisa | 2026-12-17 |
| Período coberto | 2019 – 2026-12-17 (o TabFact, de 2019/2020, entra como trabalho fundador) |
| Fontes | motor de pesquisa web geral (modos normal e alargado), com cada registo confirmado na página de origem: arXiv, ACL Anthology, páginas da ICLR e NeurIPS, Federal Reserve. Sem acesso a Scopus ou Web of Science. |
| Língua | inglês |
| Revisores | um (o autor, com apoio de IA na pesquisa e na leitura); sem dupla triagem independente |

**Expressões de pesquisa usadas** (versão original de 2026-12-17; as 2, 4, 5, 6, 7 e 9 nomeavam trabalhos já
conhecidos e foram substituídas por pesquisas por tema a 2026-12-20, secção 7):

1. `DataGemma retrieval interleaved generation Data Commons statistical hallucination`
2. `"Knowing When to Ask" Bridging Large Language Models and Data Commons`
3. `statistical question answering official statistics LLM benchmark`
4. `StatQA "Are Large Language Models Good Statisticians"`
5. `TabFact table-based fact verification`
6. `Chain-of-Table evolving tables reasoning chain table understanding`
7. `numeric hallucination LLM numerical claims fact-checking QuanTemp benchmark`
8. `verifying numerical claims in LLM generated text against tables or data sources hallucination detection numbers 2024 2025`
9. `"Knowledge-Centric Hallucination Detection" RefChecker`
10. `LLM agents World Bank indicators data question answering tool calling verification`
11. `LLM chatbot sustainable development goals indicators official statistics hallucination UN data assistant evaluation`
12. `model risk management large language models SR 11-7 generative AI validation`

O Data360 não precisou de pesquisa: o repositório `github.com/worldbank/data-ai-chatbot` já tinha sido lido e medido
a 2026-12-10 (`resultados_fase7_H1.md`, secção "Comparação de arquitetura").

**Critérios de inclusão:**

- artigo revisto por pares, preprint arXiv ou documento oficial de um regulador;
- trata pelo menos um destes temas: LLMs ancorados em dados estatísticos públicos, QA sobre estatísticas, verificação
  de afirmações contra tabelas, verificação de afirmações numéricas, ou gestão de risco de modelo aplicada a IA
  generativa;
- texto, ou pelo menos o resumo, lido na fonte primária.

**Critérios de exclusão:**

- blogs de fornecedores e de consultoras (por exemplo, páginas comerciais sobre "SR 11-7 para LLMs");
- registos vistos só através de agregadores, sem leitura da fonte;
- benchmarks de estatística geral sem dados oficiais (StatEval, StatABench, SleuthBench);
- trabalhos já citados no Capítulo 2: Self-RAG, FinQA, PAL, ALCE, CRITIC, Toolformer, ReAct, ChatClimate,
  ChatNetZero, RAGAS, Adaptive-RAG, revisão sobre autocorreção, Tool receipts, Aggregate confusion.

**Limites declarados:**

- Não é uma revisão sistemática: não há protocolo registado nem dupla triagem, e não se contou o total de registos
  vistos, por isso não há fluxograma PRISMA.
- Sete das dezoito fontes são preprints arXiv sem revisão por pares (quatro de 2026-12-17 e três da repetição de
  2026-12-20). Estão assinaladas nas tabelas das secções 2 e 6.
- Um motor de pesquisa geral não garante cobertura completa. A ausência de um trabalho nesta pesquisa não prova que
  ele não existe; o argumento da lacuna está formulado com isso em conta (secção 4).

## 2. Fontes incluídas e interpretação confirmada

Na coluna "Leitura", **texto** quer dizer que se leu o corpo do artigo nas secções relevantes; **resumo** quer dizer
que se leu só o resumo.

| # | Referência (APA 7) | Tipo | Leitura | O que diz, confirmado na fonte | Onde entra |
|---|---|---|---|---|---|
| 1 | Radhakrishnan, P., Chen, J., Xu, B., Ramaswami, P., Pho, H., Olmos, A., Manyika, J., & Guha, R. V. (2024). *Knowing when to ask: Bridging large language models and data* (arXiv:2409.13741). | preprint (Google) | texto | DataGemma. O RIG treina o Gemma para emitir consultas ao Data Commons no meio do texto; o RAG busca as tabelas antes de gerar. A avaliação é humana, em 101 perguntas. No RIG, os números certos passam de 5–17 % para cerca de 58 %. No RAG, os números citados estão certos em 99 % dos casos, mas as inferências feitas a partir deles estão erradas em 6–20 %. | H1 (C0→C1 e o erro nas contas); posicionamento |
| 2 | World Bank. (n.d.-b). *Data360 Chat* [Software]. GitHub. https://github.com/worldbank/data-ai-chatbot | software oficial | código (2026-12-10) | Um LLM chama o MCP do Data360, e cada número recebe o selo "Verified" se coincide com um resultado de ferramenta ou "Unverified" se não coincide. Há três ferramentas de cálculo, mas é o modelo que escolhe se as usa. Não há recuperação de documentos nem avaliação publicada. | H1b (a mesma arquitetura que o C1/sem_sandbox), H2 |
| 3 | Ferguson, N., Bundy, A., & Nuamah, K. (2026). *Exploring the meta-level reasoning of large language models via a tool-based multi-hop tabular question answering task* (arXiv:2601.07696). | preprint | texto | 20 modelos de pergunta sobre indicadores do Banco Mundial, guardados em CSV locais, com 7 ferramentas de recuperação e 13 aritméticas; 8 modelos abertos e pequenos (o maior comercial é o GPT-4.1 Mini). A exatidão fica entre 0,6 e 0,8. Só com ferramentas de dados, e as contas "manually", a exatidão cai; no Qwen 3 32B cai 10 pontos (Fig. 2b). "We did not observe hallucination data values". Não verifica os números da resposta nem a sua proveniência. | H1b: o resultado mais próximo, e concordante |
| 4 | Lageweg, L., Goes, K., van den Broek, T., Pijpers, F., Groth, P., & Kalo, J.-C. (2026). *A text-to-SQL benchmark for official statistics* (arXiv:2611.32646). | preprint (Univ. Amsterdam + Statistics Netherlands) | texto | LOCuST: cerca de 2 500 perguntas sobre mais de 2 000 tabelas do CBS, em inglês e neerlandês. Os LLMs têm dificuldade em escrever SQL que responda bem; de ponta a ponta, a exatidão de execução fica em 0,10 (inglês) e 0,05 (neerlandês), e nenhum modelo passa de 16 % de respostas totalmente certas. Mede a geração de SQL, não a verificação dos números. | H1 (motivação: QA sobre estatística oficial é difícil) |
| 5 | Zhu, Y., Du, S., Li, B., Luo, Y., & Tang, N. (2024). Are large language models good statisticians? *Advances in Neural Information Processing Systems 37* (Datasets and Benchmarks Track). | conferência | resumo | StatQA: 11 623 exemplos sobre escolher o teste de hipóteses certo. O melhor modelo, o GPT-4o, acerta 64,83 %. | fronteira: "statistical QA" neste sentido é outra tarefa (método estatístico, não valores oficiais) |
| 6 | Chen, W., Wang, H., Chen, J., Zhang, Y., Wang, H., Li, S., Zhou, X., & Wang, W. Y. (2020). TabFact: A large-scale dataset for table-based fact verification. *ICLR 2020*. | conferência | resumo | 118 mil afirmações sobre 16 mil tabelas da Wikipédia, classificadas como sustentadas ou refutadas. O desafio combina raciocínio linguístico e simbólico. | H2 (a verificação contra tabelas como tarefa de classificação) |
| 7 | Wang, Z., Zhang, H., Li, C.-L., Eisenschlos, J. M., Perot, V., Wang, Z., Miculicich, L., Fujii, Y., Shang, J., Lee, C.-Y., & Pfister, T. (2024). Chain-of-Table: Evolving tables in the reasoning chain for table understanding. *ICLR 2024*. | conferência | resumo | O LLM escolhe operações sobre a tabela e é o programa que as executa. Atinge o estado da arte no TabFact e no WikiTQ. | H1b (execução programática em vez de conta de cabeça) |
| 8 | Venktesh, V., Anand, A., Anand, A., & Setty, V. (2024). QuanTemp: A real-world open-domain benchmark for fact-checking numerical claims. *SIGIR 2024*, 650–660. https://doi.org/10.1145/3626772.3657874 | conferência | resumo | Afirmações numéricas reais, comparativas, estatísticas, de intervalo e temporais, recolhidas de verificadores profissionais. O melhor baseline tem macro-F1 de 58,32. | H2 (verificar números é difícil, mesmo com evidência) |
| 9 | Hu, X., Ru, D., Qiu, L., Guo, Q., Zhang, T., Xu, Y., Luo, Y., Liu, P., Zhang, Z., & Zhang, Y. (2024). Knowledge-centric hallucination detection. *EMNLP 2024*, 6953–6975. | conferência | resumo | RefChecker: extrai triplos de afirmações e verifica cada um contra uma referência; 11 mil triplos anotados. | H2 (unidade de verificação ao nível da afirmação; aqui a unidade é a citação indicador–país–ano) |
| 10 | Guo, D., Wu, J., & Yiu, S. M. (2026). FinGround: Detecting and grounding financial hallucinations via atomic claim verification. *ACL 2026 Industry Track*. (arXiv:2604.23588) | conferência | texto | Extrai de cada afirmação numérica o valor, a unidade, o período e a entidade, e compara-os com as células da tabela; volta a calcular os valores derivados com tolerância de ±0,5 %. Reescreve as afirmações contraditas com citação. O F1 nas numéricas é 88,1 %, o mais baixo dos seis tipos. A deteção é feita por um classificador LLM (GPT-4o destilado num modelo de 8B). Só filings da SEC, em inglês. | **H2: o trabalho mais próximo**; a diferença está na secção 4 |
| 11 | Board of Governors of the Federal Reserve System, Office of the Comptroller of the Currency, & Federal Deposit Insurance Corporation. (2026). *Revised guidance on model risk management* (SR 26-2). | regulador | texto | Substitui a SR 11-7 (2011). Elementos: validação, outcomes analysis, monitorização contínua e "effective challenge". Nota 3: "Generative AI and agentic AI models are novel and rapidly evolving. As such, they are not within the scope of this guidance." | Model Risk Management (secção 3) |
| 12 | Bhattacharyya, A., Yu, Y., Yang, H., Singh, R., Joshi, T., Chen, J., & Yalavarthy, K. (2025). *Model risk management for generative AI in financial institutions* (arXiv:2503.15668). | preprint (Wells Fargo) | texto | Organiza a validação da IA generativa pelos três pilares da SR 11-7: conceptual soundness, outcome analysis e ongoing monitoring. Sobre a alucinação: "the generation captures the trend but grossly misinterprets the details especially where financial numbers are involved". | Model Risk Management (secção 3) |

## 3. Ligação a Risk Management

A SR 26-2, que desde abril de 2026 substitui a SR 11-7, deixa a IA generativa e agêntica **explicitamente fora do
âmbito** (nota 3). Pede apenas que as práticas gerais de governação guiem os controlos. Ou seja: hoje não há
orientação de supervisão específica sobre como validar um sistema como o ESG-GPT. Bhattacharyya et al. (2025), da Wells Fargo, dizem o
mesmo do lado da indústria: a alucinação, sobretudo nos números, é o risco novo, e validam-na pelos mesmos três
pilares.

A tese pode ligar-se a isto em três pontos, cada um um elemento da SR 26-2 aplicado a um sistema agêntico:

- **Outcomes analysis.** A escada C0→C3 (H1) e os defeitos injetados (H2) comparam as saídas do sistema com uma
  verdade conhecida.
- **Controlos automáticos de saída.** O verificador e as recusas do servidor conferem cada número contra a fonte
  antes de a resposta sair. São um controlo de saída, não um substituto da validação humana.
- **Ongoing monitoring.** A deriva dos dados medida em dezembro de 2026, em que o Banco Mundial reviu quatro casos
  entre corridas, mostra porque a validação tem de ser repetida e porque cada resposta leva o `data_snapshot_id`.

Esta é a ligação a usar nas keywords "Model Risk Management" e "Hallucination Mitigation".

## 4. A lacuna, depois da pesquisa

**O que a pesquisa encontrou e que estreita a lacuna:**

- **Ancorar LLMs em estatística pública não é novo.** Já foi feito pelo DataGemma (Data Commons), pelo Data360 Chat
  (Banco Mundial) e por Ferguson et al. (indicadores do Banco Mundial).
- **Os LLMs erram contas mesmo com os dados certos.** Ferguson et al. (2026) mostram-no com uma ablação das
  ferramentas aritméticas, e o DataGemma com 6–20 % de inferências erradas. **A H1b confirma este resultado num
  segundo sistema; não é a primeira a mostrá-lo.**
- **Detetar e corrigir números contra tabelas também já existe.** O FinGround (2026) fá-lo em finanças, com
  comparação exata e tolerância de ±0,5 % nos valores derivados.

**O que nenhuma das fontes encontradas faz em conjunto, e por isso continua a ser a contribuição:**

1. **Verificação determinística no servidor, sem LLM no circuito de deteção.** No FinGround e no RefChecker quem
   deteta é um LLM. No DataGemma a avaliação é humana. No Data360 há um selo, mas nenhuma correção.
2. **Correção referencial.** Verificar não só o valor, mas se a citação aponta para o ponto de dados certo
   (indicador, país e ano pedidos). Medida com defeitos injetados e com a taxa de falsos positivos em respostas
   corretas (H2a/H2b).
3. **Uma escada que isola cada peça.** Dados, depois cálculo determinístico, depois verificador, no mesmo modelo, nas
   mesmas perguntas e com a mesma política de recuperação (H1). Ferguson et al. isolam só as ferramentas aritméticas,
   e sem verificação.
4. **O domínio ESG soberano**, com dados e documentos qualitativos (CCDRs) no mesmo sistema (H3). Nenhuma fonte
   encontrada combina os dois.

**Revisto depois da repetição de 2026-12-20 (secção 6).** Os pontos 1 e 2 deixaram de estar vazios: o NumTrace e o
Alfaqeeh et al. medem o erro referencial ("número certo, ponto de dados errado"), o Alfaqeeh et al. com um verificador
determinístico, e o EG-VAR garante por prova formal que uma afirmação verificada descende de uma chamada de ferramenta.
Todos auditam DEPOIS de a resposta estar escrita, ou exigem provas em Lean. A formulação passou a ser: "não se
identificou estudo em que o servidor insere cada número a partir de uma morada citada enquanto a resposta é produzida e
o verifica de forma determinística, nem que meça, injetando defeitos, quanto essa verificação apanha quando um valor
certo é citado para o indicador, país ou ano errados; nem estudo que isole dados, cálculo e verificação numa escada
controlada sobre dados ESG soberanos." 

## 5. Estado

- Os números do FinGround, do LOCuST, do Ferguson et al. e do Bhattacharyya et al. foram confirmados no PDF a
  2026-12-17.
- As 12 referências estão em `cap2_referencias_zotero.json` (CSL-JSON, importável no Zotero).
- O TabFact, o Chain-of-Table, o QuanTemp, o RefChecker e o StatQA foram lidos só no resumo. Chega para a frase de
  enquadramento com que entram na tese, mas não para os citar com mais pormenor.

## 6. Repetição em bases académicas (2026-12-20)

As mesmas 12 expressões foram corridas no **Google Scholar** (pelo autor, num browser; 2 primeiras páginas, filtro
2019–2026, por relevância), e no **OpenAlex** (API, 25 primeiros por relevância). O **Semantic Scholar** também foi
tentado, mas limitou metade dos pedidos e não trouxe nenhuma fonte que as outras duas não tivessem; por isso não é
declarado na tese. Resultados brutos em `scratchpad/busca/resultados.json` (não versionado).

Fontes novas retidas (6):

| # | Referência | Tipo | Leitura | O que faz | Onde entra |
|---|---|---|---|---|---|
| 13 | Zhu, T., White, M., Liu, X., & Liu, X.-Y. (2026). *NumTrace* (arXiv:2610.34887). | preprint | resumo | Veredictos separados de valor e de ligação (entidade, período, conta) para cada número de agentes financeiros; "right number, wrong account" é 67,5–81,8 % das afirmações falhadas. | H2: confirma o modo de falha referencial |
| 14 | Alfaqeeh, M., et al. (2026). *Beyond fabrication: Misattributed numbers in papers written by AI research agents* (arXiv:2610.38691). | preprint | resumo | ~4 em 5 números sem suporte são valores reais da experiência/corrida errada; verificador determinístico do contexto, >90 % de precisão. | H2 e verificador v2 |
| 15 | Ren, J. (2026). *Evidence-grounded verified agentic reasoning … tool-attested kernel proofs* (arXiv:2607.12650). | preprint | resumo | EG-VAR: o núcleo Lean só aceita como verificado o que descende de uma chamada de ferramenta atestada; 120/120 num subconjunto do TableBench. | ponto 1 da lacuna |
| 16 | Aly, R., & Vlachos, A. (2024). TabVer. *TACL, 12*, 1648–1671. | revista | resumo | Verificação de afirmações contra tabelas com aritmética executada e prova em lógica natural. | H2 (verificação determinística contra tabelas) |
| 17 | Kouwenhoven, J. P. M., Lageweg, L., & Kruit, B. (2024). *ECAI 2024*, 4586–4593. | conferência | resumo | QA sobre a estatística oficial do CBS: o LLM gera uma consulta simbólica e o valor vem da base de dados. | H1 (o número vem dos dados) |
| 18 | Maheshwari, A. (2026). *The Journal of Risk Model Validation*. | revista | resumo | Validação de IA generativa segundo SR 11-7, SS1/23 e Basileia; caso de sanctions screening com LLM. | Model Risk Management |

O NumTrace e o Alfaqeeh et al. vieram do OpenAlex (pesquisa 7); o Scholar não os mostrou nas duas primeiras páginas.
O TabVer veio do Scholar (pesquisa 5). **O EG-VAR não veio de nenhuma das 12 pesquisas**: apareceu ao confirmar o
registo do TabVer no OpenAlex, e a tese declara-o assim (Apêndice B).
Dois resultados do Scholar ficaram por ler (Cloudflare): Lageweg & Smit (UNECE, 2025) e Bamil et al. (TechRxiv, 2026).

## 7. Pesquisas por tema no lugar das pesquisas por título (2026-12-20)

Seis das doze pesquisas originais (2, 4, 5, 6, 7, 9) nomeavam um artigo ou benchmark que já conhecíamos. Por isso só
podiam encontrar o que já se sabia que existia, e não serviam para confirmar a lacuna. Foram substituídas por
pesquisas por conceito, corridas só no **OpenAlex** (API, 25 primeiros por relevância, 2019 a 2026-12-20). Os resultados
brutos ficaram em `scratchpad/busca2/resultados.json`.

| # | Pesquisa por tema |
|---|---|
| 2 | `large language models grounded in public statistical data` |
| 4 | `question answering over official statistics large language models` |
| 5 | `table fact verification claims against structured data` |
| 6 | `table reasoning large language models` |
| 7 | `numerical claim verification fact-checking language models` |
| 9 | `hallucination detection numerical values reference data language models` |

**Os trabalhos já conhecidos voltaram a aparecer sozinhos:** DataGemma (pesquisa 2, posição 9), TabFact (5, posição 3),
QuanTemp (7, posição 1), RefChecker (9, posições 9 e 12), Kouwenhoven et al. (4, posição 1). O StatQA e o Chain-of-Table
não apareceram nos 25 primeiros. No Apêndice B estes seis ficam numa lista à parte, como registos conhecidos
confirmados na fonte. A pesquisa 2 é demasiado genérica e devolve sobretudo surveys de LLMs.

**Novas fontes retidas (todas com revisão por pares, confirmadas na ACL Anthology e nos proceedings da LREC):**

| Referência | Leitura | O que diz | Onde entra |
|---|---|---|---|
| Theologitis, M., Dammu, P. P. S., Shah, C., & Suciu, D. (2026). ClaimDB. *ACL 2026*, 34428–34451. | resumo | Verificação de afirmações contra composições de milhões de registos em 80 bases de dados reais; mais de metade dos 30 LLMs fica abaixo de 55 %; os modelos falham em abster-se. | Cap. 2, verificação contra tabelas; lacuna |
| Strong, M., & Vlachos, A. (2025). TSVer. *EMNLP 2025*, 29906–29926. | resumo | 287 afirmações reais contra 400 séries temporais; o Gemini-2.5-Pro chega a 63,37 de exatidão. | idem |
| Devasier, J., Putta, A. R., Wang, Q., Moses, A., & Li, C. (2026). Frame-guided synthetic claim generation… *LREC 2026*, 1721–1731. | resumo | 78 503 afirmações sintéticas sobre 434 tabelas da OECD (média de mais de 500 mil linhas); o gargalo é encontrar os dados certos. | idem; próximo do erro referencial da H2 |

Ficaram de fora: Thucy (preprint dos mesmos autores do ClaimDB), Think Right, Not More (afirmações da web, sem dados
oficiais), JT-DA (análise de dados geral).

**Veredicto:** a lacuna mantém-se. As três fontes verificam afirmações externas depois de escritas. Nenhuma insere os
números a partir de um endereço citado enquanto a resposta é produzida, nem mede a deteção de valores certos citados
para o indicador, país ou ano errados. Agora são 21 fontes retidas, das quais 7 são preprints.

## 8. O que a tese declara (2026-12-20)

A tese declara só o OpenAlex (as 12 pesquisas) e a pesquisa web geral (pesquisas 1, 3, 8, 10, 11 e 12). O Google
Scholar foi usado na repetição de 2026-12-20 mas não é declarado, porque os seus resultados não são reprodutíveis
(Gusenbauer & Haddaway, 2020). Nas pesquisas que ficaram, não trouxe nenhuma fonte única. O TabVer, que veio do Scholar
por uma pesquisa por título entretanto retirada, e o EG-VAR ficam declarados como "found outside these queries".

## 9. Pesquisa web para as seis pesquisas por tema (2026-12-20)

As pesquisas 2, 4, 5, 6, 7 e 9 foram também corridas na pesquisa web geral, para que as 12 tenham as mesmas duas
fontes. Voltaram a aparecer DataGemma, Kouwenhoven et al., TabFact, TabVer, Devasier et al., QuanTemp e Think Right.
Apareceram de novo FAITH (arXiv 2508.05201, alucinação tabular em relatórios financeiros), o StatGPT do FMI (documento
institucional, 79 % de exatidão sobre estatística oficial) e NumTemp. Nenhuma insere números a partir de um endereço
citado nem mede erros referenciais por injeção de defeitos; não foram retidas. A lacuna mantém-se.
No Apêndice B as 12 pesquisas passaram para a Tabela B.1 (pesquisa, tema).

## 10. Pesquisas reescritas em linguagem natural (2026-12-20)

As 12 pesquisas foram reescritas como alguém as escreveria numa caixa de pesquisa e corridas no OpenAlex e na web
(resultados brutos em `scratchpad/busca3/resultados.json`). Esta é a versão final na Tabela B.1:

1. `language models that answer with data from statistical databases`
2. `grounding language models in public statistics`
3. `answering questions about official statistics with language models`
4. `language models querying official statistics databases`
5. `checking claims against tables`
6. `reasoning over tables with language models`
7. `fact-checking numerical claims`
8. `verifying numbers in language model answers against source data`
9. `detecting hallucinated numbers in language model outputs`
10. `language model agents using World Bank data`
11. `chatbots for sustainable development indicators`
12. `model risk management for generative AI`

As pesquisas naturais trazem mais ruído no OpenAlex (1, 2, 8, 9 e 11 quase só devolvem trabalhos irrelevantes).
Reapareceram Kouwenhoven, LOCuST, Devasier, ClaimDB, TSVer, QuanTemp, Bhattacharyya, DataGemma e o Data360.
NumTrace, Alfaqeeh, Ferguson, FinGround, SR 26-2, Maheshwari e TabVer vieram das versões anteriores; o Apêndice B
declara que "some retained records were found with earlier wordings or while confirming other records".

**Nova fonte retida, e importante:** Solatorio, A. V. (2025). *Proof-Carrying Numbers (PCN)* (arXiv:2509.06902),
do Development Data Group do Banco Mundial (pesquisa 8, web). Texto lido. Cada afirmação é
⟨claim id, indicator, entity, time, valor, unidade, metadados⟩; o modelo escreve `<claim id="…">valor</claim>` e o
renderizador marca o número como verificado só se coincide com a afirmação (exato, arredondado, tolerância). É o
protocolo por trás do selo "Verified" do Data360 (anexo do artigo: servidor MCP do Data360). Diferenças em relação ao
ESG-GPT: (1) no PCN o modelo escreve o número e o renderizador confere-o; no ESG-GPT o modelo só escreve o endereço e o
servidor insere o valor; (2) o PCN verifica o número contra a afirmação citada, não se a afirmação é a que a pergunta
pedia, por isso um valor certo citado para o país errado sai "verified" (é o erro referencial da H2); (3) não tem
avaliação empírica ("further empirical work is needed"); (4) valores derivados ficam para trabalho futuro. Procurei
uma avaliação posterior e não encontrei.

Vistos e não retidos: StatCheck (Balalau et al., 2022, demo; verifica afirmações dos media contra o INSEE, depois de
escritas), Scrutinizer (2020), GECKO (CBS, CEUR 2024), NaijaFacts (arXiv 2026), IMF StatGPT, artigos de MRM em revistas
de qualidade duvidosa, SSRN sem resumo e uma página de fornecedor (Mickai).

**Veredicto:** a lacuna mantém-se, mas a formulação depende agora da diferença em relação ao PCN: inserção pelo
servidor em vez de verificação do número escrito, verificação referencial, e medição empírica por injeção de defeitos.
Agora são 22 fontes retidas, das quais 8 são preprints.

**Confirmação no código (2026-12-20):** o Data360 Chat (`worldbank/data-ai-chatbot`, commit 43edb07) usa o PCN. O
README chama-lhe "reference implementation for MCP + PCN integration". O frontend usa `@pcn-js/core`, `@pcn-js/ui` e
`@pcn-js/data360`. O servidor `worldbank/data360-mcp` (commit 355e8a7) preserva um `claim_id` por valor
(`mcp_server/tools.py`), e o prompt manda o modelo escrever `<claim id="short-id">...</claim>` quando
`include_claim_tags` está ativo (`mcp_server/prompts.py`). O selo "Verified"/"Unverified" da secção 2 (linha 2) é o PCN.
A tese diz "PCN, which the Data360 MCP server implements (World Bank, n.d.-c)".

**Nota (2026-12-21).** Kouwenhoven et al. (2024) saiu da tese: no Cap. 2 repetia o LOCuST (gerar uma consulta à base estatística), só que para um único valor. A referência saiu também da lista bibliográfica.
Agora são 21 fontes retidas na tese, das quais 8 são preprints (o Cap. 2 diz "eight of the twenty-one sources it added").

**Nota (2026-12-21, tarde).** TabVer (Aly & Vlachos, 2024) e EG-VAR (Ren, 2026) saíram da tese: o parágrafo do verificador no Cap. 2 passou a organizar-se pelo que cada verificador confere (fidelidade, referência), e nenhum dos dois era necessário para esse argumento. As referências saíram da lista bibliográfica, e o Apêndice B deixou de dizer que houve registos encontrados "while confirming other records" (era o caso do EG-VAR).
Agora são 19 fontes retidas na tese, das quais 7 são preprints (o Cap. 2 diz "seven of the nineteen sources it added").
