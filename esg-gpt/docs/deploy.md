# Deploy do ESG-GPT: como está montado e porquê

## A imagem em 30 segundos

```
internet ──► porta 22 (SSH), 80/443 (edge: nginx + TLS, perfil `edge`, ADR 436)
─────────────────────────────── VPS ─────────────────────────────────────────────
 docker compose
   rede default (172.28.0.0/16)                         rede sandbox (internal)
   ┌────────────────────────────────────────┐          ┌──────────────────────┐
   │ edge ──► api ──► postgres               │          │                      │
   │          │  ├──► redis                  │          │                      │
   │          │  └──► qdrant                 │          │                      │
   │          └───────────────── POST /run + token ───► executor ──┐          │
   └────────────────────────────────────────┘          └───────────┼──────────┘
                                                docker.sock ◄──────┘
                                                     │
                                                     ▼
                                 contentor sandbox efémero (sem rede, read-only, 128 MB)
```

| Peça | O que faz | Porque está assim |
|---|---|---|
| **api** | FastAPI + LangGraph: fala com o utilizador e com o LLM | é a parte exposta; **não tem o socket do Docker** |
| **executor** | recebe `{code, data, timeout}` e lança o sandbox | é o único com o socket; ~150 linhas, sem dependências |
| **sandbox** | executa o código que o modelo escreveu | um contentor por análise, sem rede, apagado no fim |
| postgres, redis, qdrant | dados | sem portas abertas em produção |
| edge | nginx: TLS, o site com o widget de chat, e a porta da API | a única porta pública; limita os pedidos por IP (429) antes de chegarem à API |
| backups | cron do host, 03:30 | teste de restore todos os domingos |

## Os conceitos, um a um

- **Docker Compose**: um ficheiro (`docker-compose.yml`) descreve os contentores, as redes e os
  volumes. `docker compose up -d` sobe tudo. Os dados ficam em *volumes*, que sobrevivem a recriar
  um contentor.
- **O socket do Docker** (`/var/run/docker.sock`): é por ele que se dão ordens ao Docker. Quem o tem
  pode lançar `docker run -v /:/host`, e assim lê e escreve o disco inteiro do host: **é root**. Por
  isso só um componente pequeno o tem.
- **Separação de privilégios**: o componente exposto (a API) é grande e recebe texto de
  desconhecidos, por isso não tem privilégios. O componente privilegiado (o executor) é pequeno e só
  aceita um tipo de pedido. Um atacante que entre na API consegue pedir que corra código, e esse
  código já corria num sandbox de qualquer forma. Não consegue dar ordens ao Docker.
- **Redes Docker**: os contentores falam pelo nome (`http://executor:8100`). Uma rede `internal` não
  tem saída para fora. Só a API e o executor estão na rede `sandbox`; o edge não chega lá.
- **Endereço onde se escuta**: `0.0.0.0` são todas as interfaces, incluindo a internet. `127.0.0.1`
  é só a própria máquina. `172.28.0.1` é a ponte Docker: o host e os contentores chegam lá, a
  internet não.
- **Firewall (UFW) e o Docker**: o Docker escreve regras de iptables que passam à frente do UFW. Uma
  porta publicada como `5432:5432` fica aberta à internet mesmo com o UFW a negá-la. Por isso:
  nenhuma porta de dados publicada em produção, e `ufw-docker` instalado.
- **TLS**: o cadeado do HTTPS. A Let's Encrypt só dá um certificado a um **domínio** que aponte para
  a VPS. Sem domínio não há HTTPS público, e é esse o passo que está à espera.
- **Reverse proxy (nginx)**: a única porta de entrada pública (80/443). Termina o TLS, serve o site
  estático e reencaminha `/v1/` e `/health/` para a API, com limites por IP: 10 pedidos/s na API,
  1/s nos formulários de acesso, 20 ligações simultâneas, 1 MB por pedido.
- **Um backup só conta depois de testado**: o `restore_test.sh` repõe o último backup num stack
  descartável e compara as contagens de linhas e de pontos com as que ficaram registadas no momento
  do backup.

