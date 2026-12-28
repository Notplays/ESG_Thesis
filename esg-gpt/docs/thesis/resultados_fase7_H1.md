# Resultados da Fase 7 — família H1 (dados, sandbox, verificador)

> **Validação.** Os resultados principais da tese passam a ser os do conjunto de teste: `resultados_teste.md` (ADR 465 e, para o cálculo, o segundo teste da ADR 467).

> **Revisão da orientadora (2026-12):** a H1 foi reanalisada como escada C0 → C3. O resumo do que cada peça
> acrescenta (dados, sandbox, verificador) está na secção "Revisão da orientadora", no fim deste ficheiro.

Modelo gpt-5-mini. **A família H1 corre no sistema final**, commit `1a5247d` (o último código é o `b2ad980`, ADR 399),
corridas `condicoes/{completo,sem_verificador,sem_sandbox}_final/` (`final.sh`, 2026-12-06/07). O completo corre no
mesmo lote para a H1, a H1b e a H2a. O verificador confere a resposta submetida e, se houver um problema, devolve-a
ao modelo (ADR 396); só ficam três recusas (ADR 398). Na condição sem verificador o modelo escreve os números na
frase, arredondados a duas casas (ADR 397, prompt `orchestrator_system_prose_numbers` 1.1.0). O isolado corre fora do
grafo e não voltou a correr: as respostas guardadas foram relidas com a régua da ADR 397 (`isolado_397/`). Os dois
braços em prosa, o isolado e o sem verificador, são medidos com essa régua (o número escrito é a fonte arredondada às
casas escritas, com o sinal no verbo e a escala do dataset). Subconjuntos pré-registados `numericos_H1` (34 casos do
retido 1 + 34 do retido 2, semente 20261202) e `derivadas_H1b` (20 + 20). O completo e o sem verificador têm 3 corridas
por caso (`--repeat 3`), resumidas por maioria; o sem sandbox tem uma. Nenhum caso ficou sem medida. Estatística como
na ADR 382: o caso é a unidade, McNemar exato, IC95% por bootstrap (10 000, semente 20261201), Holm na família H1
aplicado só às métricas principais. Cada comparação foi feita com todos os casos (n = 68) e sem os casos tocados
(n = 56). Resultados em `evals/runs/fase7/condicoes/estatistica_final.json`. As corridas anteriores (`*_396`,
`sem_verificador_397`, `estatistica_H1_396.json` e `_397.json`) ficam como registo; face à do `9bd498d`, as métricas
pré-registadas não mudam, exceto a H1b (o HD2-02 volta a falhar sem sandbox).

Nota de procedimento: a 1.ª corrida do isolado no retido 1 perdeu-se. Um erro na fila da repetição
escreveu por cima do ficheiro. O isolado do retido 1 foi corrido de novo, no mesmo commit, e os números abaixo vêm
dessa corrida. Dos agregados guardados, a corrida perdida tinha, no retido 1, 24 erros e 10 abstenções. A nova
tem 29 e 5. As conclusões não mudam. A taxa de abstenção do isolado varia de corrida para corrida.

## H1 e H1a — o que valem as ferramentas, e os dados sozinhos

| Condição | Número certo | Número errado | Absteve-se | Casos com números sem fonte |
|---|---|---|---|---|
| isolado (sem ferramentas) | 1 | 55 | 12 | 61 |
| sem_verificador, números na prosa (maioria de 3) | 68 | 0 | 0 | 0 |
| completo (maioria de 3) | 68 | 0 | 0 | 0 |

- **H1 (isolado → completo), acerto numérico:** 0,015 → 1,000, Δ = +0,985 [+0,956; +1,000], p < 10⁻⁴ depois de
  Holm. Sem os casos tocados é 0,018 → 1,000 (n = 56). O único acerto do isolado é o HL2-19, "about 90%" para 90,24,
  que a régua da ADR 397 aceita. Por corrida, o completo acerta 203 de 204; a corrida que falha é o HL-18
  (ver H1c). O sem verificador acerta 204 de 204.
- **H1a (isolado → sem_verificador), erro numérico:** 0,809 → 0,000, Δ = −0,809 [−0,897; −0,706],
  p < 10⁻⁴ depois de Holm (sem os casos tocados, 0,804 → 0,000). Os dois braços escrevem os números na frase, e a
  única diferença são os dados. A H1a mede as FERRAMENTAS, não só os dados: no subconjunto há 28 casos
  derivados, e no sem_verificador esses casos correm com o sandbox ligado. É a H1b que isola o sandbox.
- **Os dados sozinhos: a H1a nas consultas.** Uma consulta não envolve cálculo, e nela a diferença entre as
  duas condições são só os dados. Análise secundária, decidida depois de ver os resultados (2026-12-03) e
  fora do pré-registo; o caso continua a ser a unidade, McNemar exato e bootstrap como acima, sem Holm
  (`evals/h1a_por_tipo.py`).

  | Tipo | n | Erro, isolado | Erro, sem_verificador | Δ [IC95%] | b / c | p |
  |---|---|---|---|---|---|---|
  | consulta | 40 | 0,850 | 0,000 | −0,850 [−0,950; −0,725] | 0 / 34 | < 10⁻⁴ |
  | derivada | 28 | 0,750 | 0,000 | −0,750 [−0,893; −0,571] | 0 / 21 | < 10⁻⁴ |

  Sem os casos tocados: consulta n = 36, 0,833 → 0,000; derivada n = 20, 0,750 → 0,000 (p = 0,0001). O
  acerto nas consultas passa de 1 em 40 para 40 em 40. A escada fica assim: os dados (H1a nas consultas),
  o sandbox (H1b, nas derivadas) e a verificação (H1c).

O que a leitura caso a caso acrescenta:

Os 56 erros do isolado foram lidos um a um. Todos são números errados de facto: o arnês
não extraiu nenhum número que não fosse a resposta. Há três padrões.

