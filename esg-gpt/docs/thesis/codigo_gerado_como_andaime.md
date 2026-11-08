# O código gerado não estava só a fazer aritmética

Nota para a §7.2 e para a discussão. Mediu-se por acidente, ao pagar a dívida
que o ADR 264 tinha deixado em aberto, e é o resultado mais interessante da
sessão.

## O que se trocou

O ADR 264 substituiu, nas derivadas que seis operações cobrem, a geração de
código num sandbox (`run_analysis`) por uma biblioteca determinista (`compute`).
A justificação declarada **não** era velocidade — o ganho medido foi −8% de
mediana, dentro do ruído, e o próprio ADR diz que não se reporta. A
justificação era uma capacidade nova: com os inputs endereçados (ADR 259) e as
operações do servidor, o servidor passou a poder verificar a **conta**, que
nunca pôde quando o código era escrito pelo modelo e o `output` era opaco.

Essa capacidade é real e mantém-se. O que se perdeu só apareceu quando se foi
medir a adopção em perguntas difíceis.

## A medição

Onze casos derivados, quatro corridas cada, gpt-5-mini, cache de dados
desligado. A adopção da biblioteca generalizou — 20/20 nas perguntas que ela
cobre, e o `run_analysis` não foi chamado uma única vez em 36 corridas.

A correcção não acompanhou. Nos dois casos de **superlativo** — "qual destes
três países teve a maior queda" (D-02) e "normaliza os dois e diz qual melhorou
mais" (D-08) — oito corridas deram oito respostas erradas, com todos os números
certos, endereçados e verificados.

Confrontando com os artefactos anteriores à biblioteca, quando as mesmas
perguntas passavam pelo `run_analysis`:

| corrida | ferramenta | D-02 | D-08 |
|---|---|---|---|
| v6 | `run_analysis` | **South Africa** ✓ | absteve-se |
| v7 | `run_analysis` | **South Africa** ✓ | **Ethiopia** ✓ |
| v8 | `run_analysis` | **South Africa** ✓ | **Ethiopia** ✓ |
| v9 | `run_analysis` | **South Africa** ✓ | absteve-se |
| 4 corridas | `compute` | 0/4 | 0/4 |

Quatro de quatro certas com código gerado; zero de oito com a biblioteca. A
regressão é da substituição.

## O mecanismo

O `run_analysis` obriga o modelo a escrever código, e o código força a
comparação a ser **explícita**: um `max()` ou um `min()` com o sinal já
resolvido dentro da expressão, cujo `output` é a resposta. O `compute` devolve
três números soltos e deixa a comparação na cabeça do modelo — que é
precisamente a parte que ele erra.

E o sinal não é trivial. "A maior queda" é a maior `difference` quando se
subtrai o ano posterior do anterior, e o `percent_change` mais **negativo**
quando se mede do anterior para o posterior:

| operação | Angola | Etiópia | África do Sul | vencedor |
|---|---|---|---|---|
| `difference` (2015−2020) | −86 268 | −7 705 | **+7 910** | o **máximo** |
| `percent_change` | +53,35 | +74,98 | **−11,27** | o **mínimo** |

As duas dão África do Sul, por extremos opostos. O modelo usou as duas
operações em corridas diferentes do mesmo caso, e chamou "the largest drop"
ao número mais negativo nas duas vezes — numa delas a escrever a fórmula
certa ao lado: *"Angola: −86268 hectares (2015 minus 2020)"*.

> A ferramenta determinista substituiu o código gerado na aritmética e removeu,
> sem ninguém notar, o andaime de raciocínio que o código fornecia.

É isto o resultado. O código gerado tem um custo (um contentor, segundos,
superfície de ataque) e tinha um benefício que não estava no inventário de
nenhum dos dois ADRs: obrigava o modelo a externalizar um passo de raciocínio
que, deixado por externalizar, ele erra sistematicamente.

## O que não funcionou, e vale a pena registar

Três tentativas de corrigir pelo lado do modelo, todas medidas, todas falhadas:

1. **Explicar o sinal no prompt** (1.33.0). O modelo passou a declarar a sua
   escolha num campo (`answer_selects`, ADR 266) e continuou a errá-la, 4/4.
2. **Dar-lhe uma ferramenta que elege** (1.34.0). O `compute` passou a aceitar
   `candidates` + `select` e a devolver o vencedor decidido pelo servidor.
   Chamadas em seis corridas: **zero de doze**.
3. **Pedir-lhe só a intenção** (1.35.0), ficando o sinal do lado do servidor,
   com uma recusa que lhe diria o vencedor certo. Declarações do critério:
   **zero**.

O padrão é o do ADR 196 — uma capacidade existe no servidor e não é adoptada —
e a lição é de método: uma instrução nova dentro de um prompt longo não altera
um hábito estabelecido, e três tentativas seguidas da mesma forma foi gasto
mau. O ADR 254 já dizia o que fazer à segunda: medir antes de projectar outra
vez.

A correcção que se fez é **subtractiva**. A frase que causou a regressão foi
escrita por nós no ADR 264 — *"PREFER IT over run_analysis whenever one of
those six is what the question asks for"* — e a 1.36.0 retira-a: a biblioteca
fica para as derivadas de UM número, onde mede 20/20 e dá a verificação da
conta, e a pergunta "qual deles" volta ao código gerado, onde a comparação se
escreve.

## O que fica como contributo

A visibilidade, e não a correcção. Sem o `answer_selects` do ADR 266, estas
oito respostas erradas continuariam a contar como oito passagens — porque a
asserção verificava se o nome esperado **aparecia** na resposta, e a pergunta
nomeia todos os candidatos. Quatro dos sete casos com esta forma estão no
conjunto retido, que corre uma vez e no fim.

E um limite, medido em vez de argumentado: a verificação por construção alcança
a ORIGEM de um número (ADR 259), a sua ARITMÉTICA (ADR 264) e a ESTRUTURA de
uma escolha (ADR 266). Não alcança o raciocínio sobre o sinal, porque esse não
está nos números — está na leitura deles.
