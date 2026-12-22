"""VIDEO ANALYZER: catalogo, proxies, deteccao de cenas, metricas tecnicas, rostos, miniaturas e folhas de contato.

Tudo e feito sobre PROXIES de baixa resolucao (SDR, 15 fps) gerados em <projeto>/00_catalogo/proxies.
Os originais nunca sao modificados.
"""
from __future__ import annotations

import math
import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .common import (MODELOS, classificar, fmt_tc, ler_json, log, probe, run, salvar_json)

PROXY_W = 360
PROXY_FPS = 15
TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
           "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


# ----------------------------------------------------------------------------- catalogo
def catalogar(entrada: Path, proj: Path) -> dict:
    entrada = Path(entrada)
    arquivos = sorted(p for p in entrada.rglob("*") if p.is_file()) if entrada.is_dir() else [entrada]
    antigo = {m["arquivo"]: m for m in (ler_json(proj / "00_catalogo" / "catalogo.json", {}) or {}).get("midias", [])}
    midias = []
    for f in arquivos:
        tipo = classificar(f)
        if tipo == "ignorado":
            continue
        st = f.stat()
        prev = antigo.get(str(f))
        if prev and prev.get("bytes") == st.st_size and prev.get("mtime") == int(st.st_mtime):
            midias.append(prev)
            continue
        item = {"arquivo": str(f), "nome": f.name, "tipo": tipo, "bytes": st.st_size, "mtime": int(st.st_mtime)}
        if tipo in ("video", "audio", "imagem", "logo", "referencia"):
            try:
                item["probe"] = probe(f)
            except Exception as e:  # arquivo corrompido
                item["erro"] = str(e)[:300]
        if tipo == "audio":
            item["papel"] = _papel_audio(f)
        midias.append(item)
    # ids estaveis por ordem de criacao/nome
    def chave(m):
        return (m["tipo"], (m.get("probe") or {}).get("criacao") or "", m["nome"])
    midias.sort(key=chave)
    for i, m in enumerate(midias, 1):
        m["id"] = f"m{i:03d}"
    resumo = {}
    for m in midias:
        resumo[m["tipo"]] = resumo.get(m["tipo"], 0) + 1
    dur_total = sum((m.get("probe") or {}).get("duracao", 0) for m in midias if m["tipo"] == "video")
    cat = {"entrada": str(entrada), "midias": midias, "resumo": resumo, "duracao_total_videos": round(dur_total, 1)}
    salvar_json(proj / "00_catalogo" / "catalogo.json", cat)
    log(f"Catalogo: {resumo} | {dur_total / 60:.1f} min de video")
    return cat


def _papel_audio(f: Path) -> str:
    n = f.stem.lower()
    if any(k in n for k in ("narra", "locu", "voz", "voice", "vo_", "off")):
        return "narracao"
    if any(k in n for k in ("sfx", "efeito", "fx_", "whoosh")):
        return "efeito"
    return "musica"


# ----------------------------------------------------------------------------- proxies
def gerar_proxy(m: dict, pasta: Path) -> Path:
    src = Path(m["arquivo"])
    pasta.mkdir(parents=True, exist_ok=True)
    out = pasta / f"{m['id']}.mp4"
    if out.exists() and out.stat().st_mtime > m["mtime"]:
        return out
    v = m["probe"]["video"]
    w, h = v["w"], v["h"]
    escala = f"scale={PROXY_W}:-2" if w <= h else f"scale=-2:{PROXY_W}"  # lado menor = 360
    vf = escala + ("," + TONEMAP if v.get("hdr") else ",format=yuv420p") + f",fps={PROXY_FPS}"
    run(["ffmpeg", "-i", src, "-an", "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-g", str(PROXY_FPS), out])
    return out


# ----------------------------------------------------------------------------- faces
_tl = threading.local()


