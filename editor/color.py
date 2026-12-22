"""CINEMATIC COLOR GRADING: correcao primaria por clipe + uniformizacao entre tomadas + look por genero.

Principios: correcoes limitadas (sem exagero), tons de pele preservados (saturacao maxima ~1.10 e
deslocamentos de matiz pequenos), sem nitidez artificial por padrao, reducao de ruido so quando medida.
"""
from __future__ import annotations

import math

import numpy as np

# Looks discretos. Cada um e uma cadeia FFmpeg aplicada DEPOIS da correcao primaria.
# {k} = intensidade (0..1.5) para escalar os parametros.
LOOKS: dict[str, dict] = {
    "neutro": {"curva": (0.0, 0.25, 0.25, 0.75, 0.76, 1.0), "sat": 1.02, "bal": {}},
    "gastronomia": {"curva": (0.0, 0.25, 0.235, 0.75, 0.775, 1.0), "sat": 1.09,
                    "bal": {"rm": 0.025, "bm": -0.025, "rh": 0.015, "bh": -0.02}},
    "casamento": {"curva": (0.03, 0.25, 0.255, 0.75, 0.765, 0.985), "sat": 0.94,
                  "bal": {"rh": 0.02, "bh": -0.015, "bs": 0.012}},
    "evento": {"curva": (0.01, 0.25, 0.245, 0.75, 0.77, 0.995), "sat": 1.04,
               "bal": {"rm": 0.01, "rh": 0.012, "bh": -0.012}},
    "comercial": {"curva": (0.0, 0.25, 0.235, 0.75, 0.775, 1.0), "sat": 1.04, "bal": {}},
    "cinematico": {"curva": (0.02, 0.25, 0.23, 0.75, 0.78, 0.98), "sat": 0.95,
                   "bal": {"bs": 0.035, "gs": 0.008, "rh": 0.03, "bh": -0.03}},
}


def _curva(c: tuple, k: float) -> str:
    b0, x1, y1, x2, y2, w1 = c
    lerp = lambda a, b: a + (b - a) * k  # noqa: E731
    pts = [(0, lerp(0, b0)), (x1, lerp(x1, y1)), (x2, lerp(x2, y2)), (1, lerp(1, w1))]
    return "curves=all='" + " ".join(f"{x:.3f}/{y:.3f}" for x, y in pts) + "'"


def correcao_primaria(t: dict, cfg_cor: dict, luma_seq: float | None) -> dict:
    """Calcula ganhos RGB (balanco de branco) e gamma (exposicao) para uma tomada."""
    r, g, b = t["rgb_neutro"]
    ganhos = [1.0, 1.0, 1.0]
    if cfg_cor.get("auto_wb", True) and g > 1 and t.get("frac_neutro", 0) > 0.03:
        s = float(cfg_cor.get("forca_wb", 0.6))
        alvo_rg, alvo_bg = float(cfg_cor.get("alvo_rg", 1.0)), float(cfg_cor.get("alvo_bg", 1.0))
        gr = (alvo_rg * g / r) if r > 1 else 1.0
        gb = (alvo_bg * g / b) if b > 1 else 1.0
        ganhos = [float(np.clip(1 + s * (gr - 1), 0.88, 1.12)), 1.0, float(np.clip(1 + s * (gb - 1), 0.88, 1.12))]
    gamma = 1.0
    if cfg_cor.get("auto_exposicao", True):
        alvo = float(cfg_cor.get("luma_alvo", 0.46))
        if luma_seq is not None:
            u = float(cfg_cor.get("uniformizar", 0.5))
            alvo = (1 - u) * alvo + u * luma_seq
        med = float(np.clip(t["luma"], 0.05, 0.95))
        # so corrige desvios relevantes (>4%) para nao "mexer por mexer"
        if med < alvo - 0.04:          # subexposto: clareia (ate 1.35)
            gamma = float(np.clip(math.log(med) / math.log(alvo), 1.0, 1.35))
        elif med > alvo + 0.15:        # so escurece o que esta realmente claro demais, e pouco
            gamma = float(np.clip(math.log(med) / math.log(alvo + 0.15), 0.90, 1.0))
            # nao clarear o que ja esta estourado
            if t.get("alto", 0) > 0.05 and gamma > 1:
                gamma = 1.0
    return {"ganhos": [round(x, 4) for x in ganhos], "gamma": round(gamma, 4)}


def cadeia_cor(corr: dict, cfg_cor: dict, t: dict, lut_nome: str | None = None) -> str:
    """Cadeia de filtros FFmpeg para um clipe (ja em SDR/bt709)."""
    f = []
    if cfg_cor.get("reducao_ruido") in ("auto", True, "sim"):
        if cfg_cor.get("reducao_ruido") != "auto" or t.get("ruido", 0) > 0.022:
            f.append("hqdn3d=1.5:1.2:5:4")
    gr, gg, gb = corr["ganhos"]
    if any(abs(x - 1) > 0.004 for x in (gr, gg, gb)):
        f.append(f"colorchannelmixer=rr={gr:.4f}:gg={gg:.4f}:bb={gb:.4f}")
    if abs(corr["gamma"] - 1) > 0.01:
        f.append(f"eq=gamma={corr['gamma']:.4f}")
    look = LOOKS.get(cfg_cor.get("preset", "neutro"), LOOKS["neutro"])
    k = float(cfg_cor.get("intensidade", 1.0))
    f.append(_curva(look["curva"], k))
    if look["bal"]:
        f.append("colorbalance=" + ":".join(f"{n}={v * k:.4f}" for n, v in look["bal"].items()))
    sat = 1 + (look["sat"] - 1) * k
    sat = min(sat, 1.10)  # protecao de pele
    if abs(sat - 1) > 0.005:
        f.append(f"eq=saturation={sat:.3f}")
    if lut_nome:
        f.append(f"lut3d=file={lut_nome}:interp=tetrahedral")
    if float(cfg_cor.get("nitidez", 0)) > 0:
        a = float(cfg_cor["nitidez"])
        f.append(f"unsharp=5:5:{min(a, 0.6):.2f}:5:5:0")
    return ",".join(f)
