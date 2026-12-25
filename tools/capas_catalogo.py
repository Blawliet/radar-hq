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
from stores.base import Fetcher  # noqa: E402
from texto import normalizar  # noqa: E402

COLECAO = RAIZ / "tools" / "painel" / "colecao_bruno.json"
MAPA = RAIZ / "tools" / "painel" / "capas_bruno.json"
ORDEM = ("Leitura", "Amazon Brasil", "Loja Panini", "Pipoca & Nanquim", "Amora Bookstore")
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
    return [" ".join(f"{q} {autor}".split()), " ".join(q.split())]


def main() -> None:
    colecao = json.loads(COLECAO.read_text(encoding="utf-8"))
    mapa = json.loads(MAPA.read_text(encoding="utf-8"))
    so = {x.strip() for x in os.getenv("CAPAS_SO", "").split(",") if x.strip()}
    alvos = []
    for chave, item in colecao.items():
        if not item.get("catalogo") or (so and chave not in so):
            continue
        nome = f"{chave}-{item.get('inicio', 1):02d}"
        if nome in mapa or any(CAPAS.glob(nome + ".*")):
            continue
        alvos.append((chave, nome, item))
    print(len(alvos), "obras sem capa", flush=True)
    lojas = {lj.nome: lj for lj in montar_lojas(RAIZ / "config" / "lojas.yaml") if lj.nome in ORDEM}
    for lj in lojas.values():
        lj.max_resultados = 12
    f = Fetcher(delay=1.0)
    relatorio = {}
    CAPAS.mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers=CAB, follow_redirects=True, timeout=30) as cliente:
        for chave, nome, item in alvos:
            ok = None
            for loja in ORDEM:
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
                    if IMAGEM.search(url):
                        img = url
                    else:
                        r = f.get(url)
                        if r.status != 200 or not r.html:
                            r = f.get_render(url)
                        img = imagem_da_pagina(r.html or "", r.url_final or url) if r.status == 200 else None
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