def _modelo_ascii() -> Path | None:
    """OpenCV nao abre caminhos com acentos no Windows: copia o modelo para um caminho ASCII."""
    modelo = MODELOS / "face_detection_yunet_2023mar.onnx"
    if not modelo.exists():
        return None
    if str(modelo).isascii():
        return modelo
    destino = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "editor_video" / modelo.name
    if not destino.exists() or destino.stat().st_size != modelo.stat().st_size:
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(modelo, destino)
    return destino


def _imwrite(path: Path, img: np.ndarray) -> None:
    ok, buf = cv2.imencode(Path(path).suffix, img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if ok:
        buf.tofile(str(path))


def _faces(img: np.ndarray) -> list[tuple[float, float, float, float, float]]:
    modelo = _modelo_ascii()
    if modelo is None:
        return []
    h, w = img.shape[:2]
    det_obj = getattr(_tl, "det", None)
    if det_obj is None:
        det_obj = _tl.det = cv2.FaceDetectorYN.create(str(modelo), "", (w, h), 0.75, 0.3, 50)
    det_obj.setInputSize((w, h))
    _, det = det_obj.detect(img)
    if det is None:
        return []
    return [(float(d[0]) / w, float(d[1]) / h, float(d[2]) / w, float(d[3]) / h, float(d[14])) for d in det]


# ----------------------------------------------------------------------------- metricas
def _metricas_quadro(bgr: np.ndarray, prev_gray: np.ndarray | None, com_faces: bool) -> tuple[dict, np.ndarray]:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    g = gray.astype(np.float32) / 255.0
    sat = hsv[..., 1].astype(np.float32) / 255.0
    # pixels quase neutros em tons medios -> referencia de balanco de branco (gray-world restrito)
    neutro = (sat < 0.30) & (g > 0.20) & (g < 0.85)
    frac_neutro = float(neutro.mean())
    if frac_neutro > 0.03:
        b, gg, r = [float(bgr[..., i][neutro].mean()) for i in range(3)]
    else:
        b, gg, r = [float(bgr[..., i].mean()) for i in range(3)]
    mov = 0.0
    mapa_mov = None
    if prev_gray is not None:
        diff = cv2.absdiff(gray, prev_gray)
        mov = float(diff.mean()) / 255.0
        mapa_mov = diff.astype(np.float32)
    # centro de interesse horizontal/vertical: bordas + movimento (+ rostos)
    sob = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    peso = sob / (sob.mean() + 1e-6)
    if mapa_mov is not None:
        peso = peso + 2.0 * mapa_mov / (mapa_mov.mean() + 1e-6)
    ys, xs = np.mgrid[0:g.shape[0], 0:g.shape[1]]
    tot = float(peso.sum()) + 1e-6
    cx, cy = float((peso * xs).sum() / tot / g.shape[1]), float((peso * ys).sum() / tot / g.shape[0])
    faces = _faces(bgr) if com_faces else None
    if faces:
        areas = [f[2] * f[3] for f in faces]
        A = sum(areas)
        cx = sum((f[0] + f[2] / 2) * a for f, a in zip(faces, areas)) / A
        cy = sum((f[1] + f[3] / 2) * a for f, a in zip(faces, areas)) / A
    # ruido: residuo de alta frequencia em areas lisas
    blur = cv2.GaussianBlur(g, (5, 5), 0)
    lisas = cv2.Laplacian(blur, cv2.CV_32F) ** 2 < 1e-4
    ruido = float((g - blur)[lisas].std()) if lisas.mean() > 0.05 else 0.0
    d = {
        "nitidez": float(lap.var()),
        "luma": float(np.median(g)), "luma_media": float(g.mean()),
        "p2": float(np.percentile(g, 2)), "p98": float(np.percentile(g, 98)),
        "alto": float((gray >= 250).mean()), "baixo": float((gray <= 6).mean()),
        "sat": float(sat.mean()), "rgb_neutro": [r, gg, b], "frac_neutro": frac_neutro,
        "mov": mov, "cx": cx, "cy": cy, "ruido": ruido,
    }
    if faces is not None:
        d["rostos"] = len(faces)
        d["area_rostos"] = float(sum(f[2] * f[3] for f in faces))
    return d, gray


def _hist(bgr: np.ndarray) -> list[float]:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h = cv2.calcHist([hsv], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256])
    h = cv2.normalize(h, h).flatten()
    return [round(float(x), 4) for x in h]


