"""Anúncios de usados (Enjoei e OLX) das séries do controle.

Abre a busca de cada série no navegador (os dois sites recusam acesso simples) e grava
data/controle/anuncios/<serie>.json com título, preço, volumes e link de cada anúncio.
Não guarda nome nem cidade de quem anuncia: só a sigla do estado, quando o link traz.

Uso: python tools/anuncios.py               (todas as séries)
     python tools/anuncios.py air-gear,orbe
"""
from __future__ import annotations

import json
import logging
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from controle import FORA, SERIES, TITULOS, pertence  # noqa: E402
from controle import RAIZ  # noqa: E402

log = logging.getLogger("anuncios")
SAIDA = RAIZ / "data" / "controle" / "anuncios"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
NAO_LIVRO = ["action figure", "boneco", "figure", "funko", "camiseta", "poster", "pôster", "caneca", "chaveiro",
             "card", "carta", "adesivo", "quadro", "almofada", "cosplay de", "fantasia", "peruca"]

# o que cada site mostra em cada cartão de anúncio (lido no navegador em 10/12)
JS = {
    "Enjoei": """() => [...document.querySelectorAll('div.c-product-card')].map(c => ({
        titulo: c.querySelector('.c-product-card__title')?.innerText || '',
        preco: c.querySelector('.c-product-card__price')?.innerText || '',
        url: c.querySelector('a[data-testid="product-link"]')?.href || ''}))""",
    "OLX": """() => [...document.querySelectorAll('section.olx-adcard')].map(c => ({
        titulo: c.querySelector('.olx-adcard__title')?.innerText || '',
        preco: c.querySelector('.olx-adcard__price')?.innerText || '',
        url: c.querySelector('a.olx-adcard__link')?.href || ''}))""",
}
BUSCA = {
    "Enjoei": "https://www.enjoei.com.br/s?q={q}&sr=same_country",
    "OLX": "https://www.olx.com.br/brasil?q={q}",
}


def preco(txt: str) -> float | None:
    m = re.search(r"R\$\s*([\d.]+(?:,\d{2})?)", txt or "")
    if not m:
        return None
    return float(m.group(1).replace(".", "").replace(",", "."))


def vols_anuncio(titulo: str) -> list[int]:
    """Volumes citados no título: faixa ('1 ao 15', '12-16') ou números soltos ('14, 18 e 25')."""
    t = titulo.lower()
    t = re.sub(r"\b(19|20)\d{2}\b", " ", t)               # anos não são volumes
    t = re.sub(r"\b\d{1,2}\s*(?:mang[aá]s?|hqs?|livros?|edi[cç][oõ]es|itens|unidades|exemplares|volumes)\b", " ", t)  # "kit 3 mangás"
    m = re.search(r"(?<![\d$])(?<!\d[.,])0*(\d{1,2})\s*(?:a|ao|à|-|–|até|ate)\s*0*(\d{1,2})(?!\d|[.,]\d)", t)
    if m and 0 <= int(m.group(1)) < int(m.group(2)) <= 40:
        return list(range(int(m.group(1)), int(m.group(2)) + 1))
    nums = re.findall(r"(?<![\d$])(?<!\d[.,])0*(\d{1,2})(?!\d|[.,]\d|%)", t)
    return sorted({int(n) for n in nums if 0 <= int(n) <= 40})


def faixa(v: list[int]) -> str:
    if not v:
        return ""
    if len(v) > 2 and v == list(range(v[0], v[-1] + 1)):
        return f"{v[0]} a {v[-1]}"
    return ", ".join(map(str, v))


def consultas(chave: str, serie: dict) -> list[str]:
    qs = [serie["chave"]] + [t for t in TITULOS.get(chave, [])[:2]]
    vistas, saida = set(), []
    for q in qs:
        k = re.sub(r"[^\w]+", " ", q.lower()).strip()
        if k not in vistas:
            vistas.add(k)
            saida.append(q)
    return saida[:2]


BLOQUEADOS: set[str] = set()   # site que mostrou desafio do Cloudflare: não insiste até a próxima execução


def varrer(pagina, chave: str, serie: dict) -> list[dict]:
    achados: dict[str, dict] = {}
    for site, modelo in BUSCA.items():
        for q in consultas(chave, serie):
            if site in BLOQUEADOS:
                break
            url = modelo.format(q=quote_plus(q))
            try:
                pagina.goto(url, timeout=45000, wait_until="domcontentloaded")
                seletor = "div.c-product-card" if site == "Enjoei" else "section.olx-adcard"
                try:
                    pagina.wait_for_selector(seletor, timeout=20000, state="attached")
                except Exception:  # noqa: BLE001  (busca sem resultado ou página diferente)
                    if "cloudflare" in pagina.title().lower() or "attention required" in pagina.title().lower():
                        BLOQUEADOS.add(site)
                    log.info("%s %r: nenhum cartão (título da página: %r, %d bytes)", site, q,
                             pagina.title()[:80], len(pagina.content()))
                    continue
                pagina.mouse.wheel(0, 4000)
                pagina.wait_for_timeout(1500)
                cartoes = pagina.evaluate(JS[site])
            except Exception as e:  # noqa: BLE001
                log.info("%s %s: %s", site, q, str(e)[:150])
                continue
            for c in cartoes:
                tit = " ".join((c.get("titulo") or "").split())
                link = (c.get("url") or "").split("?")[0]
                if not tit or not link or link in achados:
                    continue
                low = tit.lower()
                # anúncio de usado raramente traz o nome oficial completo: "exige" fica só para as lojas
                if not pertence(tit, {**serie, "exige": []}) or any(f in low for f in NAO_LIVRO + FORA):
                    continue
                vols = vols_anuncio(tit)
                completa = bool(re.search(r"complet", low))
                if not vols and not completa:
                    continue
                uf = urlsplit(link).netloc.split(".")[0] if site == "OLX" else ""
                achados[link] = {
                    "loja": site, "titulo": tit, "preco": preco(c.get("preco", "")),
                    "volumes": vols, "volumes_txt": faixa(vols) or "coleção completa",
                    "novo": bool(re.search(r"lacrad|nunca lid|novo|embalad", low)),
                    "uf": uf.upper() if len(uf) == 2 else "", "url": link}
            time.sleep(2)
    return sorted(achados.values(), key=lambda a: (a["volumes"][:1] or [99], a["preco"] or 9999))


def main():
    from playwright.sync_api import sync_playwright
    pedidas = sys.argv[1].split(",") if len(sys.argv) > 1 and sys.argv[1] else list(SERIES)
    SAIDA.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        nav = p.chromium.launch()
        ctx = nav.new_context(user_agent=UA, locale="pt-BR", viewport={"width": 1280, "height": 1600})
        pagina = ctx.new_page()
        for chave in pedidas:
            serie = dict(SERIES[chave], id=chave)
            res = varrer(pagina, chave, serie)
            if not res and (SAIDA / f"{chave}.json").exists():
                log.info("%s: nenhum anúncio lido, mantenho o arquivo anterior", chave)
                continue
            (SAIDA / f"{chave}.json").write_text(json.dumps(
                {"serie": serie["nome"], "quando": time.strftime("%Y-%m-%d %H:%M"), "achados": res},
                ensure_ascii=False, indent=1), encoding="utf-8")
            log.info("%s: %d anúncios (Enjoei %d, OLX %d)", chave, len(res),
                     sum(a["loja"] == "Enjoei" for a in res), sum(a["loja"] == "OLX" for a in res))
        nav.close()


if __name__ == "__main__":
    main()
