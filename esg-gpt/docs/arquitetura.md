# Nota de arquitetura

O que este sistema é, o que cada peça faz, e como se encaixam. 

---

## O que faz

Responde a perguntas em linguagem natural sobre indicadores ESG do Banco Mundial
— *"qual foi a área florestal do Brasil em 2023?"*, *"quanto cresceram as
emissões da Polónia desde 2010?"*, *"o que dizem os relatórios sobre as causas da
seca em Angola?"* — em **47 línguas**.

A língua da resposta é o modelo a espelhar a pergunta. As 47 são as línguas em
que o *sistema* fala: a detecção da língua, as opções de clarificação que o
utilizador tem de escolher, e as notas que dizem o que aconteceu aos números.
Uma língua só conta como suportada quando **todas** as mensagens têm tradução
para ela — uma língua a meio renderizaria algumas etiquetas nela e outras em
inglês, uma mistura pior do que ficar em inglês do princípio ao fim.

Três tipos de pergunta, três caminhos:

| tipo | exemplo | como é servido |
|---|---|---|
| **consulta** | "área florestal do Brasil em 2023" | API do Banco Mundial |
| **derivada** | "quanto cresceu desde 2010" | API + cálculo em sandbox |
| **interpretativa** | "o que dizem os relatórios sobre..." | busca nos relatórios (RAG) |

## A ideia central: nenhum número é escrito pelo modelo

Esta é a decisão que explica quase todo o resto do desenho.

O modelo de linguagem **nunca escreve um número na resposta**. Escreve um
marcador e uma *morada*:

```
resposta do modelo:  "A área florestal do Brasil foi {v1}% do território."
morada que dá:       {placeholder: "v1", source_tool_call_id: "call_abc",
                      country_code: "BRA", year: "2023", field: "value"}
                            ↓
o servidor vai ao resultado da ferramenta, lê o número, e preenche o marcador
```

Consequência: **um número inventado é impossível por construção.** Não é
detectado depois — não há por onde entrar. Se a morada não resolver, o marcador
fica vazio e isso é visível, em vez de sair um número plausível e errado.

O resto do ponto de dados escreve-se da **mesma citação**, por partes: `{v1:year}`
o ano, `{v1:start}` e `{v1:end}` as duas pontas de uma variação,
`{v1:start_value}`/`{v1:end_value}` os valores nessas pontas. Um ano **nunca** é
uma citação própria (ADR 395): era assim que o modelo punha o ano no lugar do
valor (*"a esperança de vida foi de 2024 anos"*).

```
resposta do modelo:  "Caiu {v1}% de {v1:start} para {v1:end}."
                            ↓
o leitor vê:         "Caiu -3.729% de 2013 para 2023."
```

E o que o servidor pode decidir, decide-o ele, em vez de deixar o modelo
adivinhar e corrigir depois: resolve o indicador e vai buscar os dados antes da
primeira volta do modelo, faz as contas determinísticas (variação, rácio, por
habitante) sem pedir código, e escolhe a escala de um rácio na origem, para que o
modelo só veja um número para cada coisa (ADR 279, 394).

O que isto **não** garante: um número verdadeiro debaixo de uma frase errada. O
sistema tem verificações próprias para isso, descritas mais abaixo.

---

## O caminho de um pedido

```
Widget do site (login por email, sessão em cookie; ou uma API key, para scripts)
   │  envia: mensagem + thread_id + janela de histórico (guardada no browser)
   ▼
nginx ─── TLS · 10 pedidos/s e 20 ligações por IP · 429 acima disso
   ▼
FastAPI ─── valida a sessão ou a key · 5 perguntas/min e um orçamento por utilizador · gera trace_id
   │
   ▼
LangGraph  ← Postgres guarda o estado completo, por conversa
   │
   ├─ reescreve a pergunta para forma autónoma (só aqui o histórico é lido)
   │
   ├─ ciclo do agente, até 16 voltas ──┬── API do Banco Mundial ← Redis ← Postgres
   │   o modelo escolhe uma ferramenta ├── Postgres: catálogo de indicadores
   │   de cada vez, de entre 16        ├── Qdrant: busca vetorial
   │                                   └── Docker: contentor efémero (cálculo)
   │
   ├─ verificador: confere a resposta (três conferências) e, se falha, devolve-a
   │  ao modelo; se passa, serve cada número da sua morada e julga as frases
   │
   └─ escreve a proveniência de cada número · registra tudo
```

