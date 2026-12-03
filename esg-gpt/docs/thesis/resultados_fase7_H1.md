# Resultados da Fase 7 — família H1 (dados, sandbox, verificador)

Modelo gpt-5-mini. A família H1 corre no commit `72a1c1d` (ADR 394), que descongelou o sistema para simplificar o
verificador: serve o valor da morada e deteta o que está errado, e a escala dos rácios passou a ser decidida na origem,
no `run_analysis`. O isolado é a corrida do commit congelado `eb707c9` (ADR 390): corre fora do grafo, e nada do que
mudou lhe toca. Subconjuntos pré-registados `numericos_H1` (34 casos do retido 1 + 34 do retido 2, semente 20261202) e
`derivadas_H1b` (20 + 20). O completo e o sem_verificador têm 3 corridas por caso (`--repeat 3`), resumidas por maioria;
o sem_sandbox tem uma. As corridas estão em `condicoes/{completo,sem_verificador,sem_sandbox}_394/`. As do `eb707c9` e
da ADR 391 ficam como registo. Houve 14 corridas perdidas por indisponibilidade da API do Banco Mundial
(`worldbank_unavailable`), fora do denominador. Nenhum caso ficou sem medida, porque o HD2-14 do sem_sandbox foi
corrido de novo. Estatística como na ADR 382: o caso é a unidade, McNemar exato, IC95% por bootstrap (10 000, semente
20261201), Holm na família H1 aplicado só às métricas principais. Cada comparação foi feita com todos os casos (n = 68)
e sem os casos tocados (n = 56). Resultados em `evals/runs/fase7/condicoes/estatistica_H1_394.json`.

Nota de procedimento: a 1.ª corrida do isolado no retido 1 perdeu-se. Um erro na fila da repetição
escreveu por cima do ficheiro. O isolado do retido 1 foi corrido de novo, no mesmo commit, e os números abaixo vêm
dessa corrida. Dos agregados guardados, a corrida perdida tinha, no retido 1, 24 erros e 10 abstenções. A nova
tem 29 e 5. As conclusões não mudam. A taxa de abstenção do isolado varia de corrida para corrida.

## H1 e H1a — o que valem as ferramentas, e os dados sozinhos

| Condição | Número certo | Número errado | Absteve-se | Casos com números sem fonte |
|---|---|---|---|---|
| isolado (sem ferramentas) | 0 | 56 | 12 | 61 |
| sem_verificador (maioria de 3) | 68 | 0 | 0 | 0 |
| completo (maioria de 3) | 67 | 0 | 1 | 0 |

- **H1 (isolado → completo), acerto numérico:** 0,000 → 0,985, Δ = +0,985 [+0,956; +1,000], p < 10⁻⁴ depois de Holm.
  Sem os casos tocados é 0,000 → 0,982 (n = 56). A abstenção do completo é o HL-03 (ver H1c).
- **H1a (isolado → sem_verificador), erro numérico:** 0,824 → 0,000, Δ = −0,824 [−0,912; −0,735],
  p < 10⁻⁴ depois de Holm. A H1a mede as FERRAMENTAS, não só os dados: no subconjunto há 28 casos
  derivados, e no sem_verificador esses casos correm com o sandbox ligado. É a H1b que isola o sandbox.
- **Os dados sozinhos: a H1a nas consultas.** Uma consulta não envolve cálculo, e nela a diferença entre as
  duas condições são só os dados. Análise secundária, decidida depois de ver os resultados (2026-12-03) e
  fora do pré-registo; o caso continua a ser a unidade, McNemar exato e bootstrap como acima, sem Holm
  (`evals/h1a_por_tipo.py`).

  | Tipo | n | Erro, isolado | Erro, sem_verificador | Δ [IC95%] | b / c | p |
  |---|---|---|---|---|---|---|
  | consulta | 40 | 0,875 | 0,000 | −0,875 [−0,975; −0,775] | 0 / 35 | < 10⁻⁴ |
  | derivada | 28 | 0,750 | 0,000 | −0,750 [−0,893; −0,571] | 0 / 21 | < 10⁻⁴ |

  Sem os casos tocados: consulta n = 36, 0,861 → 0,000; derivada n = 20, 0,750 → 0,000 (p = 0,0001). O
  acerto nas consultas passa de 0 em 40 para 40 em 40. A escada fica assim: os dados (H1a nas consultas),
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
  para 7,4 s no completo (Δ = −2,1 [−2,9; −0,8]), porque o gpt-5-mini raciocina longamente mesmo sem ferramentas.
  Os tokens multiplicam-se por 10 (1 883 → 18 821 por pergunta) e as idas ao modelo sobem de 1 para 1,30.

