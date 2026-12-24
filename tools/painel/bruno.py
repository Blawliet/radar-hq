"""Monta os CSVs do painel "Controle Basta Comprar" a partir de data/controle/*.json.

Saída em data/painel/bruno/ (volumes.csv e ofertas.csv). Rodar da raiz do repositório:
    python tools/painel/bruno.py
"""
import json, csv, os
from pathlib import Path
AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
R = os.environ.get("PAINEL_DADOS", str(RAIZ / "data" / "controle")).rstrip("/") + "/"
OUT = Path(os.environ.get("PAINEL_SAIDA", RAIZ / "data" / "painel" / "bruno"))
OUT.mkdir(parents=True, exist_ok=True)
# Volumes que tenho e total de cada série: tools/painel/colecao_bruno.json.
# A rotina diária copia a coluna "Volumes que tenho" da planilha Coleção para lá ("planilha" = nome na coluna A).
def _faixa(txt):
    s = set()
    for p in filter(None, (x.strip() for x in str(txt).split(","))):
        a, _, b = p.partition("-")
        s |= set(range(int(a), int(b) + 1)) if b else {int(a)}
    return s
COLECAO = json.load(open(AQUI / "colecao_bruno.json", encoding="utf-8"))
SERIES = {k: (c["nome"], c["total"], _faixa(c["tenho"])) for k, c in COLECAO.items()}
INICIO = {k: c["inicio"] for k, c in COLECAO.items()}
NOVAS = {"noragami", "minha-adoravel-cosplayer", "spawn-origens", "spawn", "jujutsu-kaisen", "black-clover", "dr-stone", "janela-triangular"}

# palavras que o título precisa ter (depois de normalizado), por série
EXIGE = {"diarios-apotecaria": ["hitorigoto diarios"], "thorgal": ["classica"], "blueberry": ["definitiva"]}   # edições da Pipoca & Nanquim
EVITA_CRU = {"preco-desonra": ["novo preço", "novo preco", "satsuma", "mais forte que a espada"], "metabaroes": ["devir", "combo"], "citrus": ["citrus+", "citrus +", "citrus plus", "football", "amériques", "litro", "latas", "pré-treino", "engov", "unid."]}   # Citrus+ é a continuação
# palavras que tiram a oferta da série (outra edição com nome parecido)
EVITA = {"homem-aranha-definitiva": [" tiras ", " jornal "],
         "battle-royale": [" deluxe ", " remastered ", " novel ", " collection set ", " angels border "]}
# pelo menos uma destas (a edição da Conrad sai como "Battle Royale # 01")
ALGUM = {"battle-royale": [" omnibus ", " pipoca ", " vol "]}
import sys as _sys
_sys.path.insert(0, str(RAIZ / "src"))
from texto import normalizar

