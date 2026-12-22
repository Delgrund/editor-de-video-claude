"""RENDER + EXPORT MANAGER: EDL -> segmentos normalizados -> montagem -> mixagem -> graficos/legendas -> entrega.

Etapas (todas com arquivos intermediarios versionados em 03_render/vNNN/<formato>/):
  1. segmentos: cada clipe vira um MKV (x264 CRF14 + PCM) ja reenquadrado, tonemapeado e corrigido
  2. montagem: concat / xfade (video) e concat / acrossfade (stems de audio)
  3. mixagem: voz tratada + ambiente + musica com ducking -> loudnorm 2 passadas
  4. legendas: transcricao local do stem de voz -> ASS ou faixa RGBA
  5. final: overlays animados + legendas + fades -> MP4 (H.264 High, bt709, faststart)
"""
from __future__ import annotations

import json
import math
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import psutil

from . import audio_tools, color, graphics, seguir, subtitles, zona, zoom
from .analyzer import TONEMAP
from .common import log, nome_formato, parse_formato, probe, run, salvar_json

XFADE = {"dissolver": "fade", "mergulho_preto": "fadeblack", "mergulho_branco": "fadewhite",
         "deslizar": "slideleft", "fade": "fade"}


# ----------------------------------------------------------------------------- desempenho
class Monitor:
    """Amostra CPU/memoria durante a renderizacao (inclui processos ffmpeg filhos)."""

    def __init__(self, intervalo=0.5):
        self.intervalo, self.amostras, self._stop = intervalo, [], threading.Event()

    def __enter__(self):
        self.t0 = time.time()
        psutil.cpu_percent(None)
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()
        return self

    def _loop(self):
        me = psutil.Process()
        while not self._stop.is_set():
            try:
                procs = [me] + me.children(recursive=True)
                rss = sum(p.memory_info().rss for p in procs if p.is_running())
            except psutil.Error:
                rss = 0
            self.amostras.append((psutil.cpu_percent(None), rss, psutil.virtual_memory().percent))
            self._stop.wait(self.intervalo)

    def __exit__(self, *a):
        self._stop.set()
        self.th.join()
        cpu = [s[0] for s in self.amostras] or [0]
        rss = [s[1] for s in self.amostras] or [0]
        self.resumo = {"tempo_s": round(time.time() - self.t0, 1), "cpu_medio_pct": round(sum(cpu) / len(cpu), 1),
                       "cpu_pico_pct": round(max(cpu), 1), "ram_pico_processos_mb": round(max(rss) / 2 ** 20),
                       "ram_sistema_pico_pct": max((s[2] for s in self.amostras), default=0)}


# ----------------------------------------------------------------------------- enquadramento
def _recorte(w: int, h: int, W: int, H: int, cx: float, cy: float, rostos: bool = False) -> tuple | None:
    """Recorte (cw, ch, x, y) da fonte guiado pelo centro de interesse; None se perderia mais de 55% da imagem."""
    A, S = W / H, w / h
    if abs(A - S) < 0.01:
        return w, h, 0, 0
    if S > A:
        cw, ch = int(round(h * A / 2) * 2), h
    else:
        cw, ch = w, int(round(w / A / 2) * 2)
    if (cw * ch) / (w * h) < 0.45:
        return None
    x = int(min(max(cx * w - cw / 2, 0), w - cw))
    # regra dos tercos: com pessoas, o ponto de interesse (rostos) fica no terco superior do quadro
    frac = 0.36 if rostos else 0.45
    y = int(min(max(cy * h - ch * frac, 0), h - ch))
    return cw, ch, x, y


def _reenquadrar(w: int, h: int, W: int, H: int, cx: float, cy: float, rostos: bool = False) -> tuple[str, bool]:
    """Retorna (filtro, usa_fundo_desfocado). Se o recorte perderia imagem demais (ex.: vertical -> 16:9),
    usa enquadramento com fundo desfocado."""
    r = _recorte(w, h, W, H, cx, cy, rostos)
    if r is None:
        return "", True
    crop = "" if r == (w, h, 0, 0) else f"crop={r[0]}:{r[1]}:{r[2]}:{r[3]},"
    return f"{crop}scale={W}:{H}:flags=lanczos", False