Leitura: só os dados tornam a resposta numérica possível. Os números que o modelo dá
de memória são, na maioria, plausíveis, desatualizados e errados. Quando o indicador não é exatamente
o que conhece, o modelo troca-o por um vizinho, às vezes dizendo-o, às vezes sem o dizer.

Defeitos de redação comuns às duas condições, que não dependem do verificador: o sinal negativo repetido
("diminuíram -3.729%" no HD-01, "redução de -2.585%" no HD-03) e um número inteiro sem
separador de milhares ("162139 people" no HL2-17).

## H1c — o que vale o verificador

**Resultado pré-registado (métrica principal, erro numérico): nulo.** 0,000 → 0,000, p = 1,0 (n = 68; sem os casos
tocados, n = 56, igual). Lacuna 0,000 → 0,015: uma abstenção por maioria no completo (HL-03), p = 1,0.

**O que mudou desde a ADR 391.** Na corrida anterior, a única diferença visível entre as duas condições era a escala:
num rácio entre um indicador em Mt e a população, o modelo copiava às vezes a saída crua do código (2,99 × 10⁻⁶) e
escrevia "toneladas". O servidor já refazia o rácio na escala certa (ADR 369), e o verificador servia esse valor; sem
ele, o leitor via a cópia (4 casos por maioria contra 0, p = 0,125). A ADR 394 corrigiu isto na origem: quando o
servidor decide a escala, o resultado do `run_analysis` deixa de trazer o número cru. Na mesma ADR, o verificador
perdeu os deveres que não eram verificar: a escala, a troca do país pelo nomeado na frase, a reescrita da janela de
anos, as notas sobre frases que não conseguia corrigir e a reescrita da frase pelo LLM.

**Leitura caso a caso (exploratória, não pré-registada).** Lidas as 400 respostas das duas condições (3 corridas
cada), contra as citações:

| Defeito visível ao leitor | sem_verificador (3 corridas) | completo (3 corridas) | ADR 391, sem_verificador |
|---|---|---|---|
| valor calculado na escala errada | 0 de 196 | 0 de 204 | 12 de 204 (4 casos por maioria) |
| ano no lugar do valor, declarado pelo modelo | 1 de 196 (HL-10) | 3 de 204 (HL-03 ×2, HL-10) | 5 de 204 (4 casos) |
| marcador de ano sobre um cálculo sem ano | 0 | 1 (HD2-09) | — |

- **A escala desapareceu nas duas condições.** Com o número cru fora do resultado da ferramenta, o modelo copia o
  valor certo. A única diferença que o verificador fazia neste conjunto passou a ser feita na origem.
- **Ano no lugar do valor.** O modelo cita o `{v1}` com `field: "year"` numa frase que pede o valor: "a esperança de
  vida na Indonésia é de 2024 anos" (HL-03), "foi de 2025%" (HL-10). Ocorre em 4 de 400 corridas (1,0 %), todas em
  consultas (4 de 235, 1,7 %), e em 2 dos 68 casos (2,9 %); só o HL-03, no completo, o tem na maioria das corridas. Os
  casos mudam de corrida para corrida (na ADR 391 foram HL-13, HL-15, HL2-09 e HL2-18), por isso é um deslize do
  modelo e não um caso difícil. O verificador nunca o corrigiu: é o modelo que declara pedir o ano, e o servidor
  serve o ano. O arnês conta-o como abstenção.
- **HD2-09, 1 corrida do completo:** "from 19.107 (1096.3) to 19.107 (10644.49)". O modelo pediu o ano a um
  resultado calculado que não tem ano, e o verificador servia o valor do cálculo no lugar dele. Corrigido depois da
  corrida (ADR 394): um ano que a morada não tem é um marcador sem valor. A métrica principal não muda: o arnês lê o
  `v1`, que estava certo.
- **O que o verificador deteta:** 2 desvios entre o valor declarado e o servido no completo (ambos no HD2-09), que vão
  para a fila de análise e para a auditoria, e 0 marcadores por resolver.
- **Outros defeitos, iguais nas duas condições:** o sinal negativo repetido ("diminuíram -3.729%") e o número inteiro
  sem separador de milhares, como na corrida anterior.

O que a tese pode dizer:
- **Resultado confirmatório:** com a métrica pré-registada, o verificador não muda o acerto numérico (nulo). Com os
  dados e o sandbox, o modelo copia os números bem: 68 de 68 casos certos sem verificação.
