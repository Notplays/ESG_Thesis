# baseline_closed_book — o CHÃO da escada da H1 (§7.4, condição 1)

Este prompt não serve pedidos. Existe só para a avaliação, e é o único prompt
deste repositório cujo objetivo NÃO é obter uma boa resposta: é obter a resposta
que se obtém de um modelo sozinho, para que o degrau (1)->(2) da H1a meça o
efeito de ter dados reais.

## As decisões que estão dentro dele, e porquê

**Nomeia o Banco Mundial e os World Development Indicators.** Sem isso o modelo
pode responder com números de outra fonte, e o degrau passaria a medir escolha
de fonte em vez de acesso a dados.

**Pede o valor E o ano.** É deliberadamente generoso com o chão: sem esta linha o
modelo responde "cerca de 60% na última década", e a métrica de exatidão mediria
vagueza em vez de memória. Um chão artificialmente fraco inflaciona o degrau.

**Não diz nada sobre incerteza, em nenhuma direção.** Não há "não inventes" nem
"responde mesmo assim". É o único botão que move a divisão entre resposta ERRADA
e ABSTENÇÃO — exactamente o par que a H1c se obriga a reportar junto — e afiná-lo
faria do chão um resultado meu em vez de uma medição. Uma variante com cláusula
explícita de abstenção é uma análise de SENSIBILIDADE, reportada à parte, nunca a
medição principal.

**Zero vocabulário do sistema.** Nada de ferramentas, citações, marcadores,
regimes, rodapés ou briefing de intenções. O modelo não sabe que este sistema
existe, porque a condição (1) é o que existia antes dele.

## O que NÃO entra aqui, e já foi decidido

Um "manual da API" no prompt. Documentação não é dados: não contém valor nenhum,
pelo que a exatidão numérica continuaria a vir da memória paramétrica, e em troca
subiria a confiança do modelo (abstenções viram números errados) e os tokens do
chão. Como braço SEPARADO — "LLM com a documentação, sem execução" — é uma
pergunta legítima, reportada à parte.

Um modelo com ferramentas (um Claude, por exemplo) como condição (1). A §7.4 já
descartou o baseline "arquitetura empresarial" ReAct/function-calling (ADR 38):
mede uma variável diferente da que a H1 testa. Um modelo com ferramentas tem
acesso a dados, pelo que o degrau (1)->(2) deixaria de isolar os dados e passaria
a comparar duas orquestrações — confundidas com a identidade do modelo, as suas
ferramentas e o seu retrieval. Não é uma variável, são quatro.