def _fundo_desfocado(W: int, H: int) -> str:
    return (f"split=2[fg][bg];[bg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"gblur=sigma=40,eq=brightness=-0.08:saturation=0.85[bgb];"
            f"[fg]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2")


# ----------------------------------------------------------------------------- segmentos
def render_segmento(c: dict, idx: int, W: int, H: int, fps: int, cfg: dict, luma_seq: float, pasta: Path,
                    cauda: float, gfx_dir: Path, lut_nome: str | None) -> dict:
    dur_out = round(c["duracao"] + cauda, 4)
    vid = pasta / f"seg_{idx:03d}.mkv"
    aud = pasta / f"seg_{idx:03d}.wav"
    n_frames = max(1, round(dur_out * fps))
    venc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-frames:v", str(n_frames)]
    if c["tipo"] in ("still", "cartela"):
        if c["tipo"] == "cartela":
            png = gfx_dir / f"cartela_{W}x{H}.png"
            graphics.cartela(W, H, c.get("logo"), c.get("texto"), cfg["graficos"], png)
            src, z = png, 0.03
        else:
            src, z = Path(c["fonte"]), 0.08
        prog = f"(1-on/{n_frames})" if c.get("zoom") == "out" else f"on/{n_frames}"
        vf = (f"scale={W * 3}:{H * 3}:force_original_aspect_ratio=increase,crop={W * 3}:{H * 3},"
              f"zoompan=z='1+{z}*{prog}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={fps},"
              f"setsar=1")
        if c["tipo"] == "still":
            corr = color.correcao_primaria({**c["metricas"], "luma": c["metricas"]["luma"]}, cfg["cor"], luma_seq)
            vf += "," + color.cadeia_cor(corr, cfg["cor"], c["metricas"], lut_nome)
        run(["ffmpeg", "-loop", "1", "-framerate", fps, "-t", dur_out + 0.5, "-i", src, "-vf", vf + ",format=yuv420p",
             *venc, "-an", vid], cwd=pasta)
        run(["ffmpeg", "-f", "lavfi", "-t", dur_out, "-i", "anullsrc=r=48000:cl=stereo", "-c:a", "pcm_s16le", aud])
        return {"video": vid, "audio": aud, "dur": dur_out, "classe": "mudo"}

    p = probe(c["fonte"])
    v = p["video"]
    vel = float(c.get("velocidade", 1.0))
    src_dur = dur_out * vel
    media_dur = p["duracao"]
    ss = float(c["inicio"])
    if ss + src_dur > media_dur - 0.02:
        ss = max(0.0, media_dur - src_dur - 0.02)
    cx, cy, tem_rosto = c.get("cx", 0.5), c.get("cy", 0.5), c.get("metricas", {}).get("rostos", 0) > 0
    refr, desfocar = _reenquadrar(v["w"], v["h"], W, H, cx, cy, rostos=tem_rosto)
    zoom_clipe = None
    # recorte que acompanha a pessoa: "seguir": true (mede agora) ou a trilha pronta (editor/seguir.py)
    tr = c.get("seguir")
    if tr is True:
        tr = seguir.trilha(Path(c["fonte"]), ss, src_dur, W, H, cfg.get("seguir"))
        if tr is None:
            log(f"  seguir ignorado em {c.get('id', idx)}: sem rosto suficiente ou ja no formato")
    if tr:
        refr, desfocar = seguir.filtro(tr, ss, src_dur, v["w"], v["h"], W, H, fps, pasta / f"seg_{idx:03d}_seguir.txt"), False
    if c.get("zoom") and tr:
        log(f"  zoom ignorado em {c.get('id', idx)}: o recorte ja segue a pessoa")
    elif c.get("zoom") and desfocar:
        log(f"  zoom ignorado em {c.get('id', idx)}: clipe com fundo desfocado")
    elif c.get("zoom"):
        cw, ch, x, y = _recorte(v["w"], v["h"], W, H, cx, cy, tem_rosto)
        zoom_clipe = zoom.do_clipe(c["zoom"], dur_out, (cx * v["w"] - x) / cw, (cy * v["h"] - y) / ch,
                                   zoom.teto(v["w"], v["h"], cw, ch, W, H, cfg.get("zoom_maximo")), cfg.get("zoom"))
        if zoom_clipe is None:
            log(f"  zoom ignorado em {c.get('id', idx)}: a fonte nao tem resolucao sobrando")
    partes = []
    if v.get("hdr") and cfg["cor"].get("hdr_tonemap", "auto") != "nao":
        partes.append(TONEMAP)
    else:
        partes.append("format=yuv420p")
    if c.get("estabilizar"):
        # estabilizacao em 2 passadas (vid.stab): detecta movimento e depois suaviza a trajetoria
        trf = f"seg_{idx:03d}.trf"
        est = cfg.get("estabilizacao", {})
        run(["ffmpeg", "-ss", f"{ss:.3f}", "-t", f"{src_dur + 0.3:.3f}", "-i", c["fonte"], "-vf",
             f"format=yuv420p,vidstabdetect=shakiness=6:accuracy=12:result={trf}", "-f", "null", "-"], cwd=pasta)
        partes.append(f"vidstabtransform=input={trf}:smoothing={est.get('suavizacao', 30)}:"
                      f"zoom={est.get('zoom', 0)}:optzoom=1:interpol=bicubic")
    tempo = ([f"setpts=PTS/{vel}"] if vel != 1.0 else []) + [f"fps={fps}"]
    if zoom_clipe:
        # zoom na resolucao da fonte, ja no fps final (conta quadros), e so depois a escala: mantem a nitidez
        partes += [f"crop={cw}:{ch}:{x}:{y}", *tempo, zoom.filtro(zoom_clipe, cw, ch, n_frames),
                   f"scale={W}:{H}:flags=lanczos", "setsar=1"]
    else:
        partes += [_fundo_desfocado(W, H) if desfocar else refr, "setsar=1", *tempo]
    corr = color.correcao_primaria(c["metricas"], cfg["cor"], luma_seq)
    partes.append(color.cadeia_cor(corr, cfg["cor"], c["metricas"], lut_nome))
    partes.append("tpad=stop_mode=clone:stop_duration=1,format=yuv420p")
    vf = ",".join(x for x in partes if x)
    run(["ffmpeg", "-ss", f"{ss:.3f}", "-t", f"{src_dur + 0.3:.3f}", "-i", c["fonte"], "-filter_complex",
         f"[0:v]{vf}[v]", "-map", "[v]", *venc, "-an", vid], cwd=pasta)
    classe = c.get("audio", "mudo")
    mf = cfg["audio"]["micro_fade_ms"] / 1000
    if classe in ("ambiente", "voz") and p.get("audio") and vel == 1.0:
        vol = cfg["audio"]["ambiente_db"] if classe == "ambiente" else cfg["audio"]["voz_db"]
        af = (f"aresample=48000,aformat=channel_layouts=stereo,"
              + (audio_tools.cadeia_voz(cfg["audio"]["reducao_ruido_voz"]) + "," if classe == "voz" else "")
              + f"volume={vol}dB,apad,atrim=0:{dur_out:.4f},afade=t=in:d={mf}:curve=tri,"
              f"afade=t=out:st={max(0, dur_out - mf):.4f}:d={mf}:curve=tri")
        run(["ffmpeg", "-ss", f"{ss:.3f}", "-t", f"{src_dur + 0.3:.3f}", "-i", c["fonte"], "-vn", "-af", af,
             "-c:a", "pcm_s16le", aud])
    else:
        classe = "mudo"
        run(["ffmpeg", "-f", "lavfi", "-t", dur_out, "-i", "anullsrc=r=48000:cl=stereo", "-c:a", "pcm_s16le", aud])
    return {"video": vid, "audio": aud, "dur": dur_out, "classe": classe, "correcao": corr,
            "fundo_desfocado": desfocar, "estabilizado": bool(c.get("estabilizar")), "zoom": zoom_clipe,
            "seguiu": bool(tr)}


