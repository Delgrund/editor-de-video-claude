"""Gera materiais de teste sinteticos e reproduziveis (nao usam material de clientes).

- trilha_teste_104bpm.wav : musica sintetica 104 BPM, 4/4, com intro suave (para testar beat sync)
- sync_flash_bip.mp4      : 10 flashes brancos com bip simultaneo (para medir sincronia A/V)
- clipes sinteticos       : clipe normal, desfocado, escuro, com dominante azul, e duplicado
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from editor.common import run  # noqa: E402

SR = 48000


def trilha(destino: Path, bpm: float = 104.0, dur: float = 70.0, seed: int = 3) -> Path:
    rng = np.random.default_rng(seed)
    n = int(SR * dur)
    t = np.arange(n) / SR
    y = np.zeros(n)
    beat = 60.0 / bpm
    # progressao I-V-vi-IV em Do (frequencias das triades)
    acordes = [(261.63, 329.63, 392.0), (196.0, 246.94, 293.66), (220.0, 261.63, 329.63), (174.61, 220.0, 261.63)]
    compasso = 4 * beat
    for k in range(int(dur / compasso) + 1):
        a = acordes[k % 4]
        s, e = int(k * compasso * SR), min(n, int((k + 1) * compasso * SR))
        if s >= n:
            break
        tt = t[s:e] - t[s]
        env = np.minimum(1, tt / 0.3) * np.exp(-tt / 6)
        pad = sum(np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(4 * np.pi * f * tt) for f in a) / 3
        y[s:e] += 0.18 * env * pad
        # arpejo dedilhado em colcheias
        for j in range(8):
            ps = s + int(j * beat / 2 * SR)
            pe = min(n, ps + int(0.4 * SR))
            if ps >= n:
                break
            f = a[j % 3] * (2 if j % 4 == 3 else 1)
            tp = t[ps:pe] - t[ps]
            y[ps:pe] += 0.10 * np.exp(-tp * 9) * np.sin(2 * np.pi * f * tp) * (1 if t[ps] > 4 * compasso / 2 else 0.5)
    intro = 2 * compasso  # bateria entra depois de 2 compassos
    nb = int(dur / beat)
    for b in range(nb):
        tb = b * beat
        if tb < intro:
            continue
        s = int(tb * SR)
        e = min(n, s + int(0.25 * SR))
        tt = t[s:e] - t[s]
        kick = np.sin(2 * np.pi * (50 + 90 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 14)
        y[s:e] += 0.55 * kick
        if b % 4 in (1, 3):  # palma no 2 e 4
            e2 = min(n, s + int(0.15 * SR))
            y[s:e2] += 0.22 * rng.standard_normal(e2 - s) * np.exp(-(t[s:e2] - t[s]) * 30)
        hs = int((tb + beat / 2) * SR)  # chimbal no contratempo
        he = min(n, hs + int(0.05 * SR))
        if hs < n:
            y[hs:he] += 0.07 * rng.standard_normal(he - hs) * np.exp(-(t[hs:he] - t[hs]) * 80)
    y = y / np.abs(y).max() * 0.85
    st = np.stack([y, np.roll(y, 120)], axis=1)
    destino.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(destino), st, SR, subtype="PCM_16")
    return destino


def sync_flash_bip(destino: Path, fps: int = 30, dur: int = 10) -> Path:
    """Flash branco de 2 quadros a cada 1 s + bip de 1 kHz de 60 ms no mesmo instante (inicio em 0.5 s)."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    v = (f"color=c=0x202020:s=1080x1920:r={fps}:d={dur},format=yuv420p,"
         f"geq=lum='if(lt(mod(T-0.5+10,1),{2 / fps - 0.001}),235,40)':cb=128:cr=128")
    a = f"aevalsrc='if(lt(mod(t-0.5+10,1),0.06),0.6*sin(2*PI*1000*t),0)':s=48000:d={dur}"
    run(["ffmpeg", "-f", "lavfi", "-i", v, "-f", "lavfi", "-i", a, "-c:v", "libx264", "-crf", "18",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", destino])
    return destino


def clipes_sinteticos(pasta: Path) -> list[Path]:
    pasta.mkdir(parents=True, exist_ok=True)
    base = "testsrc2=s=1920x1080:r=30:d=5"
    defs = {
        "normal.mp4": "format=yuv420p",
        "desfocado.mp4": "boxblur=12:2,format=yuv420p",
        "escuro.mp4": "eq=brightness=-0.35:gamma=0.6,format=yuv420p",
        "azulado.mp4": "colorchannelmixer=rr=0.75:bb=1.25,format=yuv420p",
        "tremido.mp4": "crop=1600:900:x='160+70*sin(t*13)+30*sin(t*31)':y='90+45*sin(t*17)',scale=1920:1080,format=yuv420p",
    }
    out = []
    # camera na mao: imagem estatica com tremor (2-5 Hz) - simula tripe ausente
    quadro = pasta / "_quadro.png"
    run(["ffmpeg", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:d=1", "-frames:v", "1", quadro])
    p = pasta / "tremido.mp4"
    run(["ffmpeg", "-loop", "1", "-framerate", "30", "-t", "5", "-i", quadro, "-f", "lavfi", "-i", "sine=f=330:d=5",
         "-vf", defs.pop("tremido.mp4"), "-c:v", "libx264", "-crf", "20", "-c:a", "aac", "-shortest", p])
    quadro.unlink()
    out.append(p)
    for nome, vf in defs.items():
        p = pasta / nome
        run(["ffmpeg", "-f", "lavfi", "-i", base, "-f", "lavfi", "-i", "sine=f=330:d=5", "-vf", vf,
             "-c:v", "libx264", "-crf", "20", "-c:a", "aac", "-shortest", p])
        out.append(p)
    return out


if __name__ == "__main__":
    dest = Path(sys.argv[1] if len(sys.argv) > 1 else Path.home() / "Videos" / "Edicao_Projetos" / "_testes")
    print(trilha(dest / "trilha" / "trilha_teste_104bpm.wav"))
    print(sync_flash_bip(dest / "sync" / "sync_flash_bip.mp4"))
    print(clipes_sinteticos(dest / "sinteticos"))
