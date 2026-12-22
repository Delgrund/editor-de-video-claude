"""SMART CLIP SELECTOR: pontua tomadas, detecta problemas e duplicatas, escolhe a melhor janela dentro de cada tomada.

Combina metricas automaticas com anotacoes manuais/do Claude (01_analise/anotacoes.json):
  {"m003_s02": {"nota": 9, "tipo": "detalhe", "momento": "bolo", "excluir": false, "obrigatorio": true,
                "texto": "comentario", "audio": "voz"}}
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .common import ler_json, salvar_json


def _corr(h1, h2) -> float:
    if not h1 or not h2:
        return 0.0
    a, b = np.array(h1), np.array(h2)
    a, b = a - a.mean(), b - b.mean()
    den = np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9
    return float((a * b).sum() / den)


def pontuar(tomadas: list[dict], cfg: dict, anotacoes: dict | None = None) -> list[dict]:
    sel = cfg["selecao"]
    anotacoes = anotacoes or {}
    if not tomadas:
        return []
    nit_med = float(np.median([t["nitidez"] for t in tomadas])) or 1.0
    mov_p90 = float(np.percentile([t["mov"] for t in tomadas], 90)) or 1e-3
    luma_med = float(np.median([t["luma"] for t in tomadas]))
    for t in tomadas:
        prob = []
        nit_rel = t["nitidez"] / nit_med
        nitidez = min(nit_rel, 1.5) / 1.5
        if nit_rel < 0.35 or t["nitidez"] < 25:
            prob.append("desfocado")
        luma = t["luma"]
        exposicao = 1.0 - min(1.0, abs(luma - 0.47) / 0.40)
        # escuro em termos absolutos, ou bem mais escuro que o resto do material (cenas low-key coerentes passam)
        if luma < 0.16 or t["baixo"] > 0.25 or (luma < 0.28 and luma < 0.5 * luma_med):
            prob.append("subexposto")
        if t["alto"] > 0.12 or luma > 0.88:
            prob.append("superexposto")
        if t["dur"] < cfg["ritmo"]["plano_min"]:
            prob.append("curto")
        if t["tremor"] > 0.035 or t["mov"] > max(0.09, mov_p90 * 1.4):
            prob.append("tremido")
        r, g, b = t["rgb_neutro"]
        if g > 0 and (abs(r / g - 1) > 0.12 or abs(b / g - 1) > 0.12) and t["frac_neutro"] > 0.05:
            prob.append("dominante_de_cor")
        if t["ruido"] > 0.03:
            prob.append("ruido")
        movimento = min(t["mov"] / mov_p90, 1.0) if mov_p90 else 0.0
        rostos = min(t["area_rostos"] * 12, 1.0) if t["rostos"] else 0.0
        cor = 1.0 - min(1.0, abs(t["sat"] - 0.38) / 0.38)
        tec = 0.55 * nitidez + 0.45 * exposicao
        interesse = (sel["peso_rostos"] * rostos + sel["peso_movimento"] * movimento + sel["peso_cor"] * cor)
        nota = 0.75 * tec + interesse + 0.10
        pen = {"desfocado": 0.35, "subexposto": 0.2, "superexposto": 0.2, "tremido": 0.15, "curto": 0.1,
               "dominante_de_cor": 0.03, "ruido": 0.05}
        nota -= sum(pen.get(p, 0) for p in prob)
        a = anotacoes.get(t["id"], {})
        if "nota" in a:
            nota = 0.4 * nota + 0.6 * (float(a["nota"]) / 10.0)
        t["nota_auto"] = round(float(np.clip(nota, 0, 1)), 3)
        t["problemas"] = prob
        t["impacto"] = round(t["nota_auto"] * (0.6 + 0.4 * movimento) + 0.2 * rostos, 3)
        t["anotacao"] = a
    _marcar_duplicatas(tomadas, cfg["selecao"]["limiar_duplicata"])
    return tomadas


def _marcar_duplicatas(tomadas: list[dict], limiar: float) -> None:
    """Tomadas visualmente quase iguais (histograma HSV) -> mantem a melhor, marca as outras como 'repetido'."""
    ordem = sorted(tomadas, key=lambda t: -t["nota_auto"])
    mantidas: list[dict] = []
    for t in ordem:
        dup = None
        for m in mantidas:
            # segmentos do mesmo arquivo nao contam: sao janelas alternativas do mesmo plano
            if m["midia"] == t["midia"]:
                continue
            if _corr(m["hist"], t["hist"]) > limiar and abs(m["luma"] - t["luma"]) < 0.06:
                dup = m
                break
        if dup is not None:
            t["problemas"].append("repetido")
            t["duplicata_de"] = dup["id"]
        else:
            mantidas.append(t)


def utilizavel(t: dict) -> bool:
    if t.get("anotacao", {}).get("excluir"):
        return False
    if t.get("anotacao", {}).get("obrigatorio"):
        return True
    graves = {"desfocado", "subexposto", "superexposto", "repetido"}
    return not (graves & set(t["problemas"])) and t["nota_auto"] >= 0.30


def melhor_janela(t: dict, dur: float, quadros: dict | None, margem: float = 0.25) -> tuple[float, float]:
    """Escolhe [ini, fim] de duracao `dur` dentro da tomada, maximizando nitidez e estabilidade."""
    a, b = t["inicio"] + margem, t["fim"] - margem
    if b - a <= dur or not quadros:
        meio = (t["inicio"] + t["fim"]) / 2
        ini = max(t["inicio"], min(meio - dur / 2, t["fim"] - dur))
        return round(ini, 3), round(ini + dur, 3)
    ts = np.array(quadros["t"])
    nit = np.array(quadros["nitidez"])
    mov = np.array(quadros["mov"])
    msk = (ts >= a) & (ts <= b)
    if msk.sum() < 3:
        return round(a, 3), round(a + dur, 3)
    tt, nn, mm = ts[msk], nit[msk], mov[msk]
    nn = nn / (nn.max() + 1e-9)
    tremor = np.abs(np.diff(mm, prepend=mm[0]))
    score = nn - 4.0 * tremor
    melhor, best = a, -1e9
    passo = max(1, len(tt) // 40)
    for i in range(0, len(tt), passo):
        ini = tt[i]
        if ini + dur > b:
            break
        w = (tt >= ini) & (tt <= ini + dur)
        s = float(score[w].mean())
        if s > best:
            best, melhor = s, ini
    return round(float(melhor), 3), round(float(melhor) + dur, 3)


def selecionar(an: dict, cfg: dict, proj: Path) -> list[dict]:
    anot = ler_json(proj / "01_analise" / "anotacoes.json", {}) or {}
    tomadas = pontuar(an["tomadas"], cfg, anot)
    salvar_json(proj / "01_analise" / "selecao.json", [
        {k: t[k] for k in ("id", "midia", "inicio", "fim", "dur", "nota_auto", "impacto", "problemas", "miniatura")}
        | {"utilizavel": utilizavel(t)} for t in sorted(tomadas, key=lambda x: -x["nota_auto"])])
    return tomadas
