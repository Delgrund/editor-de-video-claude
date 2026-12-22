"""ZONA SEGURA dos Reels/Stories (9:16): o que o aplicativo cobre com a propria interface.

Medidas em fracao do quadro, ajustaveis em config (`zona_segura`). Sao APROXIMADAS: o Instagram nao publica margens
para Reels organico e a interface muda. Referencias: guia de anuncios da Meta citado por terceiros (topo 14%, lados 6%,
base 35%); aqui a base e 22%, o que nome + legenda recolhida ocupam no Reel comum. Para anuncio, use base 0.35.

Os botoes (curtir, comentar, enviar) so ocupam a direita da metade de baixo; em cima a direita e livre.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .common import probe, run

PADRAO = {"ativo": True, "topo": 0.13, "base": 0.22, "lado": 0.06, "direita": 0.13, "direita_desde": 0.45}


def vale_para(W: int, H: int) -> bool:
    return H / W > 1.7  # 4:5 e 1:1 no feed nao tem interface por cima


def faixas(W: int, H: int, z: dict | None = None) -> dict[str, tuple[int, int, int, int]]:
    z = {**PADRAO, **(z or {})}
    return {"topo (nome da conta e camera)": (0, 0, W, int(H * z["topo"])),
            "base (legenda do post e audio)": (0, int(round(H * (1 - z["base"]))), W, H),
            "botoes da direita": (int(W * (1 - z["direita"])), int(H * z["direita_desde"]), W, int(round(H * (1 - z["base"])))),
            "borda esquerda": (0, 0, int(W * z["lado"]), H),
            "borda direita": (int(W * (1 - z["lado"])), 0, W, H)}


def conflitos(area: tuple[int, int, int, int], W: int, H: int, z: dict | None = None) -> list[str]:
    """Faixas da interface em que o retangulo entra mais de 0,5% do quadro (sombra e arredondamento nao contam)."""
    x0, y0, x1, y1 = area
    fx, fy = W * 0.005, H * 0.005
    return [n for n, (a, b, c, d) in faixas(W, H, z).items()
            if min(x1, c) - max(x0, a) > fx and min(y1, d) - max(y0, b) > fy]


def conferir(areas: list[dict], W: int, H: int, z: dict | None = None) -> list[dict]:
    """areas: {"nome", "t", "area"}. Uma linha por texto que a interface cobre."""
    if not vale_para(W, H) or not {**PADRAO, **(z or {})}["ativo"]:
        return []
    return [{"nome": a["nome"], "t": a.get("t", 0.0), "onde": c} for a in areas if (c := conflitos(tuple(a["area"]), W, H, z))]


def folha(arq: Path, destino: Path, tempos: list[float], z: dict | None = None, altura: int = 560) -> Path | None:
    """Quadros do video com as areas cobertas escurecidas em vermelho, para conferir a olho o que nao foi medido."""
    from .analyzer import _imwrite
    v = probe(arq)["video"]
    larg = int(round(v["w"] * altura / v["h"] / 2)) * 2
    quadros = []
    for t in tempos[:8]:
        cp = run(["ffmpeg", "-ss", f"{max(0, t):.3f}", "-i", arq, "-frames:v", 1, "-vf", f"scale={larg}:{altura}", "-f", "rawvideo",
                  "-pix_fmt", "bgr24", "-"], texto=False)
        if len(cp.stdout) < larg * altura * 3:
            continue
        img = np.frombuffer(cp.stdout, np.uint8).reshape(altura, larg, 3).copy()
        masc = np.zeros((altura, larg), bool)
        for a, b, c, d in faixas(larg, altura, z).values():
            masc[b:d, a:c] = True
        img[masc] = (img[masc] * 0.55 + np.array([40, 40, 200]) * 0.45).astype(np.uint8)
        cv2.putText(img, f"{t:.1f}s", (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        quadros.append(img)
    if not quadros:
        return None
    _imwrite(destino, np.hstack(quadros))
    return destino