- **O resultado tornou-se mais forte, não mais fraco.** Na ADR 391, o verificador corrigia um erro real (a escala),
  mas esse erro vinha de o servidor mostrar ao modelo dois números para a mesma coisa. Corrigida a origem, a
  verificação deixa de mudar o que o leitor vê. Num sistema em que o modelo endereça os valores e o servidor os
  serve, é o endereçamento que faz o trabalho, e a verificação fica com a deteção: conta desvios e marcadores sem
  valor, e não reescreve.

Limites que a tese deve declarar:

1. A contagem dos defeitos é posterior à observação e exploratória; o resultado confirmatório é o nulo.
2. A família H1 corre num commit diferente do congelado (`72a1c1d`, ADR 394); a H2 e a H3 ficam no `eb707c9`. A
   correção do HD2-09 é posterior à corrida e não muda nenhuma métrica.
3. A métrica principal herdou uma cegueira do arnês: aceita o valor pedido em qualquer ponto do texto e não verifica
   o ano nem a escala. É uma limitação do desenho da avaliação, não do sistema.
4. A condição não testa o padrão de endereçamento em si: nas duas, o modelo escreve o número numa citação
   estruturada. Uma condição em que o modelo escreve os números livremente no texto fica como trabalho futuro.

## H1b — o que vale o sandbox

Subconjunto pré-registado `derivadas_H1b`: 20 + 20 casos derivados; o completo é a maioria de 3 corridas. Em 4 deles (as médias da última
década) não há valor de verdade, e por isso a métrica principal fica com n = 36. Na condição
sem_sandbox, o `run_analysis` sai da lista de ferramentas. O modelo faz as contas ele próprio, e uma citação `computed` guarda o valor
que ele DECLARA, marcado `declared_unverified`. O servidor também não calcula por ele (ADR 383).

**Resultado pré-registado (métrica principal, acerto numérico):** 0,417 → 1,000,
Δ = +0,583 [+0,417; +0,750], p < 10⁻⁴ depois de Holm. Sem os casos tocados: 0,423 → 1,000 (n = 26).
O completo acerta os 36 casos. O sem_sandbox acerta 15 e erra 21, como na corrida do `eb707c9`, com duas trocas:
o HD2-12 passa a citar a diferença, e o HD2-02 escreve "15.4%" para 15,417 %, que a tolerância estrita conta como
erro.

As 40 respostas, lidas uma a uma e agrupadas pela operação que a pergunta pede. A descrição das falhas vem da
leitura da corrida do `eb707c9`; na do `72a1c1d` os desfechos por caso são os mesmos, exceto as duas trocas acima.

| Operação | n | Sem sandbox (certos) | Completo | O que corre mal sem sandbox |
|---|---|---|---|---|
| selecionar o ano ou o país extremo | 8 | 8 | 8 | nada: não há aritmética |
| valor direto (densidade) | 1 | 1 | 1 | nada |
| diferença em pontos percentuais | 6 | 6 | 6 | nada |
| variação percentual | 6 | 0 | 6 | 5 falham por menos de 1 % (−3,695 % contra −3,729 %; "15.4%" contra 15,417 %); o HD-03 dá 2,751 % para uma queda de −2,585 % |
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
- **O sistema avisa o leitor.** Das 40 respostas sem sandbox, 32 saem com baixa confiança.
  As outras 8 são `verified` e não têm conta nenhuma: são seleções e valores diretos.
  Uma resposta sem sandbox nunca sai como verificada se tiver uma conta.
- **O sandbox também resolve a janela.** Nas 4 médias da última década, sem sandbox o modelo escolhe 2014–2023.
  Com o cálculo do servidor, a janela é a dos dados (2016–2024 ou 2016–2023).
  Os dois valores não se comparam e nenhum foi pontuado. É uma diferença de definição, não um erro medido.

**Custo do sandbox:** os tokens sobem 5 060 por pergunta, Δ = [+2 900; +7 290], porque o modelo escreve o código. A mediana
da latência sobe 2,3 s, de 8,6 s sem sandbox para 10,9 s com ele, Δ = [+0,2; +3,6]; sem os casos tocados o intervalo
inclui o zero ([−0,4; +2,8]). A métrica secundária "frase sinalizada" deixou de existir com a ADR 394.

Limites: houve uma corrida por caso no sem_sandbox, e a classificação por operação foi feita depois de ler as respostas,
por isso é exploratória. A métrica principal foi pré-registada e é ela que sustenta a conclusão.