WEB = "Busca na internet (conferir no site)"
rows = []
QUANDO = ""
def faixa(v): return str(v[0]) if len(v) == 1 else f"{v[0]} a {v[-1]}" if v == list(range(v[0], v[-1]+1)) else ", ".join(map(str, v))
for k, (nome, tot, tenho) in SERIES.items():
    if not os.path.exists(R + k + ".json"): continue          # série nova, ainda sem varredura
    d = json.load(open(R + k + ".json"))
    q = d.get("quando", "")
    QUANDO = max(QUANDO, q)
    VARRE = f"Radar, {q[8:10]}/{q[5:7]} às {q[11:13]}h{q[14:16]}" if len(q) >= 16 else "Radar"
    for a in d["achados"]:
        vols = a["volumes"]
        if not set(vols) - tenho: continue
        if k in NOVAS and "estrangeira" in (a["motivo"] or ""): continue
        if k in NOVAS and not any(t in a["titulo"].lower() for t in ("noragami", "cosplayer", "bisque", "spawn", "jujutsu", "black clover", "stone", "janela")): continue
        if "series)" in a["titulo"].lower(): continue                                   # gibi americano avulso
        if k in EXIGE and not all(e in " " + normalizar(a["titulo"]) + " " for e in EXIGE[k]): continue
        if any(e in " " + normalizar(a["titulo"]) + " " for e in EVITA.get(k, [])): continue
        if any(e in a["titulo"].lower() for e in EVITA_CRU.get(k, [])): continue
        if k in ALGUM and not any(e in " " + normalizar(a["titulo"]) + " " for e in ALGUM[k]): continue
        if k == "spawn" and "combo" in a["titulo"].lower() and vols == [1, 11]: vols = list(range(1, 12))
        if k == "spawn" and (max(vols) > 13 or " et " in a["titulo"].lower()): continue   # Spawn antigo (Abril) e francês
        if "sanji" in a["titulo"].lower() or "collection set" in a["titulo"].lower(): continue
        a["titulo"] = a["titulo"].replace("Mangá | ", "")
        m = (a["motivo"] or "")
        if a["disponivel"]: sit = "Em estoque"
        elif "estrangeira" in m: sit = "Conferir no site"
        elif m.startswith("ML: página do produto"): sit = "Conferir no site"   # catálogo do ML: preço só no site
        else: sit = "Esgotado"
        loja = a["loja"].replace("Amazon Brasil", "Amazon")
        rows.append(dict(serie=k, volume=vols[0] if len(vols) == 1 else "", volumes=faixa(vols),
                         tipo="avulso" if len(vols) == 1 else "pacote", loja=loja, titulo=a["titulo"],
                         preco=a["preco"] or "", preco_lista=(a["preco_lista"] or "") if (a["preco_lista"] or 0) > (a["preco"] or 0) else "",
                         situacao=sit, novo_usado="Usado" if "Festival" in a["titulo"] or loja.startswith("Capitão") else "Novo",
                         fonte="Página do produto no Mercado Livre (preço e vendedores no site)" if m.startswith("ML: página do produto") else VARRE,
                         url=a["url"]))
# One Piece 3 em 1 (exceção pedida pelo Bruno): só os volumes 33 e 35, que cobrem os tankôs 97-99 e 103-105.
# Entram dentro do One Piece como volumes 1033 e 1035, ao lado do 111 na grade.
EXTRA_3EM1 = {33: "97 a 99", 35: "103 a 105"}
if os.path.exists(R + "one-piece-3em1.json"):
    d = json.load(open(R + "one-piece-3em1.json"))
    q = d.get("quando", "")
    VARRE = f"Radar, {q[8:10]}/{q[5:7]} às {q[11:13]}h{q[14:16]}" if len(q) >= 16 else "Radar"
    for a in d["achados"]:
        vols = [v for v in a["volumes"] if v in EXTRA_3EM1]
        if len(a["volumes"]) != 1 or not vols: continue
        n = vols[0]; m = a["motivo"] or ""
        if str(n) not in a["titulo"]: continue          # página que virou outro produto
        sit = "Em estoque" if a["disponivel"] else "Conferir no site" if ("estrangeira" in m or m.startswith("ML: página do produto")) else "Esgotado"
        loja = a["loja"].replace("Amazon Brasil", "Amazon")
        rows.append(dict(serie="one-piece", volume=1000 + n, volumes=f"3 em 1 vol. {n}", tipo="avulso", loja=loja,
                         titulo=a["titulo"].replace("Mangá | ", ""), preco=a["preco"] or "",
                         preco_lista=(a["preco_lista"] or "") if (a["preco_lista"] or 0) > (a["preco"] or 0) else "",
                         situacao=sit, novo_usado="Usado" if loja.startswith("Capitão") else "Novo",
                         fonte="Página do produto no Mercado Livre (preço e vendedores no site)" if m.startswith("ML: página do produto") else VARRE,
                         url=a["url"]))
