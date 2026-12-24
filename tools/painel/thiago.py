"""Monta os CSVs do painel "Controle do Thiago" a partir de data/controle/pessoa-thiago.json.

Saída em data/painel/thiago/ (itens.csv e ofertas.csv). Rodar da raiz do repositório:
    python tools/painel/thiago.py
"""
import json, csv, re, sys
from pathlib import Path
AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
OUT = RAIZ / "data" / "painel" / "thiago"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(RAIZ / "src"))
from texto import normalizar
D = json.load(open(RAIZ / 'data' / 'controle' / 'pessoa-thiago.json'))
GRUPO = {"lv-dia-mais-claro": "DC", "superman-mundos-em-guerra": "DC", "parcerias-perseguicao": "DC", "lv-outro-lanterna": "DC",
         "batman-padroes-sombrios": "DC", "batman-neal-adams-absoluta": "DC", "sja-geoff-johns": "DC",
         "superman-quatro-estacoes-bolso": "DC", "superman-o-mundo": "DC", "supergirl-o-mundo": "DC", "coringa-o-mundo": "DC",
         "batman-ano-100": "DC", "tmnt-classico": "Tartarugas Ninja", "tmnt-ultimo-ronin": "Tartarugas Ninja",
         "tmnt-anos-perdidos": "Tartarugas Ninja", "tmnt-preto-branco-verde": "Tartarugas Ninja",
         "eternauta-segunda-parte": "Europeus e outros", "dylan-dog-omnibus": "Europeus e outros",
         "fantasma-fase-marvel": "Europeus e outros", "fantasma-fase-dc": "Europeus e outros",
         "guerras-de-lucas-2": "Cinema e TV", "nossos-melhores-amigos-friends": "Cinema e TV"}
# cada linha de "itens" é um livro a comprar
LIVROS = []
for it in D["itens"]:
    i = it["id"]; nome = re.sub(r"\s*\((Grandes Eventos DC|O Melhor da DC)\)", "", it["nome"])
    if i == "tmnt-ultimo-ronin":
        LIVROS += [(i, "1", "Tartarugas Ninja: O Último Ronin"), (i, "2", "Tartarugas Ninja: O Último Ronin II: Re-evolução")]
    elif i == "dylan-dog-omnibus":
        LIVROS += [(i, "4", "Dylan Dog Omnibus vol. 4"), (i, "5", "Dylan Dog Omnibus vol. 5")]
    else:
        v = it["volumes"] if it["volumes"] != "todos" else ""
        if v and not re.search(r"vol", nome, re.I): nome += f" vol. {v}"
        LIVROS.append((i, v, nome))

def chave_de(a):
    i = a["item"]; t = normalizar(a["titulo"])
    if i == "tmnt-ultimo-ronin":
        u = a["url"].lower()
        if "miranecomics" in u:          # a Mirane troca título e link entre os dois livros: vale o link
            return i + ("-2" if "re-evolucao" in u else "-1")
        return i + ("-2" if re.search(r"\b(ii|2)\b|re evolucao", t) else "-1")
    if i == "dylan-dog-omnibus":
        return f"{i}-{a['volume']}"
    return i + (f"-{a['volume']}" if a['volume'] and i in ("lv-dia-mais-claro","superman-mundos-em-guerra","batman-padroes-sombrios","batman-neal-adams-absoluta","sja-geoff-johns","tmnt-classico") else "")

from rules import Entrada
import yaml
ent = {b["id"]: Entrada.de_dict(b) for b in yaml.safe_load(open(RAIZ / 'config' / 'pessoas' / 'thiago.yaml'))["promocoes"]}
ofertas = []
for a in D["achados"]:
    t = " " + normalizar(a["titulo"]) + " "
    if not ent[a["item"]].casa(t): continue          # título trocou na conferência (ex.: Mirane)
    if a["item"] == "batman-ano-100" and "n 2" in t: continue   # Ano 100 nº 2 (minissérie antiga, só uma parte)
    k = chave_de(a)
    sit = "Em estoque" if a["disponivel"] else "Esgotado"
    pl = a["preco_lista"] if a["preco_lista"] and a["preco"] and a["preco_lista"] >= a["preco"] else ""
    tit = re.sub(r"^(Comics|DC|Livros) \| ", "", a["titulo"])
    if "miranecomics" in a["url"] and k.startswith("tmnt-ultimo-ronin"):
        tit = "Tartarugas Ninja: O Último Ronin" + (" II: Re-evolução" if k.endswith("-2") else "")
    ofertas.append(dict(id=len(ofertas) + 1, item=k, loja=a["loja"].replace(" Brasil", ""), titulo=tit,
                        preco=a["preco"] or "", preco_lista=pl, situacao=sit, url=a["url"]))
capa = json.load(open(AQUI / 'capas_thiago.json'))
itens = []
for i, v, nome in LIVROS:
    k = i + (f"-{v}" if v else "")
    itens.append(dict(chave=k, grupo=GRUPO.get(i, "Basta Ler Clube" if i.startswith("clube-") else "Outros"), nome=nome, capa=capa.get(k, "")))
chaves = {x["chave"] for x in itens}
orf = {o["item"] for o in ofertas} - chaves
assert not orf, orf
for n, rows in (("itens", itens), ("ofertas", ofertas)):
    with open(OUT / f"{n}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print(len(itens), "itens,", len(ofertas), "ofertas")
