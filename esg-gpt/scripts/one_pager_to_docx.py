"""one_pager_v2.md -> Word, com o layout do PDF original."""

import pathlib
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

MD = pathlib.Path("docs/thesis/one_pager_v2.md")
OUT = pathlib.Path("docs/thesis/One_pager_ESG-GPT_v2.docx")

FONTE = "Calibri"
CORPO = Pt(9)

doc = Document()
sec = doc.sections[0]
sec.top_margin = sec.bottom_margin = Cm(1.2)
sec.left_margin = sec.right_margin = Cm(1.6)

normal = doc.styles["Normal"]
normal.font.name = FONTE
normal.font.size = CORPO
normal.paragraph_format.space_after = Pt(3)
normal.paragraph_format.space_before = Pt(0)
normal.paragraph_format.line_spacing = 1.0

INLINE = re.compile(r"(\*\*.+?\*\*|\*.+?\*|`.+?`)")


def escrever(par, texto):
    """Interpreta **negrito**, *itálico* e `código` numa linha de markdown."""
    for pedaco in INLINE.split(texto):
        if not pedaco:
            continue
        if pedaco.startswith("**") and pedaco.endswith("**"):
            par.add_run(pedaco[2:-2]).bold = True
        elif pedaco.startswith("*") and pedaco.endswith("*"):
            par.add_run(pedaco[1:-1]).italic = True
        elif pedaco.startswith("`") and pedaco.endswith("`"):
            run = par.add_run(pedaco[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(9)
        else:
            par.add_run(pedaco)


def paragrafo(texto, *, align=None, size=None, space_before=None, space_after=None):
    par = doc.add_paragraph()
    par.paragraph_format.alignment = align or WD_ALIGN_PARAGRAPH.JUSTIFY
    if space_before is not None:
        par.paragraph_format.space_before = space_before
    if space_after is not None:
        par.paragraph_format.space_after = space_after
    escrever(par, texto)
    if size:
        for run in par.runs:
            run.font.size = size
    return par


# --- blocos do markdown: parágrafos separados por linha vazia ---
blocos, actual = [], []
for linha in MD.read_text().split("\n"):
    if linha.strip():
        actual.append(linha.strip())
    elif actual:
        blocos.append(" ".join(actual))
        actual = []
if actual:
    blocos.append(" ".join(actual))

for i, bloco in enumerate(blocos):
    if bloco.startswith("# "):
        # O título do sistema, como no PDF: centrado e maior.
        par = paragrafo(bloco[2:], align=WD_ALIGN_PARAGRAPH.CENTER, size=Pt(14), space_after=Pt(3))
        for run in par.runs:
            run.bold = True
    elif bloco.startswith("### "):
        par = doc.add_paragraph()
        par.paragraph_format.space_before = Pt(4)
        par.paragraph_format.space_after = Pt(2)
        run = par.add_run(bloco[4:])
        run.bold = True
        run.font.size = Pt(10)
    elif i == 0:
        # "MSc Thesis Proposal in Risk Management"
        paragrafo(bloco, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=Pt(2))
    elif bloco.startswith("Does an agentic"):
        par = paragrafo(bloco, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=Pt(8))
        for run in par.runs:
            run.italic = True
    elif bloco.startswith("Student name:"):
        # Duas linhas no PDF, não um parágrafo corrido.
        esquerda, direita = bloco.split(" Supervisor:", 1)
        paragrafo(esquerda, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=Pt(0))
        paragrafo("Supervisor:" + direita, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=Pt(6))
    else:
        paragrafo(bloco)

doc.save(OUT)
print(f"escrito: {OUT}  ({len(blocos)} blocos)")