ML_AG = "https://lista.mercadolivre.com.br/air-gear"
web = [
 # Air Gear no Mercado Livre (vendedores de usados), preços vistos na busca
 ("air-gear",11,"Mercado Livre","Air Gear - Volume 11",15.00,"Usado",ML_AG),
 ("air-gear",12,"Mercado Livre","Air Gear Vol 12 (Panini)",19.00,"Usado",ML_AG),
 ("air-gear",14,"Mercado Livre","Air Gear - Volume 14",15.00,"Usado",ML_AG),
 ("air-gear",18,"Mercado Livre","Mangá Air Gear Nº 18",12.90,"Usado","https://lista.mercadolivre.com.br/manga/air-gear-completo"),
 ("air-gear",19,"Mercado Livre","Air Gear 19 - Panini (Bonellihq)",25.90,"Usado","https://lista.mercadolivre.com.br/manga-air-gear-completo"),
 ("air-gear",20,"Mercado Livre","Mangá Air Gear Nº 20",12.90,"Usado","https://lista.mercadolivre.com.br/manga/air-gear-completo"),
 ("air-gear",21,"Mercado Livre","Mangá Air Gear Nº 21",12.90,"Usado","https://lista.mercadolivre.com.br/manga/air-gear-completo"),
 ("air-gear",24,"Mercado Livre","Air Gear Volume 24 Panini Lacrado",14.63,"Novo",ML_AG),
 ("air-gear",25,"Mercado Livre","Air Gear 25 Panini",13.90,"Usado",ML_AG),
 ("air-gear",26,"Mercado Livre","Mangá Air Gear Nº 26",12.90,"Usado","https://lista.mercadolivre.com.br/manga/air-gear-completo"),
 ("air-gear",27,"Mercado Livre","Manga Air Gear Oh!great Nº 27",20.00,"Usado","https://lista.mercadolivre.com.br/manga-air-gear-completo"),
 ("air-gear",None,"Mercado Livre","Kit Air Gear vol. 11, 12, 13 e 14 (Panini)",49.97,"Usado","https://lista.mercadolivre.com.br/air-gear-manga-completo","11 a 14"),
 ("air-gear",None,"Mercado Livre","Air Gear Panini 2011-2016, R$ 25 cada (perguntar disponibilidade)",25.00,"Usado",ML_AG,"vários"),
 ("air-gear",None,"Mercado Livre","Air Gear - Diversos, escolha o volume (Panini)",15.25,"Usado","https://lista.mercadolivre.com.br/manga-air-gear-completo","vários"),
 # We Never Learn
 ("we-never-learn",10,"MyP Cards","We Never Learn - 10",29.90,"Novo","https://mypcards.com/outros/produto/147063/we-never-learn-10"),
 ("we-never-learn",10,"Magazine Luiza","Livro - We Never Learn Vol. 10 (no Pix)",22.13,"Novo","https://www.magazineluiza.com.br/busca/manga+we+never+learn/"),
 ("we-never-learn",4,"Magazine Luiza","Livro - We Never Learn Vol. 4 (no Pix)",28.40,"Novo","https://www.magazineluiza.com.br/busca/manga+we+never+learn/"),
 ("we-never-learn",21,"Magazine Luiza","We Never Learn - Vol. 21 (no Pix)",32.21,"Novo","https://www.magazineluiza.com.br/busca/manga+we+never+learn/"),
 ("we-never-learn",5,"Mercado Livre","Livro We Never Learn - 05 (Livraria Leitura)",14.95,"Novo","https://lista.mercadolivre.com.br/we-never-learn"),
 ("we-never-learn",19,"Mercado Livre","We Never Learn - 19",32.90,"Novo","https://lista.mercadolivre.com.br/we-never-learn"),
 # Orbe
 ("orbe",4,"Estante Virtual","Orbe: Sobre os Movimentos da Terra 04 (a partir de)",22.00,"Usado","https://www.estantevirtual.com.br/livro/orbe-sobre-os-movimentos-da-terra-04-EIP-7776-000-BK"),
 ("orbe",5,"Magazine Luiza","Orbe 05 (no Pix)",20.35,"Novo","https://www.magazineluiza.com.br/busca/manga+terra/"),
 ("orbe",6,"Magazine Luiza","Orbe 06 (no Pix)",20.35,"Novo","https://www.magazineluiza.com.br/busca/manga+terra/"),
 ("orbe",7,"Magazine Luiza","Orbe 07 (no Pix)",20.35,"Novo","https://www.magazineluiza.com.br/busca/manga+terra/"),
]
NP = "Loja oficial NewPOP, preço lido em 08/12 (estoque não informado)"
for v in range(2, 14):
    rows.append(dict(serie="terra-das-gemas", volume=v, volumes=str(v), tipo="avulso", loja="Loja NewPOP",
                     titulo=f"Terra das Gemas (Houseki no Kuni): Volume {v:02d}", preco=26.32 if v <= 10 else 31.92,
                     preco_lista=32.90 if v <= 10 else 39.90, situacao="Conferir no site", novo_usado="Novo", fonte=NP,
                     url="https://www.lojanewpop.com.br/terra-das-gemas-houseki-no-kuni-volume-%02d" % v))
