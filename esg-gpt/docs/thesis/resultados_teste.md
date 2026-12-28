# Resultados dos conjuntos de teste

Fonte dos números do Capítulo 5. Substitui, para os resultados principais, os `resultados_fase7_*.md`, que passam a
ser validação. Decisões: ADR 463 a 467. Há dois testes, em duas versões do sistema:

| | Primeiro teste | Segundo teste |
|---|---|---|
| Perguntas | 55: 20 consulta (HL4), 20 cálculo (HD4), 15 interpretativas (HI4) | 40 de cálculo (HD5) |
| Commit | `8a1d1e7` | `94ced32` (com as correções da ADR 466) |
| O que vale como teste | consultas, H2 e H3 | **H1 nas perguntas de cálculo** |
| O que passou a desenvolvimento | as 20 HD4 | nada |

As 20 HD4 correram primeiro como teste, deram 0,50 → 0,80 na H1b (p de Holm 0,0625) e levaram às correções do
produto. Por isso já não são novas para a versão corrigida, e a tese tem de dizer esta ordem.

# Segundo teste: H1 em 40 perguntas de cálculo

## O que correu

| | |
|---|---|
| Sistema | commit `94ced32`, congelado antes de as perguntas existirem |
| Perguntas | 40 de cálculo (`evals/teste2_dataset.yaml`, sha256 `1499a64f…f5`): 36 indicadores, 50 países, 4 línguas |
| Corridas | 3 por pergunta, 4 condições, uma só vez; 2026-12-28 10:47 a 12:44 UTC |
| Prompts | contextualizer 2.29.0, mental_arithmetic 1.2.0 (C1), prose_numbers 1.5.0 (C2), orchestrator_system 1.49.0 (C3) |
| Reproduzir | `C=94ced32 evals/correr_teste2.sh`; `evals/estatistica_teste.py --teste2 --escala-errada C1:HD5-34:2.47,C1:HD5-34:247,C1:HD5-35,C1:HD5-36:0.21,C1:HD5-37:0.58,C1:HD5-38,C3:HD5-38` |

## Resultados

| Condição | Respostas certas (120) | Erradas | Abstenções | Perguntas certas (40) |
|---|---|---|---|---|
| C0, só o modelo | 26 | 56 | 38 | 8 |
| C1, com dados | 58 | 62 | 0 | 19 |
| C2, com dados e cálculo no servidor | 116 | 4 | 0 | 39 |
| C3, completo com verificador | 114 | 5 | 0 | 39 |

No C3, uma resposta (HD5-01) não foi avaliada, por indisponibilidade da API do World Bank.

| Hipótese | Métrica principal | Antes → depois | Δ [IC95 %] | p | p (Holm) |
|---|---|---|---|---|---|
| H1a, C0 → C1 | erro numérico | 0,525 → 0,525 | 0,000 [−0,175; +0,175] | 1,000 | 1,000 |
| H1b, C1 → C2 | acerto | 0,475 → 0,975 | +0,500 [+0,350; +0,650] | < 0,0001 | < 0,0001 |
| H1c, C2 → C3 | erro numérico | 0,025 → 0,025 | 0,000 [0,000; 0,000] | 1,000 | 1,000 |

- **H1b confirmada.** 20 perguntas melhoram e nenhuma piora. Parte dos erros do C1 são de arredondamento, mas não todos:
  com tolerância de 0,1 % ficam 27 contra 39 (p = 0,0005), e com 1 % ficam 29 contra 39 (p = 0,002). Esta análise estava
  declarada antes. Os erros grandes do C1 estão nas médias de vários anos, nas taxas de crescimento compostas e na
  escala das divisões (0,35 g por dólar em vez de 346).
- **H1a não confirmada nas perguntas de cálculo.** O acerto sobe de 0,200 para 0,475 (p = 0,001), mas a taxa de erro não
  desce: sem dados o modelo abstém-se em 38 de 120 respostas, e com dados responde sempre e erra as contas. Nas 20 consultas do
  primeiro teste o erro desce de 19 para 0 perguntas (p < 0,0001; análise secundária, feita depois de ver os resultados).
  Os dados resolvem as consultas; o cálculo precisa do servidor.
