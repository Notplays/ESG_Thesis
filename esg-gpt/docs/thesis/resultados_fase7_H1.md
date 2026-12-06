# Resultados da Fase 7 — família H1 (dados, sandbox, verificador)

Modelo gpt-5-mini. A família H1 corre no commit `9bd498d` (ADR 396): o verificador confere a resposta submetida e,
se houver um problema, devolve-a ao modelo; com o verificador desligado não há conferência nem recusa nenhuma. É o
terceiro commit da família desde o descongelamento: `72a1c1d` (ADR 394, o verificador serve e deteta) e `c45e2cb`
(ADR 395, um ano só entra como parte `{v1:year}`) vêm antes. O isolado é a corrida do commit congelado `eb707c9`
(ADR 390): corre fora do grafo, e nada do que mudou lhe toca. **Desde a ADR 397, a condição sem verificador é a da
§7.4: o modelo escreve os números na frase, arredondados a duas casas** (prompt `orchestrator_system_prose_numbers`
1.1.0, corrida `sem_verificador_397/`, na árvore principal sobre o `9bd498d`). Os dois braços em prosa, o isolado e
esta condição, são medidos com a régua da ADR 397 (o número escrito é a fonte arredondada às casas escritas, com o
sinal no verbo e a escala do dataset); o isolado não correu de novo, as respostas guardadas foram relidas
(`isolado_397/`). Subconjuntos pré-registados `numericos_H1` (34 casos do
retido 1 + 34 do retido 2, semente 20261202) e `derivadas_H1b` (20 + 20). O completo e o sem_verificador têm 3 corridas
por caso (`--repeat 3`), resumidas por maioria; o sem_sandbox tem uma. As corridas estão em
`condicoes/{completo,sem_verificador,sem_sandbox}_396/`; as da ADR 394, da ADR 391 e do `eb707c9` ficam como registo.
Uma corrida perdeu-se por indisponibilidade da API do Banco Mundial (`worldbank_unavailable`, HL-18 no sem_verificador)
e foi corrida de novo; nenhum caso ficou sem medida. A corrida do sem_verificador parou a meio do retido 2 quando a
sessão fechou e foi retomada nos 9 casos que faltavam, no mesmo commit. Estatística como na ADR 382: o caso é a unidade,
McNemar exato, IC95% por bootstrap (10 000, semente 20261201), Holm na família H1 aplicado só às métricas principais.
Cada comparação foi feita com todos os casos (n = 68) e sem os casos tocados (n = 56). Resultados em
`evals/runs/fase7/condicoes/estatistica_H1_397.json`; os da condição anterior, com o modelo a citar, em
`estatistica_H1_396.json`.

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
  (ver H1c).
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
  para 6,8 s no completo (Δ = −2,7 [−3,4; −1,3]), porque o gpt-5-mini raciocina longamente mesmo sem ferramentas.
  Os tokens multiplicam-se por 10 (1 883 → 18 967 por pergunta) e as idas ao modelo sobem de 1 para 1,30.

Leitura: só os dados tornam a resposta numérica possível. Os números que o modelo dá
de memória são, na maioria, plausíveis, desatualizados e errados. Quando o indicador não é exatamente
o que conhece, o modelo troca-o por um vizinho, às vezes dizendo-o, às vezes sem o dizer.

Defeitos de redação comuns às duas condições, que não dependem do verificador: o sinal negativo repetido
("diminuíram -3.729%" no HD-01, "redução de -2.585%" no HD-03) e um número inteiro sem
separador de milhares ("162139 people" no HL2-17).

## H1c — o que vale o verificador

**O que a condição mede.** Com o verificador ligado, o modelo escreve marcadores e endereça cada valor; o verificador
confere a resposta, devolve-a ao modelo se houver um problema (ADR 396) e serve os valores das moradas. Desligado, o
modelo escreve ele próprio os números na frase, arredondados a duas casas, e nada é conferido (ADR 397). A variável é
quem escreve o número. A antiga H2c (recusa e recuperação) é a parte descritiva desta hipótese.

**Resultado pré-registado (métrica principal, erro numérico): nulo.** 0,000 → 0,000, p = 1,0 (n = 68; sem os casos
tocados, n = 56, igual). Lacuna, valores sem fonte e frase sinalizada: 0 → 0. Por maioria de 3, o modelo a escrever os
números acerta os 68 casos.

**Por corrida (descritivo, não pré-registado):**

| | sem_verificador, números na prosa (ADR 397) | completo (`9bd498d`) | sem_verificador a citar (ADR 396, registo) |
|---|---|---|---|
| corridas | 204 | 240 | 204 |
| número errado | **2** (HL-20, HD-18) | 0 | 0 |
| unidade errada com o número certo | 3 (HD2-15 ×2, HD-16) | 0 | 0 |
| valor em falta ("—") | 0 | 0 | 7 |
| ano no lugar do valor | 0 | 1 (HL-18) | 0 |
| recusas | 0 | 8, todas reescritas | 0 |
| idas ao modelo, média | 1,26 | 1,27 | 1,28 |
| latência, mediana | 6,8 s | 7,0 s | 7,8 s |

