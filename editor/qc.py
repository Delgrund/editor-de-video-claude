"""VIDEO QUALITY CONTROL: inspecao tecnica do arquivo entregue.

Verifica: decodificacao completa sem erros, streams, resolucao/fps, duracao, sincronia A/V (duracao dos
streams e, opcionalmente, padrao flash+bip), loudness/true peak, quadros pretos e congelados fora do esperado,
silencios longos, clipping, e gera folha de contato do resultado para revisao visual.
Tambem: quadro solto/preto/flash de 1 quadro (piscadas), tira de quadros em cada emenda (esperado["cortes"]),
legenda sobre a boca/queixo e legenda branca sobre fundo claro (esperado["srt"] ou o .srt ao lado do video),
textos embaixo da interface do Instagram (mede o que o editor desenhou; texto ja queimado no video so na folha
_qc_zona_segura.jpg, a olho).
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import zona
from .common import log, parse_formato, probe, run, salvar_json


def _ebur128(arq: Path) -> dict:
    cp = run(["ffmpeg", "-i", arq, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"], quiet=False)
    res = {}
    resumo = cp.stderr.split("Summary:")[-1]
    for ln in resumo.splitlines():
        ln = ln.strip()
        if ln.startswith("I:"):
            res["lufs"] = float(ln.split()[1])
        elif ln.startswith("LRA:"):
            res["lra"] = float(ln.split()[1])
        elif ln.startswith("Peak:"):
            res["true_peak"] = float(ln.split()[1])
    return res


def _detectar(arq: Path) -> dict:
    cp = run(["ffmpeg", "-i", arq, "-vf", "blackdetect=d=0.25:pix_th=0.06,freezedetect=n=0.002:d=1.2",
              "-af", "silencedetect=n=-45dB:d=1.5,astats=metadata=0:reset=0", "-f", "null", "-"], quiet=False)
    pretos, cong, sil = [], [], []
    clip = 0
    for ln in cp.stderr.splitlines():
        if "black_start" in ln:
            p = dict(x.split(":") for x in ln.split("]")[-1].split() if ":" in x)
            pretos.append([float(p["black_start"]), float(p["black_end"])])
        elif "freeze_start" in ln:
            cong.append([float(ln.split("freeze_start:")[1].split()[0]), None])
        elif "freeze_end" in ln and cong:
            cong[-1][1] = float(ln.split("freeze_end:")[1].split()[0])
        elif "silence_start" in ln:
            sil.append([float(ln.split("silence_start:")[1].split()[0]), None])
        elif "silence_end" in ln and sil:
            sil[-1][1] = float(ln.split("silence_end:")[1].split()[0])
        elif "Number of samples clipped" in ln or "Peak count" in ln:
            pass
        elif "Max level" in ln:
            try:
                if abs(float(ln.split(":")[-1])) >= 0.999:
                    clip += 1
            except ValueError:
                pass
    return {"pretos": pretos, "congelados": cong, "silencios": sil, "clipping_canais": clip}


def folha_resultado(arq: Path, destino: Path, n: int = 12) -> Path:
    p = probe(arq)
    dur = (p.get("video") or {}).get("duracao") or p["duracao"]   # imagem pode ser mais curta que o audio
    cap = cv2.VideoCapture(str(arq)) if str(arq).isascii() else None
    thumbs = []
    for i in range(n):
        t = dur * (i + 0.5) / n
        tmp = destino.parent / f"_qc_{i:02d}.jpg"
        run(["ffmpeg", "-ss", f"{t:.3f}", "-i", arq, "-frames:v", "1", "-vf", "scale=-2:420:out_range=full,format=yuvj420p", tmp])
        if tmp.exists():
            thumbs.append(Image.open(tmp).convert("RGB"))
            tmp.unlink(missing_ok=True)
    if not thumbs:
        thumbs = [Image.new("RGB", (236, 420), (40, 0, 0))]
    if cap:
        cap.release()
    w, h = thumbs[0].size
    col = 6 if h > w else 4
    lin = int(np.ceil(n / col))
    folha = Image.new("RGB", (col * w, lin * h), (0, 0, 0))
    for i, im in enumerate(thumbs):
        folha.paste(im, ((i % col) * w, (i // col) * h))
    folha.save(destino, quality=88)
    return destino


def medir_sincronia_flash_bip(arq: Path) -> dict:
    """Para o video de teste flash+bip: compara instante dos flashes (luma) com os bips (energia de audio)."""
    tmpw = Path(arq).with_suffix(".sync.wav")
    run(["ffmpeg", "-i", arq, "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", tmpw])
    import soundfile as sf
    y, sr = sf.read(str(tmpw))
    tmpw.unlink(missing_ok=True)
    env = np.abs(y)
    win = int(sr * 0.002)
    env = np.convolve(env, np.ones(win) / win, mode="same")
    thr = env.max() * 0.4
    on = np.where((env[1:] > thr) & (env[:-1] <= thr))[0] / sr
    bips = [t for i, t in enumerate(on) if i == 0 or t - on[i - 1] > 0.3]
    cap = cv2.VideoCapture(str(arq))
    fps = cap.get(cv2.CAP_PROP_FPS)
    lum, i = [], 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        lum.append(float(fr.mean()))
        i += 1
    cap.release()
    lum = np.array(lum)
    thr_v = (lum.max() + np.median(lum)) / 2
    idx = np.where((lum[1:] > thr_v) & (lum[:-1] <= thr_v))[0] + 1
    flashes = [k / fps for k in idx]
    pares = []
    for f in flashes:
        if bips:
            b = min(bips, key=lambda x: abs(x - f))
            if abs(b - f) < 0.5:
                pares.append((b - f) * 1000)
    return {"flashes": len(flashes), "bips": len(bips), "desvios_ms": [round(x, 1) for x in pares],
            "desvio_medio_ms": round(float(np.mean(pares)), 1) if pares else None,
            "desvio_max_ms": round(float(np.max(np.abs(pares))), 1) if pares else None}


def inspecionar(arq: Path, cfg: dict, esperado: dict | None = None) -> dict:
    from .subtitles import area_legenda
    arq = Path(arq)
    esperado = esperado or {}
    log(f"QC: {arq.name}")
    problemas, ok = [], []
    try:
        run(["ffmpeg", "-v", "error", "-i", arq, "-f", "null", "-"])
        ok.append("decodifica do inicio ao fim sem erros")
    except Exception as e:
        problemas.append({"grav": "alta", "item": "decodificacao", "detalhe": str(e)[:300]})
    p = probe(arq)
    v, a = p.get("video"), p.get("audio")
    if not v:
        problemas.append({"grav": "alta", "item": "sem stream de video"})
    if not a:
        problemas.append({"grav": "alta", "item": "sem stream de audio"})
    res = {"arquivo": str(arq), "probe": p}
    if v and esperado.get("formato"):
        W, H = parse_formato(esperado["formato"])
        if (v["w"], v["h"]) != (W, H):
            problemas.append({"grav": "alta", "item": "resolucao", "detalhe": f"{v['w']}x{v['h']} != {W}x{H}"})
        else:
            ok.append(f"resolucao {W}x{H}")
    if v and esperado.get("fps") and abs(v["fps"] - esperado["fps"]) > 0.05:
        problemas.append({"grav": "media", "item": "fps", "detalhe": f"{v['fps']} != {esperado['fps']}"})
    if esperado.get("duracao"):
        dd = abs(p["duracao"] - esperado["duracao"])
        if dd > cfg["qc"]["tolerancia_duracao"]:
            problemas.append({"grav": "media", "item": "duracao", "detalhe": f"{p['duracao']:.2f}s vs {esperado['duracao']:.2f}s"})
        else:
            ok.append(f"duracao {p['duracao']:.2f}s (alvo {esperado['duracao']:.2f}s)")
    if v and a:
        dav = abs(v["duracao"] - a["duracao"]) * 1000
        res["diferenca_streams_ms"] = round(dav, 1)
        if dav > cfg["qc"]["max_desvio_av_ms"]:
            problemas.append({"grav": "alta" if dav > 1000 else "media", "item": "sincronia A/V (duracao dos streams)",
                              "detalhe": f"{dav:.0f} ms" + (" - IMAGEM ACABA ANTES DO SOM" if v["duracao"] < a["duracao"] - 1 else "")})
        else:
            ok.append(f"streams A/V alinhados ({dav:.0f} ms)")
    if a:
        lo = _ebur128(arq)
        res["loudness"] = lo
        alvo = cfg["audio"]["lufs"]
        if lo.get("lufs") is not None and abs(lo["lufs"] - alvo) > cfg["qc"]["tolerancia_lufs"]:
            problemas.append({"grav": "media", "item": "loudness", "detalhe": f"{lo['lufs']} LUFS (alvo {alvo})"})
        elif lo.get("lufs") is not None:
            ok.append(f"loudness {lo['lufs']} LUFS")
        if lo.get("true_peak") is not None and lo["true_peak"] > cfg["audio"]["true_peak"] + 0.5:
            problemas.append({"grav": "media", "item": "true peak", "detalhe": f"{lo['true_peak']} dBTP"})
    det = _detectar(arq)
    res["deteccoes"] = det
    dur = p["duracao"]
    for s, e in det["pretos"]:
        if s > 0.6 and e < dur - 2.0:  # fades de abertura/encerramento sao esperados
            problemas.append({"grav": "media", "item": "quadro preto inesperado", "detalhe": f"{s:.2f}-{e:.2f}s"})
    for s, e in det["congelados"]:
        e = e if e is not None else dur
        if e < dur - 2.6:  # cartela final estatica e esperada
            problemas.append({"grav": "baixa", "item": "imagem congelada", "detalhe": f"{s:.2f}-{e:.2f}s"})
    for s, e in det["silencios"]:
        e = e if e is not None else dur
        if e - s > 2.5 and e < dur - 1.0:
            problemas.append({"grav": "baixa", "item": "silencio longo", "detalhe": f"{s:.2f}-{e:.2f}s"})
    if v:
        cortes = [float(c) for c in esperado.get("cortes") or []]
        quadros, fps_q = _quadros_cinza(arq)
        pis = piscadas(quadros, fps_q, cortes)
        del quadros
        res["piscadas"] = pis
        for x in pis:
            if x["na_emenda"] or x["tipo"] != "quadro solto":
                problemas.append({"grav": "media", "item": f"{x['tipo']} ({'na emenda' if x['na_emenda'] else 'no meio do plano'})",
                                  "detalhe": f"{x['t']:.2f}s (quadro {x['quadro']})"})
        if not pis:
            ok.append("nenhum quadro solto/preto/flash entre os quadros")
        if cortes:
            res["tiras_emendas"] = [str(x) for x in tiras_emendas(arq, cortes, arq.parent / f"{arq.stem}_qc_emendas.jpg")]
        srt = esperado.get("srt") or (arq.with_suffix(".srt") if arq.with_suffix(".srt").exists() else None)
        if srt:
            leg = checar_legendas(arq, Path(srt), esperado.get("legenda"))
            res["legendas"] = leg
            for x in leg["sobre_boca"]:
                problemas.append({"grav": "media", "item": "legenda sobre a boca/queixo" +
                                  (" NO PRIMEIRO SEGUNDO" if x["primeiro_segundo"] else ""),
                                  "detalhe": f"{x['t']:.2f}s \"{x['texto']}\""})
            for x in leg["baixo_contraste"]:
                problemas.append({"grav": "baixa", "item": "legenda com pouco contraste (fundo claro)",
                                  "detalhe": f"{x['t']:.2f}s razao {x['razao']}:1 \"{x['texto']}\""})
            if leg["amostras"] and not leg["sobre_boca"] and not leg["baixo_contraste"]:
                ok.append(f"legendas fora da boca e com contraste ({leg['amostras']} amostras)")
        z = cfg.get("zona_segura") or {}
        if zona.vale_para(v["w"], v["h"]) and z.get("ativo", True):
            areas = list(esperado.get("areas_texto") or [])
            if srt:
                caps = bool((esperado.get("legenda") or {}).get("maiusculas"))
                areas += [{"nome": f"legenda \"{b['texto']}\"", "t": b["i"], "legenda": True,
                           "area": area_legenda(v["w"], v["h"], b["texto"].upper() if caps else b["texto"])} for b in _ler_srt(Path(srt))]
            cobertos = zona.conferir(areas, v["w"], v["h"], z)
            res["zona_segura"] = {"medidos": len(areas), "cobertos": cobertos}
            for x in cobertos[:6]:
                problemas.append({"grav": "media", "item": "texto embaixo da interface do Instagram",
                                  "detalhe": f"{x['t']:.1f}s {x['nome']}: {', '.join(x['onde'])}"})
            if areas and not cobertos:
                ok.append(f"{len(areas)} textos dentro da zona segura do Reels")
            ts = [a["t"] for a in esperado.get("areas_texto") or []][:4]
            ts += [p["duracao"] * (k + 0.5) / (8 - len(ts)) for k in range(8 - len(ts))]
            f = zona.folha(arq, arq.parent / f"{arq.stem}_qc_zona_segura.jpg", sorted(ts), z)
            res["folha_zona_segura"] = str(f) if f else None
    folha = folha_resultado(arq, arq.parent / f"{arq.stem}_qc_folha.jpg")
    res.update({"aprovado_tecnico": not any(x["grav"] == "alta" for x in problemas) and
                not any(x["grav"] == "media" for x in problemas), "ok": ok, "problemas": problemas,
                "folha_contato": str(folha)})
    salvar_json(arq.parent / f"{arq.stem}_qc.json", res)
    return res


# ----------------------------------------------------------------------------- emendas
def _quadros_cinza(arq: Path, largura: int = 48) -> tuple[np.ndarray, float]:
    """Todos os quadros em cinza, bem pequenos (uint8; ~4 KB por quadro). Retorna (quadros, fps)."""
    p = probe(arq)
    v = p["video"]
    h = max(2, int(round(v["h"] * largura / v["w"] / 2)) * 2)
    cp = run(["ffmpeg", "-v", "error", "-i", arq, "-vf", f"scale={largura}:{h},format=gray", "-f", "rawvideo", "-"],
             quiet=True, texto=False)
    q = np.frombuffer(cp.stdout, np.uint8)
    n = len(q) // (largura * h)
    return q[: n * largura * h].reshape(n, h, largura), float(v["fps"] or 30)


def piscadas(quadros: np.ndarray, fps: float, cortes: list[float] | None = None) -> list[dict]:
    """Quadro solto: diferente dos dois vizinhos, que sao parecidos entre si (flash, quadro preto, 'pop').

    Pega o defeito de 1 quadro que a folha de contato nao mostra: um quadro preto ou de outro plano numa emenda.
    """
    if len(quadros) < 3:
        return []
    def dif(a: int, b: int) -> np.ndarray:  # media |quadro[k+a] - quadro[k+b]| para k = 0..n-3, em blocos
        n, out = len(quadros) - 2, []
        for s in range(0, n, 2000):
            e = min(n, s + 2000)
            out.append(np.abs(quadros[s + a:e + a].astype(np.int16) - quadros[s + b:e + b]).mean(axis=(1, 2)))
        return np.concatenate(out)
    luz = quadros.mean(axis=(1, 2))
    d1, d2, d0 = dif(1, 0), dif(1, 2), dif(2, 0)  # f vs f-1, f vs f+1, f-1 vs f+1
    base = float(np.median(d1)) + 1.0
    cortes = cortes or []
    out = []
    for k in np.where((np.minimum(d1, d2) > max(12.0, 4 * base)) & (d0 < 0.35 * np.minimum(d1, d2)))[0]:
        f = int(k) + 1
        t = f / fps
        tipo = "quadro preto" if luz[f] < 18 and min(luz[f - 1], luz[f + 1]) > 40 else (
            "flash claro" if luz[f] > max(luz[f - 1], luz[f + 1]) + 60 else "quadro solto")
        perto = [c for c in cortes if abs(c - t) <= 2.5 / fps]
        out.append({"t": round(t, 3), "quadro": f, "tipo": tipo, "na_emenda": bool(perto)})
    return out


def tiras_emendas(arq: Path, cortes: list[float], destino: Path, lado: int = 3, largura: int = 120,
                  max_cortes: int = 120, por_pagina: int = 15) -> list[Path]:
    """Uma linha por emenda: `lado` quadros antes e depois do corte (o corte e a linha vermelha do meio).

    Paginas de `por_pagina` emendas: destino_01.jpg, destino_02.jpg... (uma imagem gigante fica ilegivel).
    """
    from .analyzer import _imwrite
    p = probe(arq)
    v = p.get("video")
    if not v or not cortes:
        return []
    fps = float(v["fps"] or 30)
    h = int(round(v["h"] * largura / v["w"]))
    linhas = []
    for c in cortes[:max_cortes]:
        ini = max(0.0, c - lado / fps)
        cp = run(["ffmpeg", "-v", "error", "-ss", f"{ini:.3f}", "-i", arq, "-frames:v", str(2 * lado),
                  "-vf", f"scale={largura}:{h},format=bgr24", "-f", "rawvideo", "-"], quiet=True, texto=False)
        q = np.frombuffer(cp.stdout, np.uint8)
        n = len(q) // (largura * h * 3)
        fr = list(q[: n * largura * h * 3].reshape(n, h, largura, 3)) + [np.zeros((h, largura, 3), np.uint8)] * (2 * lado - n)
        fr = [f.copy() for f in fr]
        cv2.putText(fr[0], f"{c:.2f}s", (3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
        meio = np.full((h, 3, 3), (0, 0, 255), np.uint8)  # linha vermelha = o corte
        linhas.append(np.hstack(fr[:lado] + [meio] + fr[lado:]))
    destino.parent.mkdir(parents=True, exist_ok=True)
    paginas = []
    for k in range(0, len(linhas), por_pagina):
        pag = destino.with_name(f"{destino.stem}_{k // por_pagina + 1:02d}{destino.suffix}")
        _imwrite(pag, np.vstack(linhas[k:k + por_pagina]))
        paginas.append(pag)
    return paginas


# ----------------------------------------------------------------------------- legendas
def _ler_srt(srt: Path) -> list[dict]:
    blocos = []
    for bl in Path(srt).read_text(encoding="utf-8-sig").replace("\r", "").split("\n\n"):
        ls = [x for x in bl.strip().split("\n") if x.strip()]
        if len(ls) >= 2 and "-->" in ls[1]:
            def seg(x):
                h, m, s = x.strip().replace(",", ".").split(":")
                return int(h) * 3600 + int(m) * 60 + float(s)
            a, b = ls[1].split("-->")
            blocos.append({"i": seg(a), "f": seg(b), "texto": " ".join(ls[2:])})
    return blocos


_DET: dict = {}


def _boca_e_queixo(img: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Retangulos (x0, y0, x1, y1) da boca ate o queixo de cada rosto (YuNet, cantos da boca)."""
    from .analyzer import _modelo_ascii
    h, w = img.shape[:2]
    if "det" not in _DET:
        modelo = _modelo_ascii()
        if modelo is None:
            return []
        _DET["det"] = cv2.FaceDetectorYN.create(str(modelo), "", (w, h), 0.75, 0.3, 50)
    det = _DET["det"]
    det.setInputSize((w, h))
    _, dd = det.detect(img)
    out = []
    maior = max((float(d[2] * d[3]) for d in dd), default=0.0) if dd is not None else 0.0
    for d in (dd if dd is not None else []):
        if d[2] * d[3] < 0.4 * maior:  # tatuagem, cracha, foto na parede, gente ao fundo
            continue
        x, y, fw, fh = (float(v) for v in d[:4])
        boca_y = min(float(d[11]), float(d[13]))
        out.append((int(x), int(boca_y - 0.06 * fh), int(x + fw), int(y + fh * 1.08)))
    return out


