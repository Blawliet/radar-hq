"""Baixa a capa de cada volume das séries do controle (data/controle/<serie>.json).

Para cada volume, abre as páginas de produto achadas na varredura (Panini primeiro,
depois as outras lojas), lê a imagem principal (og:image) e grava
data/controle/capas/<serie>-<volume>.<ext>. Volumes sem página na varredura usam
as páginas extras de EXTRAS.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
from stores.base import Fetcher  # noqa: E402

PASTA = RAIZ / "data" / "controle"
CAPAS = PASTA / "capas"
PREFERENCIA = ["Loja Panini", "Comix Book Shop", "Amazon", "Comic Boom", "Monstra", "Ri Happy",
               "Livrarias Curitiba", "Taverna do Rei", "Mirane", "Pipoca", "Rika", "Capitão", "Amora"]
EXTRAS = {
    "retalhos": {1: ["https://www.companhiadasletras.com.br/9788535914481-retalhos/p", "https://www.companhiadasletras.com.br/livro/9788535914481/retalhos"]},
    "decadencia": {1: ["https://www.companhiadasletras.com.br/9786555945256-decadencia-8695/p", "https://www.companhiadasletras.com.br/livro/9786555945256/decadencia"]},
    "orbe": {n: [f"https://panini.com.br/orbe-sobre-os-movimentos-da-terra-0{n}"] for n in range(1, 9)},
    "we-never-learn": {n: [f"https://panini.com.br/we-never-learn-vol-{n}"] for n in range(1, 22)},
    "air-gear": {n: [f"https://www.comix.com.br/air-gear-n-{n:02d}.html", f"https://www.comix.com.br/air-gear-n-{n}.html"]
                 for n in range(1, 38)},
    "spawn-origens": {n: [f"https://panini.com.br/spawn-origens-vol-{n}", f"https://panini.com.br/spawn-origens-vol-{n:02d}"]
                      for n in range(1, 32)},
    "spawn": {n: [f"https://panini.com.br/spawn-vol-{n}", f"https://panini.com.br/spawn-vol-{n:02d}"] for n in range(1, 14)},
    "noragami": {25: ["https://mundosinfinitos.com.br/geek/produto/Manga-Noragami-Vol-25-129914.aspx"],
                 27: ["https://mundosinfinitos.com.br/geek/produto/Manga-Noragami-Vol-27-138757.aspx",
                      "https://miranecomics.com.br/produtos/noragami-27/"]},
    "punpun": {1: ["https://www.amazon.com.br/Boa-Noite-Punpun-Inio-Asano/dp/8545709617"]},
    # capas chapadas do volume 1 (página da Amazon do livro certo)
    "dragon-ball": {1: ["https://www.amazon.com.br/Dragon-Ball-1-Akira-Toriyama/dp/6555124644"]},
    "one-piece": {1: ["https://www.amazon.com.br/One-Piece-Ed-Eiichiro-Oda/dp/8573516976"]},
    "one-piece-3em1": {33: ["https://www.comix.com.br/media/catalog/product/o/n/onepiece3em132.jpg", "https://www.comix.com.br/media/catalog/product/cache/6525f4433975e88c1411adaa06624960/o/n/onepiece3em132.jpg"],
                       35: ["https://www.amazon.com.br/dp/6525937051", "https://panini.com.br/one-piece-3-em-1-vol-35"]},
    "haikyu": {1: ["https://www.amazon.com.br/Haikyu-Vol-01-haruichi-Furudate/dp/6555941294"]},
    "devilman": {1: ["https://www.amazon.com.br/Devilman-edi%C3%A7%C3%A3o-Hist%C3%B3rica-Go-Nagai/dp/8583622582"]},
    "saga-lanterna-verde": {1: ["https://www.amazon.com.br/Saga-do-Lanterna-Verde/dp/6525928060"]},
    "saga-flash": {1: ["https://www.amazon.com.br/Saga-do-Flash-01/dp/6525912024"]},
    # capas conferidas pelo Bruno em 24/12 (chapadas, edição certa)
    "aquaman-johns": {1: ["https://capas.leitura.com.br/300/9786525906768.jpg"]},
    "baltimore": {1: ["https://capas.leitura.com.br/300/9786559517237.jpg", "https://www.amazon.com.br/dp/6559517233"], 2: ["https://capas.leitura.com.br/300/9786585739207.jpg", "https://www.amazon.com.br/dp/6585739205"]},
    "devilman": {1: ["https://cdn.awsli.com.br/2500x2500/54/54752/produto/42083986/a2d4c298fa.jpg"]},
    "flash-johns": {1: ["https://www.amazon.com.br/dp/655960666X"]},
    "gantz": {1: ["https://static.skeelo.com/remote/320/480/100/https://skoob.s3.amazonaws.com/livros/67669/GANTZ_A1_1393107976B.jpg"]},
    "gatilho": {1: ["https://pipocaenanquim.com.br/media/catalog/product/cache/8ba61e6f43935f01927e65d3d5c2ff7a/9/1/91nkde7kyl_wq3lfe038wjx8xqp.jpeg"]},
    "jujutsu-kaisen": {1: ["https://panini.com.br/jujutsu-kaisen-batalha-de-feiticeiros-vol-1-amjuk001r10", "https://d14d9vp3wdof84.cloudfront.net/image/589816272436/image_ate1a25se53svd0k05soqq1f1d/-S265-FWEBP"]},
    "lv-av-absoluta": {1: ["https://capas.leitura.com.br/300/9786525911359.jpg"]},
    "procurador": {1: ["https://pipocaenanquim.com.br/media/catalog/product/cache/8ba61e6f43935f01927e65d3d5c2ff7a/7/1/71zcogjgjll_werugzb439ak3ara_1.jpeg"]},
    "ping-pong": {1: ["https://static.estantevirtual.com.br/book/00/06Q-2197-000/06Q-2197-000_detail1.jpg", "https://capas.leitura.com.br/300/9786555942149.jpg"]},
    "saga-bkv": {1: ["https://static.estantevirtual.com.br/book/00/FWJ-8096-000/FWJ-8096-000_detail1.jpg", "https://capas.leitura.com.br/300/9788575326367.jpg"]},
    "thorgal": {1: ["https://pipocaenanquim.com.br/media/catalog/product/cache/8ba61e6f43935f01927e65d3d5c2ff7a/t/h/thorgal_site_1.jpg"]},
    "uzumaki": {1: ["https://static.estantevirtual.com.br/book/00/U5G-9144-000/U5G-9144-000_detail1.jpg", "https://capas.leitura.com.br/300/9786555142822.jpg"]},
    "vagabond": {1: ["https://panini.com.br/vagabond-vol-1-amabp001r6"]},
    "terra-das-gemas": {1: ["https://www.amazon.com.br/Terra-das-Gemas-Houseki-Kuni/dp/6586799872"]},
}
CAB = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/131.0 Safari/537.36", "Accept-Language": "pt-BR,pt;q=0.9"}
IMAGEM = re.compile(r"\.(?:jpe?g|png|webp)(?:\?|$)|cloudfront\.net/image/|/remote/\d+/", re.I)
RUIM = re.compile(r"logo|leitura-og|placeholder|sem-imagem|no-image|banner|favicon|sprite", re.I)


def imagem_da_pagina(html: str, base: str) -> str | None:
    s = BeautifulSoup(html, "lxml")
    for sel, attr in [('meta[property="og:image"]', "content"), ('meta[name="twitter:image"]', "content"),
                      ("#landingImage", "data-old-hires"), ("#landingImage", "src"),
                      ('link[rel="image_src"]', "href"), (".product-image-photo", "src"),
                      (".woocommerce-product-gallery__image img", "src")]:
        el = s.select_one(sel)
        if el and el.get(attr) and not RUIM.search(el.get(attr)):
            return urljoin(base, el.get(attr))
    return None


def baixar(cliente: httpx.Client, url: str, destino: Path) -> bool:
    try:
        r = cliente.get(url)
    except httpx.HTTPError:
        return False
    tipo = r.headers.get("content-type", "")
    if r.status_code != 200 or not tipo.startswith("image/") or len(r.content) < 4000:
        return False
    ext = {"image/png": "png", "image/webp": "webp"}.get(tipo.split(";")[0], "jpg")
    destino.with_suffix("." + ext).write_bytes(r.content)
    return True


def main():
    CAPAS.mkdir(parents=True, exist_ok=True)
    f = Fetcher(delay=1.0)
    relatorio = {}
    with httpx.Client(headers=CAB, follow_redirects=True, timeout=30) as cliente:
        for arq in sorted(p for p in PASTA.glob("*.json") if p.stem != "capas"):
            chave = arq.stem
            dados = json.loads(arq.read_text(encoding="utf-8"))
            achados = sorted(dados["achados"], key=lambda x: next(
                (i for i, p in enumerate(PREFERENCIA) if x["loja"].startswith(p)), 99))
            alvos: dict[str, list[str]] = {}
            if "itens" in dados:                    # controle de uma pessoa: capa por item (e volume)
                for a in achados:
                    nome = f"{chave}-{a['item']}" + (f"-{a['volume']:02d}" if a.get("volume") else "")
                    alvos.setdefault(nome, []).append(a["url"])
            else:
                por_vol: dict[int, list[str]] = {}
                for a in achados:
                    if len(a["volumes"]) == 1:          # pacotes não servem de capa
                        por_vol.setdefault(a["volumes"][0], []).append(a["url"])
                if 1 in por_vol:   # volume 1 é a capa da estante: Amazon primeiro (capa chapada, sem foto do livro)
                    por_vol[1].sort(key=lambda u: "amazon." not in u)
                for n, urls in EXTRAS.get(chave, {}).items():
                    por_vol[n] = urls + por_vol.get(n, [])     # página oficial primeiro
                alvos = {f"{chave}-{n:02d}": por_vol[n] for n in sorted(por_vol)}
            for nome, urls in alvos.items():
                destino = CAPAS / nome
                if any(CAPAS.glob(destino.name + ".*")):
                    relatorio[destino.name] = "já tinha"
                    continue
                ok = None
                for url in urls[:5]:
                    if IMAGEM.search(url):          # link direto da imagem
                        if baixar(cliente, url, destino):
                            ok = url
                            break
                        continue
                    r = f.get(url)
                    if r.status != 200 or not r.html:
                        r = f.get_render(url)
                    img = imagem_da_pagina(r.html or "", r.url_final or url) if r.status == 200 else None
                    if img and baixar(cliente, img, destino):
                        ok = url
                        break
                relatorio[destino.name] = ok or "sem capa"
                print(destino.name, "->", ok or "sem capa", flush=True)
    antigo = {}
    try:
        antigo = json.loads((PASTA / "capas.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    relatorio = {**antigo, **{k: v for k, v in relatorio.items() if v != "já tinha"}}
    (PASTA / "capas.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