## Os passos

**VPS nova** (só precisa de Docker e de `ufw-docker`):
```bash
git clone <repo> && cd ESG_Thesis/esg-gpt
cp .env.example .env                                   # preencher; nunca vai para o git
scp -r velha:~/backups/esg-gpt/<stamp> ~/restore/      # trazer o último backup
deploy/setup.sh --prod --restore ~/restore/<stamp>
```

**Domínio e TLS** (ADR 436), uma vez:
1. registos A `@` e `app` para o IP da VPS (só A, sem AAAA): o site e a API ficam no domínio; o
   `app.` foi do OpenWebUI (ADR 437), retirado a 2026-12-15, e hoje só redireciona para o site;
2. `sudo ufw route allow proto tcp from any to any port 80` e o mesmo para `443` (o Docker passa à
   frente do UFW; por porta e não pelo IP do contentor, que muda quando é recriado);
3. no `.env`: `DOMAIN`, `LETSENCRYPT_EMAIL`, `COMPOSE_PROFILES=edge`;
4. `deploy/tls.sh --staging` para ensaiar (dry-run, não guarda nada), depois `deploy/tls.sh`.
A renovação é automática (serviço `certbot`).

**Atualizar**: `git pull && deploy/setup.sh --prod` (o script é idempotente). Nesta VPS, que também
serve para desenvolvimento, corre-se sem `--prod`, para os scripts do host chegarem aos dados por
127.0.0.1.

O que o `setup.sh` faz, por ordem:
1. verifica o Docker e o `.env`, e gera o token do executor se faltar;
2. constrói as imagens (sandbox, executor, api);
3. sobe o Postgres;
4. repõe o backup, se lhe passares um;
5. corre as migrações num contentor;
6. sobe tudo e espera pelo `/health/ready`;
7. escreve o bloco do cron.

**Comandos do dia a dia**
```bash
docker compose ps                          # estado
docker compose logs -f api                 # logs da API (ou executor, postgres…)
docker compose up -d --build api           # depois de mudar código
deploy/backup/backup.sh                    # backup manual
deploy/backup/restore_test.sh              # testar o último backup
```
Para desenvolver com `--reload`: `docker compose stop api` e depois `make dev`.

## Perguntas que te podem fazer

- **"Porque não Kubernetes?"** É um só nó, sem alta disponibilidade nem escala para gerir. O
  Kubernetes acrescentaria complexidade sem ganho (proposta §5.11).
- **"Como isolas o código que o LLM gera?"** Em três camadas. Corre num contentor sem rede,
  read-only, sem capabilities, com 128 MB e 64 processos, apagado no fim. Esse contentor é lançado
  por um executor mínimo. A API, que é a parte exposta, nunca toca no Docker.
- **"E se alguém comprometer a API?"** Consegue pedir que se corra código, que já corria num sandbox.
  Não consegue lançar contentores privilegiados nem montar o disco do host, porque não tem o socket.
- **"E se comprometerem o executor?"** Aí é root no host, e é por isso que ele é minúsculo. Aceita
  três campos validados, exige um token, só está numa rede interna e não tem dependências. O passo
  seguinte seria um runtime como o gVisor para o sandbox.
- **"Como sabes que os backups funcionam?"** São repostos todas as semanas num ambiente descartável
  e comparados com as contagens registadas no momento do backup. No primeiro teste bateram 42 de 42.
- **"O que acontece se um serviço cair?"** O Docker reinicia-o (`restart: unless-stopped`). Os
  healthchecks dizem quando está pronto, e o `/health/ready` verifica o Postgres, o Redis e o Qdrant.
- **"Quantos utilizadores aguenta?"** O limite é a quota da Azure (200 000 tokens/min), não a VPS. A
  ~19 000 tokens por pergunta, dá ≈10 perguntas por minuto. É uma estimativa; um load test daria o
  número real.

## Por fazer
- Domínio → nginx + TLS (Let's Encrypt).
- Cópia dos backups fora da VPS (hoje estão no mesmo disco).
- Grafana sobre o `audit_log`; alerta de custo diário.
