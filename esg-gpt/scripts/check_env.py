"""Fase 0 gate: verifica ligação a Postgres, Redis e Qdrant."""

import os
import sys

import httpx
import redis as redis_lib
from sqlalchemy import create_engine, text

ok = True
try:
    create_engine(os.environ["DATABASE_URL"]).connect().execute(text("SELECT 1"))
    print("postgres: ok")
except Exception as e:
    ok = False
    print(f"postgres: FAIL ({e})")
try:
    redis_lib.from_url(os.environ["REDIS_URL"]).ping()
    print("redis: ok")
except Exception as e:
    ok = False
    print(f"redis: FAIL ({e})")
try:
    httpx.get(os.environ["QDRANT_URL"] + "/collections", timeout=5).raise_for_status()
    print("qdrant: ok")
except Exception as e:
    ok = False
    print(f"qdrant: FAIL ({e})")
sys.exit(0 if ok else 1)