# ----------------------------------------------------------------------------- montagem
def _cadeia(n: int, trans: list[dict], durs: list[float], tipo: str) -> tuple[str, str]:
    """Monta cadeia incremental concat/xfade (video) ou concat/acrossfade (audio)."""
    f, cur, tot = [], ("[v0]" if tipo == "v" else "[a0]"), durs[0]
    for i in range(1, n):
        nxt = f"[v{i}]" if tipo == "v" else f"[a{i}]"
        out = f"[{tipo}c{i}]"
        t = trans[i]
        if t["tipo"] in XFADE and t["dur"] > 0:
            d = t["dur"]
            if tipo == "v":
                f.append(f"{cur}{nxt}xfade=transition={XFADE[t['tipo']]}:duration={d:.3f}:offset={tot - d:.4f}{out}")
            else:
                f.append(f"{cur}{nxt}acrossfade=d={d:.3f}:c1=tri:c2=tri{out}")
            tot += durs[i] - d
        else:
            norm = ",settb=AVTB" if tipo == "v" else ""
            f.append(f"{cur}{nxt}concat=n=2:v={1 if tipo == 'v' else 0}:a={0 if tipo == 'v' else 1}{norm}{out}")
            tot += durs[i]
        cur = out
    return ";".join(f), cur


def montar_video(segs: list[dict], trans: list[dict], pasta: Path, fps: int = 30) -> Path:
    out = pasta / "montagem.mkv"
    ins = []
    for s in segs:
        ins += ["-i", s["video"].name]
    if len(segs) == 1:
        shutil.copy(segs[0]["video"], out)
        return out
    fc, last = _cadeia(len(segs), trans, [s["dur"] for s in segs], "v")
    pre = ";".join(f"[{i}:v]fps={fps},settb=AVTB,setpts=PTS-STARTPTS[v{i}]" for i in range(len(segs)))
    fc = pre + ";" + fc
    run(["ffmpeg", *ins, "-filter_complex", fc, "-map", last, "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
         "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", out.name],
        cwd=pasta, desc=f"Montando {len(segs)} clipes")
    return out


