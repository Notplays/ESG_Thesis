"""A régua dos números em prosa vive em `src/tools/numeros.py` desde a ADR 406:
o servidor usa-a em produção para conferir a prosa quando o verificador está
desligado. Este módulo mantém os imports das avaliações e dos testes."""

from src.tools.numeros import (  # noqa: F401
    bate_arredondado,
    indice_da_fonte,
    numeros_com_casas,
    numeros_da_fonte,
    numeros_em,
    parece_um_ano,
    quantos_numeros_afirmados,
    valores_sem_fonte,
)
