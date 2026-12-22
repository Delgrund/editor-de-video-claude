"""SEGUIR A PESSOA: recorte que acompanha o rosto (ex.: video 16:9 -> reel 9:16), como um operador de camera.

Como se move: o quadro fica PARADO enquanto o rosto esta na zona central do recorte; so quando a pessoa sai dela o
quadro desliza, sem pressa, ate recentralizar. Num corte seco dentro do material, o recorte salta junto com o corte.

Limites (dizer ao usuario): segue ROSTOS, nao sabe quem esta falando. Com varias pessoas que cabem juntas, enquadra o
grupo; se nao cabem, fica com a pessoa principal (a maior, e depois a mesma). Sem rosto em boa parte do trecho,
devolve None e quem chamou usa o enquadramento de sempre.

Trilha: {"t0": inicio na FONTE (s), "passo": s entre pontos, "cx": [...], "cy": [...]} - centro do recorte, 0 a 1.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .common import log, probe, run

PADRAO = {"passo": 0.2, "zona": 0.14, "suave": 0.45, "min_rosto": 0.35, "corte": 38.0}


# ----------------------------------------------------------------------------- medida
def _amostras(arquivo: Path, ini: float, dur: float, passo: float) -> tuple[list[list[tuple]], np.ndarray]:
    """Rostos (x, y, w, h; 0 a 1) a cada `passo` s e a diferenca de imagem em relacao a amostra anterior."""
    from .analyzer import _faces
    v = probe(arquivo)["video"]
    lw = 640 if v["w"] >= v["h"] else 360
    lh = int(round(v["h"] * lw / v["w"] / 2)) * 2
    cp = run(["ffmpeg", "-ss", f"{max(0.0, ini):.3f}", "-t", f"{dur:.3f}", "-i", arquivo, "-an",
              "-vf", f"fps={1 / passo:.4f}:start_time=0:round=up,scale={lw}:{lh}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], texto=False)
    q = np.frombuffer(cp.stdout, np.uint8)
    n = len(q) // (lw * lh * 3)
    rostos, dif, ant = [], np.zeros(n), None
    for k, img in enumerate(q[: n * lw * lh * 3].reshape(n, lh, lw, 3)):
        rostos.append([f[:4] for f in _faces(img.copy())])
        mini = cv2.resize(img, (32, 18), interpolation=cv2.INTER_AREA).astype(np.int16)
        if ant is not None:
            dif[k] = float(np.abs(mini - ant).mean())
        ant = mini
    return rostos, dif


# ----------------------------------------------------------------------------- alvo
def _alvo(rostos: list[tuple], anterior: tuple | None, larg: float) -> tuple[float, float] | None:
    """Centro de interesse de uma amostra. `larg`: largura do recorte (0 a 1)."""
    if not rostos:
        return None
    maior = max(r[2] * r[3] for r in rostos)
    bons = [r for r in rostos if r[2] * r[3] >= 0.35 * maior]
    centro = lambda r: (r[0] + r[2] / 2, r[1] + r[3] / 2)  # noqa: E731
    x0, x1 = min(r[0] for r in bons), max(r[0] + r[2] for r in bons)
    if len(bons) > 1 and x1 - x0 <= 0.85 * larg:  # o grupo cabe
        return (x0 + x1) / 2, float(np.mean([centro(r)[1] for r in bons]))
    if anterior is not None:
        return min((centro(r) for r in bons), key=lambda c: abs(c[0] - anterior[0]) + abs(c[1] - anterior[1]))
    return centro(max(bons, key=lambda r: r[2] * r[3]))


def _preencher(v: list[float | None]) -> np.ndarray:
    a = np.array([np.nan if x is None else x for x in v], dtype=float)
    ok = ~np.isnan(a)
    return np.interp(np.arange(len(a)), np.where(ok)[0], a[ok])


def _operador(pos: np.ndarray, zona: float, sigma: float) -> np.ndarray:
    """Zona morta + suavizacao. `zona` na mesma unidade de pos; `sigma` em amostras."""
    n = len(pos)
    janela = np.array([np.median(pos[max(0, k - 2):k + 3]) for k in range(n)])  # tira falha de deteccao
    alvo, atual, movendo = np.empty(n), float(np.median(janela[: min(n, 5)])), False
    for k in range(n):
        d = janela[k] - atual
        if abs(d) > zona:
            movendo = True
        if movendo:
            atual = janela[k]
            if abs(janela[min(n - 1, k + 2)] - janela[k]) < zona * 0.25:  # a pessoa parou: para junto
                movendo = False
        alvo[k] = atual
    if n < 3 or sigma <= 0:
        return alvo
    r = int(np.ceil(3 * sigma))
    g = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    return np.convolve(np.pad(alvo, r, mode="edge"), g / g.sum(), mode="valid")


def planejar(rostos: list[list[tuple]], dif: np.ndarray, larg: float, alt: float, cfg: dict | None = None) -> dict | None:
    """Trilha do centro do recorte (sem t0). larg/alt: tamanho do recorte em relacao a fonte."""
    c = {**PADRAO, **(cfg or {})}
    n = len(rostos)
    if n == 0 or sum(1 for r in rostos if r) < c["min_rosto"] * n:
        return None
    cortes = [0] + [k for k in range(1, n) if dif[k] > c["corte"]] + [n]
    cx, cy, vistos = np.full(n, 0.5), np.full(n, 0.5), 0
    for a, b in zip(cortes, cortes[1:]):
        ant, pts = None, []
        for k in range(a, b):
            ant_novo = _alvo(rostos[k], ant, larg)
            ant = ant_novo or ant
            pts.append(ant_novo)
        if not any(pts):
            continue  # plano sem ninguem: centro
        vistos += 1
        sig = c["suave"] / c["passo"]
        cx[a:b] = _operador(_preencher([p and p[0] for p in pts]), c["zona"] * larg, sig)
        # regra dos tercos: rosto no terco superior do recorte (so importa quando sobra altura)
        cy[a:b] = _operador(_preencher([p and p[1] for p in pts]), c["zona"] * alt, sig) + 0.14 * alt
    lim = lambda v, t: np.clip(v, t / 2, 1 - t / 2)  # noqa: E731
    return {"passo": c["passo"], "cx": [round(float(x), 4) for x in lim(cx, larg)],
            "cy": [round(float(y), 4) for y in lim(cy, alt)], "cortes": cortes[1:-1]} if vistos else None


def tamanho(w: int, h: int, W: int, H: int) -> tuple[float, float]:
    """Maior recorte W:H dentro de w x h, em fracao da fonte."""
    r = (W / H) / (w / h)
    return (r, 1.0) if r < 1 else (1.0, 1 / r)


def trilha(arquivo: Path, ini: float, dur: float, W: int, H: int, cfg: dict | None = None) -> dict | None:
    c = {**PADRAO, **(cfg or {})}
    v = probe(arquivo)["video"]
    larg, alt = tamanho(v["w"], v["h"], W, H)
    if min(larg, alt) > 0.985:
        return None  # ja esta no formato
    log(f"Seguindo a pessoa: {Path(arquivo).name} {ini:.1f}-{ini + dur:.1f} s")
    rostos, dif = _amostras(arquivo, ini, dur, c["passo"])
    t = planejar(rostos, dif, larg, alt, c)
    return {"t0": round(ini, 3), **t} if t else None


# ----------------------------------------------------------------------------- filtro
def comandos(tr: dict, ini: float, dur: float, SW: int, SH: int, W: int, H: int, fps: float) -> list[tuple[float, int, int]]:
    """(t do segmento, x, y) do recorte W x H na fonte ja escalada para SW x SH; so quando a posicao muda."""
    cx, cy, passo = np.array(tr["cx"]), np.array(tr["cy"]), tr["passo"]
    idx = np.arange(len(cx))
    secos = set(tr.get("cortes") or [])
    out, ultimo = [], None
    for k in range(int(dur * fps) + 2):
        t = k / fps
        p = float(np.clip((ini + t - tr["t0"]) / passo, 0, len(cx) - 1))
        prox = int(np.floor(p)) + 1
        if prox in secos:  # nao deslizar por cima de um corte seco da fonte
            p = float(prox if p > prox - 0.5 else prox - 1)
        x = int(np.clip(round(np.interp(p, idx, cx) * SW - W / 2), 0, SW - W))
        y = int(np.clip(round(np.interp(p, idx, cy) * SH - H / 2), 0, SH - H))
        if (x, y) != ultimo:
            out.append((t, x, y))
            ultimo = (x, y)
    return out


def filtro(tr: dict, ini: float, dur: float, w: int, h: int, W: int, H: int, fps: float, arq_cmd: Path) -> str:
    """Escala antes de recortar: cada passo do movimento vale 1 pixel da SAIDA (sem degrau visivel)."""
    e = max(W / w, H / h)
    SW, SH = max(W, int(round(w * e / 2)) * 2), max(H, int(round(h * e / 2)) * 2)
    cmds = comandos(tr, ini, dur, SW, SH, W, H, fps)
    # meio quadro adiantado: o comando vale para o quadro certo mesmo com arredondamento de tempo
    linhas = [f"{max(0.0, t - 0.5 / fps):.4f} crop@seguir x {x}, crop@seguir y {y};" for t, x, y in cmds]
    arq_cmd.write_text("\n".join(linhas) + "\n", encoding="ascii")
    _, x0, y0 = cmds[0]
    return (f"scale={SW}:{SH}:flags=lanczos,format=yuv444p,sendcmd=f={arq_cmd.name},"
            f"crop@seguir={W}:{H}:{x0}:{y0},format=yuv420p")
