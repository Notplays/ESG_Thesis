# Resultados da Fase 7 — família H2 (decisão de recuperar, ciclos, recusas)

> **Validação.** Os resultados principais da tese passam a ser os do conjunto de teste: `resultados_teste.md` (ADR 465).

A H2a corre no sistema final, commit `1a5247d`, gpt-5-mini (corridas `condicoes/{completo,forcada}_final/`,
`final.sh`, 2026-12-06/07). A H2b e a H2c abaixo são o registo da 2.ª base, no `eb707c9` (ADR 390). As corridas da H2a
no `eb707c9` (`forcada/`, `completo_rep/`, `estatistica_H2a.json`) ficam como registo.

## H2a — recuperação escolhida vs forçada

Na condição forçada (`FORCE_RETRIEVAL=true`), o próprio `agent_step` monta a primeira chamada ao
`search_esg_documents` e salta o modelo nessa iteração. A única diferença entre as condições é QUEM
decide a chamada. Houve 3 corridas por caso em cada condição (`--repeat 3`). O caso é a unidade: maioria nas métricas
binárias, média nas contínuas. Subconjuntos pré-registados: `interpretativas_H3_H2a` (28) e `factuais_H2a` (30).
Estatística em `evals/runs/fase7/condicoes/estatistica_final.json`.

### Resultado pré-registado

Métrica principal: a proporção de casos interpretativos em que o juiz interveio (reescreveu ou
retirou frases), com n = 22.

| | Completo (escolhida) | Forçada | Δ [IC95%] | p (McNemar, Holm) |
|---|---|---|---|---|
| juiz interveio | 0,727 | 0,591 | −0,136 [−0,409; +0,136] | 0,508 |

**Nulo.** Sem os casos tocados (n = 18): 0,778 → 0,667, p = 0,688. No `eb707c9` também era nulo (0,773 → 0,500,
p = 0,109).

### Métricas secundárias

| Métrica | Completo | Forçada | Δ [IC95%] |
|---|---|---|---|
| fidelidade, interpretativas (n = 22) | 0,875 | 0,919 | **+0,044 [+0,002; +0,086]** |
| latência p50, factuais (n = 30) | 6,9 s | 14,5 s | **+7,6 s [+4,7; +9,0]** |
| latência p95, factuais | 17,1 s | 30,4 s | **+13,3 s [+8,1; +16,7]** |
| tokens, factuais | 21 978 | 23 756 | **+1 778 [+720; +3 014]** |
| idas ao modelo, factuais | 1,44 | 1,54 | +0,10 [0,00; +0,21] |
| acerto numérico, factuais com verdade (n = 14) | 1,000 | 1,000 | 0,000 (p = 1,0) |

Sem os casos tocados, a fidelidade fica +0,046 [−0,005; +0,093]: o intervalo já toca o zero.

### Leitura caso a caso — interpretativas

1. **Nas interpretativas, o modelo já pesquisa sempre que deve.** No completo, pesquisou nas 66 corridas
   interpretativas com cobertura (22 casos × 3 corridas) e nas 12 dos 4 casos sem cobertura (HK), que dão knowledge
   mode nas duas condições. As 6 corridas restantes são de dois casos mistos que o sistema responde com os números da
   API, sem pesquisar, e que na forçada também ficam numéricos. A pergunta "pesquisar ou não" nunca esteve em jogo
   nestes casos. O que a H2a mede aqui é quem escreve a pesquisa e em que momento.
2. **Os excertos que chegam ao modelo são os mesmos.** Na corrida do `eb707c9` a sobreposição (Jaccard) dos excertos
   entre as condições era de 0,954, e dentro de cada condição, entre corridas, de 0,96 a 0,97. A recuperação não mudou
   desde então. Isto é esperado, porque o reranker pontua a pergunta do utilizador e não a pesquisa do modelo (ADR
   351). A escrita da pesquisa só conta no estágio 1, e com um corpus filtrado por país isso quase não muda nada (ver a
   H3).
