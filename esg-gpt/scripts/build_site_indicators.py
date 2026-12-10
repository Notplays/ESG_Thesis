"""Writes the site's "What you can ask about" section from src/tools/indicator_themes.

The list on the page and the one the server gives are the same data; the page is
static HTML, so it is regenerated here between two markers in site/index.html.

    uv run --no-sync python -m scripts.build_site_indicators
"""

import html
import pathlib

from src.tools.indicator_themes import THEMES

PAGE = pathlib.Path(__file__).resolve().parents[1] / "site" / "index.html"
START, END = "<!-- indicators:start -->", "<!-- indicators:end -->"
SEVERAL = (
    "For Kenya, give me the latest access to electricity, renewable share of electricity, "
    "forest area, life expectancy, under-5 mortality and poverty at $3.00 a day."
)


def _pergunta(nome: str) -> str:
    """A ready question the visitor edits: Portugal is only a starting point."""
    return f"What is the latest {nome[0].lower() + nome[1:]} in Portugal?"


def _section() -> str:
    total = sum(len(t) for t in THEMES.values())
    grupos = []
    for i, (tema, nomes) in enumerate(THEMES.items()):
        botoes = "".join(
            f'<button class="chip" data-ask="{html.escape(_pergunta(n))}">{html.escape(n)}</button>'
            for n in nomes.values()
        )
        aberto = " open" if i == 0 else ""
        grupos.append(
            f'<details class="theme"{aberto}><summary>{html.escape(tema)}'
            f' <span class="count">{len(nomes)}</span></summary>'
            f'<div class="chips">{botoes}</div></details>'
        )
    return (
        f"{START}\n"
        '<section class="band" id="indicators">\n  <div class="wrap">\n'
        '    <h2>What you can ask about</h2>\n    <div class="rule"></div>\n'
        f'    <p class="intro">Ártemis covers {total} World Bank indicators, for every country '
        "and region. Pick one to start a question, then change the country or the year.</p>\n"
        f'    <div class="themes">{"".join(grupos)}</div>\n'
        '    <div class="several"><span class="type">Several at once</span>'
        f"<p>{html.escape(SEVERAL)}</p>"
        f'<button class="more" data-ask="{html.escape(SEVERAL)}">Ask →</button></div>\n'
        "  </div>\n</section>\n"
        f"{END}"
    )


def main() -> None:
    page = PAGE.read_text()
    if START in page:
        antes, resto = page.split(START, 1)
        page = antes + _section() + resto.split(END, 1)[1]
    else:
        alvo = '<section class="band grey" id="how">'
        page = page.replace(alvo, _section() + "\n\n" + alvo, 1)
    PAGE.write_text(page)


if __name__ == "__main__":
    main()
