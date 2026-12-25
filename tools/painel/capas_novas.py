"""Prepara as capas que ainda não estão nos painéis.

Para cada volume (Bruno) ou livro (Thiago) sem capa no mapa, procura a imagem baixada em
data/controle/capas/, corta a borda lisa, reduz para 240 px de largura e grava em
data/painel/capas_novas/<painel>/<chave>.jpg. Depois de subir essas imagens para o painel,
registre o /_blob/<id> de cada uma no mapa (capas_bruno.json ou capas_thiago.json).

    python tools/painel/capas_novas.py
"""
import csv
import json
import re
import shutil
from pathlib import Path

from PIL import Image, ImageChops

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
CAPAS = RAIZ / "data" / "controle" / "capas"
SAIDA = RAIZ / "data" / "painel" / "capas_novas"


# capas baixadas que vieram erradas (conferidas à mão): nunca subir
ERRADAS = {"noturnos-01", "cavaleiros-do-zodiaco-01", "crise-de-identidade-01", "fairy-tail-01", "fragmentos-do-horror-01", "helter-skelter-01", "invasao-01", "mob-psycho-100-01", "monstro-do-pantano-por-alan-moore-01", "o-reino-01", "sailor-moon-eternal-edition-01", "silvestre-01", "superman-entre-a-foice-e-o-martelo-01", "black-clover-16", "black-clover-27", "black-clover-34", "druuna-02", "thorgal-04", "gantz-21", "gantz-26", "gantz-27"}


# volumes do painel que têm a capa baixada com outro nome (One Piece 3 em 1 dentro do One Piece)
APELIDO = {"one-piece-1033": ["one-piece-3em1-33"], "one-piece-1035": ["one-piece-3em1-35"]}


def preparar(origem: Path, destino: Path) -> None:
    im = Image.open(origem).convert("RGB")
    fundo = Image.new("RGB", im.size, im.getpixel((0, 0)))
    caixa = ImageChops.difference(im, fundo).convert("L").point(lambda p: 255 if p > 18 else 0).getbbox()
    if caixa and (caixa[2] - caixa[0]) * (caixa[3] - caixa[1]) > 0.3 * im.size[0] * im.size[1]:
        im = im.crop(caixa)
    if im.size[0] > im.size[1] * 1.2:
        im = im.crop((im.size[0] // 2, 0, im.size[0], im.size[1]))
    im = im.resize((240, round(im.size[1] * 240 / im.size[0])), Image.LANCZOS)
    destino.parent.mkdir(parents=True, exist_ok=True)
    im.save(destino, quality=82)


def achar(*nomes: str) -> Path | None:
    for n in nomes:
        for f in sorted(CAPAS.glob(n + ".*")):
            return f
    return None


def main() -> None:
    shutil.rmtree(SAIDA, ignore_errors=True)
    total = 0
    mapa = json.load(open(AQUI / "capas_bruno.json"))
    for r in csv.DictReader(open(RAIZ / "data" / "painel" / "bruno" / "volumes.csv", encoding="utf-8")):
        k = r["chave"]
        if k in mapa or k in ERRADAS:
            continue
        f = achar(k, *APELIDO.get(k, []))
        if f:
            preparar(f, SAIDA / "bruno" / f"{k}.jpg")
            total += 1
    mapa = json.load(open(AQUI / "capas_thiago.json"))
    for r in csv.DictReader(open(RAIZ / "data" / "painel" / "thiago" / "itens.csv", encoding="utf-8")):
        k = r["chave"]
        if k in mapa:
            continue
        m = re.match(r"(.*)-(\d+)$", k)
        f = achar(f"pessoa-thiago-{k}", *( [f"pessoa-thiago-{m.group(1)}-{int(m.group(2)):02d}"] if m else []))
        if f:
            preparar(f, SAIDA / "thiago" / f"{k}.jpg")
            total += 1
    print(f"{total} capas novas em {SAIDA}")


if __name__ == "__main__":
    main()
