"""Coletores por plataforma de e-commerce.

Lojas menores rodam em plataformas prontas. Cada uma tem um jeito mais
confiável de ler estoque:
  VTEX         API pública de catálogo (AvailableQuantity)
  Shopify      /search/suggest.json + /products/<handle>.js (variant.available)
  WooCommerce  Store API /wp-json/wc/store/v1/products (is_in_stock)
  Nuvemshop    página do produto (atributo data-variants com "available")
  Outras       busca HTML + validação genérica da página (stock.py)
"""
from __future__ import annotations

import json
import logging
import os
import re
from urllib.parse import quote, quote_plus, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

from models import Oferta
from stock import _num, validar_html
from stores.base import Fetcher, Loja
from texto import normalizar

# CEP público usado só para conferir se a loja entrega na cidade de São Paulo (Av. Paulista).
CEP_ENTREGA = os.getenv("CEP_ENTREGA", "01310100")


def _post_json(url: str, corpo: dict, headers: dict | None = None, timeout: float = 20):
    import httpx
    r = httpx.post(url, json=corpo, headers={"Accept": "application/json", **(headers or {})}, timeout=timeout)
    r.raise_for_status()
    return r.json()

log = logging.getLogger("coleta")

PALAVRAS_VAZIAS = {"de", "do", "da", "dos", "das", "e", "a", "o", "por", "vol", "volume",
                   "panini", "pipoca", "nanquim", "edicao", "kit", "box"}


def relevante(titulo: str, termo: str, minimo: float = 0.6) -> bool:
    tt = set(normalizar(titulo).split())
    tokens = [x for x in normalizar(termo).split() if x not in PALAVRAS_VAZIAS and not x.isdigit()]
    if not tokens:
        return True
    return sum(1 for x in tokens if x in tt) / len(tokens) >= minimo


def limpar_url(url: str) -> str:
    """Remove rastreadores e fragmentos, mantendo a URL do produto."""
    p = urlparse(url)
    return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))


def _salvar_debug(loja: str, url: str, r, motivo: str, texto: str):
    """Para links fixos: guarda um retrato da página em data/debug/ para conferir depois."""
    import os
    from pathlib import Path
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    pasta = Path(__file__).resolve().parents[2] / "data" / "debug"
    pasta.mkdir(parents=True, exist_ok=True)
    nome = re.sub(r"[^a-z0-9]+", "-", normalizar(loja + " " + url.rsplit("/", 2)[-2 if url.endswith("/") else -1]))[:80]
    # trechos em volta das palavras que importam para estoque e preço
    janelas = []
    for chave in ("r$", "pix", "restam", "comprar", "indispon", "esgotad", "avise", "estoque"):
        for m in list(re.finditer(re.escape(chave), texto))[:3]:
            janelas.append((max(0, m.start() - 250), m.end() + 250))
    janelas.sort()
    juntas = []
    for a, b in janelas:
        if juntas and a <= juntas[-1][1]:
            juntas[-1] = (juntas[-1][0], max(juntas[-1][1], b))
        else:
            juntas.append((a, b))
    trecho = "\n[...]\n".join(texto[a:b] for a, b in juntas) or texto[:3000]
    (pasta / f"{nome}.txt").write_text(
        f"url: {url}\nfinal: {r.url_final}\nvia: {r.via}\nstatus: {r.status}\nmotivo: {motivo}\n"
        f"tamanho do texto: {len(texto)}\n\n{trecho[:12000]}", encoding="utf-8")