def detectar_cenas(proxy: Path) -> list[tuple[float, float]]:
    from scenedetect import AdaptiveDetector, detect
    cenas = detect(str(proxy), AdaptiveDetector(adaptive_threshold=3.0, min_scene_len=PROXY_FPS))
    return [(s.get_seconds(), e.get_seconds()) for s, e in cenas]


def analisar_video(m: dict, proj: Path) -> dict:
    pasta = proj / "00_catalogo"
    cache = pasta / "analise" / f"{m['id']}.json"
    c = ler_json(cache)
    if c and c.get("mtime") == m["mtime"]:
        return c
    proxy = gerar_proxy(m, pasta / "proxies")
    dur = m["probe"]["duracao"]
    cenas = detectar_cenas(proxy) or [(0.0, dur)]
    if cenas[-1][1] < dur - 0.2:
        cenas[-1] = (cenas[-1][0], dur)
    cenas = _subdividir(cenas)
    cap = cv2.VideoCapture(str(proxy))
    fps = cap.get(cv2.CAP_PROP_FPS) or PROXY_FPS
    quadros, prev, i = [], None, 0
    meios = {round((a + b) / 2 * fps): k for k, (a, b) in enumerate(cenas)}
    thumbs_dir = pasta / "miniaturas"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    hists: dict[int, list[float]] = {}
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        d, prev = _metricas_quadro(frame, prev, com_faces=(i % 3 == 0))
        d["t"] = round(i / fps, 3)
        quadros.append(d)
        if i in meios:
            k = meios[i]
            _imwrite(thumbs_dir / f"{m['id']}_s{k + 1:02d}.jpg", frame)
            hists[k] = _hist(frame)
        i += 1
    cap.release()
    tomadas = []
    for k, (a, b) in enumerate(cenas):
        qs = [q for q in quadros if a <= q["t"] < b] or quadros[-1:]
        if not qs:
            continue
        tomadas.append(_resumir_tomada(m, k, a, b, qs, hists.get(k), thumbs_dir))
    res = {"id": m["id"], "mtime": m["mtime"], "arquivo": m["arquivo"], "proxy": str(proxy), "fps_proxy": fps,
           "tomadas": tomadas, "quadros": _compactar(quadros)}
    if m["probe"].get("audio"):
        res["audio"] = analisar_audio(Path(m["arquivo"]))
    salvar_json(cache, res)
    return res


def _subdividir(cenas: list[tuple[float, float]], max_seg: float = 6.0, alvo: float = 4.0) -> list[tuple[float, float]]:
    """Planos-sequencia longos (comuns em celular) viram segmentos de ~4 s para selecao e miniaturas."""
    out = []
    for a, b in cenas:
        d = b - a
        if d <= max_seg:
            out.append((a, b))
            continue
        n = max(2, round(d / alvo))
        passo = d / n
        out.extend((a + i * passo, a + (i + 1) * passo) for i in range(n))
    return out


def _compactar(quadros: list[dict]) -> dict:
    """Guarda series temporais em colunas para reduzir o JSON."""
    chaves = ["t", "nitidez", "luma", "alto", "baixo", "sat", "mov", "cx", "cy"]
    out = {k: [round(q.get(k, 0.0), 4) for q in quadros] for k in chaves}
    out["rostos"] = [q.get("rostos", -1) for q in quadros]
    return out


