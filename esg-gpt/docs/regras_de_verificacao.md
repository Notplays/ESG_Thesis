# Regras de verificação dos números — os dois modos

Este documento resume as regras deterministas (sem modelo) que conferem os números de uma resposta. Há dois modos de
escrever um número:

- **O servidor insere** (C3, verificador ligado). O modelo escreve um marcador `{v1}` e cita a morada do valor:
  indicador, país e ano (`BRA/2023/AG.LND.FRST.ZS`). O servidor põe na frase o valor dessa morada.
- **O modelo escreve** (C2 e produção, ADR 406). O modelo escreve o número na própria frase e não cita nada.

Em ambos os modos as regras respondem a três perguntas: **o valor está certo**, **é o ponto que a frase diz** e **é o
ponto que a pergunta pediu**.

## Exemplo comum

A ferramenta devolveu o acesso à eletricidade de Angola: 47,0 % em 2021 e 48,5 % em 2022.

| Resposta | Defeito |
|---|---|
| "Angola tinha 48.5% em 2022." | nenhum |
| "Angola tinha 53.4% em 2022." | valor errado |
| "Angola tinha 47.0% em 2022." | valor certo, mas de outro ano |
| "Angola tinha 48.5% em 2021." | ano errado na frase |
| "Angola tinha 47.0% (valor mais recente)." | não é o ano pedido |

## Modo 1 — o servidor insere (C3)

### Verificador v1 (o sistema avaliado, `1a5247d`; `src/agents/verifier.py`, `value_refs.py`)

| Regra | Em palavras | Quando falha |
|---|---|---|
| Citação obrigatória | cada marcador tem uma citação | recusa |
| A morada existe | indicador, país e ano estão nos resultados de ferramenta do turno | recusa |
| Uma morada por marcador | um marcador não pode apontar para dois pontos | recusa |
| O valor é o da morada | o valor declarado pelo modelo é comparado com o da fonte; o número servido é sempre o da morada | assinala a divergência (baixa confiança); o valor errado nunca chega à resposta |
| Último ano | se a pergunta pede o valor mais recente, o servidor repõe a morada no último ano (ADR 383) | repõe (não é uma deteção) |

O v1 garante que **o número é o da morada citada**, mas não verifica que **a morada é a certa**.

### Verificador v2 (pós-diagnóstico, ADR 447; `src/agents/referencias.py`)

O v2 acrescenta ao v1 quatro regras de referência:

| Regra | Em palavras |
|---|---|
| Ano pedido | o ano citado está nos anos ou na janela da pergunta; se a pergunta não nomeia ano, é o último com dados (exceto perguntas de seleção, "o ano com maior…") |
| Ano na frase | um ano escrito na frase é o de uma das suas citações, da pergunta ou do nome do indicador |
| País na frase | numa resposta sobre vários países, o país citado está nomeado na frase do número |
| Número à mão | numa resposta numérica, um número escrito fora dos marcadores tem de existir na fonte |

## Modo 2 — o modelo escreve (C2, produção)

Como não há citação, a morada é **deduzida do próprio número**.

**Morada inferida.** É o conjunto dos pontos (indicador, país, ano) dos resultados de ferramenta cujo valor,
arredondado às casas decimais escritas, dá o número. Por exemplo, a morada de "47.0" é {AGO/2021}.

As regras aplicam-se **por esta ordem**: um número com morada é julgado pela morada, e só um número sem morada vai para o
R1.

| Regra | Em palavras | Exemplo que apanha | Código |
|---|---|---|---|
| **R2 — a frase bate com a morada** | se a frase escreve anos (ou, com vários países no turno, nomeia países), pelo menos um ponto da morada tem esse ano e esse país | "47.0% em 2022" → 47.0 é de 2021 | `src/agents/morada_inferida.py` |
| **R3 — sem ano, é o ano pedido** | se a frase não tem ano, pelo menos um ponto da morada é do ano que a pergunta pede, ou do último com dados; é o "ano pedido" do v2, aplicado à morada inferida | "47.0% (mais recente)" → o último é 2022 | idem |
| **R4 — o valor calculado bate com os anos da conta** | um resultado do `compute` tem por morada os pontos que leu (`inputs_used`); a frase não pode escrever um ano que tem dados nessa série e que a conta não leu (ADR 452) | "cresceu 30,6 % entre 2013 e 2024" → a conta leu 2014 e 2024 | `src/agents/morada_inferida.py` |
| **R1 — o número existe na fonte** | só para números sem morada (código livre no `run_analysis`, excertos): o número existe nos resultados, nos excertos ou na pergunta, com qualquer arredondamento ou potência de dez; anos, enumerações e números do nome do indicador não contam | "53.4%" sem fonte nenhuma | `src/tools/numeros.py` (ADR 397/406) |

