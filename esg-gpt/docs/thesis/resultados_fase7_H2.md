# Resultados da Fase 7 — família H2 (decisão de recuperar, ciclos, recusas)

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
   km²" no HL2-09; no sistema final os números estão certos nas duas condições. Nenhuma corrida factual tem um número
   errado.
4. **Perguntas sobre o sistema e sobre os metadados ficam iguais.** Algumas mudam de regime para knowledge mode sem
   mudar o texto; 3 corridas passam a fundamentado.

### O que a tese deve dizer

- Pré-registado: a diferença na intervenção do juiz não é significativa (p = 0,51, n = 22).
- **Deixar o modelo decidir quando pesquisar não custa nada nas interpretativas:** ele pesquisa
  sempre que deve, e os excertos que recebe são os mesmos. **Nas factuais, protege a resposta:**
  forçar a pesquisa duplica a latência mediana (6,9 → 14,5 s), aumenta os tokens e regista mal a proveniência em 7 de
  90 corridas, sem melhorar nenhum número.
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
