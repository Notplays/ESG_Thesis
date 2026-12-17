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

Desenvolvido **depois** do diagnóstico acima, só com as bases do retido 1, e testado no retido 2. Não é pré-registado
e não substitui o v1: o sistema medido na tese continua a ser o `1a5247d`. Quatro verificações determinísticas, numa
recusa nova (`reference_retry`): o ano citado é o que a pergunta pede, o ano escrito na frase vem de uma citação ou
da pergunta, o país de cada número está nomeado na sua frase (numa resposta sobre vários países) e um número escrito
à mão bate com os dados. Mesmas bases, mesmos defeitos, v1 e v2 no mesmo código (`VERIFIER_V2_ENABLED`):

| Retido 2 (teste) | v1 | v2 |
|---|---|---|
| Estruturais (D1, D2, D6, D8) | 84/94 | **94/94** |
| Valor (D3) | 27/27 | 27/27 |
| Referenciais | 8/43 | **34/43** |
| — D4 ano errado | 8/23 | 19/23 |
| — D5 país trocado | 0/5 | 0/5 |
| — D7 ano errado na frase | 0/15 | 15/15 |
| D6 número à mão | 0/10 | 10/10 |
| Falsos positivos (OK0) | 0/34 | 0/34 |

McNemar exato sobre as 164 variantes defeituosas emparelhadas: 41 detetadas só pelo v2, 0 só pelo v1, p < 10⁻¹².
Desenvolvimento (retido 1): referenciais 7/26 → 24/26, estruturais 69/75 → 75/75, 0/29 falsos positivos.

**O que fica de fora, e porquê.** Os 4 D4 que faltam são perguntas de seleção ("o ano com maior…", "qual tem a taxa
mais alta"), isentas por desenho, porque aí qualquer ano pode ser a resposta. A troca de países numa frase que nomeia os dois
(D5) não é detetada: a regra só exige que o país de cada número esteja nomeado na frase, não junto de que número. Uma
versão que lia o país mais próximo recusava frases normais ("{v1}% in Egypt and {v2}% in Morocco") e foi abandonada.

**Nota de procedimento.** As regras do ano na frase e do país foram revistas depois de o retido 2 ter sido visto, por
robustez (números decimais, anos em unidades como "constant 2015 US$", país escrito depois do número), não para apanhar
mais defeitos. Os números acima são das regras finais.

**Regressão em corridas reais.** O sistema normal (verificador e sandbox ligados) com o v2 correu nos 40 casos do
retido 2 (`numericos_H1` ∪ `derivadas_H1b`), com 3 corridas, a 2026-12-17 (`completo_v2/retido2.json`, código da
branch principal). **O v2 não recusou nenhuma resposta nas 120 corridas**, por isso não houve falsos positivos ao
vivo. Por maioria de 3, acerta os mesmos 38 de 38 casos medidos que o completo entregue (`completo_final`), sem
nenhuma diferença caso a caso. Os "erros" do HD2-07 e do HD2-16 são a deriva dos dados descrita na H1 (o sistema dá
1,524 e 337,801, os valores de hoje). Houve três falhas isoladas, uma corrida cada, nenhuma passada pelo v2: o
HL2-09 citou o ano no lugar do valor, o mesmo defeito do HL-18 no `1a5247d`; o HD2-06 saiu `delivered_with_caveats`
sem valor; e o HD2-05 caiu em knowledge mode. Idas ao modelo: 1,11 por pergunta (1,28 no entregue). Latência
mediana: 8,2 s (6,9 s). A comparação com o entregue é descritiva: a branch principal tem mudanças pós-tese além do
v2, e os dados são de outro dia.