---

## Cada peça, e o seu trabalho

### FastAPI — a porta de entrada

Valida a chave de acesso, limita os pedidos e dá a cada pergunta um `trace_id`
que a segue até ao fim (logs, auditoria, proveniência).

A confiança é **posse do segredo**: quem tem a chave, entra. Não há identidade
federada — o tenant institucional não a permite, e está fora do âmbito do
trabalho.

### LangGraph — o ciclo de decisão

Um grafo de 10 nós. O coração é um ciclo: o modelo escolhe uma ferramenta, o
servidor executa-a, o resultado volta ao modelo, e repete — até ele chamar
"submeter resposta". A submissão vai **sempre** ao verificador, que a aceita ou a
devolve ao ciclo por um dos três nós de recusa.

**Uma ferramenta por volta, no máximo 16 voltas.** Se esgotar, a pergunta
degrada para "não sei" com motivo registado, nunca para um erro.

### Postgres — tudo o que sobrevive ao fim da pergunta

Quatro papéis distintos, em dez tabelas:

| papel | o que guarda |
|---|---|
| **identidade e prova** | quem perguntou, o que o sistema fez, em que se apoiou |
| **catálogo** | os códigos de indicador reais e os seus metadados (unidade, metodologia, notas) |
| **cache durável + snapshots** | a segunda camada de cache, e um registo imutável de cada chamada à API |
| **configuração** | que versão de cada prompt está activa |

Mais as tabelas do *checkpointer* — ver abaixo.

Os **snapshots** são o que torna uma resposta auditável meses depois: o número
que alguém viu em Janeiro pode ser reconstruído, mesmo que o Banco Mundial tenha
revisto a série desde então.

### O checkpointer — como uma pergunta pode ficar a meio

Quando a pergunta é ambígua (*"qual é o CO2 de Portugal?"* — há três indicadores
possíveis), o sistema **pára e pergunta**. O estado inteiro vai para o Postgres,
indexado pelo `thread_id`:

```
pedido 1:  "qual é o CO2 de Portugal?"
           → o grafo pára e devolve três opções
           → o estado completo fica guardado
           ... o processo pode até reiniciar aqui ...
pedido 2:  o utilizador escolhe uma
           → o estado é recuperado e o grafo continua de onde parou
```

### Redis e Postgres — duas camadas de cache, com propósitos diferentes

É tentador vê-las como a mesma coisa com tempos diferentes. Não são:

| | Redis (24h) | Postgres (7 dias) |
|---|---|---|
| a pergunta que responde | *quanto tempo guardo isto em memória?* | *quanto tempo isto ainda é verdade?* |
| porquê esse prazo | rotação de memória — a VPS tem 8GB, e uma cache que não expira enche-a | é a cadência real a que os indicadores do Banco Mundial mudam |
| se falhar | fica mais lento | fica **errado** |

O Redis não tem volume persistente: um reinício apaga-o. Por isso não pode ser
garantia de nada — é um acelerador. Quando o Postgres tem o dado válido e o Redis
não, o Redis recebe **o tempo que resta** ao Postgres, nunca as 24h cheias: a
camada que não é garantia nunca promete mais do que a que é.

### Qdrant — duas colecções

| colecção | o que indexa | quem a usa |
|---|---|---|
| `indicator_metadata` | nomes e descrições dos indicadores | a resolução de "emissões de CO2" → código real |
| `esg_corpus_v{N}` | os pedaços dos relatórios | as perguntas interpretativas |

O **mesmo** modelo de embedding nas duas — misturar modelos torna os vectores
incomparáveis.

Cada pedaço de relatório tem **dois** vectores: um semântico (significado
próximo) e um lexical (palavras exactas). A busca usa os dois e funde os
resultados — é o que faz uma pergunta encontrar tanto o parágrafo que *diz* o
mesmo como o que *usa* os mesmos termos.

A colecção do corpus tem a versão no nome. A configuração aponta para a versão
activa, o que faz de uma reindexação uma **troca**, nunca uma alteração no sítio.

### LlamaIndex — a ingestão dos relatórios

Constrói o índice do Qdrant. Corre **separado** do sistema que serve perguntas:
nada no código do agente importa daqui, e o único artefacto partilhado é a
colecção.

Cinco fases. As três do meio são onde está a substância:

**Partir os documentos.** Não em pedaços de tamanho fixo — o corpus mistura
artigos, livros e relatórios técnicos, cada um com estrutura natural diferente. A
hierarquia do documento é que manda. Três regras de tamanho, e **nenhuma perde
conteúdo em silêncio**:

- um parágrafo longo é **partido**, nunca descartado;
- um pedaço curto **funde** com o vizinho da mesma secção, nunca a atravessar a
  fronteira;
- a única regra que rejeita olha às palavras, não ao tamanho — porque o
  comprimento não distingue uma frase curta real de restos de uma tabela.

Tudo o que é rejeitado vai para um relatório com o motivo.

**Dar contexto a cada pedaço.** Antes de ser indexado, cada pedaço recebe uma
frase curta, gerada por um modelo, que o situa no relatório. Sem isto, um
parágrafo que diz *"as emissões subiram 12%"* não diz de que país é.

O modelo vê três coisas, e não o relatório inteiro:

| o que recebe | o que isso dá |
|---|---|
| o cabeçalho do documento — título, países, temas | *de que país e de que assunto é isto* |
| **a secção** onde o pedaço vive, reconstruída das suas folhas por ordem de leitura | *onde no argumento isto cai* |
| o pedaço | — |

A secção, e não o relatório, por uma razão de escala: o deployment tem uma quota
de 50 mil tokens por minuto, e o relatório da Polónia tem 126 mil tokens num só
pedido. Mandar o documento a cada pedaço custava 47 vezes mais tokens e tornava
os relatórios grandes impossíveis de ingerir.

**Anotar de que fala cada documento.** Países e temas são **listas por
documento**, não por pedaço:

```
metadados: {countries: ["BRA", "IDN"], themes: [...], ...}
```

Um relatório cobre vários países, e o Qdrant casa um campo de lista em
**qualquer** elemento — o que dá "documentos sobre o Brasil" sem precisar de uma
segunda tabela. Países e temas vêm de um vocabulário fechado, nunca texto livre:
é isso que torna o filtro fiável.

Reprocessar o mesmo corpus produz o mesmo índice — os identificadores dos pedaços
são derivados da fonte e da posição.

### Docker — duas responsabilidades diferentes

**Os serviços.** Compose em todas as fases, produção incluída (uma VPS de 8GB).
As bases de dados **não publicam portas** — só rede interna. Kubernetes foi
deliberadamente excluído: um nó só, sem necessidade de escala nem alta
disponibilidade.

**O sandbox.** Aqui o Docker não é deployment, é **isolamento**. Quando uma
pergunta exige cálculo, um modelo escreve código Python e esse código corre num
contentor descartável:

```
--network none · 128MB · 1 CPU · 30s · utilizador sem privilégios · disco só-leitura
```

E **no máximo quatro ao mesmo tempo**. O tecto de memória é por contentor, não do
conjunto: sem um limite global, dez perguntas simultâneas eram dez contentores a
competir por memória com a base de dados — e quando o kernel mata por falta de
memória, não escolhe o contentor. Quatro porque a máquina tem quatro núcleos e
cada contentor leva um.

Sem rede significa que nada se pode instalar durante a execução — a imagem já traz
o que precisa. É o único sítio onde corre código gerado por um modelo, e esse
código vai para o registo de auditoria.

### Os modelos

| papel | modelo | onde corre |
|---|---|---|
| agente, cálculo, reescrita de perguntas | `gpt-5-mini` | Azure AI Foundry |
| embeddings semânticos | `text-embedding-3-small` | Azure AI Foundry |
| embeddings lexicais | BM25 | local |
| reordenação dos resultados | CrossEncoder | **local, CPU** |

---

## As verificações: o que o verificador faz

O verificador é a peça que **confere e manda refazer** (ADR 396). Corre quando o
modelo submete uma resposta, em três passos:

1. **Confere** a resposta, sem LLM. Se uma conferência falha, a resposta volta ao
   modelo com o motivo, como resultado da sua própria chamada — o canal a que ele
   já reage — e nada mais corre nessa passagem.
2. **Serve** cada número da sua morada.
3. **Julga** as frases que vêm dos relatórios (o juiz e a fundamentação, com LLM).

São três conferências (ADR 398) — as que dispararam nas corridas do sistema atual;
as outras foram criadas para defeitos que entretanto se corrigiram na origem:

| situação | exemplo |
|---|---|
| escreveu um marcador que ninguém preenche | *"de {v2}% em 2010 para {v3}%"* com só o `v1` citado — o leitor veria dois buracos |
| ficou um pedido por servir | perguntaram pelo Brasil **e** pela Índia, a resposta só traz o Brasil |
| respondeu de memória sem procurar | afirmou algo sobre um relatório sem ter lido nenhum |

A chamada derramada no texto (*"… cited_values: []}"*) não é uma recusa: o
servidor corta a resposta no primeiro identificador do esquema, sem ir ao modelo.
Numa pergunta *"qual deles"*, o servidor refaz a comparação e escreve ele próprio
o vencedor, quando o modelo não o diz (ADR 271).

O verificador também **deteta** sem recusar: um valor que o modelo declarou e
que não é o da morada vai para a fila de análise e para a auditoria.

Uma recusa por tipo e por pergunta, e cada uma dá uma volta extra de orçamento.
**Nenhuma bloqueia**: se o orçamento acabar, a resposta recusada é entregue —
fica guardada precisamente para isso.

**Com o verificador desligado** (só na avaliação, a condição (2) da H1): não há
conferências nem recusas, nada é servido, e o modelo escreve ele próprio os
números na frase, arredondados a duas casas (ADR 397). É o que mostra quanto o
verificador vale — e, com dados limpos, vale pouco em exatidão: o modelo copia os
números quase sem erros.

E no fim, cada número da resposta leva a sua **proveniência**: de que ferramenta
veio, de que leitura da API (o *snapshot*), se foi confirmado contra a fonte, e —
quando é um valor calculado — de que cálculo saiu. O endereço do ponto de dados
(país, ano, indicador) fica do lado do servidor, no registo de auditoria: é o que
permite reconstruir a resposta, mas não é o que o leitor precisa de ver.

---

## Limites, e porque são esses

| limite | valor | a razão |
|---|---|---|
| ligações ao Postgres | 10 + 15 | o Postgres aceita 100 e é **partilhado com a base da interface** — 25 cobre o pico conhecido do sistema e deixa o resto livre |
| pedidos simultâneos ao Banco Mundial | 20 | um levantamento completo é um país × todos os indicadores |
| voltas por pergunta | 16 | calibrado pela distribuição observada |
| levantamentos completos por conversa | 3 | cada um são ~80 chamadas à API |
| buscas infrutíferas no corpus | 2 | reformular a pergunta devolve o mesmo nada |
| sandbox | 128MB · 1 CPU · 30s, 4 em simultâneo | medido: importar o pandas custa 45MB de pico, e o pior caso realista — 200 países por 65 anos — ainda corre a 48MB. Os quatro lugares juntos cabem no que **um** contentor podia antes |
| pedidos por minuto | 5 | por utilizador, não por endereço IP — uma rede partilhada não deve contar como um só. São 5 e não 60 porque uma pergunta leva ~30s: um limite que ninguém consegue atingir não protege nada |

O detalhe do primeiro vale ser explicado, porque a direcção da dependência não é
óbvia: **as ligações foram dimensionadas a partir do pico da aplicação**, não ao
contrário. Quem subir a concorrência das chamadas à API sem olhar às ligações vê
o sintoma aparecer como lentidão **na interface**, não como erro no sistema.

---

## O que ainda não está feito

- **Observabilidade** — métricas e painéis. Hoje há logs estruturados com
  `trace_id` desde o primeiro dia, mas nada que os agregue.
- **Produção a sério** — TLS, backups com restauro testado.
- **O número de página de cada excerto.** Hoje a proveniência de um excerto é o
  título do documento mais uma frase que diz onde dentro dele — quem quiser
  confirmar tem de procurar no PDF. A página é a diferença entre uma citação que
  se verifica e uma em que se acredita, e exige extracção de PDF ainda não
  calibrada contra os 8 relatórios do corpus.

Já **não** está em falta, e vale dizer porquê para não voltar à lista: um *título
de secção* extraído do PDF. O trabalho dele está feito por dois sítios melhores —
o leitor recebe a frase situacional escrita na ingestão, e a contextualização lê
o texto inteiro da secção, de que um título seria apenas um subconjunto. Somado a
que cabeçalhos de PDF vêm sujos, numerados e repetidos de página para página,
seria um campo menos fiável a dizer menos.