def _resumir_tomada(m, k, a, b, qs, hist, thumbs_dir) -> dict:
    arr = lambda key: np.array([q[key] for q in qs], dtype=float)  # noqa: E731
    rg = np.array([q["rgb_neutro"] for q in qs]).mean(axis=0)
    com_face = [q for q in qs if "rostos" in q]
    movs = arr("mov")
    # enquadramento: se ha rostos em parte relevante dos quadros analisados, eles mandam no centro de interesse
    fq = [q for q in com_face if q.get("rostos", 0) > 0]
    base_c = fq if fq and len(fq) >= 0.25 * len(com_face) else qs
    cxs = np.array([q["cx"] for q in base_c], dtype=float)
    cys = np.array([q["cy"] for q in base_c], dtype=float)
    return {
        "id": f"{m['id']}_s{k + 1:02d}", "midia": m["id"], "inicio": round(a, 3), "fim": round(b, 3),
        "dur": round(b - a, 3), "nitidez": float(np.median(arr("nitidez"))),
        "luma": float(np.median(arr("luma"))), "p2": float(np.median(arr("p2"))), "p98": float(np.median(arr("p98"))),
        "alto": float(arr("alto").mean()), "baixo": float(arr("baixo").mean()), "sat": float(arr("sat").mean()),
        "rgb_neutro": [round(float(x), 2) for x in rg], "frac_neutro": float(arr("frac_neutro").mean()),
        "mov": float(movs.mean()), "tremor": float(movs.std()), "ruido": float(np.median(arr("ruido"))),
        "rostos": float(np.mean([q["rostos"] for q in com_face])) if com_face else 0.0,
        "area_rostos": float(np.mean([q["area_rostos"] for q in com_face])) if com_face else 0.0,
        "cx": float(np.median(cxs)), "cy": float(np.median(cys)),
        "cx_var": float(cxs.std()),
        "hist": hist, "miniatura": str(thumbs_dir / f"{m['id']}_s{k + 1:02d}.jpg"),
        "fps_origem": m["probe"]["video"]["fps"], "hdr": m["probe"]["video"].get("hdr", False),
        "criacao": m["probe"].get("criacao"),
    }


def analisar_audio(src: Path) -> dict:
    """Loudness integrado e silencios (ffmpeg ebur128 + silencedetect)."""
    cp = run(["ffmpeg", "-i", src, "-vn", "-af", "silencedetect=n=-38dB:d=0.4,ebur128=peak=true", "-f", "null", "-"],
             quiet=False)
    txt = cp.stderr
    sil, ini = [], None
    for ln in txt.splitlines():
        if "silence_start" in ln:
            ini = float(ln.split("silence_start:")[1].split()[0])
        elif "silence_end" in ln and ini is not None:
            fim = float(ln.split("silence_end:")[1].split()[0])
            sil.append([round(ini, 2), round(fim, 2)])
            ini = None
    lufs = None
    tp = None
    resumo = txt.split("Summary:")[-1] if "Summary:" in txt else ""
    for ln in resumo.splitlines():
        ln = ln.strip()
        if ln.startswith("I:"):
            lufs = float(ln.split()[1])
        if ln.startswith("Peak:"):
            tp = float(ln.split()[1])
    return {"lufs": lufs, "pico_dbtp": tp, "silencios": sil}


