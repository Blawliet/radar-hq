"""Capa do volume 1 das obras que entraram no painel só pelo catálogo (vindas do Notion).

Essas obras não passam pela varredura diária, então não têm página de produto guardada.
Para cada uma sem capa, busca o título na Amazon e na Leitura (capa chapada primeiro),
escolhe o primeiro resultado com o nome da obra e sem cara de box, kit ou outro volume,
abre a página, lê a imagem principal e grava data/controle/capas/<obra>-01.<ext>.

    python tools/capas_catalogo.py            # todas as que faltam
    CAPAS_SO=akira,maus python tools/capas_catalogo.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "tools"))
from capas import CAB, CAPAS, IMAGEM, PASTA, baixar, imagem_da_pagina  # noqa: E402
from stores import montar_lojas  # noqa: E402
from texto import normalizar  # noqa: E402

COLECAO = RAIZ / "tools" / "painel" / "colecao_bruno.json"
MAPA = RAIZ / "tools" / "painel" / "capas_bruno.json"
ORDEM = ("Leitura", "Amazon Brasil", "Pipoca & Nanquim")
FORA = re.compile(r"\b(box|kit|colecao|combo|pack|lote|poster|print|camiseta|caneca|ingles|english|spanish|"
                  r"edition|chaveiro|funko|card|marcador|study|guide|tale|survivor|the|of|and|paperback|hardcover|usado|seminovo)\b")
NUM = re.compile(r"(?:vol(?:ume)?\.?\s*|#|n[ºo°]\s*|\s)0*(\d{1,3})\b")
PALAVRAS_VAZIAS = {"a", "o", "as", "os", "de", "da", "do", "das", "dos", "e", "em", "por", "um", "uma", "the"}


def palavras(nome: str) -> list[str]:
    base = re.sub(r"\(.*?\)", " ", nome)
    return [p for p in normalizar(base).split() if p not in PALAVRAS_VAZIAS and len(p) > 1]


def serve(titulo: str, nome: str, total: int) -> bool:
    t = " " + normalizar(titulo) + " "
    if FORA.search(t):
        return False
    if not all(f" {p} " in t for p in palavras(nome)):
        return False
    # o título tem de começar pelo nome da obra (fora artigo e "livro"): "Maus", não "Maus pedidos" nem "Homens maus"
    inicio = re.sub(r"^\s*(livro|manga|hq)?\s*(o|a|os|as)?\s+", " ", t).split()
    nomes = re.sub(r"^\s*(o|a|os|as)\s+", " ", " " + normalizar(re.sub(r"\(.*?\)", " ", nome))).split()
    if inicio[:len(nomes)] != nomes:
        return False
    resto = inicio[len(nomes):len(nomes) + 2]
    if total == 1 and resto and resto[0] not in ("edicao", "vol", "volume", "01", "1", "unico", "capa", "graphic",
                                                "por", "de", "hq", "manga", "nova", "definitiva", "especial",
                                                "a", "o", "historia", "uma", "um", "com", "colecao"):
        return False
    if total == 1:    # obra única: não pode ser o volume 2 de alguma coisa
        if any(int(n) > 1 for n in re.findall(r"vol(?:ume)?\.?\s*0*(\d{1,3})\b", t)):
            return False
    else:             # série: só o volume 1 (ou sem número nenhum)
        nums = {int(n) for n in NUM.findall(t)} - {int(x) for x in re.findall(r"\d+", normalizar(nome))}
        nums = {n for n in nums if n < 200}
        if nums and nums != {1}:
            return False
    return True


def consultas(item: dict) -> list[str]:
    autor = item.get("autor", "")
    if not autor or "vários" in autor.lower():
        autor = item.get("editora", "")
    autor = autor.split(" e ")[0]
    q = re.sub(r"\(.*?\)", " ", item["nome"])
    if item["total"] > 1:
        q += " vol 1"
    return [" ".join(q.split()), " ".join(f"{q} {autor}".split())]


def por_isbn(cliente: httpx.Client, item: dict, destino: Path) -> str | None:
    """Acha o ISBN da edição brasileira no Google Books e baixa a capa da Leitura (ou a do Google)."""
    nome = re.sub(r"\(.*?\)", " ", item["nome"]).strip()
    autor = item.get("autor", "")
    termos = [f'intitle:"{nome}"' + (f' inauthor:"{autor.split(" e ")[0]}"' if autor and "vários" not in autor.lower() else ""),
              f'intitle:"{nome}"']
    for q in termos:
        try:
            r = cliente.get("https://www.googleapis.com/books/v1/volumes",
                            params={"q": q, "langRestrict": "pt", "maxResults": 20, "printType": "books"})
            livros = r.json().get("items", []) if r.status_code == 200 else []
            if os.getenv("CAPAS_DEBUG"):
                print(f"  google [{q}]: HTTP {r.status_code}, {len(livros)} livros | "
                      + " ; ".join((b.get('volumeInfo', {}).get('title', '') + ' ' + ','.join(i.get('identifier', '') for i in b.get('volumeInfo', {}).get('industryIdentifiers', [])))[:70] for b in livros[:5]), flush=True)
        except (httpx.HTTPError, ValueError) as e:
            print(f"  google falhou: {e}", flush=True)
            livros = []
        for b in livros:
            v = b.get("volumeInfo", {})
            titulo = " ".join(x for x in (v.get("title", ""), v.get("subtitle", "")) if x)
            if not serve(titulo, item["nome"], item["total"]):
                continue
            isbns = [i["identifier"] for i in v.get("industryIdentifiers", []) if i.get("type") == "ISBN_13"]
            for isbn in isbns:
                if not isbn.startswith(("97865", "97885")):      # só edição brasileira
                    continue
                for url in (f"https://capas.leitura.com.br/300/{isbn}.jpg",):
                    if baixar(cliente, url, destino):
                        return f"{url} ({titulo[:60]})"
            img = (v.get("imageLinks") or {}).get("thumbnail")
            if img and isbns and isbns[0].startswith(("97865", "97885")):
                img = img.replace("http://", "https://").replace("&edge=curl", "").replace("zoom=1", "zoom=2")
                if baixar(cliente, img, destino):
                    return f"{img} ({titulo[:60]})"
        time.sleep(0.5)
    return None


def main() -> None:
    colecao = json.loads(COLECAO.read_text(encoding="utf-8"))
    mapa = json.loads(MAPA.read_text(encoding="utf-8"))
    so = {x.strip() for x in os.getenv("CAPAS_SO", "").split(",") if x.strip()}
    alvos = []
    for chave, item in colecao.items():
        if not item.get("catalogo") or (so and chave not in so):
            continue
        nome = f"{chave}-{item.get('inicio', 1):02d}"
        if item.get("capa_url") and (so or nome not in mapa):
            for velho in CAPAS.glob(nome + ".*"):
                velho.unlink()
        elif nome in mapa or any(CAPAS.glob(nome + ".*")):
            continue
        alvos.append((chave, nome, item))
    print(len(alvos), "obras sem capa", flush=True)
    lojas = {lj.nome: lj for lj in montar_lojas(RAIZ / "config" / "lojas.yaml") if lj.nome in ORDEM}
    for lj in lojas.values():
        lj.max_resultados = 12
    relatorio = {}
    CAPAS.mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers=CAB, follow_redirects=True, timeout=30) as cliente:
        for chave, nome, item in alvos:
            ok = None
            urls = item.get("capa_url") or []
            for url in ([urls] if isinstance(urls, str) else urls):
                if baixar(cliente, url, CAPAS / nome):
                    ok = url
                    break
                print(f"  {nome}: falhou {url[:90]}", flush=True)
            ok = ok or por_isbn(cliente, item, CAPAS / nome)
            for loja in ([] if ok else ORDEM):
                lj = lojas.get(loja)
                if not lj:
                    continue
                achados = []
                for q in consultas(item):
                    try:
                        brutos = lj.buscar(q) or []
                        achados = [o for o in brutos if serve(o.titulo, item["nome"], item["total"])]
                        if os.getenv("CAPAS_DEBUG"):
                            print(f"  {loja} [{q}]: {len(brutos)} -> {len(achados)} | "
                                  + " ; ".join(o.titulo[:50] for o in brutos[:4]), flush=True)
                    except Exception as e:  # noqa: BLE001
                        print(f"  {loja}: busca falhou ({e})", flush=True)
                    if achados:
                        break
                for o in achados[:2]:
                    url = o.url
                    isbn = re.search(r"97[89]\d{10}", url)
                    if loja == "Leitura" and isbn:
                        url = f"https://capas.leitura.com.br/300/{isbn.group(0)}.jpg"
                    if IMAGEM.search(url):
                        img = url
                    else:
                        img = None
                        try:
                            r = cliente.get(url)
                            if r.status_code == 200:
                                img = imagem_da_pagina(r.text, str(r.url))
                        except httpx.HTTPError:
                            pass
                    if img and baixar(cliente, img, CAPAS / nome):
                        ok = f"{url} ({o.titulo[:60]})"
                        break
                if ok:
                    break
                time.sleep(0.5)
            relatorio[nome] = ok or "sem capa"
            print(nome, "->", ok or "sem capa", flush=True)
    arq = PASTA / "capas.json"
    antigo = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}
    arq.write_text(json.dumps({**antigo, **relatorio}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(sum(1 for v in relatorio.values() if v != "sem capa"), "capas baixadas de", len(relatorio))


if __name__ == "__main__":
    main()