def montar_stem(segs: list[dict], trans: list[dict], pasta: Path, classe: str, T: float) -> Path:
    out = pasta / f"clipes_{classe}.wav"
    ins, pre = [], []
    for i, s in enumerate(segs):
        ins += ["-i", s["audio"].name]
        g = "1" if s["classe"] == classe else "0"
        pre.append(f"[{i}:a]volume={g}[a{i}]")
    if len(segs) == 1:
        fc, last = pre[0].replace("[a0]", "[s]"), "[s]"
    else:
        ch, last = _cadeia(len(segs), trans, [s["dur"] for s in segs], "a")
        fc = ";".join(pre) + ";" + ch
    fc += f";{last}apad,atrim=0:{T:.4f}[o]"
    run(["ffmpeg", *ins, "-filter_complex", fc, "-map", "[o]", "-c:a", "pcm_s16le", out.name], cwd=pasta)
    return out


# ----------------------------------------------------------------------------- mixagem
def _corrigir_pico_aac(final: Path, mix_wav: Path, cfg: dict, pasta: Path) -> float | None:
    """O AAC pode estourar um transiente seco (ex.: palma da trilha) em ate ~2 dB acima do WAV ja limitado.
    Mede o true peak do MP4; se passou do alvo, baixa so o ganho necessario e recodifica o audio
    (video copiado sem recodificar). Retorna o ganho aplicado em dB, ou None se nao precisou."""
    from .qc import _ebur128
    alvo = float(cfg["audio"]["true_peak"])
    tp = _ebur128(final).get("true_peak")
    if tp is None or tp <= alvo:
        return None
    ganho = round(alvo - tp - 0.3, 2)
    tmp = final.with_name(final.stem + "_tmp_pico.mp4")
    run(["ffmpeg", "-y", "-i", str(final), "-i", mix_wav.name, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-af", f"volume={ganho}dB", "-c:a", "aac", "-b:a", f"{cfg['exportacao']['audio_kbps']}k", "-ar", "48000",
         "-t", f"{probe(final)['duracao']:.3f}", "-movflags", "+faststart", str(tmp)], cwd=pasta,
        desc=f"Pico do AAC {tp:+.1f} dBTP > {alvo} -> ganho {ganho} dB")
    tmp.replace(final)
    return ganho


def _loudnorm_medir(arq: Path, alvo: float, tp: float) -> dict:
    cp = run(["ffmpeg", "-i", arq, "-af", f"loudnorm=I={alvo}:TP={tp}:LRA=11:print_format=json", "-f", "null", "-"],
             quiet=False)
    txt = cp.stderr
    return json.loads(txt[txt.rfind("{"): txt.rfind("}") + 1])


