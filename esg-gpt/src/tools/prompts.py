"""Prompt versioning: tabela + loader. Fase 2.3 (IMPLEMENTATION_PLAN.md),
proposta §5.6.

`prompt_versions` já existe desde a migração inicial (Fase 1.2,
src/models/db.py:PromptVersion) com unique(name, version). Regra central:
"nunca editar a versão em vigor" — `template` é imutável assim que
inserido; a ÚNICA coluna que muda depois de criada é `is_active`, e só
através de set_active_version (rollback) ou create_prompt_version(...,
activate=True) (nova versão). Deactivate-then-activate corre na mesma
transação para nunca deixar duas versões activas do mesmo nome.

Sem cache aqui de propósito: prompts mudam raramente mas podem ser
rollback-ed com o processo já a correr (set_active_version); cachear em
processo arriscava servir uma versão desactivada. O custo de um SELECT por
chamada é irrelevante ao volume deste projeto — ao contrário do cache de
dados do World Bank (worldbank.py), que existe para poupar chamadas
externas repetidas, não para latência local de Postgres.
"""

import logging
from typing import NamedTuple

from sqlalchemy import select, update

from src.api.db import get_session_factory
from src.models.db import PromptVersion

logger = logging.getLogger(__name__)


class LoadedPrompt(NamedTuple):
    name: str
    version: str
    template: str


class PromptNotFoundError(Exception):
    """Sem versão ativa para este nome — nunca inferir um prompt por omissão."""


async def get_active_prompt(name: str) -> LoadedPrompt:
    """Loader — usado pelos agentes em runtime (Contextualizador, Supervisor, ...)."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        row = await session.scalar(
            select(PromptVersion).where(PromptVersion.name == name, PromptVersion.is_active)
        )
    if row is None:
        raise PromptNotFoundError(f"No active prompt version for {name!r}")
    return LoadedPrompt(name=row.name, version=row.version, template=row.template)


async def create_prompt_version(
    name: str, version: str, template: str, *, activate: bool = True
) -> None:
    """INSERT imutável de uma versão nova. Nunca faz UPDATE de um template
    existente — uma correção ao texto é sempre uma `version` nova."""
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        if activate:
            await session.execute(
                update(PromptVersion)
                .where(PromptVersion.name == name, PromptVersion.is_active)
                .values(is_active=False)
            )
        session.add(
            PromptVersion(name=name, version=version, template=template, is_active=activate)
        )
    logger.info(
        "prompt_version_created",
        extra={"prompt_name": name, "version": version, "activate": activate},
    )


async def set_active_version(name: str, version: str) -> None:
    """Rollback — muda só is_active entre versões já existentes; nunca toca
    em template/version/name de nenhuma linha (proposta §5.6)."""
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        target = await session.scalar(
            select(PromptVersion).where(
                PromptVersion.name == name, PromptVersion.version == version
            )
        )
        if target is None:
            raise PromptNotFoundError(f"No prompt version {name!r}:{version!r}")
        await session.execute(
            update(PromptVersion)
            .where(PromptVersion.name == name, PromptVersion.is_active)
            .values(is_active=False)
        )
        target.is_active = True
    logger.info("prompt_version_activated", extra={"prompt_name": name, "version": version})
