# ADRs — decisões de implementação vs. proposta v10.1 (congelada)
Formato: data · decisão · porquê · secção da proposta afetada.
A proposta não ganha versões novas durante a implementação — a realidade regista-se aqui.

## ADR 3 — Autenticação via API key em vez de Entra ID/OAuth2
**Data:** 2026-07-15
**Decisão:** identidade do utilizador final (login no OpenWebUI) e autenticação
serviço-a-serviço com a Azure AI Foundry usam **API keys estáticas geridas
como segredo** (`.env` em dev, GitHub Actions Secrets / Compose secrets em
CI/deployment), não OAuth2/Entra ID nem Key Vault.
**Porquê:** Microsoft Entra ID está bloqueado no tenant institucional (Nova
IMS/Noxus) — sem controlo sobre App Registrations nem políticas de
Conditional Access, a viabilidade da infraestrutura de identidade não está
nas mãos do autor. Além disso, identidade federada (OAuth2 + JWKS + Key
Vault RBAC) é complexidade de plataforma fora do contributo de investigação
da tese — mesmo raciocínio já aplicado à exclusão de Kubernetes (§5.11). Uma
alternativa intermédia (RBAC pessoal via `az login`) foi descartada por
depender de reautenticação do tenant fora do controlo do autor (MFA
periódica, sign-in risk-based), inviável para um deployment sem supervisão
constante durante ~9 meses.
**Secções da proposta afetadas:** §3.1, §4, §5.3 (texto completo do ADR),
§5.11, §5.12, §6.0 (`ESGQueryState.user_sub`), §8, §9 (Fase 1), §10,
Apêndice A.