web += [
 ("terra-das-gemas",3,"Mercado Livre","Manga: Terra Das Gemas (Houseki No Kuni) Vol.03 New Pop",19.45,"Novo","https://www.mercadolivre.com.br/manga-terra-das-gemas-houseki-no-kuni-vol03-new-pop/p/MLB21168188"),
 ("food-wars",18,"Mercado Livre","Food Wars - Volume 18 (Livraria Leitura)",19.00,"Novo","https://lista.mercadolivre.com.br/manga-shokugeki"),
 ("food-wars",21,"Mercado Livre","Mangá Food Wars! - Volume 21",25.90,"Novo","https://lista.mercadolivre.com.br/manga-shokugeki"),
]
ML_NG = "https://lista.mercadolivre.com.br/noragami"
ML_NGM = "https://lista.mercadolivre.com.br/noragami-manga"
web += [
 ("noragami",25,"Mercado Livre","Mangá - Noragami - 25 - Novo/lacrado",27.64,"Novo",ML_NGM),
 ("noragami",26,"Mercado Livre","Noragami Vol. 26 (Panini), 23% off",26.87,"Novo",ML_NG),
 ("noragami",26,"Mercado Livre","Noragami Volume 26 - Mangá Panini (Box da Leitura)",34.90,"Novo","https://lista.mercadolivre.com.br/box-noragami-manga"),
 ("noragami",27,"Mercado Livre","Livro Noragami Vol. 27 (Panini), 12% off",30.71,"Novo",ML_NGM),
 ("noragami",27,"Mercado Livre","Mangá - Noragami - 27 - Novo/lacrado (Mundos Infinitos)",34.90,"Novo",ML_NG),
 ("spawn-origens",12,"Mercado Livre","Spawn: Origens - Vol. 12 [hq: Panini], frete grátis",48.45,"Novo","https://lista.mercadolivre.com.br/spawn-hq"),
 ("minha-adoravel-cosplayer",10,"Mercado Livre","Minha Adorável Cosplayer Vol 10 (Panini)",36.03,"Novo","https://www.mercadolivre.com.br/minha-adoravel-cosplayer-vol-10-de-shinichi-fukuda-editorial-panini-en-portugus/p/MLB38687689"),
 ("minha-adoravel-cosplayer",12,"Mercado Livre","Sono Bisque Doll: Minha Adorável Cosplayer 12 - Novo/lacrado",35.08,"Novo","https://www.mercadolivre.com.br/sono-bisque-doll-minha-adoravel-cosplayer-de-shinichi-fukuda-vol-12-editorial-panini-capa-mole-em-portugus/p/MLB40034031"),
 ("minha-adoravel-cosplayer",13,"Mercado Livre","Sono Bisque Doll: Minha Adorável Cosplayer 13 (Panini)",27.30,"Novo","https://lista.mercadolivre.com.br/cosplay-manga"),
 ("minha-adoravel-cosplayer",13,"Mercado Livre","Sono Bisque Doll: Minha Adorável Cosplayer 13 (Livraria Leitura)",42.35,"Novo","https://lista.mercadolivre.com.br/cosplay-manga"),
]
OLX = "OLX, anúncio visto na busca (conferir)"
OLX_AG = "https://www.olx.com.br/anuncios/air-gear"
OLX_FW = "https://www.olx.com.br/anuncios/food-wars"
ML2 = "https://lista.mercadolivre.com.br/mang%C3%A1-air-gear"
olx = [
 # (serie, volume|None, volumes_txt, titulo, preco, novo_usado, url, loja)
 ("air-gear", 29, "29", "AIR GEAR volume 29 - Edição Panini, novo, lacrado", 30.00, "Novo", OLX_AG, "OLX"),
 ("air-gear", 18, "18", "AIR GEAR volume 18 - Edição Panini, ótimo estado", 20.00, "Usado", OLX_AG, "OLX"),
 ("air-gear", None, "14, 18, 24, 25", "Mangá Air Gear - volumes 14, 18, 24 e 25", 40.00, "Usado", OLX_AG, "OLX"),
 ("air-gear", 13, "13", "Air Gear - Volume 13", 15.00, "Usado", ML2, "Mercado Livre"),
 ("air-gear", 22, "22", "Air Gear - Volume 22", 15.00, "Usado", ML2, "Mercado Livre"),
 ("air-gear", 23, "23", "Air Gear 23 - Panini", 24.90, "Usado", ML2, "Mercado Livre"),
 ("food-wars", None, "10, 17, 22, 34, 35", "Food Wars 10, 17, 22, 34, 35 - volumes novos", 99.00, "Novo", OLX_FW, "OLX"),
 ("food-wars", None, "1 a 36", "Food Wars / Shokugeki no Soma 1 ao 36 completo", 600.00, "Usado", OLX_FW, "OLX"),
 ("food-wars", None, "1 a 29", "Mangá Food Wars - 1 ao 29", 350.00, "Usado", "https://pr.olx.com.br/regiao-de-ponta-grossa-e-guarapuava/livros-e-revistas/manga-food-wars-1-ao-29-1479565134", "OLX"),
 ("we-never-learn", 5, "5", "We Never Learn Volume 5 - Lacrado", 30.00, "Novo", "https://www.olx.com.br/livros-e-revistas/hqs-e-mangas/estado-pb/paraiba", "OLX"),
 ("we-never-learn", None, "1 a 21", "Coleção completa We Never Learn, lacrada", 400.00, "Novo", "https://www.olx.com.br/livros-e-revistas/hqs-e-mangas/estado-rj/rio-de-janeiro-e-regiao/zona-norte", "OLX"),
 ("we-never-learn", None, "3 a 7", "We Never Learn - Mangás 3 ao 7", 175.00, "Usado", "https://www.olx.com.br/estado-ba/sul-da-bahia/itajuipe", "OLX"),
 ("terra-das-gemas", 2, "2", "Terra das gemas volume 2", 18.00, "Usado", "https://www.olx.com.br/livros-e-revistas/hqs-e-mangas/estado-sc", "OLX"),
 ("terra-das-gemas", 5, "5", "Terra das Gemas (Houseki no Kuni) Vol. 5, embalado", 30.00, "Novo", "https://www.olx.com.br/anuncios/gemas-preciosas", "OLX"),
 ("terra-das-gemas", None, "9, 10", "Terra das Gemas - Volumes 9 e 10 lacrados + brinde", 50.00, "Novo", "https://www.olx.com.br/anuncios/gemas-preciosas", "OLX"),
 ("terra-das-gemas", None, "1 a 10", "Terra das Gemas/Houseki no Kuni volumes 1 ao 10", 200.00, "Usado", "https://www.olx.com.br/livros-e-revistas/capa-comum/estado-sp/sao-paulo-e-regiao", "OLX"),
 ("noragami", None, "1 a 27", "Mangá Noragami coleção completa, 27 volumes, quase todos lacrados (Vitória, ES)", 400.00, "Usado", "https://es.olx.com.br/norte-do-espirito-santo/livros-e-revistas/manga-noragami-colecao-completa-27-volumes-1457580584", "OLX"),
 ("noragami", None, "1 a 27", "Coleção completa Noragami, 27 volumes + brindes (Maringá, PR)", 700.00, "Usado", "https://pr.olx.com.br/regiao-de-maringa/livros-e-revistas/colecao-completa-manga-noragami-27-volumes-brindes-panini-1470332862", "OLX"),
 ("orbe", None, "1 a 8", "Orbe sobre os movimentos da Terra 1 ao 8 (completo)", 300.00, "Usado", "https://www.olx.com.br/livros-e-revistas/livros/estado-ce/fortaleza-e-regiao/fortaleza", "OLX"),
]
AZ = "Azuos Metal"
kits_bl = [
 # (volumes_txt, loja, titulo, preco, situacao, url, fonte)
 ("1 a 5", AZ, "Kit Blue Lock - Vol. 1-5 [Mangá: Panini] (R$ 198,46 no Pix)", 208.91, "Conferir no site", "https://azuosmetal.com.br/produtos/kit-blue-lock-vol-1-5-manga-panini/", WEB),
 ("1 a 10", AZ, "Kit Blue Lock - Vol. 1-10 [Mangá: Panini] (R$ 360,96 no Pix)", 379.96, "Conferir no site", "https://azuosmetal.com.br/produtos/kit-blue-lock-vol-1-10-manga-panini/", WEB),
 ("26 a 30", AZ, "Kit Blue Lock - Vol. 26-30 [Mangá: Panini]", 189.96, "Esgotado", "https://azuosmetal.com.br/produtos/kit-blue-lock-vol-26-30-manga-panini/", "Página da loja lida em 08/12"),
 ("1 a 5", "Magazine Luiza", "Mangá Blue Lock KIT Vol. 1 ao 5 (Storie Otaku), novo e lacrado", "", "Esgotado", "https://www.magazineluiza.com.br/manga-blue-lock-kit-vol-1-ao-5-yuusuke-nomura-portugues-novo-e-lacrado-blue-lock-manga/p/kc29gae9gh/sa/fito/", "Página da loja lida em 08/12"),
 ("1 a 3", "Mercado Livre", "Coleção Mangá Blue Lock Volumes 1-3 Lacrados Em Português", 149.90, "Conferir no site", "https://lista.mercadolivre.com.br/blue-lock-manga-completo", WEB),
 ("1 a 3", "Mercado Livre", "Kit Mangá Blue Lock Vol. 1 Ao 3 - Panini", 179.90, "Conferir no site", "https://lista.mercadolivre.com.br/blue-lock-1", WEB),
 ("1 a 10", "Mercado Livre", "Kit Blue Lock - Vol. 1-10 [mangá: Panini]", 455.76, "Conferir no site", "https://lista.mercadolivre.com.br/blue-lock-livro", WEB),
 ("21 e 22", "Mercado Livre", "Kit Mangá Blue Lock Volumes 21 E 22 Panini", 104.40, "Conferir no site", "https://produto.mercadolivre.com.br/MLB-5097688728-kit-manga-blue-lock-volumes-21-e-22-panini-_JM", WEB),
 ("1 a 3", "OLX", "Mangá Blue Lock 01 ao 03", 84.00, "Conferir no site", "https://mg.olx.com.br/regiao-de-pocos-de-caldas-e-varginha/livros-e-revistas/manga-blue-lock-01-ao-03-1253371073", OLX),
 ("vários", "OLX", "Coleção Blue Lock Mangá (volumes não informados)", 900.00, "Conferir no site", "https://rj.olx.com.br/rio-de-janeiro-e-regiao/hobbies-e-colecoes/colecao-blue-lock-manga-1407472984", OLX),
]
for vt, loja, tit, p, sit, url, fonte in kits_bl:
    rows.append(dict(serie="blue-lock", volume="", volumes=vt, tipo="pacote", loja=loja, titulo=tit, preco=p,
                     preco_lista="", situacao=sit, novo_usado="Usado" if loja == "OLX" else "Novo", fonte=fonte, url=url))
