"""Sonda de lojas: roda no GitHub Actions (mesmo IP do radar) e grava o que cada
site responde em data/sonda/, para ajustar coletores sem adivinhar.

Uso: python tools/sondar.py [alvo1,alvo2,...]   (sem argumento = todos)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

PASTA = Path(__file__).resolve().parents[1] / "data" / "sonda"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0.0.0 Safari/537.36")
CAB = {"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
       "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}

DICAS = {
    "vtex": r"vtex|vteximg", "magento": r"mage/|Magento|catalogsearch", "shopify": r"cdn\.shopify",
    "nuvemshop": r"nuvemshop|tiendanube|d26lpennugtm8s", "woocommerce": r"woocommerce|wp-content",
    "tray": r"tray\.com|traycdn", "loja_integrada": r"lojaintegrada", "wake": r"fbits|wake\.tech",
    "next": r"__NEXT_DATA__", "aspnet": r"__VIEWSTATE|\.aspx", "cloudflare": r"cf-chl|challenge-platform|Just a moment",
    "linx": r"linx|chaordic", "yampi": r"yampi", "vnda": r"vnda",
}

ALVOS: dict[str, list[tuple[str, str]]] = {
    "leitura": [
        ("home", "https://leitura.com.br/"),
        ("home-www", "https://www.leitura.com.br/"),
        ("busca-q", "https://www.leitura.com.br/busca?q=frieren"),
        ("busca-search", "https://www.leitura.com.br/search?q=frieren"),
        ("busca-pesquisa", "https://www.leitura.com.br/pesquisa?t=frieren"),
        ("vtex-api", "https://www.leitura.com.br/api/catalog_system/pub/products/search?ft=frieren&_from=0&_to=9"),
        ("vtex-ft", "https://www.leitura.com.br/frieren"),
        ("magento", "https://www.leitura.com.br/catalogsearch/result/?q=frieren"),
    ],
    "mundos": [
        ("home", "https://mundosinfinitos.com.br/"),
        ("home-www", "https://www.mundosinfinitos.com.br/"),
        ("busca", "https://mundosinfinitos.com.br/geek/solucoes/busca.aspx?t=frieren"),
        ("busca-www", "https://www.mundosinfinitos.com.br/geek/solucoes/busca.aspx?t=frieren"),
    ],
    "mundos-busca": [
        ("t", "https://mundosinfinitos.com.br/geek/solucoes/Busca.aspx?t=frieren"),
        ("q", "https://mundosinfinitos.com.br/geek/solucoes/busca.aspx?q=frieren"),
        ("busca", "https://mundosinfinitos.com.br/geek/solucoes/busca.aspx?busca=frieren"),
        ("termo", "https://mundosinfinitos.com.br/geek/solucoes/busca.aspx?termo=frieren"),
        ("produto", "https://mundosinfinitos.com.br/geek/solucoes/Busca.aspx?a=374&o=0"),
    ],
    "comiccity": [
        ("busca", "https://www.comiccitystore.com.br/buscar?q=batman"),
        ("produto", "https://www.comiccitystore.com.br/a-vida-da-capita-marvel"),
    ],
    "mirane": [
        ("produto", "https://miranecomics.com.br/produtos/sakamoto-days-16/"),
    ],
    "amazon": [
        ("busca", "https://www.amazon.com.br/s?k=frieren&i=stripbooks"),
        ("dp-bloqueado", "https://www.amazon.com.br/dp/652591311X"),
        ("dp-ok", "https://www.amazon.com.br/dp/6525935903"),
        ("aod", "https://www.amazon.com.br/gp/aod/ajax/ref=auto_load_aod?asin=652591311X&pc=dp"),
    ],
    "ev": [
        ("home", "https://www.estantevirtual.com.br/"),
        ("busca", "https://www.estantevirtual.com.br/busca?q=air+gear"),
        ("api-busca", "https://www.estantevirtual.com.br/busca/api?q=air+gear"),
        ("pesquisa", "https://www.estantevirtual.com.br/pesquisa?q=air+gear"),
        ("livro", "https://www.estantevirtual.com.br/livros/oh-great/air-gear-11"),
    ],
    "enjoei": [
        ("busca", "https://www.enjoei.com.br/s?q=air+gear&sr=same_country"),
        ("busca2", "https://www.enjoei.com.br/s?q=spawn+origens"),
    ],
    "mythos": [
        ("home", "https://www.lojamythos.com.br/"),
        ("busca", "https://www.lojamythos.com.br/busca?q=hellboy"),
        ("busca2", "https://www.lojamythos.com.br/search?q=hellboy"),
    ],
    "olx": [
        ("busca", "https://www.olx.com.br/brasil?q=air+gear"),
        ("busca2", "https://www.olx.com.br/brasil?q=spawn+origens"),
    ],
    "magalu": [
        ("busca", "https://www.magazineluiza.com.br/busca/frieren/"),
    ],
    "kabum": [
        ("api", "https://servicespub.prod.api.aws.grupokabum.com.br/catalog/v2/products?query=wolverine&page_number=1&page_size=20"),
        ("produto", "https://www.kabum.com.br/produto/1065184"),
    ],
}


def resumo(nome: str, url: str, r: httpx.Response | None, erro: str = "", via: str = "http") -> str:
    if r is None:
        return f"## {nome} [{via}]\nurl: {url}\nERRO: {erro}\n"
    corpo = r.text if hasattr(r, "text") else ""
    dicas = [k for k, rx in DICAS.items() if re.search(rx, corpo[:400000], re.I)]
    tit = re.search(r"<title[^>]*>(.*?)</title>", corpo, re.I | re.S)
    cab = {k: v for k, v in r.headers.items() if k.lower() in (
        "server", "content-type", "x-powered-by", "cf-ray", "x-vtex-cache-status", "set-cookie", "location", "via")}
    texto = re.sub(r"<script.*?</script>|<style.*?</style>", " ", corpo, flags=re.S | re.I)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = re.sub(r"\s+", " ", texto)
    extras = []
    for rx in (r'<a[^>]+class="[^"]*nome-produto[^"]*"[^>]*>', r'data-variants="[^"]{0,1500}', r'"availability"[^,}]{0,80}', r'"price"\s*:\s*"?[\d.,]+',
               r'application/ld\+json[^<]{0,1200}'):
        for m in list(re.finditer(rx, corpo))[:3]:
            extras.append(m.group(0)[:1500])
    return (f"## {nome} [{via}]\nurl: {url}\nfinal: {r.url}\nstatus: {r.status_code}\n"
            f"cabecalhos: {json.dumps(cab, ensure_ascii=False)[:800]}\ntamanho: {len(corpo)}\n"
            f"titulo: {(tit.group(1).strip()[:200] if tit else '')}\nplataforma (dicas): {dicas}\n"
            f"trechos: {json.dumps(extras, ensure_ascii=False)[:5000]}\n"
            f"texto: {texto[:3000]}\n")


def com_navegador(urls):
    saida = {}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return saida
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, locale="pt-BR")
        pg = ctx.new_page()
        for nome, url in urls:
            try:
                resp = pg.goto(url, timeout=30000, wait_until="domcontentloaded")
                pg.wait_for_timeout(4000)
                html = pg.content()

                class R:  # imita httpx.Response
                    pass
                r = R(); r.text = html; r.url = pg.url; r.status_code = resp.status if resp else 0
                r.headers = dict(resp.headers) if resp else {}
                saida[nome] = resumo(nome, url, r, via="navegador")
            except Exception as e:
                saida[nome] = resumo(nome, url, None, str(e)[:300], via="navegador")
        b.close()
    return saida


def rede(url: str, espera_ms: int = 12000) -> str:
    """Abre a página num navegador novo e lista as chamadas XHR/fetch que ela faz."""
    from playwright.sync_api import sync_playwright
    linhas = [f"## rede {url}"]
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, locale="pt-BR", viewport={"width": 1366, "height": 900})
        pg = ctx.new_page()
        vistos = []

        def resp(r):
            try:
                if r.request.resource_type in ("xhr", "fetch"):
                    corpo = ""
                    try:
                        corpo = r.text()[:600]
                    except Exception:
                        pass
                    vistos.append(f"{r.request.method} {r.status} {r.url[:400]}\n    {corpo!r}")
            except Exception:
                pass
        pg.on("response", resp)
        try:
            r = pg.goto(url, timeout=45000, wait_until="domcontentloaded")
            pg.wait_for_timeout(espera_ms)
            linhas.append(f"status: {r.status if r else 0} final: {pg.url} titulo: {pg.title()}")
            html = pg.content()
            linhas.append("forms: " + json.dumps(re.findall(r"<form[^>]*>", html)[:10], ensure_ascii=False))
            linhas.append("inputs: " + json.dumps(re.findall(r"<input[^>]*(?:busca|search|pesq|termo|q\b)[^>]*>", html, re.I)[:10], ensure_ascii=False))
            linhas.append("scripts busca: " + json.dumps(re.findall(r".{0,120}(?:busca\.aspx|Busca\.aspx)\?[^\"']{0,80}.{0,40}", html)[:8], ensure_ascii=False))
            linhas.append("ld+json: " + json.dumps(re.findall(r'application/ld\+json[^>]*>(.{0,1500})', html, re.S)[:3], ensure_ascii=False))
            linhas.append("links busca: " + json.dumps(sorted(set(re.findall(
                r'href="([^"]*(?:busca|pesquisa|search|catalogo)[^"]*)"', html, re.I)))[:20], ensure_ascii=False))
            texto = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(
                r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)))
            linhas.append("texto: " + texto[:2500])
        except Exception as e:
            linhas.append(f"ERRO: {e}"[:400])
        linhas.append("chamadas:")
        linhas += vistos[:80]
        b.close()
    return "\n".join(linhas) + "\n"


REDE = {
    "leitura-rede": ["https://leitura.com.br/catalogo?q=frieren"],
    "mundos-rede": ["https://www.mundosinfinitos.com.br/"],
    "leitura-produto": ["https://leitura.com.br/produto/frieren-e-a-jornada-para-o-alem-01-kanehito-yamada-9786525903712"],
    "kabum-json": [],
    "ev-rede": ["https://www.estantevirtual.com.br/busca?q=air+gear", "https://www.estantevirtual.com.br/"],
}


def _linha(nome, r, corpo_max=700):
    if isinstance(r, Exception):
        return f"## {nome}\nERRO {type(r).__name__}: {str(r)[:300]}\n"
    return f"## {nome}\nstatus {r.status_code} final {r.url}\n{r.text[:corpo_max]!r}\n"


def diag_ml(c):
    out = []
    cid, sec = os.getenv("ML_CLIENT_ID", ""), os.getenv("ML_CLIENT_SECRET", "")
    if not (cid and sec):
        return "sem credenciais ML\n"
    t = c.post("https://api.mercadolibre.com/oauth/token", data={
        "grant_type": "client_credentials", "client_id": cid, "client_secret": sec})
    out.append(f"## token status {t.status_code} escopos {t.json().get('scope')!r}\n")
    h = {"Authorization": f"Bearer {t.json().get('access_token')}", "Accept": "application/json"}
    api = "https://api.mercadolibre.com"
    pid = None
    for nome, cam in [("products-search", "/products/search?status=active&site_id=MLB&q=frieren&limit=3"),
                      ("sites-search", "/sites/MLB/search?q=frieren&limit=3"),
                      ("items-fixo", "/products/MLB54797458/items?limit=5"),
                      ("produto-fixo", "/products/MLB54797458")
                      ]:
        try:
            r = c.get(api + cam, headers=h)
            out.append(_linha(nome, r))
            if nome == "products-search" and r.status_code == 200:
                res = r.json().get("results") or []
                pid = res[0]["id"] if res else None
        except Exception as e:
            out.append(_linha(nome, e))
    if pid:
        for nome, cam in [("items-busca", f"/products/{pid}/items?limit=5"), ("produto-busca", f"/products/{pid}")]:
            try:
                out.append(_linha(nome, c.get(api + cam, headers=h), 1500))
            except Exception as e:
                out.append(_linha(nome, e))
    # sem token (alguns recursos públicos voltaram a responder sem autenticação)
    for nome, cam in [("sem-token-items", "/products/MLB54797458/items?limit=5"),
                      ("sem-token-search", "/products/search?status=active&site_id=MLB&q=frieren&limit=3")]:
        try:
            out.append(_linha(nome, c.get(api + cam, headers={"Accept": "application/json"})))
        except Exception as e:
            out.append(_linha(nome, e))
    return "".join(out)


def diag_woo(c, base, termos=("frieren", "air gear")):
    out = []
    for t in termos:
        for nome, url in [("store-v1", f"{base}/wp-json/wc/store/v1/products?search={t}&per_page=5"),
                          ("store", f"{base}/wp-json/wc/store/products?search={t}&per_page=5"),
                          ("wp-search", f"{base}/wp-json/wp/v2/search?search={t}&subtype=product&per_page=5"),
                          ("wp-product", f"{base}/wp-json/wp/v2/product?search={t}&per_page=5"),
                          ("html", f"{base}/?s={t}&post_type=product")]:
            try:
                r = c.get(url)
                nomes = ""
                if "json" in r.headers.get("content-type", ""):
                    try:
                        d = r.json()
                        nomes = [x.get("name") or x.get("title") for x in d][:5] if isinstance(d, list) else str(d)[:200]
                    except Exception:
                        pass
                out.append(f"## {t} {nome}: status {r.status_code} itens {nomes!r}\n")
            except Exception as e:
                out.append(_linha(f"{t} {nome}", e))
            time.sleep(1)
    return "".join(out)


def diag_nav(base, buscas, seletor):
    from playwright.sync_api import sync_playwright
    out = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(user_agent=UA, locale="pt-BR")
        pg = ctx.new_page()
        for u in buscas:
            try:
                t0 = time.time()
                r = pg.goto(base + u, timeout=40000, wait_until="domcontentloaded")
                pg.wait_for_timeout(3000)
                links = pg.eval_on_selector_all(seletor, "els => els.map(e => (e.textContent||'').trim() + ' | ' + e.href)")
                out.append(f"## {u} status {r.status if r else 0} final {pg.url} ({time.time()-t0:.1f}s) "
                           f"titulo {pg.title()!r}\n{len(links)} links: {json.dumps(links[:10], ensure_ascii=False)}\n")
            except Exception as e:
                out.append(f"## {u} ERRO {str(e)[:300]}\n")
        b.close()
    return "".join(out)


def diag_tg(c, canal):
    r = c.get(f"https://t.me/s/{canal}")
    posts = re.findall(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', r.text, re.S)
    datas = re.findall(r'<time datetime="([^"]+)"', r.text)
    limpos = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", p))[:300] for p in posts]
    return (f"## t.me/s/{canal} status {r.status_code} tamanho {len(r.text)} posts {len(posts)} "
            f"datas {datas[:2]} .. {datas[-2:]}\n" + "\n".join(f"- {x}" for x in limpos[-8:]) + "\n")


def diag2():
    out = [f"# diag2 em {time.strftime('%d/%m %H:%M')}\n"]
    with httpx.Client(headers=CAB, follow_redirects=True, timeout=40) as c:
        cid, sec = os.getenv("ML_CLIENT_ID", ""), os.getenv("ML_CLIENT_SECRET", "")
        t = c.post("https://api.mercadolibre.com/oauth/token", data={
            "grant_type": "client_credentials", "client_id": cid, "client_secret": sec}).json()
        h = {"Authorization": f"Bearer {t.get('access_token')}", "Accept": "application/json"}
        api = "https://api.mercadolibre.com"
        r = c.get(api + "/products/search?status=active&site_id=MLB&domain_id=MLB-BOOKS&q=quarteto+fantastico+hickman&limit=5", headers=h)
        out.append(f"## search books status {r.status_code}\n")
        ids = [x["id"] for x in (r.json().get("results") or [])] if r.status_code == 200 else []
        for pid in ids[:4]:
            p = c.get(f"{api}/products/{pid}", headers=h).json()
            out.append(f"- {pid} {p.get('name','')[:80]!r} status {p.get('status')} buy_box {json.dumps(p.get('buy_box_winner'))[:600]}\n")
            bb = p.get("buy_box_winner") or {}
            if bb.get("item_id"):
                for cam in (f"/items/{bb['item_id']}", f"/items?ids={bb['item_id']}&attributes=price,original_price,available_quantity,status"):
                    rr = c.get(api + cam, headers=h)
                    out.append(f"  {cam} -> {rr.status_code} {rr.text[:400]!r}\n")
        for cam in ["/products/MLB54797458/items?limit=5&status=active", "/sites/MLB/search?product_id=MLB54797458",
                    "/highlights/MLB/category/MLB1196"]:
            rr = c.get(api + cam, headers=h)
            out.append(f"## {cam} -> {rr.status_code} {rr.text[:300]!r}\n")
        # Amora: busca do WordPress + Store API por id
        base = "https://amorabookstore.com.br"
        for termo in ("frieren", "one punch man"):
            rr = c.get(f"{base}/wp-json/wp/v2/search?search={termo}&subtype=product&per_page=10")
            res = rr.json() if rr.status_code == 200 else []
            ids = [str(x["id"]) for x in res]
            out.append(f"## amora wp-search {termo}: {[(x['id'], x['title'], x['url']) for x in res][:5]}\n")
            if ids:
                r2 = c.get(f"{base}/wp-json/wc/store/v1/products?include={','.join(ids)}&per_page=10")
                d = r2.json() if r2.status_code == 200 else []
                out.append(f"  include -> {r2.status_code} " + json.dumps([(x.get('id'), x.get('name'), x.get('prices', {}).get('price'),
                           x.get('is_in_stock'), x.get('permalink')) for x in d], ensure_ascii=False)[:1500] + "\n")
                r3 = c.get(f"{base}/wp-json/wc/store/v1/products/{ids[0]}")
                out.append(f"  por id -> {r3.status_code} {r3.text[:300]!r}\n")
    (PASTA / "diag2.txt").write_text("".join(out), encoding="utf-8")
    print("diag2 ok")


def diagnostico():
    partes = [f"# diagnóstico em {time.strftime('%d/%m %H:%M')}\n"]
    with httpx.Client(headers=CAB, follow_redirects=True, timeout=40) as c:
        for titulo, fn in [("MERCADO LIVRE", lambda: diag_ml(c)),
                           ("AMORA", lambda: diag_woo(c, "https://amorabookstore.com.br")),
                           ("CAPITAO ONIGIRI", lambda: diag_woo(c, "https://www.capitaoonigiri.com.br", ("frieren",))),
                           ("TELEGRAM grupo2quadrinhos", lambda: diag_tg(c, "grupo2quadrinhos")),
                           ("TELEGRAM hqbarata", lambda: diag_tg(c, "hqbarata"))]:
            try:
                partes.append(f"\n===== {titulo}\n" + fn())
            except Exception as e:
                partes.append(f"\n===== {titulo}\nERRO {type(e).__name__}: {str(e)[:300]}\n")
    for titulo, base, buscas, sel in [
        ("COMIC CITY (navegador)", "https://www.comiccitystore.com.br",
         ["/buscar?q=batman", "/buscar?q=air+gear", "/buscar?q=homem+aranha+edicao+definitiva"], "a.nome-produto"),
        ("AMORA (navegador)", "https://amorabookstore.com.br",
         ["/?s=frieren&post_type=product", "/?s=air+gear&post_type=product"], "a[href*='/produto/'], a.woocommerce-LoopProduct-link")]:
        try:
            partes.append(f"\n===== {titulo}\n" + diag_nav(base, buscas, sel))
        except Exception as e:
            partes.append(f"\n===== {titulo}\nERRO {type(e).__name__}: {str(e)[:300]}\n")
    (PASTA / "diag.txt").write_text("".join(partes), encoding="utf-8")
    print("diag ok")


def main():
    pedidos = set(sys.argv[1].split(",")) if len(sys.argv) > 1 and sys.argv[1] else set(ALVOS)
    PASTA.mkdir(parents=True, exist_ok=True)
    if "diag" in pedidos:
        diagnostico()
    if "diag2" in pedidos:
        diag2()
    if "nesta" in pedidos:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        import canal_publico as cp
        cfg = cp.config()
        achou = bool(cfg["chat"]) or bool(cp.descobrir_chat(cfg))
        (PASTA / "nesta.txt").write_text(f"pareado: {achou}\n", encoding="utf-8")
        print("nesta", achou)
    if "nesta-teste" in pedidos:
        # rascunho de teste com a melhor oferta guardada (capa + histórico de preço)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        import sqlite3
        import canal_publico as cp
        from models import Oferta
        cfg = cp.config()
        con = sqlite3.connect(Path(__file__).resolve().parents[1] / "data" / "radar.db")
        tok = os.environ["TELEGRAM_BOT_TOKEN"]
        row = None
        try:
            row = con.execute("SELECT dados FROM canal_candidatos ORDER BY desconto DESC LIMIT 1").fetchone()
        except sqlite3.OperationalError:
            pass
        if row:
            d = json.loads(row[0])
            o = Oferta("Amazon Brasil", d["titulo"], d["url"], d["preco"], preco_lista=d["preco_lista"],
                       vendedor=d.get("vendedor"), extra={"asin": d.get("asin"), "imagem": d.get("imagem")})
            post = cp.montar_post(o, cfg["tag"], cp.historico_preco(con, o))
            if o.extra.get("imagem"):
                httpx.post(f"https://api.telegram.org/bot{tok}/sendPhoto", timeout=30, json={
                    "chat_id": cfg["chat"], "photo": o.extra["imagem"],
                    "caption": "🖼️ Capa: segure a imagem e salve (ou compartilhe direto no WhatsApp)."})
        else:
            post = "📚 *Teste*"
        r = httpx.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=20, json={
            "chat_id": cfg["chat"], "parse_mode": "HTML", "link_preview_options": {"is_disabled": True},
            "text": "🧪 <b>Teste</b> do Nesta Estante\n\n" + cp.mensagem_rascunho(post, 1, 1)})
        (PASTA / "nesta.txt").write_text(f"teste enviado: {r.status_code} {r.json().get('ok')}\n{post}\n", encoding="utf-8")
        print("nesta-teste", r.status_code)
    if "colecao" in pedidos:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        import yaml
        from colecao import carregar
        linhas = []
        for arq in sorted((Path(__file__).resolve().parents[1] / "config" / "pessoas").glob("*.yaml")):
            cfg = yaml.safe_load(arq.read_text(encoding="utf-8")) or {}
            if cfg.get("colecao"):
                e = carregar(cfg["colecao"], cfg.get("nome") or arq.stem)
                linhas.append(f"## {arq.stem}: {len(e['bloqueios'])} bloqueios, "
                              f"{len(e['promocoes'])} promoções, {len(e['raros'])} raros")
                for k in ("promocoes", "raros"):
                    for d in e[k]:
                        linhas.append(f"{k}: {d['nome']} | termos {d['termos']} | volumes {d['volumes']} | buscas {d['buscas']}")
        (PASTA / "colecao.txt").write_text("\n".join(linhas) + "\n", encoding="utf-8")
        print("colecao ok")
    for alvo, urls in REDE.items():
        if alvo in pedidos and urls:
            (PASTA / f"{alvo}.txt").write_text("".join(rede(u) for u in urls), encoding="utf-8")
            print(alvo, "ok")
    if "panini-gql" in pedidos:
        from urllib.parse import quote
        linhas = []
        for termo in ("noragami", "adoravel cosplayer", "sono bisque doll"):
            q = ('{products(search:"%s",pageSize:60){total_count items{name url_key stock_status '
                 'price_range{minimum_price{final_price{value}}}}}}' % termo)
            r = httpx.get("https://panini.com.br/graphql?query=" + quote(q), headers=CAB, timeout=30)
            linhas.append(f"## {termo}: HTTP {r.status_code}")
            try:
                d = r.json()["data"]["products"]
                linhas.append(f"total {d['total_count']}")
                for it in d["items"]:
                    pr = it["price_range"]["minimum_price"]["final_price"]["value"]
                    linhas.append(f"{it['stock_status']}\t{pr}\t{it['name']}\t{it['url_key']}")
            except Exception as e:
                linhas.append(f"erro {e}: {r.text[:300]}")
        (PASTA / "panini-gql.txt").write_text("\n".join(linhas) + "\n", encoding="utf-8")
        print("panini-gql ok")
    if "kabum-json" in pedidos:
        r = httpx.get(ALVOS["kabum"][0][1], headers=CAB, timeout=20)
        d = r.json()["data"]
        (PASTA / "kabum-json.txt").write_text(json.dumps(d[:3], ensure_ascii=False, indent=1)[:20000], encoding="utf-8")
    with httpx.Client(headers=CAB, follow_redirects=True, timeout=60) as c:
        for alvo, urls in ALVOS.items():
            if alvo not in pedidos:
                continue
            partes = [f"# sonda {alvo} em {time.strftime('%d/%m %H:%M')}\n"]
            for nome, url in urls:
                try:
                    partes.append(resumo(nome, url, c.get(url)))
                except Exception as e:
                    partes.append(resumo(nome, url, None, f"{type(e).__name__}: {e}"[:300]))
                time.sleep(1)
            nav = com_navegador(urls[:3])
            partes += list(nav.values())
            (PASTA / f"{alvo}.txt").write_text("\n".join(partes), encoding="utf-8")
            print(alvo, "ok")


def tarjar():
    """O repositório é público: nada de e-mail, CPF ou telefone nos arquivos da sonda."""
    regras = [(r"[\w.+-]+@[\w-]+\.[\w.]+", "[e-mail]"),
              (r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b", "[cpf]"),
              (r"\(?\b\d{2}\)?\s?9\d{4}-?\d{4}\b", "[telefone]")]
    for arq in PASTA.glob("*.txt"):
        s = arq.read_text(encoding="utf-8", errors="replace")
        novo = s
        for rx, troca in regras:
            novo = re.sub(rx, troca, novo)
        if novo != s:
            arq.write_text(novo, encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    finally:
        tarjar()
