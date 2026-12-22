"""COPIAR EDICAO: mede um video de referencia e transforma a edicao dele em uma RECEITA reaplicavel ao seu material.

O que e medido (tudo local, FFmpeg + OpenCV + librosa):
- cortes secos, mergulhos no preto/branco e dissolves, quadro a quadro;
- duracao de cada plano (em segundos e em batidas da musica) e o ritmo geral;
- cor/luz/contraste/saturacao/movimento de cada plano e a cor media do video (Lab);
- musica: BPM e quantos cortes caem na batida.
NAO e medido: textos/legendas na tela, efeitos, velocidade (camera lenta), enquadramento. Esses ficam com o editor.

A receita (receita.json) e usada pelo planner (`briefing["receita"]`): fronteiras dos planos, transicoes e o "perfil"
de cada plano (claro/escuro, parado/mexido) para escolher a tomada certa para cada posicao. A cor vira um LUT .cube
(transferencia de media/desvio em Lab, com forca limitada para manter a cor natural).
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .common import ffmpeg, fmt_tc, log, probe, run, salvar_json

LARG = 96          # largura da analise (pixels)
FPS_MAX = 30


# ----------------------------------------------------------------------------- leitura
def _quadros(video: Path, fps: float, hdr: bool) -> tuple[np.ndarray, float]:
    """Todos os quadros em RGB pequeno (LARG x ~) via FFmpeg (aceita caminhos com acento)."""
    p = probe(video)["video"]
    w, h = p["w"], p["h"]
    H = max(2, int(round(LARG * h / w / 2)) * 2)
    tom = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
           "zscale=t=bt709:m=bt709:r=tv," if hdr else "")
    f = min(fps or FPS_MAX, FPS_MAX)
    raw = subprocess.run([ffmpeg(), "-nostdin", "-loglevel", "error", "-i", str(video), "-an",
                          "-vf", f"{tom}fps={f},scale={LARG}:{H}:flags=area,format=rgb24", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    q = np.frombuffer(raw, np.uint8).reshape(-1, H, LARG, 3)
    return q, f


def _hist(rgb: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    h = cv2.calcHist([hsv], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256]).flatten()
    return h / (h.sum() + 1e-9)


def _dist(h1: np.ndarray, h2: np.ndarray) -> float:
    """Distancia de histogramas (0 = iguais, 1 = nada em comum)."""
    return float(1.0 - np.minimum(h1, h2).sum())


# ----------------------------------------------------------------------------- deteccao de transicoes
def detectar_transicoes(q: np.ndarray, fps: float, limiar_corte: float = 0.30) -> list[dict]:
    n = len(q)
    if n < 3:
        return []
    cinza = q.mean(axis=3).astype(np.float32) / 255.0
    luma = cinza.mean(axis=(1, 2))
    hs = [_hist(x) for x in q]
    hd = np.array([0.0] + [_dist(hs[i], hs[i - 1]) for i in range(1, n)])
    pd = np.concatenate([[0.0], np.abs(np.diff(cinza, axis=0)).mean(axis=(1, 2))])
    trans: list[dict] = []
    usado = np.zeros(n, bool)

    # 1) mergulho no preto / flash branco: sequencia de quadros quase pretos (ou quase brancos) entre dois planos
    for tipo, msk in (("mergulho_preto", luma < 0.035), ("mergulho_branco", luma > 0.94)):
        i = 0
        while i < n:
            if msk[i]:
                j = i
                while j < n and msk[j]:
                    j += 1
                if 0 < i and j < n:   # no meio do video (inicio/fim no preto nao e transicao)
                    a, b = i, j
                    alvo = luma[i:j].mean()
                    # rampa: quadros em que a luz vai em direcao ao preto/branco
                    while a > 1 and abs(luma[a - 1] - alvo) < abs(luma[a - 2] - alvo) and i - a < fps:
                        a -= 1
                    while b < n - 1 and abs(luma[b] - alvo) < abs(luma[b + 1] - alvo) and b - j < fps:
                        b += 1
                    trans.append({"quadro": (i + j) // 2, "tipo": tipo, "dur": round(max(b - a, 2) / fps, 3)})
                    usado[max(0, a - 2):min(n, b + 3)] = True
                i = j
            else:
                i += 1

    # 2) corte seco: salto grande de histograma e de pixels, bem acima da vizinhanca
    for i in range(1, n):
        if usado[i]:
            continue
        viz = np.concatenate([hd[max(1, i - 8):i], hd[i + 1:i + 9]])
        base = float(np.median(viz)) if len(viz) else 0.0
        if hd[i] >= limiar_corte and hd[i] >= 3.0 * base + 0.08 and pd[i] >= 0.04:
            if trans and trans[-1]["tipo"] == "corte" and i - trans[-1]["quadro"] < 3:
                continue
            trans.append({"quadro": i, "tipo": "corte", "dur": 0.0})
            usado[max(0, i - 2):i + 3] = True

    # 3) dissolve: mudanca grande entre i-k e i+k sem salto unico, e o quadro do meio parece a MISTURA dos dois
    k = max(3, int(round(0.2 * fps)))
    cand = np.zeros(n, bool)
    for i in range(k, n - k):
        if usado[i - k:i + k + 1].any():
            continue
        longe = _dist(hs[i - k], hs[i + k])
        # nenhum quadro sozinho pode explicar a maior parte da mudanca (senao e corte ou movimento brusco)
        if longe < 0.35 or hd[i - k + 1:i + k + 1].max() >= 0.7 * longe:
            continue
        mistura = 0.5 * (cinza[i - k] + cinza[i + k])
        erro = float(np.abs(cinza[i] - mistura).mean())
        dif = float(np.abs(cinza[i - k] - cinza[i + k]).mean())
        cand[i] = dif > 0.03 and erro < 0.35 * dif
    i = 0
    while i < n:   # cada sequencia de candidatos = 1 dissolve, marcado no centro
        if cand[i]:
            j = i
            while j < n and cand[j]:
                j += 1
            trans.append({"quadro": (i + j - 1) // 2, "tipo": "dissolver", "dur": round((j - i + 2 * k) / fps * 0.5, 3)})
            i = j
        else:
            i += 1
    trans.sort(key=lambda t: t["quadro"])
    for t in trans:
        t["tempo"] = round(t["quadro"] / fps, 3)
    return trans


# ----------------------------------------------------------------------------- perfil dos planos
def _perfil(q: np.ndarray) -> dict:
    if len(q) == 0:
        return {"luma": 0.0, "contraste": 0.0, "sat": 0.0, "calor": 0.0, "movimento": 0.0}
    sub = q[:: max(1, len(q) // 12)]
    cinza = q.mean(axis=3) / 255.0
    hsv = np.stack([cv2.cvtColor(x, cv2.COLOR_RGB2HSV) for x in sub])
    rgb = sub.reshape(-1, 3).astype(np.float32) / 255.0
    mov = float(np.abs(np.diff(cinza, axis=0)).mean()) if len(q) > 1 else 0.0
    return {"luma": round(float(cinza.mean()), 4), "contraste": round(float(cinza.std()), 4),
            "sat": round(float(hsv[..., 1].mean() / 255.0), 4),
            "calor": round(float((rgb[:, 0] - rgb[:, 2]).mean()), 4), "movimento": round(mov, 4)}


def estatisticas_lab(q: np.ndarray) -> dict:
    """Media e desvio em Lab (OpenCV, float) para transferencia de cor."""
    sub = q[:: max(1, len(q) // 60)].reshape(-1, 1, 3).astype(np.float32) / 255.0
    lab = cv2.cvtColor(sub, cv2.COLOR_RGB2LAB).reshape(-1, 3)
    return {"media": [round(float(x), 3) for x in lab.mean(0)], "desvio": [round(float(x), 3) for x in lab.std(0)]}


# ----------------------------------------------------------------------------- receita
def analisar_referencia(video: Path, pasta: Path) -> dict:
    video = Path(video)
    pasta.mkdir(parents=True, exist_ok=True)
    p = probe(video)
    if not p.get("video"):
        raise ValueError(f"{video.name} nao tem video.")
    v = p["video"]
    log(f"Analisando referencia: {video.name} ({p['duracao']:.1f}s, {v['w']}x{v['h']})")
    q, fps = _quadros(video, v["fps"], v.get("hdr", False))
    n = len(q)
    dur = n / fps
    trans = detectar_transicoes(q, fps)
    # fronteiras: corte no quadro; dissolve/mergulho no meio da transicao
    bordas = [0] + [t["quadro"] for t in trans] + [n]
    planos = []
    for k, (a, b) in enumerate(zip(bordas[:-1], bordas[1:])):
        if b - a < 2:
            continue
        miolo = q[a + (1 if b - a > 4 else 0): b - (1 if b - a > 4 else 0)]
        t_ent = trans[k - 1] if k > 0 else None
        planos.append({"inicio": round(a / fps, 3), "fim": round(b / fps, 3), "dur": round((b - a) / fps, 3),
                       "transicao": {"tipo": t_ent["tipo"], "dur": t_ent["dur"]} if t_ent else {"tipo": "corte", "dur": 0.0},
                       **_perfil(miolo), "_quadro": (a + b) // 2})
    # abertura saindo do preto / fechamento indo ao preto: nao sao planos, sao fades do video
    abre = fecha = False
    if len(planos) > 2 and planos[0]["dur"] < 0.8 and planos[0]["luma"] < 0.15 and planos[1]["transicao"]["tipo"] != "corte":
        planos[1]["inicio"], planos[1]["dur"] = 0.0, round(planos[1]["fim"], 3)
        planos[1]["transicao"] = {"tipo": "corte", "dur": 0.0}
        planos.pop(0)
        abre = True
    if len(planos) > 2 and planos[-1]["dur"] < 0.8 and planos[-1]["luma"] < 0.15 and planos[-1]["transicao"]["tipo"] != "corte":
        planos[-2]["fim"] = planos[-1]["fim"]
        planos[-2]["dur"] = round(planos[-2]["fim"] - planos[-2]["inicio"], 3)
        planos.pop()
        fecha = True
    # musica da referencia
    musica = None
    if p.get("audio"):
        from . import audio_tools
        wav = pasta / "audio_referencia.wav"
        run(["ffmpeg", "-i", video, "-vn", "-ac", "1", "-ar", "22050", wav])
        try:
            mus = audio_tools.analisar_musica(wav, pasta)
            bt = np.array(mus["batidas"])
            if len(bt) >= 8 and mus["bpm"] > 0:
                cortes = np.array([pl["inicio"] for pl in planos[1:]])
                dist = np.array([np.min(np.abs(bt - c)) for c in cortes]) if len(cortes) else np.array([])
                na = float((dist <= 0.08).mean()) if len(dist) else 0.0
                tb = 60.0 / mus["bpm"]
                for pl in planos:
                    pl["batidas"] = round(pl["dur"] / tb, 2)
                musica = {"bpm": mus["bpm"], "cortes_na_batida": round(na, 2), "sincronizada": na >= 0.5,
                          "inicio_primeira_batida": float(bt[0]), "batidas": [round(float(x), 3) for x in bt]}
        except Exception as e:  # musica ruim/sem ritmo nao impede a receita
            log(f"Referencia: musica nao analisada ({e})")
    durs = np.array([pl["dur"] for pl in planos])
    tipos = {}
    for pl in planos[1:]:
        tipos[pl["transicao"]["tipo"]] = tipos.get(pl["transicao"]["tipo"], 0) + 1
    receita = {
        "versao_receita": 1, "fonte": str(video), "duracao": round(dur, 3), "fps": fps,
        "formato": f"{v['w']}x{v['h']}", "planos": planos, "musica": musica, "cor": estatisticas_lab(q),
        "abre_do_preto": abre, "fecha_no_preto": fecha,
        # ultimo plano escuro e parado (fundo preto com logo/texto) = cartela final
        "final_cartela": bool(len(planos) > 2 and planos[-1]["luma"] < 0.15 and planos[-1]["movimento"] < 0.01),
        "resumo": {"planos": len(planos), "dur_media": round(float(durs.mean()), 3),
                   "dur_mediana": round(float(np.median(durs)), 3), "dur_min": round(float(durs.min()), 3),
                   "dur_max": round(float(durs.max()), 3), "cortes_por_minuto": round(60 * (len(planos) - 1) / dur, 1),
                   "abertura_media": round(float(durs[:3].mean()), 3), "transicoes": tipos,
                   "luma_media": round(float(np.mean([pl["luma"] for pl in planos])), 3)},
    }
    folha = folha_receita(q, receita, pasta / "folha_referencia.jpg")
    for pl in planos:
        pl.pop("_quadro", None)
    receita["folha"] = str(folha)
    salvar_json(pasta / "receita.json", receita)
    log(f"Receita: {len(planos)} planos, media {receita['resumo']['dur_media']:.2f}s, transicoes {tipos}, "
        f"musica={'%.0f BPM, %.0f%% na batida' % (musica['bpm'], 100 * musica['cortes_na_batida']) if musica else 'nao'}")
    return receita


def folha_receita(q: np.ndarray, receita: dict, destino: Path, colunas: int = 8) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    try:
        f = ImageFont.truetype("segoeui.ttf", 13)
    except OSError:
        f = ImageFont.load_default()
    pl = receita["planos"]
    cel_w = 150
    h0 = int(cel_w * q.shape[1] / q.shape[2])
    linhas = math.ceil(len(pl) / colunas)
    img = Image.new("RGB", (colunas * cel_w, linhas * (h0 + 34)), (18, 18, 18))
    d = ImageDraw.Draw(img)
    for k, p in enumerate(pl):
        x, y = (k % colunas) * cel_w, (k // colunas) * (h0 + 34)
        img.paste(Image.fromarray(q[p["_quadro"]]).resize((cel_w - 4, h0)), (x + 2, y))
        tr = p["transicao"]["tipo"]
        d.text((x + 4, y + h0 + 2), f"{k + 1:02d} {fmt_tc(p['inicio'])} {p['dur']:.2f}s", font=f, fill=(240, 240, 240))
        d.text((x + 4, y + h0 + 17), f"{'' if tr == 'corte' else tr}" + (f" {p['batidas']:.1f}bt" if "batidas" in p else ""),
               font=f, fill=(230, 200, 90))
    img.save(destino, quality=88)
    return destino


# ----------------------------------------------------------------------------- aplicar
def _pos_batida(t: float, bt: np.ndarray) -> float:
    """Posicao de t na grade de batidas (indice fracionario), extrapolando antes/depois com o periodo medio."""
    per = float(np.median(np.diff(bt)))
    if t <= bt[0]:
        return (t - bt[0]) / per
    if t >= bt[-1]:
        return len(bt) - 1 + (t - bt[-1]) / per
    return float(np.interp(t, bt, np.arange(len(bt))))


def _tempo_batida(p: float, bt: np.ndarray) -> float:
    per = float(np.median(np.diff(bt)))
    if p <= 0:
        return float(bt[0] + p * per)
    if p >= len(bt) - 1:
        return float(bt[-1] + (p - len(bt) + 1) * per)
    return float(np.interp(p, np.arange(len(bt)), bt))


def fronteiras_musica(receita: dict, mus: dict, ini: float, dur_alvo: float | None = None) -> tuple[list[float], float]:
    """Cortes na nova musica na MESMA posicao de batida (inclusive fracao e fase) da referencia.

    Devolve (fronteiras a partir de 0, inicio efetivo da musica). Com a mesma musica e ini=0, reproduz a
    referencia quadro a quadro; com outra musica, cada plano dura o mesmo numero de batidas."""
    rb = np.array(receita["musica"]["batidas"], float)
    nb = np.array(mus["batidas"], float)
    j0 = int(np.searchsorted(nb, ini - 1e-3))           # primeira batida da nova musica no trecho escolhido
    pos0 = _pos_batida(0.0, rb)                           # fase do inicio do video em relacao as batidas
    t0 = _tempo_batida(j0 + pos0, nb)
    if t0 < 0:                                            # a fase cairia antes do inicio da musica: avanca 1 batida
        j0 += 1
        t0 = _tempo_batida(j0 + pos0, nb)
    out = [0.0]
    for p in receita["planos"]:
        t = _tempo_batida(j0 + _pos_batida(p["fim"], rb), nb) - t0
        out.append(round(t, 3))
    limite = min(dur_alvo or 1e9, mus["duracao"] - t0)
    if out[-1] > limite:
        out = [t for t in out if t < limite - 0.3] + [round(limite, 3)]
    return out, round(t0, 3)


def fronteiras(receita: dict, dur_alvo: float | None = None, mus: dict | None = None, ini_musica: float = 0.0
               ) -> list[float]:
    """Tempos de corte da receita no novo video.

    Com musica e referencia sincronizada: cada plano ocupa o mesmo NUMERO DE BATIDAS na nova musica.
    Sem isso: mesmas proporcoes, esticadas para dur_alvo (padrao = duracao da referencia).
    """
    planos = receita["planos"]
    sinc = receita.get("musica") and receita["musica"].get("sincronizada")
    if mus and sinc and all("batidas" in p for p in planos):
        bt = [b - ini_musica for b in mus["batidas"] if b >= ini_musica - 1e-3]
        out, idx = [0.0], 0.0
        for p in planos:
            idx += max(1.0, round(p["batidas"] * 2) / 2)   # meia batida de precisao, minimo 1
            i = int(math.floor(idx))
            if i >= len(bt) - 1:
                break
            t = bt[i] + (idx - i) * (bt[i + 1] - bt[i])
            out.append(round(t, 3))
        # a duracao sai das batidas (BPM diferente = video mais curto/longo); dur_alvo so limita
        if dur_alvo and out[-1] > dur_alvo:
            out = [t for t in out if t < dur_alvo - 0.3] + [round(dur_alvo, 3)]
        return out
    total = receita["duracao"]
    esc = (dur_alvo or total) / total
    out = [0.0]
    for p in planos:
        out.append(round(out[-1] + p["dur"] * esc, 3))
    out[-1] = round(dur_alvo or total, 3)
    return out


def _rank(v: list[float]) -> np.ndarray:
    v = np.asarray(v, float)
    if len(v) < 2:
        return np.zeros(len(v))
    return np.argsort(np.argsort(v)) / (len(v) - 1)


def casar_tomadas(seq: list[dict], receita: dict, durs: list[float] | None = None) -> list[dict]:
    """Coloca em cada posicao a tomada mais parecida com o plano da referencia (claridade e movimento por posicao
    relativa, que independe de camera/escala). Primeiro e ultimo planos priorizam a melhor nota.
    `durs` (duracao de cada posicao): tomada mais curta que a posicao (+0,4 s de folga p/ transicao) e evitada."""
    n = len(seq)
    pl = receita["planos"][:n]
    if n < 3 or len(pl) < n:
        return seq
    r_luma, r_mov = _rank([p["luma"] for p in pl]), _rank([p["movimento"] for p in pl])
    t_luma, t_mov = _rank([t["luma"] for t in seq]), _rank([t["mov"] for t in seq])
    livres = list(range(n))
    out: list[dict | None] = [None] * n
    # posicoes mais longas escolhem primeiro (sobram tomadas longas para elas); depois abertura e final
    ordem = [0, n - 1] + list(range(1, n - 1))
    if durs:
        ordem = sorted(range(n), key=lambda k: (-(durs[k] if k < len(durs) else 0), k not in (0, n - 1)))
    for k in ordem:
        def custo(j):
            c = abs(t_luma[j] - r_luma[k]) + abs(t_mov[j] - r_mov[k])
            if k in (0, n - 1):
                c -= 0.8 * seq[j]["nota_auto"]
            if durs and k < len(durs) and not seq[j].get("still") and seq[j].get("dur", 1e9) < durs[k] + 0.4:
                c += 100.0
            return c
        j = min(livres, key=custo)
        out[k] = seq[j]
        livres.remove(j)
    return out  # type: ignore[return-value]


def transicoes_da_receita(receita: dict, durs: list[float]) -> list[dict]:
    out = []
    for k, d in enumerate(durs):
        t = receita["planos"][k]["transicao"] if k < len(receita["planos"]) else {"tipo": "corte", "dur": 0}
        if k == 0 or t["tipo"] == "corte":
            out.append({"tipo": "corte", "dur": 0})
            continue
        lim = 0.45 * min(d, durs[k - 1])
        out.append({"tipo": t["tipo"], "dur": round(min(max(t["dur"], 0.15), lim, 1.2), 3)})
    return out


# ----------------------------------------------------------------------------- cor
def lut_transferencia(origem: dict, alvo: dict, destino: Path, forca: float = 0.6, n: int = 33) -> Path:
    """LUT .cube que leva a media/desvio Lab do SEU material em direcao aos da referencia.

    forca 0..1 (padrao 0,6) e limites de seguranca: desvio entre 0,75x e 1,3x; deslocamento de a*/b* limitado,
    para nao virar filtro exagerado (preferencia do usuario: cor natural)."""
    mo, so = np.array(origem["media"]), np.array(origem["desvio"]) + 1e-6
    ma, sa = np.array(alvo["media"]), np.array(alvo["desvio"])
    razao = np.clip(sa / so, 0.75, 1.3)
    desloc = ma - mo
    desloc[0] = np.clip(desloc[0], -15, 15)       # L* (0..100)
    desloc[1:] = np.clip(desloc[1:], -8, 8)       # a*, b*
    g = np.linspace(0, 1, n, dtype=np.float32)
    b_, g_, r_ = np.meshgrid(g, g, g, indexing="ij")          # .cube: R varia mais rapido
    rgb = np.stack([r_, g_, b_], -1).reshape(-1, 1, 3)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).reshape(-1, 3)
    novo = mo + (lab - mo) * razao + desloc
    # pretos e brancos ficam neutros: o efeito vai a zero nas pontas (L* 0 e 100) e e maximo nos meios-tons
    # cores ja muito saturadas tambem mexem menos (protege pele/produto e evita estourar o gamut)
    peso = np.sin(np.pi * np.clip(lab[:, :1], 0, 100) / 100.0).clip(0, 1) ** 0.7
    croma = np.hypot(lab[:, 1:2], lab[:, 2:3])
    peso = peso / (1.0 + croma / 50.0)
    lab2 = lab + forca * peso * (novo - lab)
    lab2[:, 0] = np.clip(lab2[:, 0], 0, 100)
    out = cv2.cvtColor(lab2.reshape(-1, 1, 3).astype(np.float32), cv2.COLOR_LAB2RGB).reshape(-1, 3)
    out = np.clip(out, 0, 1)
    linhas = [f"TITLE \"copia de cor da referencia (forca {forca})\"", f"LUT_3D_SIZE {n}", ""]
    linhas += [f"{r:.6f} {gg:.6f} {bb:.6f}" for r, gg, bb in out]
    destino.write_text("\n".join(linhas) + "\n", encoding="ascii")
    return destino


def estatisticas_clipes(edl: dict) -> dict:
    """Cor media (Lab) do material escolhido: 3 quadros por clipe, ja em SDR."""
    frames = []
    for c in edl["clipes"]:
        if c.get("tipo") != "video":
            continue
        tom = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
               "zscale=t=bt709:m=bt709:r=tv," if c.get("hdr") else "")
        for f in (0.2, 0.5, 0.8):
            t = c["inicio"] + f * (c["fim"] - c["inicio"])
            raw = subprocess.run([ffmpeg(), "-nostdin", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", c["fonte"],
                                  "-frames:v", "1", "-vf", f"{tom}scale=96:-2,format=rgb24", "-f", "rawvideo", "-"],
                                 capture_output=True).stdout
            if raw:
                frames.append(np.frombuffer(raw, np.uint8).reshape(-1, 96, 3))
    if not frames:
        return {"media": [50, 0, 0], "desvio": [20, 5, 5]}
    q = np.stack([f[: min(x.shape[0] for x in frames)] for f in frames])
    return estatisticas_lab(q)


def comparacao(ref: Path, novo: Path, destino: Path, altura: int = 960) -> Path:
    """Lado a lado (referencia | resultado), com o audio do resultado, para conferir ritmo e cor."""
    run(["ffmpeg", "-i", ref, "-i", novo, "-filter_complex",
         f"[0:v]scale=-2:{altura},setsar=1,fps=30[a];[1:v]scale=-2:{altura},setsar=1,fps=30[b];[a][b]hstack=shortest=1[v]",
         "-map", "[v]", "-map", "1:a?", "-c:v", "libx264", "-crf", "22", "-preset", "veryfast", "-c:a", "aac",
         "-shortest", destino], desc="Comparacao lado a lado")
    return destino