3. **A fidelidade sobe um pouco com os MESMOS excertos.** A diferença está na forma como o modelo escreve, não no que
   recebe. Com a pesquisa forçada, os excertos são o primeiro resultado de ferramenta da conversa. O efeito é pequeno
   (+0,044) e fica no limite da significância sem os casos tocados. O mecanismo não ficou estabelecido: é uma
   observação, não uma explicação.
4. **A forçada tem um custo: pesquisas repetidas.** A pesquisa do servidor corre antes de os países estarem
   resolvidos pelo modelo, e o modelo volta a pesquisar a seguir em 39 das 84 corridas interpretativas (no completo, em
   6). A 1.ª chamada salta o modelo, mas a pesquisa paga-se duas vezes.

### Leitura caso a caso — factuais

| | Completo | Forçada |
|---|---|---|
| corridas que passam no arnês | 90 / 90 | 83 / 90 |
| regime das 90 corridas | numérico 60, sem regime 30 | numérico 43, **knowledge mode 30**, fundamentado 3, sem regime 14 |

1. **Forçar a pesquisa numa pergunta de números custa 7,6 s e não dá nada em troca.** A pesquisa em si é tradução,
   estágio 1 e reranker. Numa pergunta de números, nada passa o limiar, e o turno fica marcado como knowledge mode.
