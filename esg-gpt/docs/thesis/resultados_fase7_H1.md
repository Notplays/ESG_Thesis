# Resultados da Fase 7 — família H1 (dados, sandbox, verificador)

Sistema congelado no commit `eb707c9` (ADR 390), modelo gpt-5-mini. O completo é a 2.ª
base (`evals/runs/fase7/base2`); as outras condições correram no mesmo commit, numa
worktree. Subconjunto pré-registado `numericos_H1` (34 casos do retido 1 + 34 do retido
2, semente 20261202). Uma corrida por caso, exceto no sem_verificador, que tem 3 (`--repeat 3`),
resumidas por maioria. O sem_verificador é a corrida da ADR 391 (`condicoes/sem_verificador_391/`, commit
`6945852` = `eb707c9` mais só a leitura das partes pela morada); a corrida antiga, com o acoplamento descrito na
H1c, fica em `condicoes/sem_verificador/` e `sem_verificador_rep/` como registo. Estatística como na ADR 382: o caso é a
unidade, McNemar exato, IC95% por bootstrap (10 000, semente 20261201), Holm na família
H1 aplicado só às métricas principais. Cada comparação foi feita com todos os casos (n = 68) e
sem os casos tocados (n = 56). Resultados em `evals/runs/fase7/condicoes/estatistica_H1_391.json` (o `estatistica_H1.json` é o da corrida antiga).

Nota de procedimento: a 1.ª corrida do isolado no retido 1 perdeu-se. Um erro na fila da repetição
escreveu por cima do ficheiro. O isolado do retido 1 foi corrido de novo, no mesmo commit, e os números abaixo vêm
dessa corrida. Dos agregados guardados, a corrida perdida tinha, no retido 1, 24 erros e 10 abstenções. A nova
tem 29 e 5. As conclusões não mudam. A taxa de abstenção do isolado varia de corrida para corrida.

## H1 e H1a — o que valem as ferramentas, e os dados sozinhos

| Condição | Número certo | Número errado | Absteve-se | Casos com números sem fonte |
|---|---|---|---|---|
| isolado (sem ferramentas) | 0 | 56 | 12 | 61 |
| sem_verificador (maioria de 3) | 67 | 0 | 1 | 0 |
| completo | 67 | 0 | 1 | 0 |

- **H1 (isolado → completo), acerto numérico:** 0,000 → 0,985, Δ = +0,985 [+0,956; +1,000], p < 10⁻⁴ depois de Holm.
  Sem os casos tocados é 0,000 → 1,000.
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
  para 7,9 s no completo (Δ = −1,5 [−2,3; −0,1]), porque o gpt-5-mini raciocina longamente mesmo sem ferramentas.
  Os tokens multiplicam-se por 10 (1 883 → 19 428 por pergunta) e as idas ao modelo sobem de 1 para 1,35.

Leitura: só os dados tornam a resposta numérica possível. Os números que o modelo dá
de memória são, na maioria, plausíveis, desatualizados e errados. Quando o indicador não é exatamente
o que conhece, o modelo troca-o por um vizinho, às vezes dizendo-o, às vezes sem o dizer.

Defeitos de redação comuns às duas condições, que não dependem do verificador: o sinal negativo repetido
("diminuíram -3.729%" no HD-01, "redução de -2.585%" no HD-03) e um número inteiro sem
separador de milhares ("162139 people" no HL2-17).

## H1c — o que vale o verificador

**Resultado pré-registado (métrica principal, erro numérico): nulo.** 0,000 → 0,000, p = 1,0 (n = 68; sem os
casos tocados, n = 56, igual). Lacuna 0,015 → 0,015: uma abstenção em cada condição, em casos diferentes.

Esta é a corrida da ADR 391. A primeira corrida do sem_verificador não isolava a verificação: com o verificador
desligado, as PARTES dos marcadores (`{v1:year}`, o nome do país, o do indicador) também deixavam de ser lidas da
morada, e o texto mostrava o valor do pai no lugar do ano ("71.288 anos em 71.288"). Nas 3 corridas antigas, as 97
citações de ano estragadas eram todas cópias criadas pelo servidor, nenhuma declarada pelo modelo, e 36 dos 68 casos
saíam com pelo menos um defeito por maioria. A ADR 391 separou as duas funções: sem verificação, as partes leem-se da
morada e as citações do modelo ficam como ele as declarou. O resultado pré-registado não mudou (era 0,015 → 0,000,
p = 1,0).