- **H1c sem diferença.** O C2 já erra só uma pergunta em 40, e não sobra erro que o verificador possa evitar.

Mediana de latência: C1 8,4 s, C2 8,0 s, C3 9,5 s. Tokens médios: 16 576, 16 227 e 19 854.

## Regra da escala

Fixada antes. Foram lidas as respostas aceites sem um número a menos de 0,5 % do certo. Passam a erradas 9 do C1
(HD5-34 duas, HD5-35 três, HD5-36 duas, HD5-37 uma, HD5-38 uma) e 1 do C3 (HD5-38, 0,763 em vez de 763). Sem a regra, o C1
teria 67 certas e a H1b seria 0,550 → 0,975 (p < 0,0001); a H1a seria 0,525 → 0,450 (p = 0,63). As conclusões não mudam.

## O que falhou no C2 e no C3

| Pergunta | Resposta | Certo | C2 | C3 | Causa |
|---|---|---|---|---|---|
| HD5-38 Nicarágua, ha por 1 000 km² | 448,98 | 763,13 | 2/3 | 3/3 | usou só floresta primária (448,98), apesar de a pergunta pedir toda; uma do C2 usou a área florestal e uma do C3 errou a escala |
| HD5-07 Malásia, perda média de árvores | 122 989,75 | 391 432 | 1/3 | 1/3 | a mesma troca de indicador |
| HD5-09 Japão / Reino Unido, camas | 2,15 | 5,24 | 1/3 | 0/3 | valor errado, causa por apurar |
| HD5-23 Espanha, ano do máximo | 2019 | 2019 | 0/3 | 1/3 | a resposta está certa; o avaliador julgou-a desatualizada. Fica como o avaliador a deu |

O que resta são sobretudo escolhas erradas de indicador. O verificador não as vê: 448,98 existe e está bem calculado, mas
responde a outra pergunta. Nada disto foi corrigido.

# Primeiro teste: 55 perguntas

Os números de cálculo (HD4) desta parte são agora de desenvolvimento.

## O que correu

| | |
|---|---|
| Sistema | commit `8a1d1e7`, congelado antes de qualquer pergunta do teste |
| Modelo | gpt-5-mini-2025-08-07 (Azure) |
| Perguntas | 55: 20 consulta, 20 cálculo, 15 interpretativas (`evals/teste_dataset.yaml`, sha256 `8ea12218…49`) |
| Corridas | 3 por pergunta; 2026-12-27 22:14 a 2026-12-28 03:00 UTC; C1 e correção da H2 repetidos a 28, 09:26 a 09:54 |
| Falhas externas | nenhuma; todas as respostas foram avaliadas |
| Prompts | contextualizer 2.28.0, orchestrator_system 1.49.0 (C3), prose_numbers 1.5.0 (C2, produção), mental_arithmetic 1.2.0 (C1), grounding_judge 1.6.0, hyde 1.0.0, baseline_closed_book 1.2.0, analysis_generate_code 1.4.0 |
| Reproduzir | `evals/correr_teste.sh`; estatística: `evals/estatistica_teste.py --escala-errada C1:HD4-14:0.12,C3:HD4-14,C2:HD4-14:1227,producao:HD4-14:1227` |

Estatística: a unidade é a pergunta, com a maioria das 3 corridas. McNemar exato, IC95 % por bootstrap, Holm nas três
métricas principais da H1.

## Desvios ao plano, a declarar na tese

1. **C1 corrido duas vezes.** Sem sandbox, o sistema carregava um prompt que pede marcadores (`{v1}`), mas sem
   verificador nada os preenche: 23 de 120 respostas saíram sem número. Era um defeito da montagem da condição e
   favorecia o nosso sistema. O prompt 1.2.0 é o do C2 com as instruções de cálculo trocadas.