2. **Proveniência mal registada (7 corridas).** A resposta está certa, com o número tirado da API, e o turno fica
   registado como "respondido do conhecimento do modelo" e não sai `verified`: HL-10 nas 3 corridas ("77.029% em
   2025"), HT-03 nas 3 (a comparação da qualidade da água entre a Polónia e o Brasil, 67,59 % e 68,23 %) e HL2-09 numa
   ("47.667 em 2024"). O leitor não vê aviso nenhum; o erro fica no estado e na auditoria. Mesmo assim, o sistema
   afirma uma proveniência falsa.
3. **O ano no lugar do valor desapareceu.** No `eb707c9` a forçada escrevia "foi 2025%" no HL-10 e "2024 habitantes por
   km²" no HL2-09; no sistema final esses dois números estão certos nas duas condições. Há, porém, uma corrida com
   números errados, na forçada (corrigido em 2026-12-20, leitura à mão): HU2-01, corrida 1 (área florestal do Brasil
   ao longo do tempo) escreve "1990: 58.547%, 2000: 58.547%, 2010: 58.547%, 2020: 58.547%, 2024: 2024". O modelo
   repete o endereço do valor de 2024 nos outros anos e põe o endereço do ano no lugar do valor; o de 1990 é ≈ 74 %
   (resposta do completo). Os números vêm da API, por isso o verificador aceita e o arnês passa. É um erro
   referencial, a classe que o H2 deteta pior (15/69). Uma corrida em 90; não há prova de que a pesquisa o cause.
4. **Perguntas sobre o sistema e sobre os metadados ficam iguais.** Algumas mudam de regime para knowledge mode sem
   mudar o texto; 3 corridas passam a fundamentado.
5. **O contexto forçado não acrescenta informação relevante à resposta** (2026-12-20, leitura à mão das 30 corridas
   em knowledge mode e dos casos que mais mudam). Nas 30 corridas em knowledge mode, o texto diz o mesmo que a
   corrida correspondente do completo, por outras palavras: o mesmo número da API, a mesma recusa ou a mesma
   clarificação; o rótulo não leva o modelo a escrever com o que sabe. Quando há excertos acima do limiar, entram só
   como rodapé de fontes, sem nenhuma frase tirada deles: HL2-14 (corrupção no Vietname) cita um capítulo do CCDR
   sobre clima, HL2-05 (fertilidade em Moçambique) cita dois capítulos do CCDR, e o juiz salta ambos
   (`no_qualitative_content`). No HF2-04 (floresta do Brasil em 2050) o juiz remove uma frase e perde-se a explicação
   de que 2050 não tem dados. O corpus são relatórios, não documentação dos indicadores, por isso numa pergunta de
   números não há o que acrescentar.

### O que a tese deve dizer

- Pré-registado: a diferença na intervenção do juiz não é significativa (p = 0,51, n = 22).
- **Deixar o modelo decidir quando pesquisar não custa nada nas interpretativas:** ele pesquisa
  sempre que deve, e os excertos que recebe são os mesmos. **Nas factuais, protege a resposta:**
  forçar a pesquisa duplica a latência mediana (6,9 → 14,5 s), aumenta os tokens e regista mal a proveniência em 7 de
  90 corridas, sem melhorar nenhum número nem acrescentar informação relevante ao texto.
- A forçada dá um pouco mais de fidelidade nas interpretativas (+0,044), com os mesmos excertos. É um efeito na
  escrita, pequeno, cujo mecanismo não foi isolado. Uma variante "o servidor pesquisa primeiro só nas interpretativas"
  poderia juntar o melhor das duas condições. Fica como trabalho futuro, não foi testada.

## H2b — ciclos limitados (descritiva)

Na 2.ª base completa (152 casos), as chamadas de ferramentas por caso têm p50 = 4, p95 = 8 e máximo de 22. O máximo é o
HF-01, que andava às voltas à procura de um indicador inexistente; foi corrigido na ADR 389, fora do
congelamento. Nenhum caso terminou por um guarda de execução (recursão ou orçamento de tokens):
`motivos_terminais` está vazio.

## H2c — recusa e recuperação (descritiva)

> **Passou para a H1c (ADR 396).** As recusas passaram a ser do verificador, e a condição sem verificador
> desliga-as. A recusa e recuperação é agora a parte descritiva da H1c (`resultados_fase7_H1.md`, corrida final:
> 0 recusas sem verificador, 6 em 204 corridas no completo). O registo abaixo é o da 2.ª base completa,
> no `eb707c9`, e fica como estava. Depois disso o sistema ficou com três recusas (ADR 398): marcador sem citação,
> cobertura e resposta sem pesquisar.

13 dos 152 casos tiveram pelo menos uma recusa do servidor, num total de 15 recusas. Em 13 delas o modelo reescreveu a
resposta (`rewritten`) e em 2 não mudou nada. Motivos: marcador sem citação (8), cobertura incompleta (2),
resposta sem ter pesquisado (2), valor calculado que nunca foi calculado (1), candidato errado
(1), a chamada escrita no texto da resposta (1).

## Revisão da orientadora (2026-12) — H2 como deteção e correção de defeitos

Análise **pedida na revisão da orientadora, não pré-registada**. Corre no commit entregue `1a5247d`. Com o novo
desenho, H2a passa a ser a deteção de defeitos e H2b a correção depois da recusa. A comparação recuperação
escolhida vs forçada (secção H2a acima) fica como análise complementar.

**Procedimento.** O completo correu uma vez nos casos `numericos_H1` ∪ `derivadas_H1b` com o estado final guardado
(`evals/h2_captura.py` → `h2_estados/retido{1,2}.states.jsonl`). As bases são só as respostas `verified` (63: 29 do
retido 1, 34 do retido 2). Ficaram de fora 17 `delivered_incomplete`. A cada base o `evals/h2_defeitos.py` aplica um
defeito à submissão final e submete-a de novo pelo `agent_step` real, com o LLM substituído por uma resposta fixa. A
deteção conta quando há recusa, morada por resolver ou divergência material. Os defeitos referenciais (D4, D5, D9) são
**consistentes**: mudam a morada e o valor declarado para o do ponto errado, para não serem apanhados pelo valor.

| Defeito | Família | Detetados |
|---|---|---|
| D1 citação em falta | estrutural | 63/63 |
| D2 morada inexistente (ano 1900) | estrutural | 49/49 |
| D8 marcador com duas moradas | estrutural | 41/41 |
| D6 número escrito à mão, sem marcador | estrutural | 0/16 |
| D3 valor declarado ×1,1 | valor | 49/49 (o servidor corrige, baixa confiança) |
| D4 ano errado (consistente) | referencial | 15/41 (todos repostos pelo servidor, ADR 383) |
| D5 país errado (consistente) | referencial | 0/6 |
| D7 ano errado na frase | referencial | 0/22 |
| D9 indicador errado | referencial | n = 0 (sem casos aplicáveis) |
| OK0 submissão intacta | controlo | 0/63 falsos positivos |

Precisão 1,0 (0 falsos positivos em 63). Por família: estrutural 153/169, valor 49/49, referencial 15/69. O recall
global (217/287) depende da mistura de defeitos e não se reporta sozinho. Os 15 D4 "detetados" não passam pelo
verificador: quando a pergunta pede o valor mais recente, o `agent_step` repõe a morada no último ano antes de o
verificador a ver. Uma primeira versão do script não contava esta reposição e dava 0/41 (`h2_estados/h2a.json`, guardado
como registo). Os números corretos, no `1a5247d`, estão em `h2_estados/v2/retido{1,2}_v1_entregue.json`.

**Leitura.** O verificador garante a **fidelidade numérica** (o número é o da fonte na morada citada) e a integridade
estrutural das citações. Não garante a **correção referencial** (fora da reposição do ano pelo servidor): uma morada válida mas errada, com o valor certo
dessa morada, passa. Um número escrito à mão, sem marcador, também passa (D6). Ambos são limitações a declarar. Não se
muda o código, pela regra pós-tese.

**H2b — correção depois da recusa.** O `evals/h2_correcao.py` retoma o grafo real (modelo real) a partir de cada
variante recusada e conta como corrigida a resposta que termina `verified` com os mesmos valores servidos que a base.
As citações do campo ano não contam: citar "2024" como valor ou só na morada dá a mesma resposta ao leitor. Resultado
em `h2_estados/h2b.json`. Uma primeira corrida contava essas citações e deu 136/153; os 17 casos "falhados" estavam
todos certos (`h2b_criterio_com_anos.json`, guardada como registo).

| Defeito recusado | Corrigidos |
|---|---|
| D1 citação em falta | 62/63 |
| D2 morada inexistente | 49/49 |
| D8 marcador com duas moradas | 41/41 |
| **Total** | **152/153 (99,3 %)** |
| OK0 sem defeito (falsas correções) | 0 de 63 respostas válidas alteradas |

O custo da correção é de 1 ida extra ao modelo em 148 casos e 2 idas em 5, com uma latência mediana de 2,5 s (p95 de
4,4 s) por correção. A única falha (HD-03, D1) termina com os anos em branco: "caiu −2,585 % entre — e —". O modelo
citou a variação três vezes, em vez de citar os dois pontos de onde ela vem.

**Leitura.** Quando o verificador recusa, o modelo corrige quase sempre, e numa só ida. As respostas que já estavam
certas nunca foram estragadas. A garantia do sistema depende, portanto, do que o verificador deteta, não da
capacidade de correção do modelo.

### Verificador v2 (pós-diagnóstico, ADR 447)

**Para a tese, uma frase só:** depois deste diagnóstico, uma versão do verificador com quatro verificações de
referência (o ano pedido, o ano escrito, o país nomeado e o número escrito à mão) foi desenvolvida no retido 1, usado
como retido de desenvolvimento, e testada no retido 2. Detetou 34 de 43 defeitos referenciais, sem falsos positivos,
e não recusou nenhuma resposta em 120 corridas reais. Não substitui o sistema medido (`1a5247d`).

O detalhe (comparação defeito a defeito, McNemar, limitações, nota de procedimento, regressão) está na ADR 447 e em
`h2_estados/v2/` e `completo_v2/`. Não vai para o texto, para não duplicar números.



### H2a nos dois braços — o modelo escreve vs o servidor insere (ADR 449)

Pedido do David (2026-12-21) para H2 complementar H1c: os mesmos defeitos aplicados ao braço em que o **modelo
escreve** cada número (C2, regra da prosa da ADR 397/406) e ao braço em que o **servidor insere** a partir de uma
morada citada (C3, verificador). Emparelhado: as mesmas 63 bases `verified` e os mesmos resultados de ferramenta. No
braço da prosa o defeito é aplicado ao texto servido (`evals/h2_prosa.py`) e conferido pela régua da prosa: todo o
número escrito tem de existir nos resultados de ferramenta, excertos ou pergunta, em qualquer arredondamento ou escala.

| Defeito | Família | Servidor insere (C3) | Modelo escreve (prosa) |
|---|---|---|---|
| D1, D2, D8 (citação, morada) | estrutural | 153/153 | não aplicável (não há moradas) |
| D6 número à mão | estrutural | 0/16 | = D3 (todo o número é escrito) |
| D3 valor ×1,1 | valor | 49/49 (o valor servido vem da morada) | 47/51 (só detetado) |
| D4 ano errado, valor desse ano | referencial | 0/41 detetados (15 repostos pelo servidor, ADR 383) | 0/43 |
| D5 país errado, valor desse país | referencial | 0/6 | 0/6 |
| D7 ano errado na frase | referencial | 0/22 | 0/55 |
| OK0 sem defeito | controlo | 0/63 | 0/63 |

Os n diferem entre braços porque os pontos aplicáveis diferem (o texto servido tem mais anos e números do que as
citações). Os 4 D3 que passam na prosa são coincidências: o número alterado existe noutra forma na fonte (70 e 53
estão lá; 38 = 0,379 em escala; 9,0 ≈ 8,9 arredondado). A régua do servidor atual (`_conferir_a_prosa`, com a conta
mental da ADR 443) dá exatamente os mesmos números (`prosa/h2a_prosa_regua_servidor_atual.json`).

**Leitura.** Nos defeitos de valor, os dois braços detetam quase tudo. No C3 o defeito altera o valor declarado, que
nunca é servido: o número vem sempre da morada, por isso um valor errado não chega à resposta. Na prosa tem de ser
detetado e devolvido ao modelo, o que custa uma ida (hoje, em produção, a régua só avisa o leitor, ADR 406); uma
coincidência com outro valor da fonte passa. Nos referenciais, nenhum dos dois
garante a morada certa; o C3 só ganha onde o servidor repõe o ano (ADR 383). A proveniência não é exclusiva do C3: o
modelo que escreve também pode citar a morada de cada número (fazia-o antes; foi retirado para poupar tokens), e então
as verificações de referência do v2 (ADR 447, 34/43) aplicam-se aos dois. A diferença que fica é que no C3 o número
vem da morada, e na prosa número e morada são duas afirmações que é preciso conferir uma contra a outra.

### Morada inferida no braço da prosa (ADR 450)

Regra nova (`src/agents/morada_inferida.py`), determinista: para cada número da prosa, os pontos do turno cujo valor,
arredondado às casas escritas, é esse número (a "morada inferida"); se a frase nomeia anos (ou, com vários países,
países) e nenhuma morada inferida bate com eles, deteta. Desenvolvida só no retido 1 (uma correção: números do nome do
indicador, "15-64", não são valores), congelada, testada no retido 2. Régua = prosa (ADR 397) + morada inferida.

| Retido 2 (teste) | Régua da prosa | + morada inferida |
|---|---|---|
| D3 valor ×1,1 | 26/28 | 27/28 |
| D4 ano errado, valor desse ano | 0/24 | 23/24 |
| D5 país errado | 0/5 | 0/5 |
| D7 ano errado na frase | 0/31 | 23/31 |
| OK0 falsos positivos | 0/34 | 0/34 |

Falsos positivos em respostas reais do C2 (H1c, 240 corridas; aproximação: os resultados de ferramenta são os de outra
corrida da mesma pergunta, capturados na H2): 1 caso em 40 (3 corridas, HD2-15), onde um valor calculado (2,99 t per capita) coincide com um ponto de 1984.
Fica como medido. O que passa: frases sem ano nem país, valores derivados (sem ponto de origem), séries com o mesmo
valor em anos seguidos, números com menos de 2 algarismos significativos, e a troca entre dois países nomeados na
mesma frase (D5, a mesma limitação do v2).

**R3 (depois do teste).** Frase sem ano → a morada inferida tem de ser do ano pedido ou do último com dados (o
`ano_pedido` do v2). Retido 1: D4 16/19 → 17/19, sem falsos positivos; retido 2 igual. Dados em
`prosa/h2a_inferida_r3_*.json`.

**Custo dos dois modos (H1c, 68 casos emparelhados, média das 3 corridas por caso).** C3 − C2, mediana das diferenças
com IC 95 % bootstrap: latência −2,3 s [−2,8; −1,5] (C2 9,9 s, C3 6,9 s), tokens +672 [+644; +705] por pergunta (o
prompt dos marcadores), idas ao modelo +0, recusas +0. A latência depende do fornecedor e não se atribui ao modo. O
mecanismo do C3 no `1a5247d` são ~1 550 linhas (`verifier.py` + `value_refs.py`); a régua da prosa e a morada inferida
são ~460 (`numeros.py` + `morada_inferida.py`), sem marcadores no prompt. As linhas não se comparam como custo: o C3
inclui a renderização, as unidades e as moradas.

**Para a tese (revisão do subagente, 2026-12-21).** A H2a nos dois braços (ADR 449) fica no texto. A morada inferida
fica fora do Abstract e do 1.5: uma frase no Cap. 5, junto à do v2, e uma no Cap. 6. Frase proposta para o Cap. 5:
"After the evaluation, a deterministic rule that infers the data point from the written number and checks it against
the years and countries named in the sentence was developed on held-out set 1 and tested once on held-out set 2. Like
the post-diagnosis verifier in C3, it detected most wrong-year defects in prose, without false detections on unaltered
answers, but not swapped countries; it is not part of the evaluated system." Custos na H1c, uma frase: o C3 gasta cerca
de 5 % mais tokens por pergunta (as instruções dos marcadores), com as mesmas idas ao modelo; a latência não se
atribui ao modo. Não afirmar: que um modo é melhor ou mais barato no conjunto, comparações entre 23/24 e 19/23, linhas
de código, vantagem de latência.

### H2b no braço da prosa (ADR 451)

`evals/h2_correcao_prosa.py`, no `1a5247d` com `VERIFY_NUMBERS_ENABLED=false` (C2) e o prompt do C2 da H1c
(`orchestrator_system_prose_numbers` 1.1.0, lido sem o ativar). Parte das 129 variantes que a verificação da prosa
detetou na H2a (`prosa/h2a_inferida_variantes.json`), retoma o grafo real com o modelo real e uma recusa simulada com a
forma das do servidor (o sistema avaliado não recusa números em prosa). Corrigida = a volta termina normalmente, a nova
resposta passa a verificação da prosa e tem os valores que a base servia. Pontuação no código atual (`--pontuar`).

| | Corrigidas |
|---|---|
| Valor errado | 44/48 |
| Ano errado (valor de outro ano, ou ano mudado na frase) | 74/81 |
| **Total** | **118/129 (91 %)** |

Custo: 1 ida extra em 115, 2 em 11, 3 em 2, e 1 caso que esgotou o orçamento (16 idas, HD2-13); latência mediana 2,6 s
(p95 5,2 s). As 11 falhas: 6 em que o modelo "corrigiu" para outro ponto coerente (número e ano de 2022 ou 2023, quando
a pergunta pedia o mais recente: passa a verificação, porque o R3 só se aplica a frases sem ano); 3 em que voltou a
escrever um valor de outro ano (HL-17, HD2-19 ×2); 1 sem resposta (orçamento); 1 artefacto de arredondamento (HD2-19:
2,735 escrito 2,74, certo, marcado sem fonte pelo arredondamento em vírgula flutuante da régua). Não comparável com a
H2b do C3 (152/153): lá os defeitos recusados eram estruturais (citação, morada); os de valor o servidor resolve sem o
modelo, e os de ano o v1 não recusava.

## Para o capítulo 5: mapa de controlos (rascunho, 2026-12-22)

Ainda não está no docx (o capítulo 5 ainda não está escrito). Juiz: taxa de intervenção da H3 (secundária) e piloto de
veracidade (`veracidade_do_nao_sustentado.md`, 14 frases parciais); o κ não entra (adenda ao ADR 380).

Read as a model risk control map, the results assign each kind of error to the mechanism that addresses it and state
how far the evidence for each goes (Table 5.x). Errors of recall and calculation are prevented by the architecture:
access to the data removed most wrong or missing numbers, and server-side computation removed the calculation errors
that remained (H1). Errors of value and reference in model-written numbers are detected by deterministic checks: in the
defect-injection tests they caught almost every wrong value and wrong year without
flagging correct answers, but not two countries swapped within one sentence
(H2a); after a refusal, the model corrected nine in ten flagged answers (H2b). Unsupported qualitative claims are
flagged by the grounding judge, which marked at least one sentence in about two thirds of the retrieval answers. This
evidence is of a different kind. In a manual check of fourteen flagged sentences, most flagged elements were true but
absent from the retrieved passages, so the judge measures support by the sources rather than truth, and its accuracy
as a detector was not established. The map therefore separates three levels of assurance: prevention measured on real
runs, detection measured on injected defects, and flagging that is described but not validated. A model risk function
validating such a system could rely on the first two and would treat the third, together with the swapped country, as
residual risk to be disclosed.

| Error | Control | Evidence | Residual risk |
|---|---|---|---|
| Wrong or missing figure (recall) | Data access through tools | H1a, real runs | Few errors remain, all in calculations |
| Calculation error | Server-side computation | H1b, real runs | None observed |
| Wrong value | Deterministic check of model-written numbers | H2a, injected defects | Value that coincides with another source value |
| Value of the wrong year | Inferred data point checked against the sentence and the question | H2a, injected defects | A year the answer never fetched |
| Two countries swapped in one sentence | None | H2a, injected defects | Not detected |
| Unsupported qualitative claim | Grounding judge | H3 flag rate; manual check | Flags missing support, not falsehood; accuracy not established |

**Decisão (2026-12-22):** o braço do C3 sai da H2 na tese. A H2 descreve o que as verificações da escrita pelo modelo
apanham e o que lhes escapa; os resultados do C3 ficam só nas ADRs 449 e 451 e neste ficheiro.

## Morada inferida para valores calculados (R4, ADR 452)

| | antes (R1+R2+R3) | com R4 |
|---|---|---|
| Valor errado (ambos os retidos) | 48/51 | 48/51 |
| Valor de outro ano | 40/43 | 40/43 |
| Ano errado na frase | 41/55 | 47/55 |
| País trocado | 0/6 | 0/6 |
| Respostas intactas assinaladas | 0/63 | 1/63 (HD2-05, erro real) |
| Detetados no total | 129/155 | 135/155 |
| H2b corrigidos | 118/129 | 124/135 |
| De ponta a ponta | 118/155 (76 %) | 124/155 (80 %) |

Anos no total: 81/98 → 87/98. Dados: `prosa/h2a_inferida_contas.json`, `prosa/h2b_prosa_contas_pontuado.json`.

## Controlo preventivo vs detetivo: o servidor escrever mais do que o valor (ideia do David, 2026-12-22)

**Importante, para os capítulos 5 e 6.** Já está uma versão curta no 2.5 (fim do P117).

A ideia: o que as verificações sobre números escritos pelo modelo não apanham não é aleatório. Falha
sempre porque o verificador tem de reconstruir, a partir do texto, a proveniência que o modelo não teve
de dizer. Se o servidor escrevesse também o **ano**, o **país** e, numa seleção, o **critério** ("o
maior", "o vencedor") ao lado de cada valor, e cada frase usasse **uma só fonte** (uma tool call, uma
tabela), essas classes de erro deixavam de ser possíveis em vez de só detetáveis. Fica um só erro: citar
o ponto errado, verificável contra a pergunta (R3).

O que o H2 mostra que falha, e que isto resolveria por construção:
- dois países trocados na mesma frase (0/6 no H2a);
- o superlativo errado ("o maior foi 2015" com o par 2015/5.2 verdadeiro) — **não medido no H2a**,
  encontrado por inspeção da regra (nenhuma regra verifica o critério);
- ano ambíguo: "2.008 %" lido como o ano 2008 (HD2-08); o verificador não sabe se 2023 é ano ou valor;
- país por adjetivo ("a economia brasileira") — o nome não está na lista, o país fica por verificar;
- um ano que a resposta nunca foi buscar passa (HD-01, HD2-01, HD2-02);
- falso alarme possível do R4 numa frase com um valor do lookup e um calculado ("em 2013 era 0.9 e
  cresceu 30.6% entre 2014 e 2024"); não apareceu nas respostas reais.

Porque NÃO virou o H2 (decisão de 2026-12-22): parte é verdade por construção; o H1c já mostrou que a
inserção não muda a exatidão (o ganho é garantia, não menos erros); o H2 já mudou três vezes. A parte
empírica (fluência, latência, se o modelo cumpre) fica para trabalho futuro.

### Para o capítulo 5 (rascunho, inglês)

> The errors that the checks on model-written numbers miss share one cause. Two countries swapped within
> one sentence, a year that the answer never fetched, a year that cannot be told apart from a value, and
> a country named by an adjective all arise because the verifier must reconstruct from the text the
> provenance that the model never had to state. When the server inserts the numbers, that provenance is
> known. In the evaluated system the server inserts only the value; the year and the country around it
> are still written by the model. If the server also wrote the year, the country and, for a selection,
> the criterion beside each value, and each sentence drew on a single data source, these errors would
> become impossible rather than merely detectable; the only error left would be citing the wrong data
> point, which can be checked against the question. In model risk terms, the checks on model-written
> numbers are a detective control whose coverage H2 measures, and insertion extended in this way would be
> a preventive control. H1c found that insertion did not change accuracy; its value lies in this
> assurance, not in fewer errors.

### Para o capítulo 6 (trabalho futuro, inglês)

> Server insertion can be extended to the year, the country and the selection criterion beside each
> value, with one data source per sentence. Whether answers remain fluent, how latency changes, and
> whether the errors that H2 misses disappear in practice are open empirical questions.

### Por tipo de erro: o que o servidor a escrever evitaria, e como (para a discussão do H2)

Por construção, **não medido**. Escrever assim no capítulo 5 ("would be prevented by construction").

| Erro (família H2a) | Verificação sobre a escrita do modelo (H2a) | Inserção atual (só o valor) | Inserção alargada (valor + ano + país + critério) | Como |
|---|---|---|---|---|
| Valor errado (D3) | quase todos apanhados; falha quando coincide com outro ponto | evitado | evitado | o valor é lido da morada citada |
| Valor de outro ano (D4) | maioria; falha em séries com o mesmo valor | possível (o ano do texto é do modelo) | evitado | o servidor escreve o ano da morada ao lado do valor |
| Ano errado na frase (D7) | maioria; falha num ano que a resposta não foi buscar | possível | evitado | idem |
| País errado (D5) / troca na frase | 0/6 | possível | evitado | o servidor escreve o país da morada |
| Janela de um cálculo | R4; falha com código livre | possível | evitado | o servidor escreve "entre 2014 e 2024" a partir do `inputs_used` |
| Superlativo ("o maior") | não verificado | possível | evitado | o servidor escreve o critério a partir da seleção que calculou |
| Ponto errado escolhido (ano ou país que a pergunta não pediu) | R3 quando a frase não tem ano | possível, verificável contra a pergunta | o único que sobra; verificável contra a pergunta (R3) | — |
| Indicador errado | não verificado | possível | possível | nenhuma das duas resolve; fica para o juiz ou para o leitor |

Ideia para o texto: cada falha do H2a corresponde a um campo que o modelo escreve e que o servidor sabe.
O que nenhuma arquitetura resolve é a escolha do ponto, e sobretudo do indicador.