rows.append(dict(serie="blue-lock", volume=30, volumes="30", tipo="avulso", loja="OLX", titulo="Mangá Blue Lock Vol. 30 - Usado",
                 preco=15.00, preco_lista="", situacao="Conferir no site", novo_usado="Usado", fonte=OLX,
                 url="https://pa.olx.com.br/regiao-de-belem/livros-e-revistas/manga-blue-lock-vol-30-usado-1527733544"))
for k, v, vt, tit, p, nu, url, loja in olx:
    rows.append(dict(serie=k, volume=v or "", volumes=vt, tipo="avulso" if v else "pacote", loja=loja, titulo=tit,
                     preco=p, preco_lista="", situacao="Conferir no site", novo_usado=nu,
                     fonte=OLX if loja == "OLX" else WEB, url=url))
for w in web:
    k, v, loja, tit, p, nu, url = w[:7]
    vols = w[7] if len(w) > 7 else str(v)
    rows.append(dict(serie=k, volume=v or "", volumes=vols, tipo="avulso" if v else "pacote", loja=loja, titulo=tit,
                     preco=p, preco_lista="", situacao="Conferir no site", novo_usado=nu, fonte=WEB, url=url))
# Mundos Infinitos (página da coleção lida hoje)
MI = {4: "138651", 5: "139013", 6: "139235", 7: "139698", 8: "140566"}
for v, pid in MI.items():
    rows.append(dict(serie="orbe", volume=v, volumes=str(v), tipo="avulso", loja="Mundos Infinitos",
                     titulo=f"Orbe: Sobre Os Movimentos Da Terra 0{v}", preco=39.90, preco_lista="",
                     situacao="Em estoque", novo_usado="Novo", fonte="Página da loja lida em 08/12",
                     url=f"https://mundosinfinitos.com.br/geek/produto/Manga-Orbe-Sobre-Os-Movimentos-Da-Terra-0{v}-{pid}.aspx"))