2. **Correção da H2 corrida duas vezes.** A primeira usou a versão 1.1.0 do prompt em vez da congelada (1.5.0).
3. **Regra da escala, decidida depois de ver as respostas.** O avaliador aceita valores que diferem por uma potência
   de dez (Mt e kt, por exemplo). No HD4-14 (Cazaquistão, kg por dólar) isso aceitava 1227 kg e 0,12 kg em vez de
   1,23 kg. Contam como erradas em todas as condições: C1 uma resposta, C2 uma, C3 três, produção três.
4. As perguntas foram escritas por um agente separado, que não era totalmente cego (ADR 463), e o gold não foi
   revisto por uma pessoa.

As primeiras corridas do C1 e da correção estão em `evals/runs/teste/invalidos/`.

## H1 — dados, cálculo e verificação

Respostas certas, em 120 por condição (40 perguntas × 3):

| Condição | Consulta (60) | Cálculo (60) | Total | Abstenções |
|---|---|---|---|---|
| C0, só o modelo | 4 | 14 | 18 | 14 |
| C1, com dados | 59 | 30 | 89 | 1 |
| C2, com dados e cálculo no servidor | 59 | 48 | 107 | 1 |
| C3, completo com verificador | 60 | 52 | 112 | 0 |
| Produção (descritiva) | 60 | 46 | 106 | 0 |

| Hipótese | Métrica principal | n | Antes → depois | Δ [IC95 %] | p | p (Holm) |
|---|---|---|---|---|---|---|
| H1a, C0 → C1 | erro numérico | 40 | 0,800 → 0,250 | −0,550 [−0,725; −0,350] | < 0,0001 | 0,0001 |
| H1b, C1 → C2 | acerto, cálculo | 20 | 0,500 → 0,800 | +0,300 [+0,100; +0,500] | 0,031 | 0,0625 |
| H1c, C2 → C3 | erro numérico | 40 | 0,100 → 0,075 | −0,025 [−0,125; +0,050] | 1,000 | 1,000 |

- **H1a confirmada.** Os dados são o que mais conta. Nas consultas, 4 em 60 certas sem dados e 59 em 60 com dados.
- **H1b não confirmada a 5 % depois de Holm** (0,0625). O sentido é o esperado: 6 perguntas melhoram e nenhuma piora.
  Análise secundária, feita depois de ver os resultados: em 4 das 6 (HD4-01, 02, 04, 05) o erro do C1 é inferior a
  0,1 % (−45,84 % em vez de −45,83 %). Com uma tolerância de 0,1 % ou de 1 %, a diferença desce para 15 contra 17 em
  20 (p = 0,5). Só as taxas de crescimento compostas (HD4-07, HD4-08) têm erros grandes: 4,03 % em vez de 6,99 %.
- **H1c sem efeito demonstrado.** O C2 já erra pouco, e os erros que restam não são do tipo que o verificador vê.

Mediana de latência nas numéricas: C1 7,3 s, C2 7,5 s, C3 8,4 s, produção 6,9 s. Tokens médios: 14 749, 15 365,
18 506 e 15 403.

### O que falhou

| Pergunta | Resposta | Certo | C1 | C2 | C3 |
|---|---|---|---|---|---|
| HD4-12 Rússia, ano mínimo da esperança de vida | 2005 | 1994 | 3/3 | 3/3 | 0/3 |
| HD4-13 Suíça, artigos por milhão de habitantes | 23 197,82 (o total) | 2 685,50 | 3/3 | 2/3 | 3/3 |
| HD4-14 Cazaquistão, kg de CO2 por dólar | 1 227 (C1: 0,12) | 1,23 | 1/3 | 1/3 | 3/3 |
| HD4-15 Países Baixos, t por km² | 5 544,99 (C1: outros) | 5 545,00 | 3/3 | 3/3 | 0/3 |
| HD4-16 Finlândia, patentes por 100 000 trabalhadores | 1 557 (o total) | 55,61 | 3/3 | 3/3 | 2/3 |
| HL4-19 Madagáscar, mamíferos ameaçados | recusa por fora de âmbito | 133 | 1/3 | 1/3 | 0/3 |