def _luminancia(cinza: float) -> float:
    c = cinza / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def checar_legendas(arq: Path, srt: Path, cfg_leg: dict | None = None, max_amostras: int = 80) -> dict:
    """Legenda sobre a boca/queixo (pior no 1o segundo) e contraste da legenda branca com o fundo.

    A posicao da legenda vem da mesma geometria que subtitles.gerar usa; o texto e branco com contorno escuro.
    """
    from .subtitles import area_legenda
    p = probe(arq)
    v = p.get("video")
    blocos = _ler_srt(srt) if srt and Path(srt).exists() else []
    res = {"amostras": 0, "sobre_boca": [], "baixo_contraste": []}
    if not v or not blocos:
        return res
    W, H = v["w"], v["h"]
    passo = max(1, len(blocos) // max_amostras)
    caps = bool((cfg_leg or {}).get("maiusculas"))
    for b in blocos[::passo] + ([blocos[0]] if passo > 1 else []):
        t = b["i"] + min(0.3, (b["f"] - b["i"]) / 2)
        cp = run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", arq, "-frames:v", "1", "-f", "image2pipe",
                  "-vcodec", "png", "-"], quiet=True, texto=False)
        img = cv2.imdecode(np.frombuffer(cp.stdout, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        res["amostras"] += 1
        x0, y0, x1, y1 = area_legenda(W, H, b["texto"].upper() if caps else b["texto"])
        for bx0, by0, bx1, by1 in _boca_e_queixo(img):
            if min(x1, bx1) - max(x0, bx0) > 0 and min(y1, by1) - max(y0, by0) > 0.15 * (by1 - by0):
                res["sobre_boca"].append({"t": round(t, 2), "texto": b["texto"], "primeiro_segundo": t < 1.0})
                break
        faixa = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        # o texto (branco) e o contorno (escuro) sao a minoria da faixa: a mediana e o fundo
        if faixa.size > 50:
            razao = 1.05 / (_luminancia(float(np.median(faixa))) + 0.05)
            if razao < 3.0:
                res["baixo_contraste"].append({"t": round(t, 2), "texto": b["texto"], "razao": round(razao, 2)})
    return res


def inspecionar_plano(edl: dict, cfg: dict) -> dict:
    """QC do PLANO (EDL), antes de renderizar.

    Checa o que so existe na montagem e some no arquivo final: duracao de cada plano contra os
    limites do perfil e variacao do ritmo ao longo do filme. Guias de edicao sao
    diretos nisso: "ritmo constante cansa, rapido ou lento" - o que vale e a variacao.
    """
    problemas, ok = [], []
    clipes = [c for c in edl.get("clipes", []) if c.get("tipo") != "cartela"]
    duracoes = [float(c["duracao"]) for c in clipes if c.get("duracao")]
    res: dict = {"n_clipes": len(clipes)}
    if not duracoes:
        return {**res, "ok": ok, "problemas": problemas, "aprovado_plano": True}

    ritmo = cfg.get("ritmo", {})
    pmin, pmax = ritmo.get("plano_min"), ritmo.get("plano_max")
    if pmin is not None:
        curtos = [c["id"] for c, d in zip(clipes, duracoes) if d < pmin - 0.05]
        if curtos:
            problemas.append({"grav": "baixa", "item": "plano mais curto que o perfil",
                              "detalhe": f"{len(curtos)} clipe(s) < {pmin}s: {', '.join(curtos[:8])}"})
    if pmax is not None:
        longos = [c["id"] for c, d in zip(clipes, duracoes) if d > pmax + 0.05]
        if longos:
            problemas.append({"grav": "media", "item": "plano mais longo que o perfil",
                              "detalhe": f"{len(longos)} clipe(s) > {pmax}s: {', '.join(longos[:8])}"})
    if pmin is not None and pmax is not None and not any(
            p["item"].startswith("plano mais") for p in problemas):
        ok.append(f"todos os planos entre {pmin}s e {pmax}s")

    media = float(np.mean(duracoes))
    variacao = float(np.std(duracoes)) / media if media else 0.0
    res.update({"duracao_media": round(media, 3), "variacao_ritmo": round(variacao, 3)})
    minimo = float(cfg.get("qc", {}).get("variacao_ritmo_min", 0.15))
    if len(duracoes) >= 6 and variacao < minimo:
        problemas.append({"grav": "baixa", "item": "ritmo sem variacao",
                          "detalhe": f"desvio relativo {variacao:.2f} < {minimo} - planos quase todos "
                                     f"com {media:.1f}s; o filme tende a cansar"})
    elif len(duracoes) >= 6:
        ok.append(f"ritmo varia (desvio relativo {variacao:.2f}, media {media:.1f}s)")

    res.update({"aprovado_plano": not any(x["grav"] in ("alta", "media") for x in problemas),
                "ok": ok, "problemas": problemas})
    return res
