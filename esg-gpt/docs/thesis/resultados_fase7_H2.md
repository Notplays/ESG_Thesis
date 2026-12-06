# Resultados da Fase 7 — família H2 (decisão de recuperar, ciclos, recusas)

Sistema congelado em `eb707c9` (ADR 390), gpt-5-mini.

## H2a — recuperação escolhida vs forçada

Na condição forçada (`FORCE_RETRIEVAL=true`), o próprio `agent_step` monta a primeira chamada ao
`search_esg_documents` e salta o modelo nessa iteração. A única diferença entre as condições é QUEM
decide a chamada. Houve 3 corridas por caso em cada condição: no completo, a 2.ª base mais o `completo_rep` (×2);
na forçada, `--repeat 3`. O caso é a unidade: maioria nas métricas binárias, média nas contínuas.
Subconjuntos pré-registados: `interpretativas_H3_H2a` (28) e `factuais_H2a` (30).

### Resultado pré-registado

Métrica principal: a proporção de casos interpretativos em que o juiz interveio (reescreveu ou
retirou frases), com n = 22.

| | Completo (escolhida) | Forçada | Δ [IC95%] | p (McNemar, Holm) |
|---|---|---|---|---|
| juiz interveio | 0,773 | 0,500 | −0,273 [−0,545; 0,000] | 0,109 |

**Nulo ao nível de 5 %.** Sem os casos tocados (n = 18): 0,778 → 0,556, p = 0,219.

### Métricas secundárias

| Métrica | Completo | Forçada | Δ [IC95%] |
|---|---|---|---|
| fidelidade, interpretativas (n = 22) | 0,866 | 0,922 | **+0,056 [+0,020; +0,092]** |
| latência p50, factuais (n = 30) | 7,8 s | 14,8 s | **+7,0 s [+3,6; +8,7]** |
| latência p95, factuais | 22,9 s | 36,3 s | +13,4 s [−1,7; +20,6] |
| tokens, factuais | 23 306 | 24 051 | +745 [−1 395; +3 709] |
| idas ao modelo, factuais | 1,56 | 1,56 | 0,00 |
| acerto numérico, factuais com verdade (n = 14) | 1,000 | 0,929 | −0,071 (p = 1,0) |

### Leitura caso a caso — interpretativas

1. **Nas interpretativas, o modelo já pesquisa sempre que deve.** No completo, pesquisou nas 66 corridas
   interpretativas com cobertura (22 casos × 3 corridas). Nos 4 casos sem cobertura (HK), as duas condições deram knowledge mode
   nas 12 corridas. A pergunta "pesquisar ou não" nunca esteve em jogo nestes casos. O que a H2a mede aqui é
   quem escreve a pesquisa e em que momento.
2. **Os excertos que chegam ao modelo são os mesmos.** A sobreposição (Jaccard) dos excertos entre as condições é de 0,954. Dentro de cada
   condição, entre corridas, é de 0,96 a 0,97. Isto é esperado, porque o reranker pontua a pergunta do utilizador e não a
   pesquisa do modelo (ADR 351). A escrita da pesquisa só conta no estágio 1, e com um corpus filtrado por país
   isso quase não muda nada (ver a H3).
3. **A fidelidade sobe e as intervenções do juiz descem, com os MESMOS excertos.** A diferença está na forma
   como o modelo escreve, não no que recebe. As respostas da forçada são mais curtas (mediana de 16
   afirmações contra 18,5). Com a pesquisa forçada, os excertos são o primeiro resultado de
   ferramenta da conversa, antes de qualquer outra coisa. O mecanismo não ficou estabelecido: é uma observação, não uma
   explicação.
4. **A forçada tem um custo: pesquisas repetidas.** A pesquisa do servidor corre antes de os países estarem
   resolvidos pelo modelo, e o modelo volta a pesquisar a seguir em 30 das 66 corridas (no completo, em 3 de 66). As idas
   ao modelo não sobem, porque a 1.ª chamada salta o modelo, mas a pesquisa paga-se duas vezes.

### Leitura caso a caso — factuais

| | Completo | Forçada |
|---|---|---|
| corridas que passam no arnês | 90 / 90 | 79 / 90 |
| regime das 90 corridas | numérico 64, sem regime 26 | numérico 42, **knowledge mode 29**, fundamentado 3, sem regime 16 |

