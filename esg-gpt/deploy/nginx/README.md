# deploy/nginx

The `edge` service (`deploy/nginx/edge/`) is the only public entry (80/443). It
terminates TLS with a Let's Encrypt certificate (`deploy/tls.sh`, renewed by the
`certbot` service), serves the static site and its chat widget from `site/`, and
proxies `/v1/` and `/health/` to the API. Per-IP limits answer 429 before a
request reaches the API: 10 requests/s on `/v1/`, 1/s on `/v1/access/`, 20
concurrent connections, 1 MB per request. `app.` only redirects to the site.
Postgres, Redis and Qdrant publish no ports.
