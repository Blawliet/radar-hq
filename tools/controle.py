"""Varredura dedicada de séries: procura volume a volume em todas as lojas do radar
e grava data/controle/<serie>.json com preço, estoque e link de cada achado.

Uso: python tools/controle.py            (todas as séries de SERIES)
     python tools/controle.py air-gear   (só uma)
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from stores import montar_lojas  # noqa: E402
from texto import normalizar  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                    datefmt="%H:%M:%S")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("controle")

BRINQUEDO = ["action figure", "boneco", "figura", "figure", "funko", "estatua", "mcfarlane toys", "camiseta",
             "poster", "dvd", "blu ray", "jogo", "game", "chaveiro", "caneca"]
SERIES = {
    "air-gear": {"nome": "Air Gear", "chave": "air gear", "faltam": range(11, 38),
                 "consultas": ["air gear", "air gear panini", "air gear manga"],
                 "por_volume": "air gear {n}"},
    "we-never-learn": {"nome": "We Never Learn", "chave": "we never learn", "faltam": range(4, 22),
                       "consultas": ["we never learn"], "por_volume": "we never learn {n}"},
    "orbe": {"nome": "Orbe: Sobre os Movimentos da Terra", "chave": "orbe", "faltam": range(4, 9),
             "consultas": ["orbe sobre os movimentos da terra", "orbe movimentos da terra"],
             "por_volume": "orbe sobre os movimentos da terra {n}"},
    "terra-das-gemas": {"nome": "Terra das Gemas", "chave": "terra das gemas", "faltam": range(1, 14),
                        "consultas": ["terra das gemas", "houseki no kuni", "terra das gemas newpop"],
                        "por_volume": "terra das gemas {n}"},
    "food-wars": {"nome": "Food Wars", "chave": "food wars", "faltam": range(1, 37),
                  "consultas": ["food wars", "food wars shokugeki no soma", "food wars panini"],
                  "por_volume": "food wars {n}"},
    "blue-lock": {"nome": "Blue Lock", "chave": "blue lock", "faltam": range(1, 38),
                  "consultas": ["blue lock", "kit blue lock", "box blue lock", "colecao blue lock",
                                "blue lock pack", "blue lock panini"],
                  "por_volume": "blue lock {n}"},
    "noragami": {"nome": "Noragami", "chave": "noragami", "faltam": range(1, 28),
                 "consultas": ["noragami", "noragami panini"], "por_volume": "noragami {n}"},
    "minha-adoravel-cosplayer": {"nome": "Minha Adorável Cosplayer", "chave": "adoravel cosplayer",
                                 "chaves": ["adoravel cosplayer", "sono bisque doll"],
                                 "faltam": range(1, 17),
                                 "consultas": ["minha adoravel cosplayer", "sono bisque doll"],
                                 "por_volume": "minha adoravel cosplayer {n}"},
    "jujutsu-kaisen": {"nome": "Jujutsu Kaisen", "chave": "jujutsu kaisen",
                       "faltam": [5, 6, 7, 9, 10, 11, 12, 13] + list(range(15, 31)),
                       "consultas": ["jujutsu kaisen", "jujutsu kaisen panini"], "por_volume": "jujutsu kaisen {n}",
                       "evitar": ["modulo", "fanbook", "guia oficial", "romance", "light novel", "colorir", "artbook",
                                  "cards", "card game"]},
    "black-clover": {"nome": "Black Clover", "chave": "black clover", "faltam": range(13, 39),
                     "consultas": ["black clover", "black clover panini"], "por_volume": "black clover {n}",
                     "evitar": ["quartet knights", "romance", "light novel", "guia", "artbook", "colorir",
                                "grimorio perfeito"]},
    "dr-stone": {"nome": "Dr. Stone", "chave": "dr stone", "faltam": [8] + list(range(13, 28)),
                 "consultas": ["dr stone", "dr stone panini"], "por_volume": "dr stone {n}",
                 "evitar": ["reboot", "byakuya", "science future", "4d"]},
    "homem-aranha-definitiva": {"nome": "O Espetacular Homem-Aranha: Edição Definitiva", "chave": "homem aranha",
                                "exige": ["definitiv"], "faltam": range(2, 23),
                                "consultas": ["espetacular homem aranha edicao definitiva", "homem aranha edicao definitiva"],
                                "por_volume": "espetacular homem aranha edicao definitiva {n}",
                                "evitar": ["colecao definitiva", "salvat", "omnibus", "marvel saga", "biblioteca historica", "tiras", "jornal",
                                           "miranha", "miles morales", "superior", "noir", "pelucia", "funko"]},
    # o mangá da Panini sai como "Kusuriya No Hitorigoto - Diários De Uma Apotecária NN";
    # a light novel da Alt é "Diários de uma apotecária N (Kusuriya no Hitorigoto)" ou "... Livro N"
    "diarios-apotecaria": {"nome": "Diários de uma Apotecária", "chave": "apotecaria", "exige": ["hitorigoto diarios"],
                           "faltam": range(1, 21),
                           "consultas": ["diarios de uma apotecaria manga", "diarios de uma apotecaria"],
                           "por_volume": "diarios de uma apotecaria {n}",
                           "evitar": ["light novel", "novel", "editora alt", "romance", "kit literatura", "artbook", "livro", "combo", "brinde",
                                      "colorir", "poster", "caneca", "pelucia", "chaveiro"]},
    "saga-flash": {"nome": "A Saga do Flash", "chave": "saga do flash", "faltam": range(1, 31),
                   "consultas": ["a saga do flash"], "por_volume": "a saga do flash {n}",
                   "evitar": ["flashpoint", "absolute", "mulher maravilha", "funko", "lego", "boneco", "camiseta"]},
    "saga-lanterna-verde": {"nome": "A Saga do Lanterna Verde", "chave": "saga do lanterna verde", "faltam": range(1, 31),
                            "consultas": ["a saga do lanterna verde"], "por_volume": "a saga do lanterna verde {n}",
                            "evitar": ["tropa", "absolute", "funko", "lego", "boneco", "camiseta", "anel"]},
    # só a edição nova da JBC (Wideban, 2 em 1, desde 2021); a antiga meio-tankô fica de fora
    "inuyasha": {"nome": "Inuyasha (Wideban)", "chave": "inuyasha", "exige": ["wideban"], "faltam": range(4, 31),
                 "consultas": ["inuyasha wideban"], "por_volume": "inuyasha wideban {n}",
                 "evitar": ["yashahime", "hanyo", "artbook", "funko", "pelucia", "boneco", "camiseta", "chaveiro"]},
    "battle-royale": {"nome": "Battle Royale Omnibus", "chave": "battle royale", "faltam": [1, 3, 4],
                      "consultas": ["battle royale omnibus"], "por_volume": "battle royale omnibus {n}",
                      "evitar": ["romance", "livro", "angels border", "ultimate", "filme", "blu ray", "dvd", "jogo", "funko",
                                 "deluxe", "remastered", "novel", "collection set"]},
    "spy-x-family": {"nome": "Spy x Family", "chave": "spy x family", "faltam": range(4, 21),
                     "consultas": ["spy x family"], "por_volume": "spy x family {n}",
                     "evitar": ["funko", "boneco", "pelucia", "camiseta", "caneca", "chaveiro", "artbook", "guia",
                                "romance", "light novel", "novel", "eyes only", "family portrait", "colorir", "filme"]},
    "janela-triangular": {"nome": "A Noite Além da Janela Triangular", "chave": "janela triangular",
                          "faltam": range(6, 11), "consultas": ["noite alem da janela triangular", "janela triangular"],
                          "por_volume": "janela triangular {n}"},
    "spawn-origens": {"nome": "Spawn Origens", "chave": "spawn origens",
                      "faltam": [12, 15] + list(range(17, 36)),
                      "consultas": ["spawn origens", "spawn origens panini"],
                      "por_volume": "spawn origens {n}",
                      "evitar": BRINQUEDO},
    "spawn": {"nome": "Spawn (mensal)", "chave": "spawn", "faltam": range(11, 31),
              "consultas": ["spawn panini", "spawn vol"], "por_volume": "spawn vol {n}",
              "evitar": BRINQUEDO + ["origens", "omnibus", "rei spawn", "king spawn", "cogliostro", "sam e twitch",
                                     "sam and twitch", "twitch", "medieval", "compendio", "batman", "pistoleiro",
                                     "gunslinger", "apresenta", "condenados", "scorched", "universo", "curse",
                                     "maldicao", "she spawn", "monolith", "anjo", "angela", "violator", "malebolgia"]},
}
FORA = ["artbook", "episode nagi", "nagi", "livro de colorir", "colorir", "ingles", "english", "japones", "japanese", "espanol", "importad", " em ing", " em jpn",
        "kodansha", "viz media", "unlimited", "trick", "poster", "camiseta", "pelucia", "action figure",
        "chaveiro", "caneca", "funko", "dvd", "blu-ray"]
LOJAS_FORA = ("Telegram", "KaBuM")   # Mercado Livre entra pela API de catálogo (link direto do anúncio)
SAIDA = RAIZ / "data" / "controle"
LIMITE_LOJA = 14 * 60


def volumes(titulo: str, maximo: int = 40) -> list[int]:
    """Volumes citados no título. maximo: maior volume que a série pode ter (One Piece passa de 100)."""
    t = normalizar(titulo)
    d = r"\d{1,3}" if maximo >= 100 else r"\d{1,2}"
    pacote = any(p in t for p in ("pacote", "colecao", "kit", "box", " ao ", "lote"))
    m = re.search(rf"({d})\s*(?:a|ao|-|~|e)\s*({d})\b", t)
    if not m and pacote:
        m = re.search(rf"\b({d}) ({d})\b", t)     # "26-30" vira "26 30" na normalização
    if m and pacote:
        a, b = int(m.group(1)), int(m.group(2))
        if 0 < a < b <= maximo:
            return list(range(a, b + 1))
    nums = re.findall(rf"(?:vol(?:ume)?\.?|n[oº°]?\.?|#|-|–)\s*0*({d})\b", t)
    if not nums:
        nums = re.findall(rf"\b0*({d})\b(?!.*\b{d}\b)", t)
    return sorted({int(n) for n in nums if 0 <= int(n) <= maximo})


LOJAS_HQ = ("taverna", "rika", "comix", "panini", "amora", "onigiri", "comic boom", "mirane", "mythos", "pipoca", "devir")


def titulo_exato(titulo: str, serie: dict, url: str = "", loja: str = "") -> bool:
    """Obras de título comum (Retalhos, Noturnos): o título tem de ser só o nome da obra, e o autor,
    o ISBN ou uma loja de quadrinhos tem de confirmar que é o livro certo."""
    base = re.split(r"\s[-–|]\s|[:(]", titulo, maxsplit=1)[0]
    base = normalizar(base)
    base = re.sub(r"^(livro( fisico)?|hq|manga)\s+", "", base)
    base = re.sub(r"\s+(vol(ume)?\s*)?0*1$", "", base).strip()
    if base not in serie["exato"]:
        return False
    conf = serie.get("confirma", [])
    if not conf or any(x in loja.lower() for x in LOJAS_HQ):
        return True
    alvo = " " + normalizar(titulo) + " " + url.lower()
    return any(c in alvo for c in conf)


def pertence(titulo: str, serie: dict, url: str = "", loja: str = "") -> bool:
    t = " " + normalizar(titulo) + " "
    if serie.get("exato") and not titulo_exato(titulo, serie, url, loja):
        return False
    if not any(c in t for c in serie.get("chaves", [serie["chave"]])):
        return False
    if not all(any(x in t for x in c.split("|")) for c in serie.get("exige", [])):   # "a|b": qualquer uma
        return False
    if serie["chave"] == "orbe" and "movimento" not in t:
        return False
    if any(f in t for f in serie.get("evitar", [])):
        return False
    if any(f in titulo.lower() for f in serie.get("evitar_cru", [])):
        return False
    return not any(f in t for f in FORA)


# Séries só do painel (catálogo da coleção): ficam em tools/series_catalogo.json, fora do radar do Telegram
_CAT = json.loads((Path(__file__).resolve().parent / "series_catalogo.json").read_text(encoding="utf-8"))
for _k, _s in _CAT["series"].items():
    SERIES.setdefault(_k, _s)


TITULOS = {   # nome como a editora escreve, com pontuação, para a 2ª e 3ª tentativa de busca
    "air-gear": ["Air Gear"], "we-never-learn": ["We Never Learn"],
    "orbe": ["Orbe: Sobre os Movimentos da Terra", "Orbe"], "terra-das-gemas": ["Terra das Gemas", "Houseki no Kuni"],
    "food-wars": ["Food Wars! Shokugeki no Soma", "Food Wars"], "blue-lock": ["Blue Lock"],
    "noragami": ["Noragami"], "minha-adoravel-cosplayer": ["Sono Bisque Doll: Minha Adorável Cosplayer", "Sono Bisque Doll"],
    "jujutsu-kaisen": ["Jujutsu Kaisen: Batalha de Feiticeiros", "Jujutsu Kaisen"], "black-clover": ["Black Clover"],
    "dr-stone": ["Dr. Stone", "Dr Stone"], "janela-triangular": ["A Noite Além da Janela Triangular"],
    "spawn-origens": ["Spawn: Origens", "Spawn Origens"], "spawn": ["Spawn"],
    "diarios-apotecaria": ["Diários de uma Apotecária", "Kusuriya no Hitorigoto"],
    "inuyasha": ["Inuyasha Wideban", "Inuyasha - Wideban"],
    "battle-royale": ["Battle Royale Omnibus", "Battle Royale - Omnibus"],
    "spy-x-family": ["Spy x Family", "Spy X Family Vol."],
    "saga-flash": ["A Saga do Flash"], "saga-lanterna-verde": ["A Saga do Lanterna Verde"],
    "homem-aranha-definitiva": ["O Espetacular Homem-Aranha: Edição Definitiva", "Homem-Aranha Edição Definitiva"],
}
for _k, _t in _CAT["titulos"].items():
    TITULOS.setdefault(_k, _t)


def variantes(serie: dict, n: int) -> list[str]:
    """Três ou mais jeitos de escrever o volume: o padrão, o nome oficial e com 'Vol.'."""
    qs = [serie["por_volume"].format(n=n)]
    for t in TITULOS.get(serie.get("id", ""), [serie["nome"]]):
        qs += [f"{t} {n}", f"{t} Vol. {n}", f"{t} {n:02d}"]
    vistas, saida = set(), []
    for q in qs:
        k = q.lower()
        if k not in vistas:
            vistas.add(k)
            saida.append(q)
    return saida[:5]


def varrer_loja(loja, serie: dict) -> list[dict]:
    t0 = time.time()
    loja.max_resultados = max(getattr(loja, "max_resultados", 12), 30)
    achados: dict[str, object] = {}

    def buscar(q):
        try:
            for o in loja.buscar(q) or []:
                if pertence(o.titulo, serie, getattr(o, "url", "") or "", getattr(loja, "nome", "") or ""):
                    achados.setdefault(o.url, o)
        except Exception as e:  # noqa: BLE001
            log.info("%s: busca %r falhou: %s", loja.nome, q, e)

    for q in serie["consultas"]:
        buscar(q)
    teto = max(40, max(serie["faltam"]) + 5)
    vistos = {v for o in achados.values() for v in volumes(o.titulo, teto)}
    for n in ([] if getattr(loja, "so_series", False) else serie["faltam"]):
        if time.time() - t0 > LIMITE_LOJA:
            log.info("%s: tempo esgotado nas buscas por volume (parou no %s)", loja.nome, n)
            break
        for q in variantes(serie, n):            # tenta outras grafias até achar o volume
            if n in vistos or time.time() - t0 > LIMITE_LOJA:
                break
            buscar(q)
            vistos = {v for o in achados.values() for v in volumes(o.titulo, teto)}
    saida = []
    for o in achados.values():
        vols = volumes(o.titulo, teto)
        if serie.get("unico") and (not vols or serie.get("clube")):   # volume único: número no título não é volume (WE3)
            vols = [1]
        if not vols or not set(vols) & set(serie["faltam"]):
            continue
        if time.time() - t0 > LIMITE_LOJA + 240:
            break
        try:
            o = loja.validar(o)
        except Exception as e:  # noqa: BLE001
            o.disponivel, o.motivo_estoque = False, f"erro na conferência: {e}"
        saida.append({"loja": loja.nome, "titulo": o.titulo, "volumes": vols, "preco": o.preco or None,
                      "preco_lista": o.preco_lista, "disponivel": bool(o.disponivel),
                      "motivo": o.motivo_estoque, "url": o.url})
    log.info("%s: %d achados, %d em estoque (%.0fs)", loja.nome, len(saida),
             sum(x["disponivel"] for x in saida), time.time() - t0)
    return saida


def itens_pessoa(nome: str) -> list:
    """Entradas (promoções e raros) do radar de uma pessoa, como itens de controle."""
    import yaml
    from rules import Entrada
    d = yaml.safe_load((RAIZ / "config" / "pessoas" / f"{nome}.yaml").read_text(encoding="utf-8"))
    itens = []
    for grupo in ("raros", "promocoes"):
        for bloco in d.get(grupo) or []:
            e = Entrada.de_dict(bloco)
            if e.ativo:
                itens.append(e)
    return itens


def varrer_itens(loja, itens) -> list[dict]:
    """Uma loja, vários itens: busca pelas consultas de cada item e confere estoque."""
    from texto import extrair_volume
    t0 = time.time()
    loja.max_resultados = max(getattr(loja, "max_resultados", 12), 20)
    saida = []
    for e in itens:
        if time.time() - t0 > LIMITE_LOJA:
            log.info("%s: tempo esgotado (parou em %s)", loja.nome, e.id)
            break
        achados = {}
        for q in e.buscas or [e.nome]:
            try:
                for o in loja.buscar(q) or []:
                    t = " " + normalizar(o.titulo) + " "
                    if not e.casa(t) or any(f in t for f in FORA + BRINQUEDO):
                        continue
                    vol = extrair_volume(t.strip())
                    if not e.volumes.todos and not e.volumes.aceita(vol):
                        continue
                    achados.setdefault(o.url, (o, vol))
            except Exception as ex:  # noqa: BLE001
                log.info("%s: busca %r falhou: %s", loja.nome, q, ex)
        for o, vol in achados.values():
            try:
                o = loja.validar(o)
            except Exception as ex:  # noqa: BLE001
                o.disponivel, o.motivo_estoque = False, f"erro na conferência: {ex}"
            saida.append({"item": e.id, "loja": loja.nome, "titulo": o.titulo, "volume": vol,
                          "preco": o.preco or None, "preco_lista": o.preco_lista,
                          "disponivel": bool(o.disponivel), "motivo": o.motivo_estoque, "url": o.url})
    log.info("%s: %d achados, %d em estoque (%.0fs)", loja.nome, len(saida),
             sum(x["disponivel"] for x in saida), time.time() - t0)
    return saida


def main_pessoa(nome: str):
    itens = itens_pessoa(nome)
    lojas = [lj for lj in montar_lojas(RAIZ / "config" / "lojas.yaml") if not lj.nome.startswith(LOJAS_FORA)]
    mi = mundos_infinitos()
    lojas.append(mi)
    with ThreadPoolExecutor(max_workers=len(lojas)) as ex:
        res = [x for parte in ex.map(lambda lj: varrer_itens(lj, itens), lojas) for x in parte]
    res.sort(key=lambda x: (x["item"], not x["disponivel"], x["preco"] or 9999))
    SAIDA.mkdir(parents=True, exist_ok=True)
    (SAIDA / f"pessoa-{nome}.json").write_text(json.dumps(
        {"pessoa": nome, "quando": time.strftime("%Y-%m-%d %H:%M"), "lojas": [lj.nome for lj in lojas],
         "itens": [{"id": e.id, "nome": e.nome, "volumes": e.volumes_txt, "buscas": e.buscas,
                    "editora": e.editora} for e in itens],
         "achados": res}, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("== %s: %d itens, %d achados gravados", nome, len(itens), len(res))


def mundos_infinitos():
    """Fora do radar (a busca leva 30 s ou mais), mas cabe numa varredura dedicada:
    só as buscas pelo nome da série, com o navegador esperando os produtos aparecerem."""
    from stores.base import Fetcher
    from stores.plataformas import HtmlLoja
    f = Fetcher(delay=2)
    f.timeout_pagina_ms, f.espera_seletor_ms = 60000, 50000
    loja = HtmlLoja(f, {"nome": "Mundos Infinitos", "base": "https://mundosinfinitos.com.br",
                        "busca": "/geek/solucoes/busca.aspx?t={q}", "padrao_produto": "/geek/produto/",
                        "playwright": True, "seletor_busca": "a[href*='/geek/produto/']",
                        "max_resultados": 40})
    loja.so_series = True
    return loja


def main():
    pedidas = sys.argv[1].split(",") if len(sys.argv) > 1 and sys.argv[1] else list(SERIES)
    for p in [p for p in pedidas if p.startswith("pessoa:")]:
        main_pessoa(p.split(":", 1)[1])
    pedidas = [p for p in pedidas if not p.startswith("pessoa:")]
    SAIDA.mkdir(parents=True, exist_ok=True)
    for chave in pedidas:
        serie = dict(SERIES[chave], id=chave)
        if not serie.get("sem_vol1"):
            serie["faltam"] = sorted(set(serie["faltam"]) | {1})   # o volume 1 é a capa da estante
        lojas = [lj for lj in montar_lojas(RAIZ / "config" / "lojas.yaml")
                 if not lj.nome.startswith(LOJAS_FORA)]
        lojas.append(mundos_infinitos())
        so = [x.strip() for x in os.getenv("CONTROLE_LOJAS", "").split(",") if x.strip()]
        if so:
            lojas = [lj for lj in lojas if lj.nome in so]
        with ThreadPoolExecutor(max_workers=len(lojas)) as ex:
            res = [x for parte in ex.map(lambda lj: varrer_loja(lj, serie), lojas) for x in parte]
        arq = SAIDA / f"{chave}.json"
        if so and arq.exists():
            # só algumas lojas: mantém o que as outras acharam na varredura anterior
            antigos = json.loads(arq.read_text(encoding="utf-8"))["achados"]
            res = [a for a in antigos if a["loja"] not in so] + res
        res.sort(key=lambda x: (x["volumes"][0], not x["disponivel"], x["preco"] or 9999))
        (SAIDA / f"{chave}.json").write_text(json.dumps(
            {"serie": serie["nome"], "quando": time.strftime("%Y-%m-%d %H:%M"),
             "lojas": [lj.nome for lj in lojas], "achados": res}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        log.info("== %s: %d achados gravados", serie["nome"], len(res))


if __name__ == "__main__":
    main()
