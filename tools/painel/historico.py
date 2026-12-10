"""Histórico do menor preço em estoque de cada volume (painel do Bruno).

data/painel/historico_bruno.json guarda, por volume, o menor preço em estoque de cada dia:
    {"air-gear-11": {"2026-12-08": [24.9, "Amazon"], ...}, ...}
O bruno.py atualiza o dia da varredura a cada execução. Para refazer desde o começo,
a partir das varreduras guardadas no git:
    python tools/painel/historico.py --refazer
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
ARQ = RAIZ / "data" / "painel" / "historico_bruno.json"


def carregar() -> dict:
    return json.loads(ARQ.read_text(encoding="utf-8")) if ARQ.exists() else {}


def minimos(rows: list[dict]) -> dict:
    """Menor preço em estoque de cada volume nas ofertas avulsas do painel."""
    m = {}
    for r in rows:
        if r["situacao"] != "Em estoque" or r["tipo"] != "avulso" or not r["preco"] or r["volume"] == "":
            continue
        ch = f"{r['serie']}-{int(r['volume']):02d}"
        p = round(float(r["preco"]), 2)
        if ch not in m or p < m[ch][0]:
            m[ch] = [p, r["loja"]]
    return m


def registrar(hist: dict, dia: str, mins: dict) -> dict:
    for ch, v in mins.items():
        dias = hist.setdefault(ch, {})
        if dia not in dias or v[0] < dias[dia][0]:
            dias[dia] = v
    return hist


def resumo(hist: dict, ch: str, hoje: str) -> dict:
    """Menor preço já visto (com loja e dia), o preço do dia anterior com dado e desde quando há registro."""
    dias = hist.get(ch) or {}
    if not dias:
        return {"min_hist": "", "min_hist_loja": "", "min_hist_data": "", "preco_anterior": "", "desde": ""}
    dia_min = min(dias, key=lambda d: (dias[d][0], d))
    antes = [d for d in sorted(dias) if d < hoje]
    return {"min_hist": dias[dia_min][0], "min_hist_loja": dias[dia_min][1],
            "min_hist_data": f"{dia_min[8:10]}/{dia_min[5:7]}", "preco_anterior": dias[antes[-1]][0] if antes else "",
            "desde": f"{min(dias)[8:10]}/{min(dias)[5:7]}"}


def refazer():
    """Roda o bruno.py sobre a última varredura de cada dia guardada no git."""
    def git(*a):
        return subprocess.run(["git", *a], cwd=RAIZ, capture_output=True, text=True, check=True).stdout
    commits = git("log", "--reverse", "--format=%H %ad", "--date=format:%Y-%m-%d", "--", "data/controle").split("\n")
    ultimo = {}
    for linha in filter(None, commits):
        h, dia = linha.split()
        ultimo[dia] = h
    hist = {}
    for dia, h in sorted(ultimo.items()):
        with tempfile.TemporaryDirectory() as tmp:
            dados = Path(tmp) / "controle"
            (dados / "anuncios").mkdir(parents=True)
            for nome in filter(None, git("ls-tree", "-r", "--name-only", h, "data/controle").split("\n")):
                if nome.endswith(".json"):
                    alvo = dados / nome.removeprefix("data/controle/")
                    alvo.parent.mkdir(parents=True, exist_ok=True)
                    alvo.write_text(git("show", f"{h}:{nome}"), encoding="utf-8")
            env = dict(os.environ, PAINEL_DADOS=str(dados), PAINEL_SAIDA=str(Path(tmp) / "out"), PAINEL_SEM_HISTORICO="1")
            subprocess.run([sys.executable, str(AQUI / "bruno.py")], env=env, check=True, capture_output=True)
            import csv
            rows = list(csv.DictReader(open(Path(tmp) / "out" / "ofertas.csv", encoding="utf-8")))
            registrar(hist, dia, minimos(rows))
            print(dia, h[:7], len(rows), "ofertas")
    ARQ.parent.mkdir(parents=True, exist_ok=True)
    ARQ.write_text(json.dumps(hist, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    print(len(hist), "volumes no histórico")


if __name__ == "__main__" and "--refazer" in sys.argv:
    refazer()