def _texto_simples(t: str) -> str:
    """minúsculas, sem acento e com espaços normalizados, mas mantendo pontuação (R$ 4.556,07)."""
    import unicodedata
    t = unicodedata.normalize("NFKD", t or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", t)


# ----------------------------------------------------------------- detecção
MARCADORES = [
    ("vtex", re.compile(r"vtex(commerce|assets|img|\.com)|/api/catalog_system|vtex-", re.I)),
    ("shopify", re.compile(r"cdn\.shopify\.com|Shopify\.theme|myshopify\.com", re.I)),
    ("nuvemshop", re.compile(r"nuvemshop|tiendanube|d26lpennugtm8s\.cloudfront", re.I)),
    ("woocommerce", re.compile(r"woocommerce|wc-block|/wp-content/plugins/woocommerce", re.I)),
    ("magento", re.compile(r"Magento_|mage/cookies|/static/version\d+/frontend", re.I)),
    ("tray", re.compile(r"tray\.com\.br|traycdn|images\.tcdn\.com\.br", re.I)),
    ("lojaintegrada", re.compile(r"lojaintegrada|cdn\.awsli\.com\.br", re.I)),
]


def detectar_plataforma(f: Fetcher, base: str) -> str:
    r = f.get(base)
    if r.status != 200:
        return f"erro-http-{r.status}"
    for nome, rx in MARCADORES:
        if rx.search(r.html):
            return nome
    return "html"


BUSCA_PADRAO = {
    "woocommerce": "/?s={q}&post_type=product",
    "nuvemshop": "/search/?q={q}",
    "magento": "/catalogsearch/result/?q={q}",
    "tray": "/loja/busca.php?palavra_busca={q}",
    "lojaintegrada": "/buscar?q={q}",
    "html": "/busca?q={q}",
}
PRODUTO_PADRAO = {
    "woocommerce": r"/produto/",
    "nuvemshop": r"/produtos/",
    "lojaintegrada": r"/[^/]+-\d+$|/produto/",
}


# ----------------------------------------------------------------- VTEX
class VtexLoja(Loja):
    def _busca_inteligente(self, base, termo):
        """Busca nova da VTEX (Intelligent Search) + detalhes por productId.

        Algumas lojas (Ri Happy, dez/2026) recusam com HTTP 400 ("Scripts are not allowed")
        qualquer busca antiga com mais de uma palavra; a busca nova responde, mas sem estoque
        nem preço, que vêm do catálogo filtrado pelos ids (fq=productId, sem espaços)."""
        st, res = self.f.get(f"{base}/api/io/_v/api/intelligent-search/product_search/"
                             f"?query={quote(termo)}&count={max(self.max_resultados, 20)}&page=1&locale=pt-BR",
                             json=True)
        ids = [p.get("productId") for p in ((res or {}).get("products") or []) if p.get("productId")]
        if not ids:
            return st, []
        fq = "&".join(f"fq=productId:{i}" for i in ids[:40])
        return self.f.get(f"{base}/api/catalog_system/pub/products/search?{fq}&_from=0&_to=49", json=True)

    def buscar(self, termo):
        base = self.cfg["base"].rstrip("/")
        url = (f"{base}/api/catalog_system/pub/products/search?ft={quote(termo)}"
               f"&_from=0&_to={self.max_resultados - 1}")
        if getattr(self, "_so_inteligente", False):
            status, dados = self._busca_inteligente(base, termo)
        else:
            status, dados = self.f.get(url, json=True)
            if status == 400 and " " in termo.strip():
                log.info("%s: busca antiga recusou (HTTP 400); usando a busca nova da VTEX", self.nome)
                self._so_inteligente = True
                status, dados = self._busca_inteligente(base, termo)
        saida = []
        for p in dados or []:
            melhor = None
            for item in p.get("items", []):
                for s in item.get("sellers", []):
                    co = s.get("commertialOffer", {})
                    if co.get("AvailableQuantity", 0) > 0 and co.get("Price", 0) > 0:
                        if not melhor or co["Price"] < melhor[0]["Price"]:
                            melhor = (co, s.get("sellerName"), item.get("itemId"), s.get("sellerId"))
            if not melhor or not relevante(p.get("productName", ""), termo):
                continue
            co, vendedor, sku, vend_id = melhor
            saida.append(Oferta(
                loja=self.nome, titulo=p["productName"], url=limpar_url(p["link"]),
                preco=float(co["Price"]), preco_lista=float(co.get("ListPrice") or 0) or None,
                vendedor=vendedor, extra={"qtd_api": co.get("AvailableQuantity"), "sku": sku, "seller": vend_id},
            ))
        return saida

    def validar(self, o):
        r = self.f.get(o.url)
        res = validar_html(o.url, r.url_final, r.status, r.html, False, sinal_externo=True)
        o.disponivel, o.motivo_estoque = res.disponivel, f"VTEX qtd {o.extra.get('qtd_api')} | {res.motivo}"
        # a API da VTEX é o estoque da própria loja; "esgotado" solto na página (vitrine,
        # selo de outro produto) não derruba, só OutOfStock nos dados do produto
        if not res.disponivel and r.status == 200 and res.motivo.startswith(
                ("aviso na página", "botão de compra desabilitado")):
            o.disponivel = True
            o.motivo_estoque = f"VTEX API: {o.extra.get('qtd_api')} em estoque (página: {res.motivo})"
        if o.disponivel and o.extra.get("sku"):
            self._conferir_entrega(o)
        return o

    def _conferir_entrega(self, o):
        """Simula o frete para São Paulo: há produto que só sai para retirada numa loja física
        (Livrarias Curitiba). Se a loja não entrega, não conta como em estoque."""
        base = self.cfg["base"].rstrip("/")
        try:
            sim = _post_json(f"{base}/api/checkout/pub/orderForms/simulation?sc=1", {
                "items": [{"id": str(o.extra["sku"]), "quantity": 1, "seller": str(o.extra.get("seller") or "1")}],
                "postalCode": CEP_ENTREGA, "country": "BRA"})
        except Exception as e:  # noqa: BLE001  (sem resposta: fica como estava)
            log.info("%s: simulação de frete falhou (%s)", self.nome, str(e)[:100])
            return
        itens = sim.get("items") or []
        slas = ((sim.get("logisticsInfo") or [{}])[0].get("slas") or [])
        entrega = [x for x in slas if x.get("deliveryChannel", "delivery") == "delivery"]
        if itens and itens[0].get("availability") != "available" or not entrega:
            o.disponivel = False
            o.motivo_estoque = "não entrega em São Paulo (só retirada em loja física)"


# ----------------------------------------------------------------- Shopify
class ShopifyLoja(Loja):
    def buscar(self, termo):
        base = self.cfg["base"].rstrip("/")
        url = (f"{base}/search/suggest.json?q={quote_plus(termo)}"
               f"&resources[type]=product&resources[limit]={min(self.max_resultados, 10)}")
        status, dados = self.f.get(url, json=True)
        prods = ((dados or {}).get("resources", {}).get("results", {}).get("products", []))
        saida = []
        for p in prods:
            if not relevante(p.get("title", ""), termo):
                continue
            saida.append(Oferta(
                loja=self.nome, titulo=p["title"], url=f"{base}/products/{p['handle']}",
                preco=float(p.get("price") or 0), extra={"handle": p["handle"]},
            ))
        return saida

    def validar(self, o):
        base = self.cfg["base"].rstrip("/")
        status, dados = self.f.get(f"{base}/products/{o.extra['handle']}.js", json=True)
        variantes = [v for v in (dados or {}).get("variants", []) if v.get("available")]
        if not variantes:
            o.disponivel, o.motivo_estoque = False, "Shopify: nenhuma variante disponível"
            return o
        v = min(variantes, key=lambda x: x["price"])
        o.preco = v["price"] / 100
        o.preco_lista = (v.get("compare_at_price") or 0) / 100 or None
        r = self.f.get(o.url)
        res = validar_html(o.url, r.url_final, r.status, r.html, False, sinal_externo=True)
        o.disponivel, o.motivo_estoque = res.disponivel, f"Shopify variant.available | {res.motivo}"
        return o


# ----------------------------------------------------------------- HTML genérico
class HtmlLoja(Loja):
    """Busca HTML + validação da página. Serve para Nuvemshop, Tray, Magento,
    Loja Integrada, Magalu, Estante Virtual e lojas próprias."""

    def __init__(self, fetcher, cfg, plataforma="html"):
        super().__init__(fetcher, cfg)
        self.plataforma = plataforma
        self.busca = cfg.get("busca") or BUSCA_PADRAO.get(plataforma, BUSCA_PADRAO["html"])
        padrao = cfg.get("padrao_produto") or PRODUTO_PADRAO.get(plataforma)
        self.rx_produto = re.compile(padrao, re.I) if padrao else None
        self.render = bool(cfg.get("playwright", False))

    def _pegar(self, url, seletor=None):
        return self.f.get_render(url, seletor) if self.render else self.f.get(url)

    def buscar(self, termo):
        base = self.cfg["base"].rstrip("/")
        q = quote(termo) if "{q_path}" in self.busca else quote_plus(termo)
        slug = re.sub(r"[^a-z0-9]+", "-", normalizar(termo)).strip("-")
        url = base + self.busca.replace("{q_slug}", slug).replace("{q_path}", q).replace("{q}", q)
        # sites montados por JavaScript: espera os produtos aparecerem antes de ler a página
        r = self._pegar(url, self.cfg.get("seletor_busca"))
        if r.status != 200:
            log.info("%s: busca devolveu HTTP %s", self.nome, r.status)
            return []
        soup = BeautifulSoup(r.html, "lxml")
        host = urlparse(base).netloc.replace("www.", "")
        vistos, saida = set(), []
        # seletor_produto: só os links dos cartões de produto (ex.: "a.nome-produto")
        sel = self.cfg.get("seletor_produto")
        links = soup.select(f"{sel}[href]") if sel else soup.find_all("a", href=True)
        for a in links:
            href = urljoin(r.url_final, a["href"])
            p = urlparse(href)
            if host not in p.netloc or p.path in ("", "/"):
                continue
            if self.rx_produto and not sel and not self.rx_produto.search(p.path):
                continue
            if re.search(r"/(busca|search|categoria|category|collections?/?$|conta|account|carrinho|cart|login|blog)", p.path, re.I):
                continue
            img = a.find("img")
            texto = " ".join(filter(None, [a.get_text(" ", strip=True), a.get("title"),
                                           img.get("alt") if img else None]))
            if not texto or not relevante(texto, termo):
                continue
            limpa = limpar_url(href)
            if limpa in vistos:
                continue
            vistos.add(limpa)
            saida.append(Oferta(loja=self.nome, titulo=texto[:200], url=limpa, preco=0))
            if len(saida) >= self.max_resultados:
                break
        return saida

    def validar(self, o):
        if self.render and self.cfg.get("validar_sem_navegador"):
            # tenta a página simples primeiro; só abre o navegador se não der para decidir
            r = self.f.get(o.url)
            res = validar_html(o.url, r.url_final, r.status, r.html, False)
            if r.status != 200 or res.motivo.startswith(("sem sinal confiável", "bloqueado")):
                r = self._pegar(o.url, self.cfg.get("seletor_espera"))
                res = validar_html(o.url, r.url_final, r.status, r.html, r.via == "browser")
        else:
            r = self._pegar(o.url, self.cfg.get("seletor_espera"))
            res = validar_html(o.url, r.url_final, r.status, r.html, r.via == "browser")
        if res.titulo:
            o.titulo = self._sem_nome_da_loja(res.titulo)
        if res.preco:
            o.preco = res.preco
        o.preco_lista = res.preco_lista or o.preco_lista
        o.vendedor = res.vendedor or o.vendedor
        o.condicao = res.condicao or o.condicao
        o.disponivel, o.motivo_estoque = res.disponivel, res.motivo

        # sinais próprios da loja (ex.: KaBuM! "Restam 7 unid." e preço no PIX).
        # Só corrigem leituras fracas ("botão desabilitado", "sem botão"); avisos de
        # esgotado e JSON-LD OutOfStock continuam valendo.
        if r.status == 200 and r.html:
            texto = _texto_simples(BeautifulSoup(r.html, "lxml").get_text(" "))
            if o.extra.get("fixa"):
                _salvar_debug(self.nome, o.url, r, res.motivo, texto)
            ok_rx = self.cfg.get("estoque_ok_regex")
            fraco = res.motivo.startswith(("botão de compra desabilitado", "página renderizada sem botão",
                                           "sem sinal confiável"))
            if ok_rx and not o.disponivel and fraco and re.search(ok_rx, texto):
                o.disponivel = True
                o.motivo_estoque = f"sinal da loja: '{re.search(ok_rx, texto).group(0)}'"
            preco_rx = self.cfg.get("preco_regex")
            m = re.search(preco_rx, texto) if preco_rx else None
            if m:
                o.preco = _num(m.group(1)) or o.preco

        if self.plataforma == "nuvemshop" and r.status == 200:
            self._refinar_nuvemshop(o, r.html)
        if not o.preco:
            o.disponivel, o.motivo_estoque = False, "não consegui ler o preço"
            # guarda um retrato das 2 primeiras páginas sem preço, para ajustar a loja depois
            self._sem_preco = getattr(self, "_sem_preco", 0) + 1
            if self._sem_preco <= 2 and r.status == 200 and r.html:
                _salvar_debug(self.nome, o.url, r, "sem preço legível",
                              _texto_simples(BeautifulSoup(r.html, "lxml").get_text(" ")))
        if o.disponivel and self.cfg.get("entrega_leitura"):
            self._conferir_entrega_leitura(o, r)
        return o

    def _conferir_entrega_leitura(self, o, r):
        """Leitura: o livro pode estar em várias lojas físicas, e algumas não enviam
        ("Esta loja não oferece envio", só retirada). Pede as ofertas do site e, da mais
        barata para a mais cara, o frete para São Paulo: vale a primeira que entrega."""
        isbn = re.search(r"(97[89]\d{10})", o.url)
        if not isbn:
            return
        sku = isbn.group(1)
        api = "https://auth.leitura.com.br/functions/v1"
        try:
            import httpx
            chave = getattr(self, "_chave_leitura", None)
            if not chave:
                js = re.search(r'src="(/assets/index-[^"]+\.js)"', r.html or "")
                corpo = (self.f.get(self.cfg["base"].rstrip("/") + js.group(1)).html or "") if js else ""
                m = re.search(r"eyJ[\w-]{20,}\.[\w-]{20,}\.[\w-]{20,}", corpo)
                # chave pública (anônima) do site, que qualquer visitante recebe; serve de reserva
                chave = self._chave_leitura = m.group(0) if m else self.cfg.get("chave_publica", "")
            h = {"apikey": chave, "Authorization": f"Bearer {chave}", "Content-Type": "application/json"}
            res = httpx.post(f"{api}/resolve-product-offers", headers=h, timeout=25, json={
                "storefront": "leitura", "skus": [sku], "includeOfferOptions": True}).json()
            ofertas = ((res.get("resolutions") or [{}])[0].get("offerOptions") or [])
            ofertas = sorted([x for x in ofertas if x.get("available") and x.get("price")], key=lambda x: x["price"])
            for oferta in ofertas[:6]:
                fr = httpx.post(f"{api}/calculate-shipping", headers=h, timeout=25, json={
                    "cep": CEP_ENTREGA, "items": [{"sku": sku, "offer_id": oferta["offerId"], "quantity": 1}]})
                if fr.status_code == 200 and (fr.json().get("quotes") or []):
                    if abs(float(oferta["price"]) - float(o.preco or 0)) > 0.01:
                        o.motivo_estoque = f"{o.motivo_estoque or ''} | entrega a partir de {oferta['sellerName']}"
                        o.preco = float(oferta["price"])
                    return
        except Exception as e:  # noqa: BLE001  (sem resposta: fica como estava)
            log.info("Leitura: não consegui conferir a entrega (%s)", str(e)[:100])
            return
        if ofertas:
            o.disponivel = False
            o.motivo_estoque = (f"só em loja física para retirada ({len(ofertas)} loja(s)); "
                                "nenhuma das mais baratas envia para São Paulo")

    def _sem_nome_da_loja(self, titulo: str) -> str:
        """'Frieren 9 - Amora Book Store |' -> 'Frieren 9'"""
        partes = re.split(r"\s+[-|–]\s+", titulo.strip(" |"))
        primeira = normalizar(self.nome).split()[0] if normalizar(self.nome) else ""
        if len(partes) > 1 and primeira and primeira in normalizar(partes[-1]):
            return " - ".join(partes[:-1]).strip()
        return titulo.strip()

    @staticmethod
    def _refinar_nuvemshop(o: Oferta, html: str):
        m = re.search(r'data-variants="([^"]+)"', html)
        if not m:
            return
        try:
            variantes = json.loads(m.group(1).replace("&quot;", '"'))
        except json.JSONDecodeError:
            return
        disp = [v for v in variantes if v.get("available")]
        if not disp:
            o.disponivel, o.motivo_estoque = False, "Nuvemshop: variantes indisponíveis"
            return
        v = min(disp, key=lambda x: x.get("price_number") or 1e9)
        o.preco = float(v.get("price_number") or o.preco)
        if v.get("compare_at_price_number"):
            o.preco_lista = float(v["compare_at_price_number"])
        # só promove para disponível se a página não trouxe aviso negativo explícito
        sinais_fracos = ("sem sinal confiável", "renderizada sem botão")
        if not o.disponivel and not any(s in o.motivo_estoque for s in sinais_fracos):
            return
        o.disponivel = True
        o.motivo_estoque = "Nuvemshop variant.available | " + o.motivo_estoque


# ----------------------------------------------------------------- Magento
GRAPHQL_MAGENTO = (
    '{products(search:"%s",pageSize:%d){items{name url_key %s stock_status '
    'price_range{minimum_price{regular_price{value} final_price{value}}}}}}'
)


class MagentoLoja(HtmlLoja):
    """Magento 2 (Loja Panini, Pipoca & Nanquim, Comix, Comic Boom).
    Usa a API GraphQL pública da loja: traz estoque (IN_STOCK/OUT_OF_STOCK),
    preço cheio e preço com desconto. Se a API estiver fechada, cai para a busca HTML."""

    def __init__(self, fetcher, cfg, plataforma="magento"):
        super().__init__(fetcher, cfg, "magento")
        self.sufixo = cfg.get("sufixo_url")          # ".html", "" ou None (= perguntar à API)
        self.graphql_ok = True

    def _graphql(self, termo):
        base = self.cfg["base"].rstrip("/")
        termo_q = termo.replace('"', " ")
        for campo_sufixo in ("url_suffix url_rewrites{url}", "url_suffix", ""):
            q = GRAPHQL_MAGENTO % (termo_q, self.max_resultados, campo_sufixo)
            status, dados = self.f.get(f"{base}/graphql?query={quote(q)}", json=True)
            if status == 200 and dados and not dados.get("errors"):
                return dados["data"]["products"]["items"]
        return None

    def buscar(self, termo):
        if not self.graphql_ok:
            return super().buscar(termo)
        itens = self._graphql(termo)
        if itens is None:
            log.info("%s: GraphQL indisponível, usando busca HTML.", self.nome)
            self.graphql_ok = False
            return super().buscar(termo)
        base = self.cfg["base"].rstrip("/")
        saida = []
        for it in itens:
            if it.get("stock_status") != "IN_STOCK" or not relevante(it.get("name", ""), termo):
                continue
            pr = (it.get("price_range") or {}).get("minimum_price") or {}
            preco = float((pr.get("final_price") or {}).get("value") or 0)
            cheio = float((pr.get("regular_price") or {}).get("value") or 0)
            reescritas = [r.get("url") for r in (it.get("url_rewrites") or []) if r.get("url")]
            direta = next((u for u in reescritas if "/" not in u.strip("/")), None)
            if direta:
                url = f"{base}/{direta.lstrip('/')}"
            else:
                sufixo = self.sufixo if self.sufixo is not None else (it.get("url_suffix") or "")
                url = f"{base}/{it['url_key']}{sufixo}"
            saida.append(Oferta(
                loja=self.nome, titulo=it["name"], url=url,
                preco=preco, preco_lista=cheio if cheio > preco else None,
                extra={"api": "magento", "preco_cheio": cheio},
            ))
        return saida

    def validar(self, o):
        if o.extra.get("api") != "magento":
            return super().validar(o)
        r = self._pegar(o.url, self.cfg.get("seletor_espera"))
        if r.status == 404:
            # a loja usa outro sufixo de URL: tenta com/sem ".html" e memoriza o que funcionar
            alt = o.url[:-5] if o.url.endswith(".html") else o.url + ".html"
            r2 = self._pegar(alt, self.cfg.get("seletor_espera"))
            if r2.status == 200:
                self.sufixo = ".html" if alt.endswith(".html") else ""
                o.url, r = alt, r2
        res = validar_html(o.url, r.url_final, r.status, r.html, r.via == "browser", sinal_externo=True)
        o.titulo = res.titulo or o.titulo
        o.disponivel = res.disponivel
        o.motivo_estoque = f"Magento IN_STOCK | {res.motivo}"
        if self.oficial and o.extra.get("preco_cheio"):
            o.preco_lista = o.extra["preco_cheio"]      # loja da editora: preço cheio = preço de capa
        return o


# ----------------------------------------------------------------- WooCommerce
class WooLoja(HtmlLoja):
    """WooCommerce (Loja Monstra). Store API pública com is_in_stock; se fechada, busca HTML."""

    def __init__(self, fetcher, cfg, plataforma="woocommerce"):
        super().__init__(fetcher, cfg, "woocommerce")
        self.api_ok = True

    def _api(self, consulta):
        base = self.cfg["base"].rstrip("/")
        return self.f.get(
            f"{base}/wp-json/wc/store/v1/products?search={quote_plus(consulta)}&per_page={self.max_resultados}",
            json=True)

    def _buscar_wp(self, termo):
        base = self.cfg["base"].rstrip("/")
        url = f"{base}/wp-json/wp/v2/search?subtype=product&per_page={self.max_resultados}&search="
        status, dados = self.f.get(url + quote_plus(termo), json=True)
        if status == 200 and isinstance(dados, list) and not dados:
            curto = " ".join([x for x in normalizar(termo).split()
                              if x not in PALAVRAS_VAZIAS and not x.isdigit()][:3])
            if curto and curto != normalizar(termo):
                status, dados = self.f.get(url + quote_plus(curto), json=True)
        if status != 200 or not isinstance(dados, list):
            log.info("%s: busca do WordPress devolveu HTTP %s", self.nome, status)
            return []
        saida = []
        for p in dados:
            nome = BeautifulSoup(p.get("title", ""), "lxml").get_text()
            if p.get("id") and p.get("url") and relevante(nome, termo):
                saida.append(Oferta(loja=self.nome, titulo=nome, url=limpar_url(p["url"]), preco=0,
                                    extra={"api": "woo-id", "woo_id": p["id"]}))
        return saida

    def _validar_por_id(self, o):
        base = self.cfg["base"].rstrip("/")
        status, p = self.f.get(f"{base}/wp-json/wc/store/v1/products/{o.extra['woo_id']}", json=True)
        if status != 200 or not isinstance(p, dict):
            o.disponivel, o.motivo_estoque = False, f"Woo API por produto: HTTP {status}"
            return o
        o.titulo = BeautifulSoup(p.get("name", ""), "lxml").get_text() or o.titulo
        pr = p.get("prices", {})
        div = 10 ** int(pr.get("currency_minor_unit", 2))
        o.preco = int(pr.get("price") or 0) / div
        lista = int(pr.get("regular_price") or 0) / div
        o.preco_lista = lista if lista > o.preco else None
        o.disponivel = bool(p.get("is_in_stock") and p.get("is_purchasable") and o.preco)
        o.motivo_estoque = "Woo API: em estoque" if o.disponivel else "Woo API: sem estoque"
        return o

    def buscar(self, termo):
        if getattr(self, "modo_wp", False):
            return self._buscar_wp(termo)
        if not self.api_ok:
            return super().buscar(termo)
        status, dados = self._api(termo)
        if status != 200 or not isinstance(dados, list):
            log.info("%s: Store API indisponível (HTTP %s), usando busca HTML.", self.nome, status)
            self.aviso = f"API da loja recusou (HTTP {status}), usando busca pelo site"
            self.api_ok = False
            return super().buscar(termo)
        # A busca do WordPress exige TODAS as palavras: "nossos melhores amigos friends" pode
        # voltar vazio enquanto "nossos melhores amigos" acha. Tenta de novo com as 3 primeiras.
        if not dados:
            curto = " ".join([x for x in normalizar(termo).split()
                              if x not in PALAVRAS_VAZIAS and not x.isdigit()][:3])
            if curto and curto != normalizar(termo):
                st2, d2 = self._api(curto)
                if st2 == 200 and isinstance(d2, list):
                    dados = d2
        self._registrar_api(termo, status, dados)
        # Loja que ignora a busca devolve sempre a mesma vitrine: aí a API não serve.
        if dados and not any(relevante(BeautifulSoup(x.get("name", ""), "lxml").get_text(), termo)
                             for x in dados):
            assinatura = tuple(str(x.get("id")) for x in dados[:5])
            vistas = getattr(self, "_vitrines", None)
            if vistas is None:
                vistas = self._vitrines = {}
            vistas[assinatura] = vistas.get(assinatura, 0) + 1
            if vistas[assinatura] >= 3 and len(vistas) == 1:
                # a busca do próprio WordPress (wp/v2/search) continua funcionando nessas
                # lojas, e a Store API responde por produto: preço e estoque vêm daí
                log.info("%s: Store API ignora o termo buscado, usando a busca do WordPress.", self.nome)
                self.aviso = "API da loja ignora a busca, usando a busca do WordPress"
                self.modo_wp = True
                return self._buscar_wp(termo)
        saida = []
        for p in dados:
            if not (p.get("is_in_stock") and p.get("is_purchasable")):
                continue
            nome = BeautifulSoup(p.get("name", ""), "lxml").get_text()
            if not relevante(nome, termo):
                continue
            pr = p.get("prices", {})
            div = 10 ** int(pr.get("currency_minor_unit", 2))
            preco = int(pr.get("price") or 0) / div
            lista = int(pr.get("regular_price") or 0) / div
            saida.append(Oferta(
                loja=self.nome, titulo=nome, url=limpar_url(p["permalink"]), preco=preco,
                preco_lista=lista if lista > preco else None, extra={"api": "woo"},
            ))
        return saida

    def _registrar_api(self, termo, status, dados):
        """Resumo do que a Store API devolveu em cada busca, em data/debug/woo-<loja>.json."""
        import json
        import os
        from pathlib import Path
        if os.getenv("PYTEST_CURRENT_TEST"):
            return
        try:
            reg = getattr(self, "_reg_api", None)
            if reg is None:
                reg = self._reg_api = {}
            reg[termo] = {
                "http": status,
                "itens": len(dados),
                "exemplos": [{"nome": BeautifulSoup(x.get("name", ""), "lxml").get_text()[:80],
                              "estoque": x.get("is_in_stock"), "compravel": x.get("is_purchasable")}
                             for x in dados[:3]],
            }
            pasta = Path(__file__).resolve().parents[2] / "data" / "debug"
            pasta.mkdir(parents=True, exist_ok=True)
            nome = re.sub(r"[^a-z0-9]+", "-", normalizar(self.nome)).strip("-")
            (pasta / f"woo-{nome}.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def validar(self, o):
        if o.extra.get("api") == "woo-id":
            return self._validar_por_id(o)
        if o.extra.get("api") != "woo":
            return super().validar(o)
        r = self._pegar(o.url)
        res = validar_html(o.url, r.url_final, r.status, r.html, r.via == "browser", sinal_externo=True)
        o.titulo = res.titulo or o.titulo
        o.disponivel, o.motivo_estoque = res.disponivel, f"Woo is_in_stock | {res.motivo}"
        # A Store API é o próprio estoque da loja. Um "esgotado" solto na página (selo de
        # outro produto, filtro "ocultar esgotados", tela de verificação) não derruba o
        # resultado; só um OutOfStock nos dados do produto ou erro na página derrubam.
        if not res.disponivel and res.motivo.startswith(("aviso na página", "bloqueado por verificação",
                                                          "botão de compra desabilitado")):
            o.disponivel = True
            o.motivo_estoque = f"Woo API: em estoque (página: {res.motivo})"
        return o