No modo 2 não há morada citada de onde ler o valor certo: um valor errado tem de ser **detetado e devolvido ao modelo**, que o reescreve (uma ida extra; não medido neste modo). Hoje, em produção, a regra só põe um aviso ao leitor (ADR 406); recusar e devolver é uma questão de configuração, como as recusas do modo 1. No modo 1 o risco passa do valor para a morada: o número vem sempre da morada citada, e o que pode estar errado é a morada.

Em produção só o R1 está ligado (ADR 406). O R2, o R3 e o R4 ainda não estão ligados ao verificador; ligá-los é uma decisão
por tomar.

## O que cada modo apanha (defeitos injetados, H2a, retido 2)

As 34 respostas `verified` do retido 2 (o conjunto de teste), com o mesmo defeito aplicado nos dois modos (ADR 449 e
450). Os n diferem entre modos porque o defeito só se aplica onde há um ponto: no modo 1 nas citações, no modo 2 no
texto servido, que tem mais anos e números escritos. O v1 é o sistema avaliado; o v2 e a morada inferida são regras
posteriores ao diagnóstico (desenvolvidas no retido 1, testadas no retido 2), e são essas duas que se comparam.

| Defeito | Modo 1, v1 (avaliado) | Modo 1, v2 (ADR 447) | Modo 2, só R1 | Modo 2, R1 + R2 + R3 + R4 |
|---|---|---|---|---|
| Valor errado | 27/27 | 27/27 | 26/28 | 27/28 |
| Valor certo, ano errado | 0/23 (8 repostos pelo servidor, ADR 383) | 19/23 | 0/24 | 23/24 |
| Ano errado na frase | 0/15 | 15/15 | 0/31 | 26/31 |
| País trocado | 0/5 | 0/5 | 0/5 | 0/5 |
| Falsos positivos (respostas intactas) | 0/34 | 0/34 | 0/34 | 0/34 (1 alerta, HD2-05, que é um erro real) |

Os n são pequenos: as diferenças entre a coluna v2 e a última não se interpretam. O R3 não mudou nada no retido 2, por
isso os números de teste da última coluna são os do R1 + R2. As respostas intactas são respostas do modo 1, mais limpas
do que a prosa real do modo 2. Nas respostas reais do C2 (240 corridas, conferidas com os resultados de ferramenta de
outra corrida da mesma pergunta, capturados na H2), a última coluna deu alertas em 1 caso de 40 (3 corridas): um valor
calculado que coincide com um ponto de 1984. Com o R4 junta-se o HD2-05 (3 corridas): "média da última década
(2014–2023)" sobre uma conta que só leu 2016–2023, com dados de 2014 e 2015 disponíveis. É o erro da ADR 384, não um
falso alarme. O R4 nasceu dos falhanços do retido 2 (ADR 452): este conjunto já não é um teste limpo para ele.

## O que nenhum modo apanha

- **Dois países nomeados na mesma frase com os números trocados.** Ligar cada número ao país mais próximo foi tentado
  no v2 e recusava frases normais.
- **Coincidências**: um número igual a um ponto que bate com a frase, incluindo séries com o mesmo valor em anos
  seguidos.
- **Valores calculados fora do `compute`.** O R4 só vê as contas do `compute`, que listam os pontos lidos; uma conta em
  código livre (`run_analysis`) não os lista. E um ano injetado que a resposta nem foi buscar não se distingue de
  descrever a janela pedida ("última década, 2015–2024" sobre uma série que começa em 2016), por isso passa.
- **Números com menos de 2 algarismos significativos** ("0", "7"): batem com demasiados pontos.

## Custo dos dois modos (H1c, 68 casos)

| | Modelo escreve | Servidor insere |
|---|---|---|
| Tokens por pergunta (mediana) | 14 350 | 15 006 (+672, as instruções dos marcadores) |
| Idas ao modelo, recusas | iguais | iguais |
| Um valor errado chega à resposta? | só se a regra não o detetar; corrigi-lo custa uma ida ao modelo (hoje, em produção, só avisa) | não, o número vem da morada, sem ida extra |

A latência mediana foi de 9,9 s com o modelo a escrever e de 6,9 s com o servidor a inserir. Depende do fornecedor e
não se atribui ao modo.