# Busca de 09/12 pelo navegador em sites que o radar não lê (Enjoei, Estante Virtual, OLX)
NAV = "Busca manual em 09/12 (anúncio, conferir)"
for linha in open(AQUI / "extras_web.txt", encoding="utf-8"):
    if not linha.strip() or linha.startswith("#"): continue
    k, v, loja, tit, p, nu, url = linha.rstrip("\n").split("|")
    rows.append(dict(serie=k, volume=int(v), volumes=v, tipo="avulso", loja=loja, titulo=tit, preco=float(p),
                     preco_lista="", situacao="Conferir no site", novo_usado=nu, fonte=NAV, url=url))
for k, vt, tit, p, nu, url, loja in [
    ("spawn-origens", "1 a 18", "Spawn: Origens vol. 1 ao 18, sem falhas, excelente estado (Salvador)", 520.00, "Usado",
     "https://ba.olx.com.br/grande-salvador/livros-e-revistas/spawn-origens-vol-1-ao-18-todd-mcfarlane-1552163558", "OLX"),
    ("spawn-origens", "1 a 16", "Spawn Origens 1 a 16 lacradas (São Luís)", 500.00, "Novo",
     "https://ma.olx.com.br/regiao-de-sao-luis/livros-e-revistas/spawn-origens-1-a-16-lacradas-1555652249", "OLX"),
    ("noragami", "1 a 27", "Noragami: Coleção Completa (27 volumes)", 790.00, "Usado",
     "https://www.estantevirtual.com.br/livro/noragami-colecao-completa-grp-LJW-7642-000", "Estante Virtual")]:
    rows.append(dict(serie=k, volume="", volumes=vt, tipo="pacote", loja=loja, titulo=tit, preco=p, preco_lista="",
                     situacao="Conferir no site", novo_usado=nu, fonte=NAV, url=url))
