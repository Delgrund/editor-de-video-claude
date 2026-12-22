"""BEAT SYNC + AUDIO MASTERING + TRANSCRICAO.

- analisar_musica: tempo, batidas, tempos fortes (downbeats), energia, melhor trecho para a duracao alvo.
- cadeia_voz: limpeza de voz (passa-alta, reducao de ruido, de-esser, compressao).
- transcrever: faster-whisper local com timestamps por palavra.
"""
from __future__ import annotations

import functools
from pathlib import Path

import numpy as np

from .common import MODELOS, ler_json, log, salvar_json


# ----------------------------------------------------------------------------- musica / batidas
def analisar_musica(arquivo: Path, cache_dir: Path) -> dict:
    import librosa

    cache = cache_dir / f"musica_{Path(arquivo).stem}.json"
    c = ler_json(cache)
    if c and c.get("mtime") == int(Path(arquivo).stat().st_mtime):
        return c
    log(f"Analisando musica: {Path(arquivo).name}")
    y, sr = librosa.load(str(arquivo), sr=22050, mono=True)
    dur = len(y) / sr
    onset = librosa.onset.onset_strength(y=y, sr=sr)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset, sr=sr, units="frames")
    tempo = float(np.atleast_1d(tempo)[0])
    bt = librosa.frames_to_time(beats, sr=sr)
    forca = onset[np.clip(beats, 0, len(onset) - 1)] if len(beats) else np.array([])
    # fase do compasso 4/4 com maior soma de ataques = tempo forte
    fase = int(np.argmax([forca[i::4].sum() if len(forca) else 0 for i in range(4)])) if len(forca) >= 8 else 0
    downbeats = bt[fase::4]
    rms = librosa.feature.rms(y=y)[0]
    rms_t = librosa.frames_to_time(np.arange(len(rms)), sr=sr)
    energia = np.interp(bt, rms_t, rms) if len(bt) else np.array([])
    res = {"arquivo": str(arquivo), "mtime": int(Path(arquivo).stat().st_mtime), "duracao": round(dur, 3),
           "bpm": round(tempo, 2), "batidas": [round(float(x), 3) for x in bt],
           "tempos_fortes": [round(float(x), 3) for x in downbeats],
           "energia": [round(float(x), 5) for x in energia],
           "rms_t": [round(float(x), 2) for x in rms_t[::20]], "rms": [round(float(x), 5) for x in rms[::20]]}
    salvar_json(cache, res)
    return res


def escolher_trecho(mus: dict, dur: float, modo: str = "energia") -> float:
    """Inicio (s) do trecho da musica que sera usado. 'inicio' = desde o comeco; 'energia' = trecho mais forte."""
    fortes = [t for t in mus["tempos_fortes"] if t + dur <= mus["duracao"]]
    if not fortes or modo == "inicio":
        return float(fortes[0]) if fortes and fortes[0] < 2.0 else 0.0
    rt, rv = np.array(mus["rms_t"]), np.array(mus["rms"])
    melhor, best = fortes[0], -1.0
    for s in fortes:
        w = (rt >= s) & (rt <= s + dur)
        if w.sum() < 2:
            continue
        # energia media + bonus de comecar forte (gancho)
        e = float(rv[w].mean()) + 0.5 * float(rv[w][: max(1, w.sum() // 8)].mean())
        if e > best:
            best, melhor = e, s
    return float(melhor)


def grade_de_cortes(mus: dict, inicio: float, dur: float, plano_medio: float, abertura_rapida: bool) -> list[float]:
    """Pontos de corte (tempo da timeline) alinhados as batidas, com intervalo medio proximo de plano_medio."""
    bts = [b - inicio for b in mus["batidas"] if inicio <= b <= inicio + dur + 0.01]
    if len(bts) < 4:
        return []
    periodo = 60.0 / mus["bpm"] if mus["bpm"] else 0.5
    n = max(1, round(plano_medio / periodo))
    # preferir multiplos musicais (1, 2, 4, 8 batidas)
    n = min((1, 2, 4, 8), key=lambda k: abs(k - n))
    passo_ini = max(1, n // 2) if abertura_rapida else n
    cortes, i = [], 0
    while i < len(bts):
        cortes.append(bts[i])
        i += passo_ini if len(cortes) <= 3 else n
    pontos = [round(c, 3) for c in cortes if 0.3 < c < dur - 0.3]
    return [0.0] + pontos + [round(dur, 3)]  # fronteiras dos planos na timeline


# ----------------------------------------------------------------------------- voz
def cadeia_voz(nivel: str = "leve") -> str:
    """Filtro FFmpeg para inteligibilidade de voz. nivel: nenhum | leve | forte."""
    if nivel == "nenhum":
        return "anull"
    nr = 8 if nivel == "leve" else 18
    return ("highpass=f=80,lowpass=f=14000,"
            f"afftdn=nr={nr}:nf=-40:tn=1,"
            "deesser=i=0.3,"
            "acompressor=threshold=-20dB:ratio=3:attack=8:release=120:makeup=3dB")


# ----------------------------------------------------------------------------- transcricao
@functools.cache
def _modelo(nome: str):
    from faster_whisper import WhisperModel
    import os
    return WhisperModel(nome, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4,
                        download_root=str(MODELOS / "whisper"))


def transcrever(arquivo: Path, modelo: str = "small", idioma: str = "pt", prompt: str | None = None,
                cache: Path | None = None) -> dict:
    if cache and cache.exists():
        return ler_json(cache)
    log(f"Transcrevendo (whisper {modelo}): {Path(arquivo).name}")
    m = _modelo(modelo)
    # decodifica com FFmpeg (16 kHz mono float) - evita incompatibilidades do PyAV e aceita qualquer formato
    import subprocess
    from .common import ffmpeg
    raw = subprocess.run([ffmpeg(), "-nostdin", "-loglevel", "error", "-i", str(arquivo), "-vn", "-ac", "1",
                          "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, dtype=np.float32).copy()
    segs, info = m.transcribe(audio, language=idioma, word_timestamps=True, vad_filter=True,
                              vad_parameters={"min_silence_duration_ms": 400}, initial_prompt=prompt,
                              beam_size=5, condition_on_previous_text=False)
    out = {"idioma": info.language, "duracao": info.duration, "segmentos": []}
    for s in segs:
        out["segmentos"].append({
            "inicio": round(s.start, 3), "fim": round(s.end, 3), "texto": s.text.strip(),
            "palavras": [{"p": w.word.strip(), "i": round(w.start, 3), "f": round(w.end, 3),
                          "prob": round(w.probability, 3)} for w in (s.words or [])],
            "sem_fala": round(s.no_speech_prob, 3)})
    if cache:
        salvar_json(cache, out)
    return out


def palavras(trans: dict, glossario: dict | None = None, prob_min: float = 0.0) -> list[dict]:
    glossario = glossario or {}
    out = []
    for s in trans.get("segmentos", []):
        if s.get("sem_fala", 0) > 0.8:
            continue
        for w in s["palavras"]:
            if w["prob"] < prob_min or not w["p"]:
                continue
            p = w["p"]
            for errado, certo in glossario.items():
                if p.strip(".,!?").lower() == errado.lower():
                    p = p.lower().replace(errado.lower(), certo)
            out.append({"p": p, "i": w["i"], "f": w["f"]})
    return out