def _normalizar(pasta: Path, pre: Path, ca: dict) -> tuple[Path, dict]:
    """Loudness em 2 passadas. Mixagem muda (LUFS -inf) passa direto: nao ha o que normalizar."""
    final = pasta / "mix_final.wav"
    m = _loudnorm_medir(pre, ca["lufs"], ca["true_peak"])
    if not math.isfinite(float(m["input_i"])):
        log("AVISO: o material nao tem som e nao ha trilha; o video sai mudo.")
        shutil.copy(pre, final)
        return final, m
    run(["ffmpeg", "-i", pre.name, "-af",
         f"loudnorm=I={ca['lufs']}:TP={ca['true_peak']}:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
         f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,"
         f"aresample=48000", "-c:a", "pcm_s24le", "mix_ln.wav"], cwd=pasta, desc="Normalizando loudness")
    # ajuste fino: mede o resultado e corrige o ganho residual com limitador de pico (alvo exato)
    from .qc import _ebur128
    med = _ebur128(pasta / "mix_ln.wav").get("lufs", ca["lufs"])
    ganho = ca["lufs"] - med
    lim = 10 ** ((ca["true_peak"] - 0.5) / 20)
    run(["ffmpeg", "-i", "mix_ln.wav", "-af", f"volume={ganho:.2f}dB,alimiter=limit={lim:.4f}:attack=3:release=60:level=0,"
         "aresample=48000", "-c:a", "pcm_s24le", final.name], cwd=pasta)
    return final, m


def fim_da_voz(wav: Path, limiar_db: float = -42.0) -> float | None:
    """Ultimo instante com voz no stem (envelope de 10 ms acima do limiar). None se nao houver voz."""
    cp = run(["ffmpeg", "-v", "error", "-i", wav, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], quiet=True, texto=False)
    a = np.frombuffer(cp.stdout, np.float32)
    if a.size < 160:
        return None
    n = a.size // 160
    rms = np.sqrt((a[: n * 160].reshape(n, 160) ** 2).mean(axis=1) + 1e-12)
    acima = np.where(20 * np.log10(rms) > limiar_db)[0]
    return float((acima[-1] + 1) * 0.01) if acima.size else None


def fade_final_audio(T: float, d: float, fim_voz: float | None, minimo: float = 0.15) -> tuple[float, float, bool]:
    """(inicio, duracao, invadiu) do fade de saida do audio sem apagar a ultima palavra.

    O fade comeca depois do fim da voz (+50 ms). Se nao sobra tempo nem para `minimo`, faz o fade minimo
    e avisa (invadiu=True): a montagem deixou a ultima palavra colada no fim e precisa de respiro.
    """
    st = T - d
    if fim_voz is not None and fim_voz + 0.05 > st:
        st = fim_voz + 0.05
    if T - st < minimo:
        return round(T - minimo, 3), minimo, True
    return round(st, 3), round(T - st, 3), False


