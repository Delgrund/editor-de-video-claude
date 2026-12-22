"""SINCRONIZAR CAMERAS E GRAVADOR pelo som (cerimonia, entrevista com duas cameras, gravador externo).

1. Grosso: correlaciona a "batida" do som (variacao de energia) dos arquivos inteiros -> acha o encaixe a ~10 ms.
2. Fino: em varias janelas, correlacao com fase (GCC-PHAT) a menos de 1 ms. As janelas tambem mostram se o relogio de
   um aparelho anda mais rapido que o do outro (deriva) e se o encaixe e de verdade: sem acordo entre elas, o arquivo
   sai como NAO SINCRONIZADO em vez de um palpite.

Convencao: t_referencia = t_arquivo * (1 + deriva) + deslocamento.
Saidas em 03_render/sincronia/vNNN/: sincronia.json, uma copia de cada camera com o melhor som ja alinhado (imagem
copiada sem recompressao) e uma previa lado a lado para conferir. Os originais nao mudam.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve

from .common import garantir_nao_original, log, probe, proxima_versao, run, salvar_json
from .limpeza import ler_audio

SR = 16000
PASSO = 160          # 10 ms
ACORDO = 0.004       # janelas que concordam dentro de 4 ms
# Calibrado em 28 arquivos reais de dois iPhones na mesma sessao (18 com trecho em comum, 10 sem):
# encaixe certo tem pico >= 1,45x o segundo (ou janelas em acordo total); falso nunca passou de 1,20x nem de 50%.
MIN_DESTAQUE = 1.35
MIN_ACORDO = 0.6


def _batida(y: np.ndarray) -> np.ndarray:
    """Subidas de energia em 4 faixas, a 100 Hz: resiste a microfone e distancia diferentes."""
    n = len(y) // PASSO
    q = y[: n * PASSO].reshape(n, PASSO)
    f = np.abs(np.fft.rfft(q * np.hanning(PASSO), axis=1))
    faixas = np.stack([f[:, a:b].mean(axis=1) for a, b in ((2, 6), (6, 12), (12, 24), (24, 60))])
    d = np.maximum(0, np.diff(np.log(faixas + 1e-4), axis=1, prepend=0))
    d[:, 0] = 0
    s = d.sum(axis=0)
    s = np.minimum(s, np.percentile(s, 99.5))
    return (s - s.mean()) / (s.std() + 1e-9)


def _grosso(ref: np.ndarray, out: np.ndarray, quantos: int = 5) -> list[tuple[float, float]]:
    """Melhores deslocamentos candidatos (s) e quanto cada pico se destaca do proximo."""
    a, b = _batida(ref), _batida(out)
    c = fftconvolve(a, b[::-1])
    lag = np.arange(len(c)) - (len(b) - 1)
    comum = np.minimum(len(a), lag + len(b)) - np.maximum(0, lag)
    minimo = min(300, 0.5 * min(len(a), len(b)))  # 3 s em comum
    nota = np.where(comum >= minimo, c / np.sqrt(np.maximum(comum, 1)), -np.inf)
    cand = []
    for _ in range(quantos):
        k = int(np.argmax(nota))
        if not np.isfinite(nota[k]):
            break
        cand.append((float(lag[k] * PASSO / SR), float(nota[k])))
        nota[max(0, k - 50):k + 51] = -np.inf
    if len(cand) == 1:
        return [(cand[0][0], 9.0)]
    return [(b, n / max(m, 1e-9)) for (b, n), (_, m) in zip(cand, cand[1:])]


def _fino(x: np.ndarray, y: np.ndarray, folga: float) -> tuple[float, float]:
    """Atraso de x em relacao a y (s) e nitidez do pico, so dentro de +-folga."""
    n = 2 * len(x)
    X = np.fft.rfft(x * np.hanning(len(x)), n) * np.conj(np.fft.rfft(y * np.hanning(len(y)), n))
    fr = np.fft.rfftfreq(n, 1 / SR)
    X = np.where((fr > 100) & (fr < 6000), X / (np.abs(X) + 1e-9), 0)
    c = np.fft.irfft(X, n)
    m = int(folga * SR)
    c = np.concatenate([c[-m:], c[: m + 1]])
    k = int(np.argmax(c))
    d = 0.0
    if 0 < k < len(c) - 1:
        den = c[k - 1] - 2 * c[k] + c[k + 1]
        d = 0.5 * (c[k - 1] - c[k + 1]) / den if den else 0.0
    return (k + d - m) / SR, float(c[k] / (np.sqrt(np.mean(c ** 2)) + 1e-12))


def _ajustar(ref: np.ndarray, out: np.ndarray, b0: float, janela: float = 6.0, n: int = 24) -> dict:
    ini, fim = max(0.0, -b0), min(len(out) / SR, len(ref) / SR - b0)  # trecho comum, no tempo do arquivo
    j = min(janela, (fim - ini) * 0.9)
    if j < 1.0:
        return {"acordo": 0.0}
    pts = []
    for t in np.linspace(ini, max(ini, fim - j), max(4, min(n, int((fim - ini) / j * 2)))):
        a, b, m = int((t + b0) * SR), int(t * SR), int(j * SR)
        x, y = ref[max(0, a):max(0, a) + m], out[b:b + m]
        k = min(len(x), len(y))
        if k < SR or np.abs(y[:k]).max() < 1e-4 or np.abs(x[:k]).max() < 1e-4:
            continue
        d, nit = _fino(x[:k], y[:k], 0.25)
        pts.append((t + j / 2, b0 + d, nit))
    if len(pts) < 3:
        return {"acordo": 0.0}
    P = np.array(pts)
    melhor, vao = None, P[-1, 0] - P[0, 0]
    for i in range(len(P)):  # reta com mais janelas de acordo; deriva real de aparelho fica abaixo de 200 ppm
        for k in range(i, len(P)):
            dt = P[k, 0] - P[i, 0]
            m = 0.0 if dt < max(30.0, 0.3 * vao) else (P[k, 1] - P[i, 1]) / dt
            if abs(m) > 2e-4:
                continue
            ok = np.abs(P[:, 1] - (P[i, 1] + m * (P[:, 0] - P[i, 0]))) < ACORDO
            if melhor is None or ok.sum() > melhor.sum():
                melhor = ok
    Q = P[melhor]
    longo = len(Q) >= 5 and Q[-1, 0] - Q[0, 0] > 60
    m, b = np.polyfit(Q[:, 0], Q[:, 1], 1) if longo else (0.0, float(np.median(Q[:, 1])))
    if abs(m) * (Q[-1, 0] - Q[0, 0]) < 0.003:  # menor que o erro da medida: nao inventar deriva
        m, b = 0.0, float(np.median(Q[:, 1]))
    res = Q[:, 1] - (m * Q[:, 0] + b)
    return {"deslocamento": float(b), "deriva": float(m), "acordo": float(melhor.mean()), "janelas": len(P),
            "erro_ms": round(float(np.std(res)) * 1000, 2), "comum_s": round(float(fim - ini), 1)}


def alinhar(ref: np.ndarray, out: np.ndarray) -> dict:
    """Deslocamento e deriva de `out` em relacao a `ref` (audios mono a 16 kHz)."""
    melhor = {"acordo": 0.0, "destaque": 0.0}
    for k, (b, destaque) in enumerate(_grosso(ref, out)):
        r = {"destaque": destaque if k == 0 else 0.0, **_ajustar(ref, out, b)}
        n = r["acordo"] * r.get("janelas", 0)
        if k == 0 and destaque >= MIN_DESTAQUE and (r["acordo"] < MIN_ACORDO or abs(r.get("deslocamento", 1e9) - b) > 0.06):
            # encaixe claro, mas a cena se mexe (cada pessoa a uma distancia) e as janelas variam: fica o encaixe grosso
            r = {**r, "deslocamento": b, "deriva": 0.0, "erro_ms": 10.0}
        if k == 0 and destaque >= MIN_DESTAQUE or (r["acordo"] >= MIN_ACORDO and n >= (3 if k == 0 else 6)):
            return {"sincronizado": True, **_redondo(r)}
        if r["acordo"] > melhor["acordo"]:
            melhor = r
    return {"sincronizado": False, **_redondo(melhor)}


def _redondo(r: dict) -> dict:
    return {k: (round(v, 7) if isinstance(v, float) else v) for k, v in r.items()}


# ----------------------------------------------------------------------------- saidas
def _com_som(cam: Path, sc: dict, som: Path, sa: dict, destino: Path) -> None:
    """Copia da camera (video sem recomprimir) com o som do melhor aparelho no lugar do dela."""
    ini = (sc["deslocamento"] - sa["deslocamento"]) / (1 + sa["deriva"])
    ritmo = (1 + sc["deriva"]) / (1 + sa["deriva"])
    dur = probe(cam)["video"]["duracao"] or probe(cam)["duracao"]
    af = ["aresample=48000"]
    if abs(ritmo - 1) * dur > 0.005:  # corrige o relogio (inaudivel: milesimos de semitom)
        af = [f"aresample=192000,asetrate={round(192000 * ritmo)},aresample=48000"]
    if ini < 0:
        af.append(f"adelay={-ini * 1000:.2f}:all=1")
    af += ["apad", f"atrim=0:{dur:.4f}"]
    run(["ffmpeg", "-i", cam, "-ss", f"{max(0.0, ini):.5f}", "-i", som, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
         "-af", ",".join(af), "-c:a", "pcm_s24le", destino], desc=f"Som alinhado em {cam.name}")


def _previa(videos: list[tuple[Path, dict]], destino: Path, dur: float = 12.0) -> Path | None:
    """Lado a lado no trecho em que todas gravam. O som vem da primeira."""
    ini = max(s["deslocamento"] for _, s in videos)
    fim = min(s["deslocamento"] + probe(v)["duracao"] * (1 + s["deriva"]) for v, s in videos)
    if fim - ini < 1:
        return None
    t = ini + max(0.0, (fim - ini - dur) / 2)
    cmd, fl = ["ffmpeg"], []
    for k, (v, s) in enumerate(videos):
        cmd += ["-ss", f"{(t - s['deslocamento']) / (1 + s['deriva']):.4f}", "-t", f"{min(dur, fim - t):.3f}", "-i", v]
        fl.append(f"[{k}:v:0]fps=30,scale=-2:480,setsar=1,format=yuv420p[v{k}]")
    junta = "".join(f"[v{k}]" for k in range(len(videos))) + f"hstack=inputs={len(videos)}[v]"
    run(cmd + ["-filter_complex", ";".join(fl + [junta]), "-map", "[v]", "-map", "0:a:0", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "22", "-c:a", "aac", "-shortest", destino], desc="Previa lado a lado")
    return destino


def sincronizar(referencia: Path, outros: list[Path], proj: Path, som_de: Path | None = None) -> dict:
    referencia = Path(referencia).resolve()
    outros = [Path(o).resolve() for o in outros]
    todos = [referencia] + outros
    info = {a: probe(a) for a in todos}
    if sem := [a.name for a in todos if not info[a].get("audio")]:
        raise ValueError(f"Sem audio, nao ha como sincronizar: {', '.join(sem)}")
    base = proj / "03_render" / "sincronia"
    pasta = base / proxima_versao(base)
    garantir_nao_original(pasta, todos + [a.parent for a in todos])
    y = ler_audio(referencia)
    res: dict[Path, dict] = {referencia: {"sincronizado": True, "deslocamento": 0.0, "deriva": 0.0, "acordo": 1.0}}
    for o in outros:
        res[o] = alinhar(y, ler_audio(o))
        r = res[o]
        log(f"{o.name}: " + (f"comeca em {r['deslocamento']:+.3f} s da referencia (margem de {r['erro_ms']} ms)"
                             if r["sincronizado"] else "NAO SINCRONIZADO: nenhum trecho em comum reconhecido"))
    ok = [a for a in todos if res[a]["sincronizado"]]
    if som_de:
        som = Path(som_de).resolve()
        if som not in res:
            raise ValueError("--audio-de precisa ser a referencia ou um dos --outros")
        if not res[som]["sincronizado"]:
            raise ValueError(f"{som.name} nao sincronizou; o som dele nao pode ser usado nas outras cameras")
    else:
        som = next((a for a in ok if not info[a].get("video")), referencia)
    pasta.mkdir(parents=True)
    arquivos = []
    cams = [a for a in ok if info[a].get("video")]
    if len(ok) > 1:
        for k, c in enumerate(cams, 1):
            if c != som:
                d = pasta / f"{k:02d}_{re.sub(r'[^A-Za-z0-9_-]+', '_', c.stem)}_som_alinhado.mov"
                _com_som(c, res[c], som, res[som], d)
                arquivos.append(str(d))
    previas = []  # uma por camera, contra a primeira: nem sempre ha um trecho em que todas gravam
    for k, c in enumerate(cams[1:], 2):
        if pv := _previa([(cams[0], res[cams[0]]), (c, res[c])], pasta / f"previa_{k:02d}_lado_a_lado.mp4"):
            previas.append(str(pv))
    out = {"pasta": str(pasta), "referencia": str(referencia), "som_de": str(som),
           "regra": "t_referencia = t_arquivo * (1 + deriva) + deslocamento",
           "arquivos": [{"arquivo": str(a), **res[a]} for a in todos], "com_som_alinhado": arquivos,
           "previas": previas, "nao_sincronizados": [a.name for a in todos if a not in ok]}
    salvar_json(pasta / "sincronia.json", out)
    return out