No C1 falham também as contas feitas de cabeça: HD4-01, 02, 07 e 08 (3/3), HD4-04 e 05 (2/3), HD4-03 (1/3).

**Leitura para a discussão.** As respostas erradas do C3 saíram marcadas como verificadas. O verificador confere de
onde vem o número, não se a frase descreve bem a conta: "23 197,82 por milhão" cita um valor que existe, com a
unidade errada. É um limite do desenho e não uma falha pontual.

## H2 — deteção de defeitos e correção

Defeitos injetados em respostas certas do C3; 40 respostas sem defeito servem de controlo.

| | Morada (C3) | Prosa |
|---|---|---|
| Detetados | 164 de 169 | 68 de 77 |
| Estruturais | 102 de 102 | — |
| Valor errado | 29 de 29 | 29 de 29 |
| Ano ou país errado | 33 de 38 | 39 de 48 |
| Falsos alarmes | 0 de 40 | 0 de 40 |

O que escapa é o ano ou o país errado quando a morada existe, e o ano errado em valores calculados.

**Correção depois da recusa (prosa): 64 de 68**, com latência mediana de 1,4 s; 58 à primeira tentativa. As quatro que
falham são de duas perguntas. No HD4-12 o modelo trocou o ano por outro errado. No HD4-13 repôs a resposta de base, mas o
avaliador conta-as como não corrigidas: guarda o valor com 6 algarismos (23 197,8) e o texto escreve 23 197,82. Além disso,
essa resposta de base já estava errada. O total fica como o avaliador o deu.

## H3 — recuperação de documentos (15 perguntas)

| | recall@3 norm. | recall@10 | MRR | Fidelidade |
|---|---|---|---|---|
| R0 densa | 0,700 | 0,803 | 0,922 | 0,876 |
| R1 densa + reranker | 0,700 | 0,749 | 0,844 | 0,879 |
| R2 híbrida + reranker (C3) | 0,700 | 0,708 | 0,791 | 0,866 |
| R3 = R2 + HyDE | 0,700 | 0,771 | 0,883 | 0,883 |
| BM25 | 0,456 | 0,496 | 0,594 | — |

- **Nenhum componente melhora a métrica principal** (Δ = 0 nos três passos). A pesquisa densa simples iguala ou supera a
  configuração usada.
- HyDE sobre R2: recall@10 +0,063 [0,017; 0,123] e MRR +0,092 [0,007; 0,203], com mais 3,5 s de latência.
- **Com e sem documentos:** cobertura dos pontos esperados 45,6 % contra 37,3 %, Δ +0,082 [−0,011; +0,170]. Inconclusivo.
  Contradições por resposta: 0,00 contra 0,04.
- Recuperação forçada: fidelidade 0,879, sem diferença relevante.
- A fidelidade média de R2 varia ligeiramente nas comparações emparelhadas (0,862 e 0,868), porque algumas respostas não
  têm frases avaliadas.
- **Falhas do C3:** HI4-10 (subsídios) perguntou "que país?" em 2 de 3; HI4-12 (Hanói) disse não ter dados de cidades e não
  pesquisou, em 3 de 3.

**Knowledge Mode:** ativou nas 12 respostas às quatro perguntas de validação sem cobertura (HK-01, HK-02, HK2-01,
HK2-02). Estas perguntas não são novas.

## Limites

- Amostra pequena: 40 perguntas de cálculo na H1 e 15 na H3. Um resultado sem diferença não prova que não há efeito.
- As perguntas dos dois testes foram escritas por um agente, e o gold não foi revisto por uma pessoa. No segundo, o
  contexto do agente trazia notas do projeto (Rússia e Bielorrússia, divisões por testar); declarou que não as usou.
- As duas partes do teste correram em versões diferentes do sistema.
- Em produção, o contextualizer 2.29.0 do segundo teste tem o número 2.30.0, com o mesmo texto (ADR 468).
- Um só modelo, um só fornecedor e um só catálogo.
- O sistema em produção tem o código do segundo teste (ADR 466), posterior ao que foi avaliado nas consultas, na H2 e na
  H3. A tese tem de o dizer.