def mixar(edl: dict, segs, trans, pasta: Path, cfg: dict, T: float) -> dict:
    ca = cfg["audio"]
    amb = montar_stem(segs, trans, pasta, "ambiente", T)
    voz_clip = montar_stem(segs, trans, pasta, "voz", T)
    tem_voz_clip = any(s["classe"] == "voz" for s in segs)
    # ---- stem de voz (clipes + narracao)
    voz = pasta / "stem_voz.wav"
    n = edl.get("narracao")
    if n:
        atraso = int(float(n["timeline_inicio"]) * 1000)
        run(["ffmpeg", "-i", voz_clip.name, "-i", n["arquivo"], "-filter_complex",
             f"[1:a]aresample=48000,aformat=channel_layouts=stereo,{audio_tools.cadeia_voz(ca['reducao_ruido_voz'])},"
             f"volume={n.get('volume_db', 0)}dB,adelay={atraso}|{atraso}[n];"
             f"[0:a][n]amix=inputs=2:normalize=0:duration=first,atrim=0:{T:.4f}[o]",
             "-map", "[o]", "-c:a", "pcm_s16le", voz.name], cwd=pasta, desc="Tratando narracao")
    else:
        shutil.copy(voz_clip, voz)
    tem_voz = bool(n) or tem_voz_clip
    # ---- stem de musica
    mus = edl.get("musica")
    musf = pasta / "stem_musica.wav"
    if mus:
        fo = float(mus.get("fade_out", 2.0))
        run(["ffmpeg", "-ss", f"{mus['inicio']:.3f}", "-t", f"{T:.4f}", "-i", mus["arquivo"], "-af",
             f"aresample=48000,aformat=channel_layouts=stereo,volume={mus.get('volume_db', -8)}dB,"
             f"afade=t=in:d={mus.get('fade_in', 0.3)},afade=t=out:st={max(0, T - fo):.3f}:d={fo},apad,atrim=0:{T:.4f}",
             "-c:a", "pcm_s16le", musf], desc="Preparando trilha")
    else:
        run(["ffmpeg", "-f", "lavfi", "-t", T, "-i", "anullsrc=r=48000:cl=stereo", "-c:a", "pcm_s16le", musf])
    # ---- mix com ducking
    red = ca["ducking_reducao_db"]
    ratio = max(2, min(20, 10 ** (red / 20)))
    if tem_voz and mus and ca.get("ducking", True):
        fc = (f"[2:a]asplit=2[v][sc];[0:a][sc]sidechaincompress=threshold=0.015:ratio={ratio:.1f}:attack=20:"
              f"release=450:makeup=1[md];[md][1:a][v]amix=inputs=3:normalize=0:duration=first[m]")
    else:
        fc = "[0:a][1:a][2:a]amix=inputs=3:normalize=0:duration=first[m]"
    # garante duracao exata (sidechain/amix podem encerrar alguns ms antes de forma intermitente)
    fc = fc[:-3] + f"[m1];[m1]apad,atrim=0:{T:.4f},asetpts=PTS-STARTPTS[m]"
    fim = edl["transicoes"]
    if fim.get("fechar_no_preto"):
        # nunca fazer fade na ultima palavra: o fade do audio comeca depois do fim da voz
        st, d, invadiu = fade_final_audio(T, float(fim.get("duracao_fade_final", 0.8)),
                                          fim_da_voz(voz) if tem_voz else None)
        if invadiu:
            log(f"AVISO: a ultima palavra termina a menos de 0,2 s do fim ({T:.2f}s); deixe respiro depois da fala.")
        fc = fc[:-3] + f"[m0];[m0]afade=t=out:st={max(0, st):.3f}:d={d}[m]"
    pre = pasta / "mix_pre.wav"
    run(["ffmpeg", "-i", musf.name, "-i", amb.name, "-i", voz.name, "-filter_complex", fc, "-map", "[m]",
         "-c:a", "pcm_s24le", pre.name], cwd=pasta, desc="Mixando (ducking)")
    final, m = _normalizar(pasta, pre, ca)
    return {"final": final, "voz": voz, "musica": musf, "ambiente": amb, "tem_voz": tem_voz, "loudnorm_medido": m}


# ----------------------------------------------------------------------------- final
def _safe_inf(W, H, com_legenda=False):
    """Altura livre embaixo dos graficos. No 9:16 com legenda, eles ficam ACIMA dela (que pode ter 2 linhas)."""
    if com_legenda and zona.vale_para(W, H):
        return 1 - subtitles.area_legenda(W, H, "x" * 26)[1] / H + 0.012
    return (0.225 if zona.vale_para(W, H) else 0.20) if H > W else 0.07