1. **Forçar a pesquisa numa pergunta de números custa 7 s e não dá nada em troca.** A pesquisa em si demora
   6,8 s em média: tradução, estágio 1 e reranker. Numa pergunta de números, nada passa o limiar,
   e o turno fica marcado como knowledge mode.
2. **Erros no regime (6 corridas).** A resposta está certa, com o número tirado da API, e o turno fica registado como
   "respondido do conhecimento do modelo" e não sai `verified`. Por exemplo: HL-14 "Existem 64 espécies de mamíferos
   ameaçadas na Tailândia"; HT2-01 "5.136 nascimentos por mulher". O leitor não vê aviso nenhum; o erro
   fica no estado e na auditoria. Mesmo assim, o sistema afirma uma proveniência falsa.
3. **Respostas com defeitos (5 corridas).** O HL-10 dá "A taxa de participação na força de trabalho no Peru … foi
   2025%" nas 3 corridas; o HL2-09 dá "2024 habitantes por km²". O ano entra no lugar do valor, e é a mesma classe de
   defeito que levou a rejeitar a opção B (ADR 390). No completo não apareceu em nenhuma das 90 corridas. Há
   também 1 corrida do HT-03 em que o modelo recusa comparar a qualidade da água, por não haver um indicador
   chamado "água".
4. **Perguntas sobre o sistema e sobre os metadados ficam iguais.** Respostas como "como verificas os números" ou "quem produz o
   Gini" mantêm-se. Algumas mudam de regime para knowledge mode sem mudar o texto. O HF2-04 (Brasil
   em 2050) passa a fundamentado e cita os cenários do CCDR, o que é aceitável.
5. **Mistas (HZ):** a forçada desvia o HZ-02 para knowledge mode em 2 de 3 corridas.

### O que a tese deve dizer

- Pré-registado: a diferença na intervenção do juiz não é significativa (p = 0,11, n = 22).
- **Deixar o modelo decidir quando pesquisar não custa nada nas interpretativas:** ele pesquisa
  sempre que deve, e os excertos que recebe são os mesmos. **Nas factuais, protege a resposta:**
  forçar a pesquisa duplica a latência mediana (7,8 → 14,8 s), regista mal a proveniência em 6 de 90
  corridas e introduz 5 respostas com defeitos.
- A forçada dá mais fidelidade nas interpretativas (+0,056), com os mesmos excertos. É um efeito na
  escrita cujo mecanismo não foi isolado. Uma variante "o servidor pesquisa primeiro só nas interpretativas"
  poderia juntar o melhor das duas condições. Fica como trabalho futuro, não foi testada.

## H2b — ciclos limitados (descritiva)

Na 2.ª base completa (152 casos), as chamadas de ferramentas por caso têm p50 = 4, p95 = 8 e máximo de 22. O máximo é o
HF-01, que andava às voltas à procura de um indicador inexistente; foi corrigido na ADR 389, fora do
congelamento. Nenhum caso terminou por um guarda de execução (recursão ou orçamento de tokens):
`motivos_terminais` está vazio.

## H2c — recusa e recuperação (descritiva)

> **Passou para a H1c (ADR 396).** As recusas passaram a ser do verificador, e a condição sem verificador
> desliga-as. A recusa e recuperação é agora a parte descritiva da H1c (`resultados_fase7_H1.md`, corrida do
> `9bd498d`: 0 recusas sem verificador, 8 em 240 corridas no completo). O registo abaixo é o da 2.ª base completa,
> no `eb707c9`, e fica como estava. Depois disso o sistema ficou com três recusas (ADR 398): marcador sem citação,
> cobertura e resposta sem pesquisar.

13 dos 152 casos tiveram pelo menos uma recusa do servidor, num total de 15 recusas. Em 13 delas o modelo reescreveu a
resposta (`rewritten`) e em 2 não mudou nada. Motivos: marcador sem citação (8), cobertura incompleta (2),
resposta sem ter pesquisado (2), valor calculado que nunca foi calculado (1), candidato errado
(1), a chamada escrita no texto da resposta (1).