PAN = "Loja Panini, catálogo lido em 09/12"
for k, v, tit, p, slug in [
    ("minha-adoravel-cosplayer", 10, "Sono Bisque Doll: Minha Adorável Cosplayer 10", 40.90, "sono-bisque-doll-minha-adoravel-cosplayer-10"),
    ("minha-adoravel-cosplayer", 11, "Sono Bisque Doll: Minha Adorável Cosplayer 11", 40.90, "sono-bisque-doll-minha-adoravel-cosplayer-11"),
    ("minha-adoravel-cosplayer", 13, "Sono Bisque Doll: Minha Adorável Cosplayer 13", 40.90, "sono-bisque-doll-minha-adoravel-cosplayer-13"),
    ("noragami", 23, "Noragami Vol. 23", 34.90, "noragami-vol-23-amawb023r")]:
    rows.append(dict(serie=k, volume=v, volumes=str(v), tipo="avulso", loja="Loja Panini", titulo=tit, preco=p,
                     preco_lista="", situacao="Esgotado", novo_usado="Novo", fonte=PAN, url="https://panini.com.br/" + slug))
# Anúncios do Enjoei e da OLX lidos todo dia por tools/anuncios.py: substituem os anotados à mão
AUTO = Path(R) / "anuncios"
for k in SERIES:
    arq = AUTO / f"{k}.json"
    if not arq.exists(): continue
    d = json.load(open(arq, encoding="utf-8"))
    q = d.get("quando", "")
    fonte = f"Anúncio lido em {q[8:10]}/{q[5:7]} (conferir com quem vende)" if len(q) >= 10 else "Anúncio (conferir)"
    lidas = {a["loja"] for a in d["achados"]} | {"Enjoei"}   # OLX costuma barrar o GitHub: aí ficam os anotados à mão
    rows = [r for r in rows if not (r["serie"] == k and r["loja"] in lidas)]
    ini = INICIO.get(k, 1); tot = SERIES[k][1]
    for a in d["achados"]:
        if any(e in a["titulo"].lower() for e in EVITA_CRU.get(k, [])): continue   # outra obra com nome parecido
        vols = [v for v in a["volumes"] if ini <= v <= tot]
        if a["volumes"] and not vols: continue
        vt = a["volumes_txt"] if not a["volumes"] else faixa(vols)
        uf = f" ({a['uf']})" if a.get("uf") else ""
        rows.append(dict(serie=k, volume=vols[0] if len(vols) == 1 else "", volumes=vt,
                         tipo="avulso" if len(vols) == 1 else "pacote", loja=a["loja"], titulo=a["titulo"] + uf,
                         preco=a["preco"] or "", preco_lista="", situacao="Conferir no site",
                         novo_usado="Novo" if a["novo"] else "Usado", fonte=fonte, url=a["url"]))