**Leitura caso a caso (exploratória, não pré-registada).** A métrica principal mede se o número pedido aparece no
texto, e não se o resto da frase está certo. Foram lidas uma a uma as 204 respostas do sem_verificador (3 corridas) e
comparadas com as 68 do completo.

| Defeito visível ao leitor | sem_verificador, corrida 1 / 2 / 3 | maioria de 3 | completo |
|---|---|---|---|
| ano no lugar do valor, vindo do servidor (a antiga cópia do pai) | 0 / 0 / 0 | 0 | 0 |
| valor calculado na escala errada ("2.99e-06 toneladas por habitante") | 4 / 5 / 3 | 4 | 0 |
| ano no lugar do valor, declarado pelo modelo ("2024%") | 2 / 2 / 1 | 1 | 1 |

- **Os defeitos de ano do servidor desapareceram** (0 em 204, eram 97 citações). Confirma a atribuição: vinham do
  acoplamento, não do modelo.
- **Escala, origem no modelo, 4 casos por maioria (HD-18, HD2-15, HD2-17, HD2-18).** Num rácio entre um indicador em
  Mt e a população ou a força de trabalho, o código gerado às vezes multiplica por 10⁶ e às vezes não. O servidor
  já refaz o rácio na escala fixa antes de devolver o resultado do `run_analysis` (2,992 t por pessoa, ADR 369), mas
  o resultado traz também a saída crua do código, e o modelo às vezes copia essa (2,99 × 10⁻⁶) e escreve
  "toneladas". Com o verificador, o leitor vê o valor que a morada serve, o do servidor; sem ele, vê a cópia do
  modelo. Nas 18 corridas do completo destes 6 casos (base 1, base 2 e a corrida da opção B), a escala sai sempre
  certa. Também aparece
  "0.000582 t of CO2 per million US$" para 581,7 (HD-16 e HD2-16, 1 corrida cada). A regra automática (três ordens de
  grandeza do valor do completo) marcou 13 corridas; uma é um falso positivo: o HD2-18, na 2.ª corrida, escreve
  "4.28e-06 Mt CO2e per person", que está certo. Ficam 12. A métrica principal não vê nenhuma: o arnês conta todas
  como corretas. Por maioria, 4 casos contra 0 no completo (McNemar exato, p = 0,125).
- **Ano no lugar do valor, declarado pelo modelo (5 corridas, 4 casos; maioria só no HL-15).** O modelo cita o
  `{v1}` com `field: "year"` numa frase que pede o valor: HL-13 "was 2024%", HL-15 "is 2025", HL2-09 "2024 personas
  por km²", HL2-18 "2022% em 2022". O arnês conta-as como abstenção, não como erro. O verificador NÃO corrige esta
  classe: no completo, o HL-16 sai "fue 2024% en 2024", com a frase sinalizada (é a `frase_sinalizada` 0,000 →
  0,015). Ocorre nas duas condições e é a mesma classe que ficou como limitação no congelamento (ADR 390).
- **Outros defeitos, iguais nas duas condições:** o sinal negativo repetido ("diminuíram -3.729%", HD-01 e HD-03), o
  número inteiro sem separador ("162139", HL2-17) e, numa corrida do HD2-11, dois marcadores sem citação que saem
  como lacuna ("Quénia —% em 2024"); o modelo deu o nome `v1` às três citações.

O que a tese pode dizer:
- **Resultado confirmatório:** com a métrica pré-registada, o verificador não muda o acerto numérico (nulo). Com os
  dados e o sandbox, o modelo copia os números bem: 67 de 68 casos certos sem verificação.
- **O que o verificador acrescenta:** substitui a cópia do modelo pelo valor que o servidor serve. Neste conjunto,
  isso corrige a escala dos valores calculados que o modelo copia da saída crua do código (4 de 68 casos por
  maioria, 12 de 204 corridas), um erro que a métrica de acerto não vê. Não corrige o ano escrito no lugar
  do valor; sinaliza-o.

Limites que a tese deve declarar:

1. A contagem dos defeitos é posterior à observação e exploratória; o resultado confirmatório é o nulo. A leitura
   caso a caso da primeira corrida atribuiu os defeitos de ano ao modelo; a inspeção das citações mostrou que vinham
   do servidor (97 em 97). A atribuição foi corrigida, e a condição foi corrida de novo sem o acoplamento (ADR 391).
2. A corrida da ADR 391 é de um commit diferente do congelado (`6945852` = `eb707c9` mais só a leitura das partes no
   ramo desligado; o ramo ligado não muda).
3. A métrica principal herdou uma cegueira do arnês: aceita o valor pedido em qualquer ponto do texto e não verifica
   o ano nem a escala. É uma limitação do desenho da avaliação, não do sistema.
4. O completo tem uma corrida por caso no subconjunto da H1, e o sem_verificador tem três. Com 4 casos contra 0, a
   diferença na escala não é significativa (p = 0,125).
5. A condição não testa o padrão de endereçamento em si: nas duas, o modelo escreve o número numa citação
   estruturada. Uma condição em que o modelo escreve os números livremente no texto fica como trabalho futuro.

## H1b — o que vale o sandbox

Subconjunto pré-registado `derivadas_H1b`: 20 + 20 casos derivados. Em 4 deles (as médias da última
década) não há valor de verdade, e por isso a métrica principal fica com n = 36. Na condição
sem_sandbox, o `run_analysis` sai da lista de ferramentas. O modelo faz as contas ele próprio, e uma citação `computed` guarda o valor
que ele DECLARA, marcado `declared_unverified`. O servidor também não calcula por ele (ADR 383).

**Resultado pré-registado (métrica principal, acerto numérico):** 0,417 → 1,000,
Δ = +0,583 [+0,417; +0,750], p < 10⁻⁴ depois de Holm. Sem os casos tocados: 0,423 → 1,000 (n = 26).
O completo acerta os 36 casos. O sem_sandbox acerta 15 e erra 21.

As 40 respostas, lidas uma a uma e agrupadas pela operação que a pergunta pede:

| Operação | n | Sem sandbox (certos) | Completo | O que corre mal sem sandbox |
|---|---|---|---|---|
| selecionar o ano ou o país extremo | 8 | 8 | 8 | nada: não há aritmética |
| valor direto (densidade) | 1 | 1 | 1 | nada |
| diferença em pontos percentuais | 6 | 5 | 6 | HD2-12: "en — es de — puntos", porque o modelo não conseguiu citar a diferença |
| variação percentual | 6 | 1 | 6 | 4 falham por menos de 1 % (−3,695 % contra −3,729 %); o HD-03 dá 2,751 % para uma queda de −2,585 % |
| rácio entre países | 4 | 0 | 4 | falham por menos de 0,1 %, e 3 ficam certos na precisão mostrada; mas o HD2-06 e o HD2-07 negam a própria conta ("No computed ratio … is available here") |
| crescimento anual composto | 4 | 0 | 4 | erros de 8 %, 16 %, 34 % e 387 %; o HD2-08 calcula pontos percentuais por ano em vez de uma taxa composta |
| por habitante, trabalhador ou PIB (mudança de unidade) | 7 | 0 | 7 | 6 ficam mil vezes abaixo ("0.00677 toneladas por habitante" contra 6,776); o HD-18 acerta o número e escreve "Mt" em vez de toneladas |
| média da última década | 4 | — | — | sem verdade; a janela escolhida pelo modelo (2014–2023) não é a do completo (2016–2024) |

Leitura:

- **Sem o sandbox, o modelo acerta o que não exige contas ou exige só uma subtração.** Acerta 14 de
  15 casos de seleção, valor direto e diferença. Falha 0 de 21 das outras
  operações, sem exceção, contando o acerto com a tolerância do sistema (10⁻⁶).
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

**Custo do sandbox:** os tokens sobem 5 011 por pergunta, Δ = [+2 252; +8 176], porque o modelo escreve o código. A mediana
da latência não muda: 10,4 s sem sandbox e 9,5 s com ele, Δ = [−2,0; +0,4]. A métrica secundária "frase sinalizada" é 0,050 → 0,000, com p = 0,5.

Limites: houve uma corrida por caso, e a classificação por operação foi feita depois de ler as respostas,
por isso é exploratória. A métrica principal foi pré-registada e é ela que sustenta a conclusão.