def analisar_imagem(m: dict, proj: Path) -> dict:
    img = cv2.imread(str(m["arquivo"]))
    if img is None:  # caminhos com acentos no Windows
        img = cv2.imdecode(np.fromfile(m["arquivo"], dtype=np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    s = PROXY_W * 2 / min(h, w)
    small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    d, _ = _metricas_quadro(small, None, com_faces=True)
    thumbs = proj / "00_catalogo" / "miniaturas"
    thumbs.mkdir(parents=True, exist_ok=True)
    th = thumbs / f"{m['id']}_s01.jpg"
    _imwrite(th, small)
    t = {"id": f"{m['id']}_s01", "midia": m["id"], "inicio": 0.0, "fim": 4.0, "dur": 4.0, "still": True,
         "nitidez": d["nitidez"], "luma": d["luma"], "p2": d["p2"], "p98": d["p98"], "alto": d["alto"],
         "baixo": d["baixo"], "sat": d["sat"], "rgb_neutro": d["rgb_neutro"], "frac_neutro": d["frac_neutro"],
         "mov": 0.0, "tremor": 0.0, "ruido": d["ruido"], "rostos": d.get("rostos", 0),
         "area_rostos": d.get("area_rostos", 0.0), "cx": d["cx"], "cy": d["cy"], "cx_var": 0.0,
         "hist": _hist(small), "miniatura": str(th), "fps_origem": 0, "hdr": False,
         "criacao": (m.get("probe") or {}).get("criacao")}
    return {"id": m["id"], "mtime": m["mtime"], "arquivo": m["arquivo"], "tomadas": [t]}


def analisar(cat: dict, proj: Path, workers: int = 3) -> dict:
    alvo = [m for m in cat["midias"] if m["tipo"] in ("video", "imagem") and "erro" not in m]
    log(f"Analisando {len(alvo)} midias (proxies, cenas, metricas, rostos)...")

    def um(m):
        try:
            return analisar_video(m, proj) if m["tipo"] == "video" else analisar_imagem(m, proj)
        except Exception as e:
            log(f"  ERRO ao analisar {m['nome']}: {e}")
            return {"id": m["id"], "erro": str(e)[:300], "tomadas": []}

    with ThreadPoolExecutor(workers) as ex:
        resultados = list(ex.map(um, alvo))
    tomadas = [t for r in resultados for t in r.get("tomadas", [])]
    an = {"tomadas": tomadas, "midias": {r["id"]: {k: v for k, v in r.items() if k not in ("tomadas", "quadros")}
                                          for r in resultados}}
    salvar_json(proj / "01_analise" / "analise.json", an)
    log(f"Analise: {len(tomadas)} tomadas em {len(resultados)} midias")
    return an


# ----------------------------------------------------------------------------- folhas de contato
def _fonte(tam: int):
    for nome in ("segoeuib.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(nome, tam)
        except OSError:
            continue
    return ImageFont.load_default()


def folhas_de_contato(tomadas: list[dict], destino: Path, por_folha: int = 24, colunas: int = 6,
                      titulo: str = "Tomadas") -> list[Path]:
    """Grade de miniaturas com id, tempo, nota e problemas - para revisao visual (inclusive pelo Claude)."""
    destino.mkdir(parents=True, exist_ok=True)
    for f in destino.glob("folha_*.jpg"):
        f.unlink()
    saidas = []
    cel_w = 300
    for p in range(math.ceil(len(tomadas) / por_folha)):
        grupo = tomadas[p * por_folha:(p + 1) * por_folha]
        thumbs = []
        for t in grupo:
            try:
                im = Image.open(t["miniatura"]).convert("RGB")
            except Exception:
                im = Image.new("RGB", (cel_w, cel_w), (40, 40, 40))
            im.thumbnail((cel_w, int(cel_w * 1.78)))
            thumbs.append(im)
        cel_h = max(im.height for im in thumbs) + 58
        linhas = math.ceil(len(grupo) / colunas)
        folha = Image.new("RGB", (colunas * cel_w, linhas * cel_h + 40), (18, 18, 18))
        dr = ImageDraw.Draw(folha)
        dr.text((10, 8), f"{titulo} - folha {p + 1}", font=_fonte(22), fill=(240, 240, 240))
        f1, f2 = _fonte(17), _fonte(14)
        for i, (t, im) in enumerate(zip(grupo, thumbs)):
            x, y = (i % colunas) * cel_w, 40 + (i // colunas) * cel_h
            folha.paste(im, (x + (cel_w - im.width) // 2, y))
            nota = t.get("nota_auto")
            cor = (120, 220, 120) if (nota or 0) >= 0.6 else (230, 200, 90) if (nota or 0) >= 0.4 else (230, 110, 110)
            dr.text((x + 6, y + im.height + 2),
                    f"{t['id']}  {fmt_tc(t['inicio'])}-{fmt_tc(t['fim'])}", font=f1, fill=(255, 255, 255))
            prob = ",".join(t.get("problemas", []))[:34]
            dr.text((x + 6, y + im.height + 24), f"nota {nota if nota is not None else '-'} {prob}", font=f2, fill=cor)
        out = destino / f"folha_{p + 1:02d}.jpg"
        folha.save(out, quality=85)
        saidas.append(out)
    return saidas
