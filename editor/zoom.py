"""ZOOM: aproximacao digital em video, discreta e com o rosto parado no mesmo ponto da tela.

Tres usos (forma de um zoom: {"de": 1.0, "ate": 1.08, "fx": 0.5, "fy": 0.4}; de == ate = enquadramento fixo):
- emenda: em fala limpa, o corte que faz a imagem PULAR troca de enquadramento (aberto <-> fechado), e o pulo passa a
  parecer uma troca de plano. Poucas trocas, com respiro entre elas (plano_min) e de preferencia em fim de frase:
  trocar em toda emenda cansa quem assiste.
- "in" / "out": aproxima/afasta devagar durante um plano inteiro. So quando a fala pede; nunca automatico.

Regras: o zoom nunca atravessa uma troca de enquadramento, nunca passa do teto de nitidez (config: zoom_maximo) e
nunca corta um rosto.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .common import log, run

PADRAO = {"emendas": True, "fechado": 1.15, "lento": 0.08, "lento_por_s": 0.02, "plano_min": 6.0, "salto_min": 6.0,
          "peso_meio_frase": 0.6}
TETO_PADRAO = {"4k_1080p": 2.0, "4k_4k": 1.15, "1080p_1080p": 1.15, "4k_9x16": 1.10, "padrao": 1.10}
MINIMO_FECHADO = 1.06  # menos que isso nao se le como troca de plano


# ----------------------------------------------------------------------------- limites
def teto(w: int, h: int, cw: int, ch: int, W: int, H: int, limites: dict | None = None) -> float:
    """Maior zoom sem perda visivel: fonte w x h, recorte cw x ch usado dela, saida W x H."""
    lim = {**TETO_PADRAO, **(limites or {})}
    r = min(cw / W, ch / H)  # pixels da fonte por pixel da saida
    if r < 0.99:             # o recorte ja esta sendo ampliado
        return max(1.0, lim["padrao"] * r)
    fonte_4k, saida_4k = max(w, h) >= 3000, max(W, H) >= 3000
    if fonte_4k and saida_4k:
        t = lim["4k_4k"]
    elif fonte_4k:
        t = lim["4k_9x16"] if w > h and H > W else lim["4k_1080p"]
    else:
        t = lim["1080p_1080p"] if r < 1.05 else lim["padrao"]
    return max(1.0, min(t, max(r, 1.15)))


def cabe(z: float, fx: float, fy: float, rostos: list[tuple]) -> float:
    """Reduz z ate todos os rostos (com folga para o cabelo) ficarem inteiros no quadro."""
    while z > 1.0:
        a, b, t = fx * (1 - 1 / z), fy * (1 - 1 / z), 1 / z
        if all(x >= a and x + w <= a + t and max(0.0, y - 0.35 * h) >= b - 0.02 and y + h <= b + t
               for x, y, w, h in (r[:4] for r in rostos)):
            return round(z, 3)
        z -= 0.01
    return 1.0


# ----------------------------------------------------------------------------- filtro
def filtro(z: dict, w: int, h: int, quadros: int) -> str:
    """Filtro FFmpeg sobre um quadro w x h. Quem chama escala a saida para o tamanho final."""
    de, ate, fx, fy = z["de"], z["ate"], z["fx"], z["fy"]
    if abs(de - ate) < 1e-4:
        if de <= 1.0001:
            return ""
        cw, ch = int(w / de / 2) * 2, int(h / de / 2) * 2
        return f"crop={cw}:{ch}:{int(fx * (w - cw) / 2) * 2}:{int(fy * (h - ch) / 2) * 2}"
    # perspective aceita fracao de pixel: o zoompan arredonda e a imagem treme em movimento lento
    inv = f"(1/({de:.5f}+({ate - de:.5f})*min(on/{max(1, quadros - 1)},1)))"
    x0, y0 = f"{fx:.5f}*W*(1-{inv})", f"{fy:.5f}*H*(1-{inv})"
    x1, y1 = f"{x0}+W*{inv}", f"{y0}+H*{inv}"
    return (f"perspective=x0='{x0}':y0='{y0}':x1='{x1}':y1='{y0}':x2='{x0}':y2='{y1}':x3='{x1}':y3='{y1}'"
            f":interpolation=cubic:eval=frame")


def do_clipe(pedido, dur: float, fx: float, fy: float, limite: float, cfg: dict | None = None) -> dict | None:
    """Campo `zoom` de um clipe da EDL: "in", "out", "fechado" ou {"tipo", "forca", "fx", "fy"}."""
    if not pedido:
        return None
    p = {"tipo": pedido} if isinstance(pedido, str) else dict(pedido)
    c = {**PADRAO, **(cfg or {})}
    if p.get("tipo") not in ("in", "out", "fechado"):
        raise ValueError(f"zoom invalido: {pedido!r} (use in, out ou fechado)")
    if p["tipo"] == "fechado":
        topo = min(1 + float(p.get("forca", c["fechado"] - 1)), limite)
        de = ate = topo
    else:
        topo = min(1 + float(p.get("forca", min(c["lento"], c["lento_por_s"] * dur))), limite)
        de, ate = (1.0, topo) if p["tipo"] == "in" else (topo, 1.0)
    if topo <= 1.001:
        return None
    limita = lambda v: min(max(float(v), 0.0), 1.0)  # noqa: E731
    return {"de": round(de, 4), "ate": round(ate, 4), "fx": limita(p.get("fx", fx)), "fy": limita(p.get("fy", fy))}


# ----------------------------------------------------------------------------- fala limpa
def _quadro(arquivo: Path, t: float, w: int, h: int) -> dict | None:
    from .analyzer import _faces
    lw = 640 if w >= h else 360
    lh = int(round(h * lw / w / 2) * 2)
    cp = run(["ffmpeg", "-ss", f"{max(0.0, t):.3f}", "-i", arquivo, "-frames:v", 1, "-vf", f"scale={lw}:{lh}",
              "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], texto=False)
    if len(cp.stdout) < lw * lh * 3:
        return None
    img = np.frombuffer(cp.stdout[:lw * lh * 3], np.uint8).reshape(lh, lw, 3)
    cinza = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(img, (lw // 4, lh // 4), interpolation=cv2.INTER_AREA),
                                          cv2.COLOR_BGR2GRAY), (5, 5), 0)
    return {"cinza": cinza, "rostos": [f[:4] for f in _faces(img.copy())]}


def salto(a: dict | None, b: dict | None) -> float:
    """Quanto a imagem pula entre dois quadros (0-255), medido onde a pessoa esta."""
    if not a or not b:
        return 0.0
    dif = np.abs(a["cinza"].astype(np.int16) - b["cinza"].astype(np.int16))
    rostos = a["rostos"] + b["rostos"]
    if rostos:  # rosto + ombros: o fundo parado nao dilui a medida
        H, W = dif.shape
        x0 = max(0, min(r[0] - 0.5 * r[2] for r in rostos))
        x1 = min(1, max(r[0] + 1.5 * r[2] for r in rostos))
        y0 = max(0, min(r[1] - 0.4 * r[3] for r in rostos))
        y1 = min(1, max(r[1] + 2.0 * r[3] for r in rostos))
        dif = dif[int(y0 * H):max(int(y1 * H), int(y0 * H) + 1), int(x0 * W):max(int(x1 * W), int(x0 * W) + 1)]
    return float(dif.mean())


def medir(arquivo: Path, manter: list[dict], w: int, h: int, fps: float) -> list[dict]:
    """Primeiro e ultimo quadro de cada trecho mantido."""
    passo = 2 / (fps or 30)
    ts = [t for m in manter for t in (m["inicio"], max(m["inicio"], m["fim"] - passo))]
    log(f"Medindo {max(0, len(manter) - 1)} emendas para o zoom...")
    with ThreadPoolExecutor(4) as ex:
        qs = list(ex.map(lambda t: _quadro(arquivo, t, w, h), ts))
    return [{"ini": qs[2 * k], "fim": qs[2 * k + 1]} for k in range(len(manter))]


def fins_de_frase(manter: list[dict], trans: dict | None) -> list[bool] | None:
    """Para cada trecho: a fala ANTES dele terminou uma frase? (pontuacao do Whisper; None sem transcricao)"""
    ws = [w for s in (trans or {}).get("segmentos", []) for w in s.get("palavras", [])]
    if not ws:
        return None
    out, ultima = [], ""
    for m in manter:
        out.append(ultima == "" or ultima[-1] in ".?!…")
        ditas = [w["p"].strip() for w in ws if m["inicio"] - 0.05 <= (w["i"] + w["f"]) / 2 <= m["fim"] + 0.05]
        ultima = next((p for p in reversed(ditas) if p), ultima)
    return out


def escolher_trocas(durs: list[float], saltos: list[float], c: dict, fins: list[bool] | None = None) -> list[int]:
    """Emendas que trocam de enquadramento: as de maior pulo primeiro, com plano_min segundos entre elas."""
    inicio = np.concatenate([[0.0], np.cumsum(durs)])
    nota = {k: saltos[k] * (1.0 if fins is None or fins[k] else c["peso_meio_frase"]) for k in range(1, len(durs))}
    escolhidas: list[int] = []
    for k in sorted((k for k in nota if nota[k] >= c["salto_min"]), key=lambda k: -nota[k]):
        # no fim do video basta meio plano: a ultima troca pode marcar o fecho
        if (inicio[k] >= c["plano_min"] and inicio[-1] - inicio[k] >= c["plano_min"] / 2
                and all(abs(inicio[k] - inicio[j]) >= c["plano_min"] for j in escolhidas)):
            escolhidas.append(k)
    return sorted(escolhidas)


def planejar(manter: list[dict], medidas: list[dict], limite: float, cfg: dict | None = None,
             aproximar: list[float] | None = None, afastar: list[float] | None = None,
             fins: list[bool] | None = None) -> dict:
    """Decide o enquadramento de cada trecho. `aproximar`/`afastar`: instantes do ORIGINAL; o zoom lento ocupa o
    plano inteiro que contem o instante (trechos seguidos sem troca de enquadramento sao um plano so)."""
    c = {**PADRAO, **(cfg or {})}
    durs = [m["fim"] - m["inicio"] for m in manter]
    saltos = [0.0] + [salto(medidas[k - 1]["fim"], medidas[k]["ini"]) for k in range(1, len(manter))]
    trocas = set(escolher_trocas(durs, saltos, c, fins)) if c["emendas"] else set()
    planos: list[list[int]] = []
    for k in range(len(manter)):
        if not planos or k in trocas:
            planos.append([k])
        else:
            planos[-1].append(k)
    avisos: list[str] = []

    def dono(t: float) -> int | None:
        for i, p in enumerate(planos):
            if any(manter[k]["inicio"] <= t <= manter[k]["fim"] for k in p):
                return i
        avisos.append(f"zoom lento em {t:.1f} s ignorado: esse instante foi cortado")
        return None

    lentos = {}
    for tipo, instantes in (("in", aproximar), ("out", afastar)):
        for t in instantes or []:
            i = dono(float(t))
            if i is not None:
                lentos[i] = tipo
    zooms: list[dict | None] = [None] * len(manter)
    fechado = False  # o primeiro plano abre no enquadramento original
    for i, p in enumerate(planos):
        quadros = [q for k in p for q in (medidas[k]["ini"], medidas[k]["fim"]) if q and q["rostos"]]
        maiores = [max(q["rostos"], key=lambda r: r[2] * r[3]) for q in quadros]
        rostos = [r for q in quadros for r in q["rostos"]
                  if r[2] * r[3] >= 0.3 * max(x[2] * x[3] for x in q["rostos"])]
        fx = float(np.median([r[0] + r[2] / 2 for r in maiores])) if maiores else 0.5
        fy = float(np.median([r[1] + r[3] / 2 for r in maiores])) if maiores else 0.45
        dur = sum(durs[k] for k in p)
        if i in lentos:
            z = do_clipe(lentos[i], dur, fx, fy, cabe(limite, fx, fy, rostos), c)
            if z is None:
                avisos.append(f"zoom lento em {manter[p[0]]['inicio']:.1f} s ignorado: sem folga de nitidez ou de quadro")
            else:
                feito = 0.0  # o movimento continua de um trecho para o outro, sem recomecar na emenda
                for k in p:
                    a, b = feito / dur, (feito + durs[k]) / dur
                    zooms[k] = {"tipo": lentos[i], "de": round(z["de"] + (z["ate"] - z["de"]) * a, 4),
                                "ate": round(z["de"] + (z["ate"] - z["de"]) * b, 4), "fx": z["fx"], "fy": z["fy"]}
                    feito += durs[k]
            fechado = lentos[i] == "in" and z is not None
            continue
        if i == 0 or fechado or not maiores:  # sem rosto nao e fala para a camera: nao mexe
            fechado = False
            continue
        topo = cabe(min(c["fechado"], limite), fx, fy, rostos)
        if topo >= MINIMO_FECHADO:
            for k in p:
                zooms[k] = {"tipo": "fechado", "de": topo, "ate": topo, "fx": round(fx, 4), "fy": round(fy, 4)}
            fechado = True
    return {"limite": round(limite, 3), "saltos": [round(s, 1) for s in saltos], "planos": len(planos),
            "trechos": zooms, "avisos": avisos}
