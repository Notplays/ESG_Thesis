# deploy/nginx

Fase 6 (IMPLEMENTATION_PLAN.md), proposta §5.12. nginx container config:
TLS termination (Let's Encrypt via companion ACME, e.g. certbot/nginx-proxy-acme,
auto-renewal), routing `/` -> openwebui, `/api` -> fastapi. Only 80/443
published; Qdrant/Redis/Postgres stay on the internal compose network.