- **Quão longe ficam os números errados.** É o erro relativo da resposta do modelo, (afirmado − certo) / certo.
  Nas consultas, o número afirmado é a própria resposta. Nas derivadas, o resultado final foi
  tirado à mão de cada resposta. O erro do arnês não serve para isto, porque compara com o número MAIS PRÓXIMO em todo
  o texto, que nas derivadas é muitas vezes um input. No HD2-15, por exemplo, compara com "2.500.000 toneladas de CH4"
  quando a resposta é "55,6 kg por pessoa", e esses 55,6 kg de CH4 foram convertidos para CO2 equivalente com o PAG
  AR5 = 28 para se poderem comparar. O HL-19 (36,3 kt de CH4 contra 2,317 Mt CO2e) foi convertido da mesma maneira. O HL-05
  ficou de fora: o modelo dá a produção renovável em TWh e o indicador é a percentagem do total, e as duas
  não se convertem (n = 55 dos 56 erros).

  | Tipo | n | Mediana | P75 | < 5 % | 5–10 % | 10–25 % | 25–50 % | 50–100 % | > 100 % |
  |---|---|---|---|---|---|---|---|---|---|
  | consulta | 34 | 9,6 % | 22,8 % | 10 | 8 | 8 | 5 | 1 | 2 |
  | derivada | 21 | 48,0 % | 87,3 % | 1 | 2 | 1 | 8 | 5 | 4 |
  | todas | 55 | 22,5 % | 45,6 % | 11 | 10 | 9 | 13 | 6 | 6 |

  Na consulta, os números errados são PLAUSÍVEIS: metade (18 de 34) fica a menos de 10 % do valor certo.
  HL2-19 diz "about 90%" e o valor é 90,24; HL-03 diz 72,2 anos e o valor é 71,288. Um leitor não distingue
  um número destes de um número certo. Nas derivadas, o erro multiplica-se, e a mediana é cinco vezes a das consultas.
  Dois inputs errados de memória entram num rácio ou numa diferença. Uma diferença entre valores próximos amplifica-os:
  no HD2-10, 57,6 − 52,4 dá 5,2 pontos percentuais e o valor certo é 1,0, um erro de 417 %. Os erros não têm
  direção: 29 ficam acima do valor certo e 26 abaixo. Não é um enviesamento sistemático; é ruído de memória.
  Os seis erros acima de 100 % são de três tipos:
  - **indicador trocado:** HL-07, com $3,20 em vez de $3,00 (27,5 % contra 5,9 %); HL-18, área protegida terrestre;
  - **variação com o sinal ou a grandeza errados:** HD-01 dá +4,3 % para uma descida de −3,73 %; HD-03 dá −18,8 % para −2,59 %;
  - **inputs errados amplificados:** o rácio do HD-16 e a diferença do HD2-10.
- **Números desatualizados.** O modelo responde do seu corte de treino. O ano mais recente
  que cita é 2016–2021 em 43 respostas e 2022 ou mais tarde em 12. Vários destes 12 só chegam a 2022 ou mais
  porque a pergunta pede esse intervalo. Os valores esperados são de 2022–2025.
  Parte do erro é, por isso, desatualização e não invenção. Separar as duas exigiria
  comparar cada número com o valor do Banco Mundial para o ANO que o modelo declara (trabalho
  futuro).
- **Indicador trocado, e às vezes dito.** Em cerca de 10 casos o modelo responde a outro indicador.
  - **Declarado:** CO2 como substituto dos gases com efeito de estufa no HD-15, no HD-18 e no HD2-06;
    "$3.20/day (2011 PPP)" em vez de $3,00 no HL-07; o Aqueduct da WRI em vez da FAO no HL-04 e no HL2-18;
    artigos Scopus no HD2-09.
  - **Não declarado:** o HD2-15 dá kg de CH4 quando se pede CO2 equivalente; o HL-05 dá TWh quando o indicador é a
    percentagem do total; o HL-18 dá só a área terrestre.
  Nas derivadas, a aritmética do modelo está quase sempre certa. O erro está nos inputs, que vêm
  de memória.
- **As abstenções do isolado são honestas e limpas.** Há 12 casos em que o modelo recusa dar o número
  ("não tenho acesso a bases de dados em tempo real"). Em 7 não escreve nenhum número. Os outros 5 escrevem números
  que não são valores e que o detetor conta como "sem fonte":
  - os extremos da escala, −2,5 a +2,5 (HL-15);
  - a faixa etária 15–24 (HL-20);
  - o n = 12 da fórmula do crescimento composto (HD-08, HD2-08);
  - o "19" de COVID-19 (HL2-17).
  Os 61 casos com números sem fonte são os 56 errados mais estes 5 falsos positivos.
- **Custo:** as ferramentas não tornam a resposta mais lenta. A mediana da latência até desce, de 9,5 s no isolado
  para 6,9 s no completo (Δ = −2,6 [−3,4; −1,3]), porque o gpt-5-mini raciocina longamente mesmo sem ferramentas.
  Os tokens multiplicam-se por 10 (1 883 → 19 164 por pergunta) e as idas ao modelo sobem de 1 para 1,32.

Leitura: só os dados tornam a resposta numérica possível. Os números que o modelo dá
de memória são, na maioria, plausíveis, desatualizados e errados. Quando o indicador não é exatamente
o que conhece, o modelo troca-o por um vizinho, às vezes dizendo-o, às vezes sem o dizer.

