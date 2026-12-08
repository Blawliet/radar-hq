"""Relógio do radar: dispara a varredura nos horários certos.

O agendador do GitHub (schedule) atrasa horas e pula execuções em repositórios
públicos: dos 10 horários do dia, só 3 ou 4 rodavam. Este relógio roda como um
job que espera até o próximo horário (horário de Brasília), dispara o radar por
workflow_dispatch e segue para o seguinte. Perto do limite de 6 h de um job,
dispara um relógio novo para continuar a corrente.

Se a corrente quebrar, o schedule do próprio relógio (a cada 3 h) reinicia.
Um relógio iniciado pelo schedule só segue se não houver outro rodando.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

TZ = ZoneInfo("America/Sao_Paulo")
HORARIOS = ["05:30", "07:30", "09:30", "11:30", "13:30", "15:30", "17:30", "19:30", "21:30", "23:30"]
RESUMO = "23:30"
DURACAO_MAX = timedelta(hours=5, minutes=30)     # o job tem até 6 h no GitHub

REPO = os.environ["GITHUB_REPOSITORY"]
API = f"https://api.github.com/repos/{REPO}"
CAB = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
       "Accept": "application/vnd.github+json"}
EU = os.environ.get("GITHUB_RUN_ID", "")


def proximo_horario(agora: datetime) -> tuple[datetime, str]:
    for dia in (0, 1):
        for h in HORARIOS:
            hh, mm = map(int, h.split(":"))
            alvo = (agora + timedelta(days=dia)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if alvo > agora:
                return alvo, h
    raise RuntimeError("sem horário")


def disparar(workflow: str, inputs: dict | None = None) -> int:
    r = httpx.post(f"{API}/actions/workflows/{workflow}/dispatches", headers=CAB, timeout=30,
                   json={"ref": os.environ.get("GITHUB_REF_NAME", "main"), "inputs": inputs or {}})
    print(f"{datetime.now(TZ):%d/%m %H:%M} disparo {workflow} {inputs or ''}: HTTP {r.status_code}", flush=True)
    return r.status_code


def outro_relogio_ativo() -> bool:
    for status in ("in_progress", "queued"):
        r = httpx.get(f"{API}/actions/workflows/relogio.yml/runs?status={status}&per_page=20",
                      headers=CAB, timeout=30)
        for run in r.json().get("workflow_runs", []):
            if str(run["id"]) != EU:
                return True
    return False


def main():
    evento = os.environ.get("GITHUB_EVENT_NAME", "")
    if evento == "schedule" and outro_relogio_ativo():
        print("já tem um relógio rodando; este sai.")
        return
    inicio = datetime.now(TZ)
    while True:
        agora = datetime.now(TZ)
        alvo, h = proximo_horario(agora)
        if alvo - inicio > DURACAO_MAX:
            # o próximo horário passa do limite deste job (ex.: a madrugada): espera até
            # perto do limite e passa a vez para um relógio novo
            resto = (inicio + DURACAO_MAX - datetime.now(TZ)).total_seconds()
            print(f"{agora:%d/%m %H:%M} próximo horário {h} fica para o próximo relógio", flush=True)
            time.sleep(max(0, resto))
            break
        espera = (alvo - agora).total_seconds()
        print(f"{agora:%d/%m %H:%M} próximo horário {h}: esperando {espera / 60:.0f} min", flush=True)
        time.sleep(max(0, espera))
        modo = "resumo" if h == RESUMO else "agora"
        for tentativa in range(3):
            if disparar("radar.yml", {"modo": modo}) == 204:
                break
            time.sleep(30)
    # continua a corrente num relógio novo (o GitHub encerra jobs com mais de 6 h)
    if disparar("relogio.yml") != 204:
        sys.exit("não consegui disparar o próximo relógio; o schedule reinicia em até 3 h")


if __name__ == "__main__":
    main()