- **As recusas, depois desta corrida (ADR 398).** Das 8 recusas do completo, 7 eram um marcador sem citação e 1 um
  valor calculado sem cálculo (HD2-15). O sistema ficou depois só com as recusas que dispararam no sistema atual:
  marcador sem citação, cobertura e resposta sem pesquisar. O HD2-15, corrido 3 vezes sem a recusa do cálculo, saiu
  certo e verificado nas 3, porque o servidor já faz a conta por habitante. Nenhuma métrica desta corrida muda.
- **Os dois números errados.** HL-20: "17.37% in 2025" em duas corridas, e na terceira "18.20% in 2023", um ano que não
  é o mais recente. HD-18: "0.00 tonnes CO2e per person"; o resultado vinha na escala 10⁻⁶ e o arredondamento a duas
  casas apagou-o. Com o verificador, nenhum dos dois chega ao leitor: o ano vem da morada e o valor é servido na escala
  que o servidor decide.
- **A unidade.** "2.99 Mt CO2e por pessoa" (HD2-15) e "581.68 Mt CO2 per million US$" (HD-16): o número está certo
  em toneladas e o modelo escreve a unidade do indicador de origem. A métrica não o vê. No completo, as mesmas
  perguntas dizem "toneladas".
- **O que o arredondamento fixo produz.** "64.00 espécies" (HL-14), "162139.00 people" (HL2-17), "35.00%": não são
  erros, mas são números que ninguém escreveria. O completo escreve "64" e "162139".
- **A régua da prosa foi corrigida depois de ver a corrida.** Gravada, a corrida tinha 22 corridas erradas; 20 eram a
  régua: o sinal no verbo ("caíram 3.73%" para −3,729, HD-01 e HD-03, 6 corridas, todas com o sentido certo, lido à
  mão) e a escala do dataset ("6.78 toneladas por habitante" para 6 776 378, 14 corridas). A correção aplica-se aos
  dois braços em prosa; no isolado não mudou nada além do HL2-19, que já passava pelo arredondamento.
- **Na condição anterior (ADR 396)**, com o modelo a citar e o verificador desligado, o efeito era outro: 7 respostas
  em 204 com um valor em falta ("—"), por citações com o rótulo errado, e 0 no completo.

O que a tese pode dizer:
- **Resultado confirmatório: nulo.** Com dados limpos e um resultado de ferramenta com o número pronto, o gpt-5-mini
  copia os números para a frase quase sem erros: 202 de 204 corridas certas, 68 de 68 casos por maioria. A H1a mostra
  que o ganho está nos dados (0,809 → 0); o verificador não acrescenta exatidão mensurável neste conjunto.
- **Descritivo:** o que o verificador muda é o que o erro de cópia raro e a apresentação deixam passar: 2 números
  errados e 3 unidades erradas em 204 corridas sem ele, contra 0 e 0 em 240 com ele (e 1 ano no lugar do valor, que o
  verificador ainda não confere), sem custo de latência nem de idas ao modelo.

Texto para o capítulo 5 (H1c), em inglês:

> H1c compares the full system with the same system with the verifier switched off, in which the model writes the
> numbers itself. With clean data the model copies numbers almost without error (in 204 runs, one value taken from
> an older year, "18.20% in 2023" instead of 17.37% in 2025; one rounded away to "0.00 tonnes"; and three wrong
> units, such as "2.99 Mt CO2e per person" instead of 2.99 tonnes), so verification adds no measurable accuracy and
> only catches these slips.

Limites que a tese deve declarar:

1. A condição foi redefinida duas vezes depois de resultados nulos (ADR 394/396 e ADR 397), e a régua da prosa foi
   corrigida depois de ver a corrida. Ficam declaradas, com os três resultados lado a lado; o confirmatório é o nulo.
2. A contagem dos defeitos é posterior à observação e exploratória.
3. A família H1 corre num commit diferente do congelado; a H2 e a H3 ficam no `eb707c9`. A condição (2) correu na
   árvore principal sobre o `9bd498d`, com as alterações da ADR 397 por gravar.
4. A régua da prosa aceita o valor absoluto; um sentido trocado só se apanha à mão (lido: nenhum). E não vê a unidade.
5. Nesta condição o modelo deixa as citações quase sempre vazias (2 de 204 corridas com citações): sem verificador,
   a resposta não tem proveniência.

## H1b — o que vale o sandbox

Subconjunto pré-registado `derivadas_H1b`: 20 + 20 casos derivados; o completo é a maioria de 3 corridas. Em 4 deles (as médias da última
década) não há valor de verdade, e por isso a métrica principal fica com n = 36. Na condição
sem_sandbox, o `run_analysis` sai da lista de ferramentas. O modelo faz as contas ele próprio, e uma citação `computed` guarda o valor
que ele DECLARA, marcado `declared_unverified`. O servidor também não calcula por ele (ADR 383).