# Anúncios do Mercado Livre anotados à mão com link de busca (sem o anúncio): saem.
# O Mercado Livre agora vem da varredura, com o link direto do anúncio.
rows = [r for r in rows if not (r["loja"] == "Mercado Livre" and "lista.mercadolivre" in (r.get("url") or ""))]
for i, r in enumerate(rows): r["id"] = i + 1
campos = ["id","serie","volume","volumes","tipo","loja","titulo","preco","preco_lista","situacao","novo_usado","fonte","url"]
with open(OUT / "ofertas.csv","w",newline="",encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=campos); w.writeheader(); w.writerows(rows)
print(len(rows), "ofertas")

import json as _j
capa = _j.load(open(AQUI / "capas_bruno.json"))
import historico
HOJE = QUANDO[:10]
hist = historico.carregar()
if HOJE and not os.environ.get("PAINEL_SEM_HISTORICO"):
    historico.registrar(hist, HOJE, historico.minimos(rows))
    historico.ARQ.write_text(json.dumps(hist, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
vrows = []
for k, (nome, tot, tenho) in SERIES.items():
    for v in range(INICIO.get(k, 1), tot + 1):
        ch = f"{k}-{v:02d}"
        vrows.append(dict(chave=ch, serie=k, nome_serie=nome, volume=v, tenho="sim" if v in tenho else "não", capa=capa.get(ch, ""),
                          **historico.resumo(hist, ch, HOJE or "9999")))
    if k == "one-piece":
        for n in EXTRA_3EM1:
            ch = f"one-piece-{1000 + n}"
            vrows.append(dict(chave=ch, serie=k, nome_serie=nome, volume=1000 + n, tenho="sim" if 1000 + n in tenho else "não",
                              capa=capa.get(ch, ""), **historico.resumo(hist, ch, HOJE or "9999")))
with open(OUT / "volumes.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(vrows[0])); w.writeheader(); w.writerows(vrows)
print(len(vrows), "volumes,", sum(1 for r in vrows if not r["capa"]), "sem capa")