def _amf_funciona() -> bool:
    try:
        run(["ffmpeg", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=0.2", "-c:v", "h264_amf", "-f", "null", "-"])
        return True
    except Exception:
        return False


def renderizar(edl: dict, proj: Path, cfg: dict, formato: str, versao: str, rapido: bool = False) -> dict:
    W, H = parse_formato(formato)
    fps = int(edl["fps"])
    nomef = nome_formato(W, H)
    pasta = proj / "03_render" / versao / nomef
    gfx_dir = pasta / "graficos"
    gfx_dir.mkdir(parents=True, exist_ok=True)
    T = float(edl["duracao"])
    clipes = edl["clipes"]
    lut_nome = None
    if cfg["cor"].get("lut"):
        lut = Path(cfg["cor"]["lut"])
        shutil.copy(lut, pasta / "look.cube")
        lut_nome = "look.cube"
    lumas = [c["metricas"]["luma"] for c in clipes if c.get("metricas")]
    luma_seq = sorted(lumas)[len(lumas) // 2] if lumas else None
    trans = [c.get("transicao", {"tipo": "corte", "dur": 0}) for c in clipes]
    caudas = [(trans[i + 1]["dur"] if i + 1 < len(clipes) and trans[i + 1]["tipo"] in XFADE else 0.0)
              for i in range(len(clipes))]
    rel: dict = {"formato": formato, "W": W, "H": H, "versao": versao}
    with Monitor() as mon:
        log(f"[{formato}] Renderizando {len(clipes)} segmentos ({W}x{H} @ {fps} fps)...")
        with ThreadPoolExecutor(3) as ex:
            segs = list(ex.map(lambda a: render_segmento(a[1], a[0], W, H, fps, cfg, luma_seq, pasta, caudas[a[0]],
                                                         gfx_dir, lut_nome), enumerate(clipes)))
        base = montar_video(segs, trans, pasta, fps)
        mix = mixar(edl, segs, trans, pasta, cfg, T)
        # ---- legendas
        ass = None
        n_leg = 0
        if edl.get("legendas", {}).get("ativo") and mix["tem_voz"]:
            corrigida = edl["legendas"].get("transcricao")  # transcricao revisada a mao (mesmo formato do Whisper)
            if corrigida:
                log(f"Legendas da transcricao revisada: {Path(corrigida).name}")
                trans_voz = json.loads(Path(corrigida).read_text(encoding="utf-8"))
                salvar_json(pasta / "transcricao_voz.json", trans_voz)
            else:
                trans_voz = audio_tools.transcrever(mix["voz"], cfg["legendas"]["modelo_whisper"], cfg["idioma"],
                                                    prompt=edl.get("briefing", {}).get("vocabulario"),
                                                    cache=pasta / "transcricao_voz.json")
            pal = audio_tools.palavras(trans_voz, cfg["legendas"].get("glossario"))
            ass = pasta / "legendas.ass"
            # a EDL pode trazer, por video, os controles das legendas dinamicas (modo, trechos, chaves...)
            from . import prefs
            controles = ("modo", "estilo_dinamico", "trechos", "chaves", "aparencias", "ancora", "versao_visual")
            leg = {**cfg["legendas"], **{k: v for k, v in edl["legendas"].items() if k in controles}}
            if edl["legendas"].get("preset") == "cinetica-gradiente-v1":
                leg = prefs.carregar(extra={"legendas": edl["legendas"]})["legendas"]
            elif "cinetica" in edl["legendas"]:
                leg = prefs._merge(leg, {"cinetica": edl["legendas"]["cinetica"]})
            if leg.get("modo") == "dinamico" and leg.get("estilo_dinamico") == "cinetica-gradiente-v1":
                ass = pasta / "legendas.mov"
                from .legenda_cinetica import medir_rostos
                leg["_rostos_cinetica"] = medir_rostos(base, W, H, fps, T)
            n_leg = subtitles.gerar(pal, W, H, leg, ass, pasta / "legendas.srt", T, fps=fps)
            if n_leg == 0:
                ass = None
        # ---- graficos
        inputs, filtros, cur = ["-i", base.name, "-i", mix["final"].name], [], "0:v"
        idx, areas = 2, []
        safe = _safe_inf(W, H, bool(ass))
        g = cfg["graficos"]
        for k, gx in enumerate(edl.get("graficos", [])):
            png = gfx_dir / f"g{k:02d}_{gx['tipo']}.png"
            if gx["tipo"] == "titulo":
                pos = graphics.titulo(W, H, gx["texto"], gx.get("sub"), {**g, **({"titulo_y": gx["y"]} if gx.get("y") else {})}, png)
            elif gx["tipo"] == "lower_third":
                pos = graphics.lower_third(W, H, gx["texto"], gx.get("sub"), g, png, safe)
            elif gx["tipo"] == "logo":
                gl = g
                if ass and zona.vale_para(W, H) and "inf" in g.get("logo_posicao", "inf_dir"):
                    gl = {**g, "logo_posicao": g.get("logo_posicao", "inf_dir").replace("inf", "sup")}
                    log("  logo foi para cima: embaixo ele bateria na legenda do 9:16")
                pos = graphics.logo(W, H, gx["arquivo"], gl, png, safe)
            else:
                continue
            areas.append({"nome": f"{gx['tipo']} \"{gx.get('texto') or Path(gx.get('arquivo', '')).name}\"",
                          "t": round((float(gx.get("inicio", 0)) + float(gx.get("fim", T))) / 2, 2), "area": graphics.area_visivel(pos)})
            inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{T:.3f}", "-i", Path(pos["png"]).relative_to(pasta).as_posix()]
            saida = f"o{k}"
            filtros.append(graphics.filtro_overlay(idx, cur, saida, {**gx, **pos}, fps))
            cur, idx = saida, idx + 1
        pos_f = []
        tr = edl["transicoes"]
        if tr.get("abrir_do_preto"):
            pos_f.append("fade=t=in:st=0:d=0.5")
        if tr.get("fechar_no_preto"):
            d = float(tr.get("duracao_fade_final", 0.8))
            pos_f.append(f"fade=t=out:st={max(0, T - d):.3f}:d={d}")
        if ass:
            if ass.suffix == ".mov":
                inputs += ["-i", ass.name]
                if pos_f:
                    filtros.append(f"[{cur}]{','.join(pos_f)}[antes_legenda]")
                    cur = "antes_legenda"
                    pos_f.clear()
                filtros.append(f"[{cur}][{idx}:v]overlay=eof_action=pass:repeatlast=0[cartaz]")
                cur = "cartaz"
            else:
                pos_f.append("subtitles=legendas.ass")
        pos_f.append("format=yuv420p")
        filtros.append(f"[{cur}]{','.join(pos_f)}[vout]")
        fc = ";".join(filtros)
        ent = proj / "04_entrega"
        ent.mkdir(parents=True, exist_ok=True)
        nome_proj = edl.get("projeto") or proj.name
        final = ent / f"{nome_proj}_{versao}_{nomef}{'_previa' if rapido else ''}.mp4"
        if rapido and _amf_funciona():
            venc = ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"]
        elif rapido:  # sem GPU AMD
            venc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"]
        else:
            ex_ = cfg["exportacao"]
            venc = ["-c:v", "libx264", "-preset", ex_["preset"], "-crf", str(ex_["crf"]), "-profile:v", "high",
                    "-x264-params", "aq-mode=3"]
        run(["ffmpeg", *inputs, "-filter_complex", fc, "-map", "[vout]", "-map", "1:a", *venc,
             "-pix_fmt", "yuv420p", "-r", str(fps), "-color_primaries", "bt709", "-color_trc", "bt709",
             "-colorspace", "bt709", "-c:a", "aac", "-b:a", f"{cfg['exportacao']['audio_kbps']}k", "-ar", "48000",
             "-t", f"{T:.3f}", "-movflags", "+faststart", str(final)], cwd=pasta,
            desc=f"Exportando final -> {final.name}")
        _corrigir_pico_aac(final, mix["final"], cfg, pasta)
        # ---- extras de entrega
        extras = {}
        if ass and cfg["exportacao"].get("srt"):
            extras["srt"] = str(shutil.copy(pasta / "legendas.srt", final.with_suffix(".srt")))
        if cfg["exportacao"].get("stems"):
            sd = ent / f"{final.stem}_stems"
            sd.mkdir(exist_ok=True)
            for k in ("voz", "musica", "ambiente"):
                shutil.copy(mix[k], sd / f"{k}.wav")
            extras["stems"] = str(sd)
    rel.update({"arquivo": str(final), "legendas": n_leg, "areas_texto": areas, "desempenho": mon.resumo, "extras": extras,
                "loudnorm_entrada": mix["loudnorm_medido"].get("input_i"),
                "segmentos": [{"clipe": c["id"], "dur": s["dur"], "audio": s["classe"], "correcao": s.get("correcao"),
                               "fundo_desfocado": s.get("fundo_desfocado", False), "seguiu": s.get("seguiu", False),
                               "estabilizado": s.get("estabilizado", False)} for c, s in zip(clipes, segs)]})
    salvar_json(pasta / "relatorio_render.json", rel)
    log(f"[{formato}] OK em {mon.resumo['tempo_s']} s -> {final}")
    return rel