**Resultado pré-registado (métrica principal, acerto numérico):** 0,444 → 1,000,
Δ = +0,556 [+0,389; +0,722], p < 10⁻⁴ depois de Holm. Sem os casos tocados: 0,462 → 1,000 (n = 26).
O completo acerta os 36 casos. O sem_sandbox acerta 16 e erra 20. Face à corrida do `72a1c1d`, só o HD2-02 muda
(agora certo); face à do `eb707c9`, também o HD2-12, que passa a citar a diferença.

As 40 respostas, lidas uma a uma e agrupadas pela operação que a pergunta pede. A descrição das falhas vem da
leitura da corrida do `eb707c9`; na do `72a1c1d` os desfechos por caso são os mesmos, exceto as duas trocas acima.

| Operação | n | Sem sandbox (certos) | Completo | O que corre mal sem sandbox |
|---|---|---|---|---|
| selecionar o ano ou o país extremo | 8 | 8 | 8 | nada: não há aritmética |
| valor direto (densidade) | 1 | 1 | 1 | nada |
| diferença em pontos percentuais | 6 | 6 | 6 | nada |
| variação percentual | 6 | 1 | 6 | 4 falham por menos de 1 % (−3,695 % contra −3,729 %); o HD-03 dá 2,751 % para uma queda de −2,585 %; o HD2-02, que antes escrevia "15.4%", acerta na corrida do `9bd498d` |
| rácio entre países | 4 | 0 | 4 | falham por menos de 0,1 %, e 3 ficam certos na precisão mostrada; mas o HD2-06 e o HD2-07 negam a própria conta ("No computed ratio … is available here") |
| crescimento anual composto | 4 | 0 | 4 | erros de 8 %, 16 %, 34 % e 387 %; o HD2-08 calcula pontos percentuais por ano em vez de uma taxa composta |
| por habitante, trabalhador ou PIB (mudança de unidade) | 7 | 0 | 7 | 6 ficam mil vezes abaixo ("0.00677 toneladas por habitante" contra 6,776); o HD-18 acerta o número e escreve "Mt" em vez de toneladas |
| média da última década | 4 | — | — | sem verdade; a janela escolhida pelo modelo (2014–2023) não é a do completo (2016–2024) |

Leitura:

- **Sem o sandbox, o modelo acerta o que não exige contas ou exige só uma subtração.** Acerta os 15
  casos de seleção, valor direto e diferença, e só 1 dos 21 das outras operações (o HD2-02), contando o acerto com a tolerância do sistema (10⁻⁶).
- **Há duas famílias de falha, com custos muito diferentes para quem lê.**
  1. *Aritmética aproximada* (variação percentual, rácio): o modelo calcula com os inputs
     já arredondados no texto e falha na 3.ª ou 4.ª casa. Ao leitor, um destes erros
     pouco importa. A tolerância estrita conta-o como errado, por desenho, porque o sistema não
     publica números que não consegue reproduzir.
  2. *Erros de método e de unidade* (crescimento composto, por habitante): são erros grandes que o leitor não vê.
     Num valor per capita, o modelo divide Mt por pessoas e escreve toneladas, e fica mil vezes abaixo.
     Num crescimento composto, confunde a taxa composta com a média linear ou erra a potência.
     Estes erros não são de arredondamento: o número sai simplesmente errado.
- **O sistema avisa o leitor.** Das 40 respostas sem sandbox, 32 saem com baixa confiança.
  As outras 8 são `verified` e não têm conta nenhuma: são seleções e valores diretos.
  Uma resposta sem sandbox nunca sai como verificada se tiver uma conta.
- **O sandbox também resolve a janela.** Nas 4 médias da última década, sem sandbox o modelo escolhe 2014–2023.
  Com o cálculo do servidor, a janela é a dos dados (2016–2024 ou 2016–2023).
  Os dois valores não se comparam e nenhum foi pontuado. É uma diferença de definição, não um erro medido.

**Um vencedor errado no completo, em 1 de 3 corridas (HD-20):** "La producción de electricidad renovable en Chile
fue mayor en 2021, con 48.082 %"; o certo é 1992 (82,7 %). O modelo só olhou para os anos recentes, e por isso não
havia candidatos para o servidor confrontar. Por maioria o caso está certo. A culpa era do servidor: a nota do ano
mais recente dizia "the answer is the most recent value: CHL 48.08 in 2021" a uma pergunta sobre o máximo. Corrigido
depois da corrida (ADR 399): numa série de um país, a nota passa a ser o extremo da série inteira. HD-20, HD-13 e HD-14,
3 corridas cada: 9 de 9 certas.

**Custo do sandbox:** os tokens sobem 4 284 por pergunta, Δ = [+1 999; +6 823], porque o modelo escreve o código. A
mediana da latência praticamente não muda: 8,8 s sem sandbox e 9,0 s com ele, Δ = +0,2 [−1,0; +1,2]. A métrica
secundária "frase sinalizada" deixou de existir com a ADR 394. No sem_sandbox, 6 respostas foram devolvidas ao modelo
por um marcador sem citação; 5 foram reescritas.

Limites: houve uma corrida por caso no sem_sandbox, e a classificação por operação foi feita depois de ler as respostas,
por isso é exploratória. A métrica principal foi pré-registada e é ela que sustenta a conclusão.