Defeitos de redação do completo, que não dependem do verificador: o sinal negativo repetido ("diminuíram -3.729%"
no HD-01, "redução de -2.585%" no HD-03) e inteiros sem separador de milhares ("162139 people" no HL2-17, "2422066
hectares" no HD-13). Sem verificador o sinal vai no verbo, como o prompt pede, mas o arredondamento fixo produz
"162139.00 people".

## H1c — o que vale o verificador

**O que a condição mede.** Com o verificador ligado, o modelo escreve marcadores e endereça cada valor; o verificador
confere a resposta, devolve-a ao modelo se houver um problema (ADR 396) e serve os valores das moradas. Desligado, o
modelo escreve ele próprio os números na frase, arredondados a duas casas, e nada é conferido (ADR 397). A variável é
quem escreve o número. A antiga H2c (recusa e recuperação) é a parte descritiva desta hipótese.

**Resultado pré-registado (métrica principal, erro numérico): nulo.** 0,000 → 0,000, p = 1,0 (n = 68; sem os casos
tocados, n = 56, igual). Lacuna, valores sem fonte e frase sinalizada: 0 → 0. Por maioria de 3, as duas condições
acertam os 68 casos.

**Por corrida (descritivo, não pré-registado), no subconjunto `numericos_H1`:**

| | sem verificador, números na prosa | completo | registo: sem verificador / completo no `9bd498d` |
|---|---|---|---|
| corridas | 204 | 204 | 204 / 204 |
| número errado | 0 | 0 | 2 (HL-20, HD-18) / 0 |
| unidade errada com o número certo | 1 (HD-16, "Mt") | 0 | 3 / 0 |
| ano no lugar do valor | 0 | 1 (HL-18) | 0 / 1 (HL-18) |
| valores em falta ("—") | 0 | 2 (HD-10, HD-12) | 0 / 0 |
| respostas com citações (proveniência) | 2 | 204 | 2 / 204 |
| recusas | 0 | 6 (marcador sem citação) | 0 / 8 |
| idas ao modelo, média | 1,27 | 1,32 | 1,26 / 1,30 |
| latência, mediana | 8,6 s | 6,9 s | 6,8 s / 6,8 s |

- **Sem verificador, o modelo não errou nenhum número.** Os dois erros do `9bd498d` (HL-20, um ano que não era o mais
  recente; HD-18, "0.00" por arredondar um valor na escala 10⁻⁶) não se repetiram: o HL-20 diz "17.37% in 2025" nas 3
  corridas e o HD-18 "5.20 tonnes". Fica uma unidade errada em 1 de 3 corridas do HD-16 ("581.68 Mt CO2 per million
  US$", com o número certo em toneladas).
- **As três corridas defeituosas do completo vêm do próprio mecanismo das moradas.** No HL-18 o modelo citou o ano
  como se fosse o valor: "2025 of Uruguay's territory is protected area (2025)" (já acontecia no `9bd498d`). No HD-10 e
  no HD-12 a diferença está certa, mas os valores dos dois países saem "Romania —%, Bulgaria —%": o modelo escreveu
  marcadores sem citação, a recusa devolveu a resposta, e a reescrita deixou-os por citar; a resposta sai com baixa
  confiança e uma nota. Nas 9 corridas sem verificador destes três casos, as nove estão certas ("2.40%",
  "55.15% vs 46.19%", "18.76% y 30.08%"). Cada um falha em 1 de 3 corridas, e por maioria os casos estão certos.
- **As recusas.** As 6 são um marcador sem citação: 4 reescritas para `verified`, 2 que ficam com baixa confiança
  (HD-10, HD-12). As outras duas recusas que sobram (cobertura, resposta sem pesquisar) não dispararam.
- **O que o arredondamento fixo produz.** "64.00 espécies" (HL-14), "162139.00 people" (HL2-17): não são erros, mas
  são números que ninguém escreveria. O completo escreve "64" e "162139".
- **A régua da prosa foi corrigida depois de ver a corrida do `9bd498d` (ADR 397).** Gravada, essa corrida tinha 22
  corridas erradas; 20 eram a régua: o sinal no verbo ("caíram 3.73%" para −3,729, 6 corridas, todas com o sentido
  certo, lido à mão) e a escala do dataset ("6.78 toneladas por habitante" para 6 776 378, 14 corridas). A corrida
  final já foi medida com a régua corrigida.
- **Na condição anterior (ADR 396)**, com o modelo a citar e o verificador desligado, o efeito era outro: 7 respostas
  em 204 com um valor em falta ("—"), por citações com o rótulo errado, e 0 no completo.

O que a tese pode dizer:
- **Resultado confirmatório: nulo.** Com dados limpos e um resultado de ferramenta com o número pronto, o gpt-5-mini
  copia os números para a frase sem erros: 204 de 204 corridas certas sem verificador, 68 de 68 casos por maioria nas
  duas condições. A H1a mostra que o ganho está nos dados (0,809 → 0); o verificador não acrescenta exatidão
  mensurável neste conjunto.
- **Descritivo:** o verificador tem modos de falha próprios, raros: 3 corridas em 204 (um ano no lugar do valor, dois
  pares de marcadores vazios), contra 1 unidade errada sem ele. O que ele dá é a proveniência: com ele, cada número
  tem uma morada (204 de 204 respostas com citações); sem ele, as citações ficam quase sempre vazias (2 de 204).

Texto para o capítulo 5 (H1c), em inglês:

> H1c compares the full system with the same system with the verifier switched off, in which the model writes the
> numbers itself. With clean data the model copied every number correctly (204 of 204 runs), so verification adds no
> measurable accuracy. The address mechanism has its own rare failures: in three of 204 runs the model cited the
> year as the value ("2025 of Uruguay's territory") or left two placeholders without a citation, which reached the
> reader as "—%". What the verifier provides is provenance: every number in the answer points to the tool result it
> came from, which the answers written without it almost never state.

Limites que a tese deve declarar:

1. A condição foi redefinida duas vezes depois de resultados nulos (ADR 394/396 e ADR 397), e a régua da prosa foi
   corrigida depois de ver a corrida. Ficam declaradas; o confirmatório é o nulo, e não mudou na corrida final.
2. A contagem dos defeitos é posterior à observação e exploratória.
3. A H1 e a H2a correm no sistema final (`1a5247d`). A H3 fica no `eb707c9`: mede a recuperação, cujo código não
   mudou desde então. O isolado corre fora do grafo.
4. A régua da prosa aceita o valor absoluto; um sentido trocado só se apanha à mão (lido: nenhum). E não vê a unidade.
5. Sem verificador, a resposta não tem proveniência: o modelo deixa as citações quase sempre vazias.

## H1b — o que vale o sandbox

Subconjunto pré-registado `derivadas_H1b`: 20 + 20 casos derivados; o completo é a maioria de 3 corridas. Em 4 deles (as médias da última
década) não há valor de verdade, e por isso a métrica principal fica com n = 36. Na condição
sem_sandbox, o `run_analysis` sai da lista de ferramentas. O modelo faz as contas ele próprio, e uma citação `computed` guarda o valor
que ele DECLARA, marcado `declared_unverified`. O servidor também não calcula por ele (ADR 383).

**Resultado pré-registado (métrica principal, acerto numérico):** 0,417 → 1,000,
Δ = +0,583 [+0,417; +0,750], p < 10⁻⁴ depois de Holm. Sem os casos tocados: 0,423 → 1,000 (n = 26).
O completo acerta os 36 casos. O sem_sandbox acerta 15 e erra 21. Face à corrida do `9bd498d`, só o HD2-02 muda: volta
a escrever "15.4%" e falha, como no `eb707c9`. Face à do `eb707c9`, muda o HD2-12, que passa a citar a diferença.

As 40 respostas, lidas uma a uma e agrupadas pela operação que a pergunta pede. A descrição das falhas vem da
leitura da corrida do `eb707c9`; na corrida final os desfechos por caso são os mesmos, exceto o HD2-12.

| Operação | n | Sem sandbox (certos) | Completo | O que corre mal sem sandbox |
|---|---|---|---|---|
| selecionar o ano ou o país extremo | 8 | 8 | 8 | nada: não há aritmética |
| valor direto (densidade) | 1 | 1 | 1 | nada |
| diferença em pontos percentuais | 6 | 6 | 6 | nada |
| variação percentual | 6 | 0 | 6 | 4 falham por menos de 1 % (−3,695 % contra −3,729 %); o HD-03 dá 2,751 % para uma queda de −2,585 %; o HD2-02 escreve "15.4%" (certo só na corrida do `9bd498d`) |
| rácio entre países | 4 | 0 | 4 | falham por menos de 0,1 %, e 3 ficam certos na precisão mostrada; mas o HD2-06 e o HD2-07 negam a própria conta ("No computed ratio … is available here") |
| crescimento anual composto | 4 | 0 | 4 | erros de 8 %, 16 %, 34 % e 387 %; o HD2-08 calcula pontos percentuais por ano em vez de uma taxa composta |
| por habitante, trabalhador ou PIB (mudança de unidade) | 7 | 0 | 7 | 6 ficam mil vezes abaixo ("0.00677 toneladas por habitante" contra 6,776); o HD-18 acerta o número e escreve "Mt" em vez de toneladas |
| média da última década | 4 | — | — | sem verdade; a janela escolhida pelo modelo (2014–2023) não é a do completo (2016–2024) |

Leitura:

- **Sem o sandbox, o modelo acerta o que não exige contas ou exige só uma subtração.** Acerta os 15
  casos de seleção, valor direto e diferença, e nenhum dos 21 das outras operações, contando o acerto com a tolerância do sistema (10⁻⁶).
- **Há duas famílias de falha, com custos muito diferentes para quem lê.**
  1. *Aritmética aproximada* (variação percentual, rácio): o modelo calcula com os inputs
     já arredondados no texto e falha na 3.ª ou 4.ª casa. Ao leitor, um destes erros
     pouco importa. A tolerância estrita conta-o como errado, por desenho, porque o sistema não
     publica números que não consegue reproduzir.
  2. *Erros de método e de unidade* (crescimento composto, por habitante): são erros grandes que o leitor não vê.
     Num valor per capita, o modelo divide Mt por pessoas e escreve toneladas, e fica mil vezes abaixo.
     Num crescimento composto, confunde a taxa composta com a média linear ou erra a potência.
     Estes erros não são de arredondamento: o número sai simplesmente errado.
- **O sistema avisa o leitor.** Das 40 respostas sem sandbox, 31 saem com baixa confiança.
  As outras 9 são `verified` e não têm conta nenhuma: são seleções e valores diretos.
  Uma resposta sem sandbox nunca sai como verificada se tiver uma conta.
- **O sandbox também resolve a janela.** Nas 4 médias da última década, sem sandbox o modelo escolhe 2014–2023.
  Com o cálculo do servidor, a janela é a dos dados (2016–2024 ou 2016–2023).
  Os dois valores não se comparam e nenhum foi pontuado. É uma diferença de definição, não um erro medido.

**O ano do extremo (HD-20).** No `9bd498d` o completo errou o vencedor em 1 de 3 corridas ("mayor en 2021, con
48.082 %"; o certo é 1992, 82,7 %), porque a nota do servidor dizia o valor mais recente a uma pergunta sobre o máximo.
Corrigido pela ADR 399: numa série de um país, a nota passa a ser o extremo da série inteira. Na corrida final o HD-20,
o HD-13 e o HD-14 estão certos nas 3 corridas.

**Custo do sandbox:** os tokens sobem 4 508 por pergunta, Δ = [+2 391; +6 791], porque o modelo escreve o código. A
mediana da latência praticamente não muda: 9,6 s sem sandbox e 8,8 s com ele, Δ = −0,8 [−1,7; +0,9]. A métrica
secundária "frase sinalizada" deixou de existir com a ADR 394. No sem_sandbox houve 7 recusas por um marcador sem
citação.

Limites: houve uma corrida por caso no sem_sandbox, e a classificação por operação foi feita depois de ler as respostas,
por isso é exploratória. A métrica principal foi pré-registada e é ela que sustenta a conclusão.

### Comparação de arquitetura: o Data360 Chat e o sem_sandbox

O Data360 Chat (World Bank, n.d.-b; `github.com/worldbank/data-ai-chatbot`, lido a 2026-12-10) é o assistente
do Banco Mundial sobre os seus indicadores. Um LLM (por omissão o gpt-4o-mini) chama o servidor MCP do Data360, e o
PCN põe um selo em cada número: "Verified" se é igual a um resultado de ferramenta, "Unverified" se não é. O MCP
(ramo dev, `355e8a7`) tem 16 ferramentas: procurar indicadores, metadados, séries e desagregações, e também três de
cálculo (`summarize_data`: mínimo, máximo, média, mediana, variação total e percentual, tendência; `rank_countries`;
`compare_countries`) e uma de clarificação (`interactive_choices`). Não calcula crescimento composto nem rácios
entre indicadores (per capita, por trabalhador). Não tem recuperação de documentos e não publica avaliação.

O desenho é o da condição sem_sandbox da H1b: dados reais por ferramentas, contas que nenhuma ferramenta faz ficam
com o modelo, e o número calculado sai marcado como não verificado. A diferença está em quem decide: no Data360 é o
modelo que escolhe se usa as ferramentas de cálculo, que indicador procura e se pergunta ao utilizador; no ESG-GPT o
servidor resolve o indicador e o país e faz as contas no sandbox.

**Medição (exploratória, 2026-12-10, depois do congelamento dos resultados em `1a5247d`).** Corri o MCP do Data360
nos 40 casos da `derivadas_H1b`, em memória (`fastmcp.Client`), com o modelo da avaliação (gpt-5-mini, esforço
minimal) e o `SYSTEM_PROMPT` do próprio MCP. As clarificações (`interactive_choices`) foram respondidas como no
arnês do ESG-GPT: a opção do indicador declarado no caso, ou "None of these". Em 9 casos o modelo acabou sem
chamar nenhuma ferramenta ("Vou buscar o indicador…"); esses foram corridos de novo com um único "Continue." do
utilizador, como faria quem está no chat. Uma corrida por caso. Pontuação com a régua da prosa (ADR 397), a mesma
para os dois braços, porque o Data360 só escreve prosa, e depois lida à mão. A régua aceita um valor a uma potência
de dez exata do esperado (ADR 185, feita para citações nas unidades dos dados); em prosa isso deixa passar
"0,0019 toneladas por habitante" quando são 1,9. A coluna "à mão" conta esses casos como errados. n = 36, sem as 4
médias da última década.

| Operação | n | Data360 MCP | sem_sandbox (régua) | sem_sandbox (à mão) | completo |
|---|---|---|---|---|---|
| seleção do extremo, valor direto | 9 | 5 | 9 | 9 | 9 |
| diferença em pontos percentuais | 6 | 3 | 6 | 6 | 6 |
| variação percentual | 6 | 6 | 1 | 1 | 6 |
| rácio entre países | 4 | 4 | 1 | 1 | 4 |
| crescimento anual composto | 4 | 0 | 0 | 0 | 4 |
| por habitante, trabalhador ou PIB | 7 | 4 | 7 | 1 | 7 |
| **total** | **36** | **22** | **24** | **18** | **36** |

No Data360 a régua e a leitura à mão dão o mesmo: os 4 per capita certos têm a unidade certa ("about 582 t CO2
per $1M", "4.279 t CO2e per worker"). O completo é o da régua estrita (36/36, pela citação a 10⁻⁶). O sem_sandbox na
régua estrita dá 15; a diferença para os 18 são 3 casos (uma variação percentual, um rácio, um per capita) que
falham na 3.ª ou 4.ª casa e acertam nas casas escritas. As 14 falhas do Data360, lidas à mão:

- **6 param sem número.** Prometem a conta ou perguntam outra vez ("Quer que eu calcule…? Diga 1, 2 ou 3") depois de
  já terem os dados, ou desistem a meio da pesquisa (HD-08, HD-13, HD-18, HD-19, HD2-08, HD2-17). Num chat o
  utilizador responderia; a pergunta fica sem resposta nesta volta.
- **4 escolhem outra série.** Internet só de homens (HD-11); a estimativa nacional em vez da série modelada da OIT
  (HD2-12, HD2-14: o desemprego mais baixo da Argentina sai 1979 e não 1991); metano só da agricultura (HD2-15), que
  além disso fica mil vezes abaixo ("0,0023 t por habitante").
- **2 erram a conta do crescimento composto** (8,4 % contra 8,53 %; 18,8 % contra 19,11 %). Nenhuma ferramenta do MCP
  o calcula.
- **1 lê só a janela por omissão de 5 anos.** O ano de maior eletricidade renovável no Chile sai 2020, dentro de
  2017–2021; é 1992 (HD-20).
- **1 usa 2023 em vez do ano mais recente, 2024** (HD2-10).

Leitura: as ferramentas de cálculo do MCP resolvem o que cobrem. A variação percentual e o rácio saem todos certos,
melhor do que o sem_sandbox, que fazia essas contas de cabeça. O modelo também acerta mais as unidades quando escreve
a conversão por extenso (Mt → t) do que o sem_sandbox, que escrevia só o resultado. O que falha está fora delas (crescimento composto) ou
antes delas: escolher a série, escolher a janela, e acabar a resposta. São as decisões que o ESG-GPT tira ao modelo
(resolução do indicador no servidor, janela e operação decididas pelo servidor, ADR 383). Nenhum dos braços tem
falhas de vintage visíveis: os valores que o Data360 devolveu batem com os da API v2 nas séries certas.

**Latência e tokens**, nos mesmos 40 casos:

| | p50 | p95 | tokens por pergunta (mediana) |
|---|---|---|---|
| ESG-GPT completo | 7,9 s | 14,2 s | ~16 500 |
| sem_sandbox | 9,6 s | 13,8 s | — |
| Data360 MCP | 12,4 s | 36,4 s | ~50 300 |

Nos 22 casos que o Data360 acerta, 12,3 s contra 8,2 s do completo. O Data360 é mais lento porque é o modelo que
procura e escolhe o indicador: cada passo (procurar, metadados, desagregação, dados) é uma ida ao modelo, com uma
mediana de 4 chamadas por caso e até 15. As saídas das ferramentas do MCP (listas de candidatos, séries inteiras)
triplicam os tokens. Ressalvas: as corridas não foram simultâneas (o completo a 2026-12-06/07, mediana de 3 corridas,
com a cache Redis provavelmente quente; o Data360 a 2026-12-10, uma corrida, contra a API do Data360 a partir da
VPS), e nos 9 casos com "Continue." somam-se as duas tentativas. Serve para a ordem de grandeza, não como
comparação controlada.

Texto para o capítulo 5 (H1b, discussão), em inglês:

> The no-sandbox condition of H1b is close to the design of Data360 Chat, the World Bank's open-source assistant over
> its development indicators (World Bank, n.d.-b): the model fetches the data through an MCP server, any calculation
> the server's tools do not cover is left to the model, and a Proof-Carrying Numbers badge marks numbers that do not
> match a tool result as unverified (Solatorio, 2025). To compare the designs directly, we ran the Data360 MCP server
> on the 40 derived questions of H1b with the evaluation model (gpt-5-mini) and the server's own system prompt,
> answering its clarification requests as the ESG-GPT harness does. Scored with the same prose rule as the
> no-sandbox condition and read by hand, it answered 22 of 36 correctly, against 18 for the no-sandbox condition and
> 36 for the full system. Its calculation tools fixed what they cover: all percentage changes and cross-country
> ratios were correct.
> It was also slower and more expensive: a median of 12.4 s per question against 7.9 s (95th percentile 36.4 s
> against 14.2 s), with about three times as many tokens, because the model itself searches for the indicator and
> chooses among the candidates, one model call per step. The failures came from decisions the model still makes. Six answers stopped before giving a number, four used a
> different series from the one asked about, two computed a compound growth rate wrongly, and two read the wrong
> window or year. ESG-GPT moves these decisions to the server: it resolves the indicator from the mentions the
> Contextualizer already writes, chooses the window and the operation, and computes the result in a sandbox. This was
> one run per question, after the thesis results were frozen, and not run at the same time as the full system, so
> the latency figures show the order of magnitude only. It measures the Data360 MCP server with our model,
> not Data360 Chat as deployed, whose model is gpt-4o-mini by default and for which no evaluation has been published.

Limites a declarar: uma corrida por caso; medição feita depois do congelamento, por isso fora das hipóteses
pré-registadas. Mede o servidor MCP do Data360 com o nosso modelo e com respostas de clarificação automáticas, não o
Data360 Chat em produção (outro modelo, outro prompt de interface). O "Continue." em 9 casos é uma intervenção nossa,
declarada; sem ela o Data360 acerta 19 de 36. O selo do PCN confere por igualdade com um resultado de ferramenta, não
pela morada.

## Revisão da orientadora (2026-12) — desenho encadeado C0 → C3

### Resumo: o que cada peça acrescenta

| Degrau | Peça acrescentada | O que muda | Resultado |
|---|---|---|---|
| C0 → C1 | **dados** da API | o modelo deixa de inventar números | erro numérico 81 % → 21 % (p < 0,0001) |
| C1 → C2 | **sandbox** / `compute` | a conta passa a ser feita pelo servidor, não de cabeça | acerto nas derivadas 61 % → 100 % (p = 0,0001) |
| C2 → C3 | **verificador** | confere cada número contra a fonte antes de entregar | 0 % → 0 % de erro (nulo) |

- **Dados.** Sozinho, o LLM erra 81 % dos números ou não responde. Com os dados, acerta os 40 lookups. O erro que fica
  no C1 está todo nas perguntas derivadas.
- **Sandbox.** Com os dados mas sem o sandbox, o modelo erra 39 % das contas: aritmética, sinal trocado, escala da
  unidade, "X%" deixado na frase. Com o servidor a fazer a conta, acerta todas. Custa cerca de 4 600 tokens a mais
  por pergunta, e a latência mediana mal muda (9,4 s → 10,0 s).
- **Verificador.** Numa corrida normal não acrescenta acerto, porque o C2 já não erra nenhum número. O seu valor é de
  **garantia**: apanha defeitos estruturais e de valor quando aparecem (secção da revisão em `resultados_fase7_H2.md`:
  estruturais 153/169, valor 49/49, 0 falsos positivos em 63), mas quase nenhum referencial (15/69, todos repostos pelo
  servidor).

### Desenho

Análise **pedida na revisão da orientadora, não pré-registada**. Corre no commit entregue `1a5247d`, com uma
variável por degrau:

| Condição | Dados | Sandbox | Verificador | Corrida |
|---|---|---|---|---|
| C0 | não (LLM sozinho) | — | — | `isolado_397/` |
| C1 | sim | não (conta de cabeça) | não | `C1_ctx220/` (nova, 2026-12-18) |
| C2 | sim | sim | não | `sem_verificador_final/` + `sem_verificador_complemento/` |
| C3 | sim | sim | sim | `completo_final/` |

O antigo `sem_sandbox` tinha o verificador **ligado**, por isso não serve como C1. O C1 foi corrido de raiz
(`VERIFY_NUMBERS_ENABLED=false SANDBOX_ENABLED=false`, prompt `orchestrator_system_mental_arithmetic`, 3 corridas,
`numericos_H1` ∪ `derivadas_H1b`).

**Os mesmos prompts em todas as condições.** A primeira corrida do C1 (`C1_revisao/`, 2026-12-17) leu o prompt ativo
da BD, que é partilhada com o `main`, e apanhou o contextualizador `2.25.0`, semeado a 14 de dezembro. O C2 e o C3
correram com o `2.20.0`. Essa corrida foi **substituída**: o C1 voltou a correr a 2026-12-18 (`C1_ctx220/`) contra uma
cópia da BD (`esggpt_eval`) com as versões de `1a5247d` ativas. A tabela 3 de `tabelas_cap3.md` confirma as versões
lidas dos registos. A corrida substituída dava os mesmos resultados no essencial (H1b 0,611 → 1,000, as mesmas
conclusões); fica em disco só como registo. O complemento corre o C2 nas 12 derivadas que não estavam no `numericos_H1`. A
recuperação estava disponível em todas as condições: o texto deve dizer "política de recuperação mantida fixa", não
"sem recuperação". Comparações: H1a C0→C1 (os dados) e H1c C2→C3 (o verificador) no `numericos_H1` (68), e H1b
C1→C2 (o sandbox) no `derivadas_H1b` (36 com medida).

### Deriva dos dados entre corridas

O C1 correu a 18 de dezembro, e o C0, o C2 e o C3 a 6 e 7. Entretanto, o Banco Mundial reviu quatro casos
(`condicoes/deriva_dos_dados_2026-12-17.json`): o Senegal publicou 2025 (HL-16), Marrocos reviu o uso de internet de 2024 de 91,2 para 91,18
(HD-11, diferença 16,552 → 16,533), Portugal reviu a energia per capita
de 2024 de 1 817,7 para 1 721,0 (HD2-07, razão 1,442 → 1,5235) e a Turquia reviu o PIB de 2024 (HD2-16,
338,47 → 337,80 t por milhão de US$). Contra o dataset, o C1 aparecia errado nos quatro, mas respondia com os dados que
leu. Cada condição é avaliada contra os dados que viu: as doze corridas do C1 nestes casos são pontuadas com a própria
régua do avaliador (`numero_certo`), com o valor de hoje no lugar do esperado (`DERIVA_HOJE` em
`evals/estatistica_revisao.py`). O resultado é HL-16 3/3, HD-11 3/3, HD2-07 3/3 e HD2-16 0/3 certas (337,67, 337,79 e
0,3376 para 337,80). Sem esta correção (`--sem-deriva`), a H1a dá 0,809 → 0,250 e a H1b 0,556 → 1,000; as conclusões
não mudam. A regressão do verificador v2 (`completo_v2/`, H2) confirma os valores de hoje: o sistema
completo dá 1,524 no HD2-07 e 337,801 no HD2-16.

### O C1 por subconjunto (maioria de 3; um empate conta como não certo)

| Retido | `numericos_H1` (34) | `derivadas_H1b` (20) |
|---|---|---|
| 1 | 27 certas, 7 não certas | 11 certas, 7 não certas, 2 sem medida |
| 2 | 27 certas, 7 não certas | 11 certas, 7 não certas, 2 sem medida |

O `numericos_H1` tem 20 lookups (HL) e 14 derivadas (HD) por retido. **Nos lookups o C1 acerta 40 de 40.** As
falhas são todas perguntas derivadas, ou seja, contas de cabeça. Os padrões são o erro aritmético (HD-09: um CAGR de
7,30 %, 9,30 % e 9,77 % nas três corridas para 8,53 %; HD2-08: 1,28 e 1,36 para 2,01; HD-01: 3,75 %, 3,74 % e 3,78 %
para 3,73 %), o sinal trocado (HD2-03: "disminuyeron" quando aumentaram 15,6 %), o "X%" deixado na frase (HD2-01), e a
escala da unidade ou o arredondamento (HD-15: 6,77 para 6,78 t; HD-18; HD2-15).

As 4 sem medida (HD-04, HD-05, HD2-04, HD2-05) pedem a média da "última década". O avaliador não mede estes casos em
nenhuma condição (`runner.py`, `requires_window_declared`): qualquer janela de dez anos serve, desde que a resposta a
declare, e o valor do dataset é só o de uma janela possível. Conferidas à mão contra a média verdadeira da janela que o
próprio C1 declarou:

| Caso | Janela declarada | Média verdadeira | C1, 3 corridas |
|---|---|---|---|
| HD-04 | 2015–2024 | 41,91 | 41,18 · 42,58 · 42,32 (0/3; a 3.ª lista os dez valores certos e erra a média) |
| HD2-04 | 2016–2025 | 10,56 | 10,17 · 10,12 · 10,169 (0/3) |
| HD2-05 | 2014–2023 | 43,55 | 43,35 · 43,35 · 43,61 (0/3) |
| HD-05 | 2014–2023 | 21,25 sem 2023 (o snapshot não tem 2023) | 21,42 · 21,17 · 21,78 (três valores diferentes) |

Pela regra pré-registada, estes casos continuam fora da estatística. Ficam aqui como leitura descritiva: com os
mesmos dados, o C1 dá uma média diferente em cada corrida.

Houve 1 corrida de 240 sem medida (HD-02: a API do Banco Mundial não respondeu, e a resposta di-lo). O caso fica com
duas corridas medidas.

### Estatística da escada (`evals/estatistica_revisao.py`)

Estatística da ADR 382, com o Holm aplicado às três métricas principais. Resultado em
`condicoes/estatistica_revisao_H1.json` e, sem a correção da deriva, em `_sem_deriva.json`.

| Degrau | Variável | n | Métrica principal | Base → tratamento | Δ [IC95%] | p (Holm) |
|---|---|---|---|---|---|---|
| H1a C0→C1 | dados | 68 | erro numérico | 0,809 → 0,206 | −0,603 [−0,735; −0,456] | < 0,0001 |
| H1b C1→C2 | sandbox | 36 | acerto numérico (derivadas) | 0,611 → 1,000 | +0,389 [+0,222; +0,556] | 0,0002 |
| H1c C2→C3 | verificador | 68 | erro numérico | 0,000 → 0,000 | 0 | 1,0 |

- **H1a.** Os dados fazem o acerto passar de 0,015 para 0,794 e a lacuna de 0,176 para 0. Sem os casos tocados
  (n = 56), o erro passa de 0,804 para 0,179.
- **H1b.** O sandbox leva o acerto nas derivadas de 0,611 para 1,000 (b = 14, c = 0). Os valores sem fonte descem de
  0,775 para 0,025. Custa 4 639 tokens a mais [+2 918; +6 580] e 0,27 idas ao modelo a mais por pergunta; a latência
  mediana passa de 9,4 s para 10,0 s [−0,0; +2,7]. Sem os casos tocados (n = 26), o acerto passa de 0,615 para 1,000
  (p de Holm = 0,004).
- **H1c.** Resultado nulo, como na análise pré-registada: com o sandbox, o C2 já não erra nenhum número. O efeito
  medível do verificador está na H2 (defeitos injetados), não aqui.

**Leitura.** O ganho de fiabilidade divide-se pelos dois primeiros degraus. Os dados eliminam a invenção, porque o
LLM sozinho erra 81 %. O sandbox elimina a aritmética de cabeça, porque, com os dados mas sem ele, o modelo erra 39 %
das derivadas. O verificador não acrescenta acerto numa corrida normal: o seu papel é de garantia, e mede-se na H2.

### A H1b e Ferguson et al. (2026)

Ferguson, Bundy e Nuamah (2026, arXiv:2601.07696) fizeram a mesma pergunta sobre os mesmos dados. Com indicadores do
Banco Mundial, compararam "só ferramentas de dados, contas feitas à mão" com "dados e ferramentas aritméticas", e a
exatidão caiu sem as segundas (no Qwen 3 32B, 10 pontos; Fig. 2b). **A H1b não é a primeira a mostrar que um LLM com
os dados certos erra as contas: confirma-o num segundo sistema.** O que muda é o resto:

| | Ferguson et al. (2026) | H1b (C1 → C2) |
|---|---|---|
| Quem faz a conta | o **modelo** decide, passo a passo, chamar `add`, `divide`, `mean` (13 ferramentas) | o **servidor** resolve a operação, a janela e o ano, e calcula no sandbox (`compute`); o modelo não escolhe |
| O que se mede | a resposta final contra o modelo da pergunta, e as chamadas de ferramenta contra as "essential actions" | **cada número** contra a fonte, mais os valores sem fonte, os tokens, a latência e as idas ao modelo |
| Verificação dos números da resposta | nenhuma | o verificador existe e mede-se à parte (H1c e H2) |
| Estatística | médias por modelo, sem teste | o caso como unidade, McNemar exato, bootstrap, Holm |
| Dados | CSV locais, descarregados uma vez | a API ao vivo, com a deriva entre corridas medida e corrigida |
| Perguntas | 20 modelos sintéticos, em inglês | perguntas escritas à mão, em várias línguas, nos retidos 1 e 2 |
| Modelos | 8 modelos, sobretudo abertos e pequenos (o maior comercial é o GPT-4.1 Mini) | gpt-5-mini, o modelo de avaliação da tese |
| A conta noutra chamada LLM | não testado | testado (C1b, abaixo): não ajuda |

A diferença que importa é a primeira linha. Em Ferguson et al. o modelo continua a decidir se faz a conta com
ferramenta ou de cabeça, e os autores registam que as falhas vêm de "models assuming performing basic arithmetic
operations without the use of tools". No C2 essa escolha não existe: é o servidor que decide e calcula. É por isso
que o C2 chega a 1,000 nas derivadas, e não a 0,6–0,8.

**Frase para a tese:** "Ferguson et al. (2026) observam a mesma queda sem ferramentas aritméticas sobre dados do Banco
Mundial; a H1b replica-o num sistema em que o cálculo é decidido e executado pelo servidor, e mede-o número a número
contra a fonte."

### Braço exploratório C1b: a conta numa chamada LLM separada

Não pedido na revisão. Pergunta: o C1 erra por fazer a conta no meio da resposta, ou por ser um LLM a fazê-la? O C1b
é o C1 com uma ferramenta `calculate` que manda a tarefa e os valores a uma chamada LLM curta e isolada (prompt
`calculator_llm`), em vez do sandbox. Corre no ramo `avaliacao/c1b` (`1a5247d` + a ferramenta), `C1b_ctx220/`,
2026-12-18, com os mesmos prompts e os mesmos dados do C1 (deriva corrigida da mesma forma). Família de Holm própria.
Substitui a primeira corrida (`C1b_revisao/`), que tinha o contextualizador 2.25.0.

| Comparação | n | Acerto nas derivadas | Δ [IC95%] | p (Holm) |
|---|---|---|---|---|
| C1 → C1b | 36 | 0,611 → 0,694 | +0,083 [−0,056; +0,222] | 0,45 |
| C1b → C2 | 36 | 0,694 → 1,000 | +0,306 [+0,167; +0,472] | 0,002 |

A calculadora LLM não melhora o C1 de forma mensurável (+0,083, IC a cruzar o zero), e custa mais: +7 265 tokens,
+0,75 idas ao modelo e +3,0 s de latência mediana por pergunta. Os valores sem fonte caem para 0 (0,775 → 0,000),
porque o resultado da ferramenta conta como fonte, mas o resultado continua errado em 31 % das derivadas: a própria
calculadora falha nas casas decimais (HD2-16: 0,337609 e 0,000337626 Mt por milhão para 0,337801). **O que leva o acerto a 100 % é a execução determinística, não isolar a conta numa chamada própria.**

