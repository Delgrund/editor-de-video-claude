"""PACOTE DE PUBLICACAO: o que falta entre o MP4 pronto e o post.

Gera em <pasta do video>/<video>_publicacao/ (nunca sobrescreve: _02, _03...):
  capa_01.jpg ...   quadros do proprio video bons para capa, em resolucao cheia
  capas_folha.jpg   todos lado a lado, com o recorte 3:4 da grade do perfil marcado
  publicacao.md     a fala do video, o espaco da legenda do post (o Claude escreve) e a checagem do rotulo de IA
Nao publica nada e nao envia nada para fora.
"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from . import audio_tools, zona
from .common import ler_json, log, probe, run, salvar_json
from .qc import _ler_srt

# Instagram/Facebook, anuncio de 02/12/2026 (conferido na imprensa em 18/12/2026; confirmar na Central de Ajuda):
# conteudo REALISTA feito ou bastante alterado com IA sem rotulo sai das recomendacoes. Vale para imagem, video e audio
# (voz clonada inclusive). Animacao, ilustracao e ajuste pequeno (cor, corte, limpeza de ruido) nao pedem rotulo.
REGRA_IA = "https://techcrunch.com/2026/12/02/instagram-cracks-down-on-undisclosed-realistic-ai-generated-content/"
_MARCAS = {
    "voz": r"eleven\s?labs|voz[ _-]?(clonada|clone|ia|sintetica)|voice[ _-]?clone|clone[ _-]?d?a?[ _-]?voz|heygen|xtts|tts",
    "musica": r"suno|udio|lyria|musica[ _-]?(ia|gerada)|music[ _-]?gen|elevenmusic",
    "video": r"veo[ _-]?\d|google[ _-]?flow|kling|runway|sora|hailuo|seedance|luma[ _-]?ray|muse[ _-]?video|lipsync|avatar[ _-]?(?:ia|ai)|higgsfield",
    "imagem": r"midjourney|nano[ _-]?banana|gpt[ _-]?image|dall[ _-]?e|imagen[ _-]?\d|flux[ _-]?\d|firefly|gemini[ _-]?generated",
}
MARCAS = {k: re.compile(rf"(?<![a-z0-9])({v})(?![a-z])", re.I) for k, v in _MARCAS.items()}
PEDE_ROTULO = {"voz": True, "video": True, "imagem": True, "musica": True}


# ----------------------------------------------------------------------------- capa
def nota_capa(m: dict, rostos: list[tuple], nitidez_ref: float) -> float:
    """Nitidez (contra o proprio video), luz, cor e rosto num lugar que a grade nao corta."""
    nit = min(1.0, m["nitidez"] / max(nitidez_ref, 1e-6))
    luz = 1 - min(1.0, abs(m["luma_media"] - 0.45) / 0.35) - min(0.5, 4 * m["alto"])
    contraste = min(1.0, (m["p98"] - m["p2"]) / 0.75)
    rosto = 0.0
    if rostos:
        x, y, w, h = max(rostos, key=lambda r: r[2] * r[3])[:4]
        dentro = 0.14 < y and y + h < 0.80 and x > 0.02 and x + w < 0.98
        rosto = min(1.0, w / 0.28) * (1.0 if dentro else 0.4)
    return round(0.34 * nit + 0.18 * max(0.0, luz) + 0.14 * contraste + 0.06 * min(1.0, m["sat"] / 0.35) + 0.28 * rosto, 4)


def olhos_fechados(img: np.ndarray) -> bool:
    """Rosto principal de olhos fechados? Mede a altura do trecho escuro (iris) na coluna central de cada olho.

    So opina com rosto grande (olhos a 60 px ou mais um do outro). Maquiagem pesada ou oculos escuros podem enganar:
    serve para ordenar as capas, nao para excluir.
    """
    from .qc import _DET, _boca_e_queixo
    _boca_e_queixo(img)  # carrega o detector
    if "det" not in _DET:
        return False
    _, dd = _DET["det"].detect(img)
    if dd is None or not len(dd):
        return False
    d = max(dd, key=lambda r: r[2] * r[3])
    e = float(np.hypot(d[6] - d[4], d[7] - d[5]))
    if e < 60:
        return False
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    abertura = []
    for x, y in ((d[4], d[5]), (d[6], d[7])):
        col = g[max(0, int(y - 0.13 * e)):int(y + 0.13 * e), max(0, int(x - 0.07 * e)):int(x + 0.07 * e)]
        pele = g[int(y + 0.2 * e):int(y + 0.45 * e), max(0, int(x - 0.15 * e)):int(x + 0.15 * e)]
        if col.size and pele.size:
            abertura.append(float((col.mean(axis=1) < 0.55 * np.median(pele)).sum()) / e)
    return bool(abertura) and max(abertura) < 0.06


def _quadro(video: Path, t: float) -> np.ndarray | None:
    cp = run(["ffmpeg", "-ss", f"{t:.3f}", "-i", video, "-frames:v", 1, "-f", "image2pipe", "-c:v", "png", "-"], texto=False)
    return cv2.imdecode(np.frombuffer(cp.stdout, np.uint8), cv2.IMREAD_COLOR) if cp.stdout else None


def capas(video: Path, pasta: Path, quantas: int = 6) -> list[dict]:
    from .analyzer import _faces, _imwrite, _metricas_quadro
    p = probe(video)
    v, dur = p["video"], p["video"].get("duracao") or p["duracao"]
    passo = max(0.25, dur / 160)
    lw = int(round(v["w"] * 640 / v["h"] / 2)) * 2
    cp = run(["ffmpeg", "-i", video, "-an", "-vf", f"fps={1 / passo:.5f}:start_time=0:round=up,scale={lw}:640", "-f", "rawvideo", "-pix_fmt",
              "bgr24", "-"], texto=False)
    q = np.frombuffer(cp.stdout, np.uint8)
    q = q[: len(q) // (lw * 640 * 3) * lw * 640 * 3].reshape(-1, 640, lw, 3)
    ms = [_metricas_quadro(img.copy(), None, False)[0] for img in q]
    ref = float(np.percentile([m["nitidez"] for m in ms], 85)) if ms else 1.0
    cand = []
    for k, (img, m) in enumerate(zip(q, ms)):
        t = k * passo
        if m["luma_media"] < 0.06 or t > dur - 0.2:  # fade
            continue
        cand.append({"t": round(t, 2), "nota": nota_capa(m, _faces(img.copy()), ref)})
    cand.sort(key=lambda c: -c["nota"])
    for c in cand[:40]:
        img = _quadro(video, c["t"])
        c["olhos_fechados"] = img is not None and olhos_fechados(img)
        if c["olhos_fechados"]:
            c["nota"] = round(c["nota"] * 0.6, 4)
    cand.sort(key=lambda c: -c["nota"])
    escolha: list[dict] = []
    for vao in (dur / (quantas + 2), 0.8):  # primeiro espalhadas pelo video; se faltar, aceita mais proximas
        for c in cand:
            if len(escolha) < quantas and all(abs(c["t"] - e["t"]) >= vao for e in escolha):
                escolha.append(c)
    folha = []
    for k, c in enumerate(escolha, 1):
        arq = pasta / f"capa_{k:02d}.jpg"
        run(["ffmpeg", "-ss", f"{c['t']:.3f}", "-i", video, "-frames:v", 1, "-vf", "scale=out_range=full,format=yuvj444p", "-q:v", 2, arq])
        c["arquivo"] = str(arq)
        img = cv2.imdecode(np.fromfile(str(arq), np.uint8), cv2.IMREAD_COLOR)
        img = cv2.resize(img, (lw, 640), interpolation=cv2.INTER_AREA)
        if zona.vale_para(v["w"], v["h"]):  # a grade do perfil mostra o miolo 3:4
            h = int(lw * 4 / 3)
            y0 = (640 - h) // 2
            img[:y0], img[y0 + h:] = img[:y0] // 3, img[y0 + h:] // 3
        cv2.putText(img, f"{k}  {c['t']:.1f}s", (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        folha.append(img)
    if folha:
        _imwrite(pasta / "capas_folha.jpg", np.hstack(folha))
    return escolha


# ----------------------------------------------------------------------------- rotulo de IA
def _com_c2pa(arq: Path) -> bool:
    """Credencial de conteudo de ferramenta de IA gravada no arquivo (C2PA / IPTC)."""
    try:
        n = arq.stat().st_size
        with open(arq, "rb") as f:
            b = f.read(3_000_000)
            if n > 6_000_000:
                f.seek(n - 3_000_000)
                b += f.read()
    except OSError:
        return False
    return b"trainedAlgorithmicMedia" in b or b"TrainedAlgorithmicMedia" in b


def pistas_ia(video: Path, proj: Path) -> list[dict]:
    """Pistas de IA no plano e nos arquivos usados. Pista nao e prova: quem confirma e o usuario."""
    fontes: set[Path] = {Path(video)}
    textos: list[tuple[str, str]] = []
    m = re.search(r"_(v\d{3})_", Path(video).name)
    edl = ler_json(proj / "03_render" / m[1] / "edl.json") if m else None
    if edl:
        usados = [c.get("fonte") for c in edl.get("clipes", [])]
        for k in ("musica", "narracao"):
            x = edl.get(k)
            usados.append(x if isinstance(x, str) else (x or {}).get("arquivo") if isinstance(x, dict) else None)
        usados += [g.get("arquivo") for g in edl.get("graficos", [])]
        for u in filter(None, usados):
            fontes.add(Path(u))
            textos.append((Path(u).name, "/".join(Path(u).parts[-3:])))
        textos.append(("briefing", str(edl.get("briefing", ""))))
    elif (proj / "00_voz").exists():  # filme feito fora do planner (Remotion): olhar a pasta de voz
        textos += [(f.name, f.name) for f in (proj / "00_voz").rglob("*") if f.is_file()]
    for arq in list((proj).glob("*.md")) + list((proj / "02_plano").glob("*.md")):
        textos.append((arq.name, arq.read_text(encoding="utf-8", errors="ignore")[:200_000]))
    out, vistos = [], set()
    for nome, txt in textos:
        for tipo, rx in MARCAS.items():
            if (a := rx.search(txt)) and (nome, tipo) not in vistos:
                vistos.add((nome, tipo))
                out.append({"tipo": tipo, "pista": a[0], "onde": nome})
    for f in fontes:
        if f.is_file() and _com_c2pa(f):
            out.append({"tipo": "video", "pista": "credencial C2PA de conteudo gerado por IA", "onde": f.name})
    return out


def veredito_ia(declarado: list[str] | None, pistas: list[dict]) -> str:
    if declarado is not None:
        tipos = [t.lower() for t in declarado]
        if pede := [t for t in tipos if PEDE_ROTULO.get(t, True)]:
            return f"**LIGAR o rotulo de IA ao publicar** (informado: {', '.join(pede)}), se for realista."
        outros = sorted({p["tipo"] for p in pistas})
        return "Informado: nada feito com IA. Nao precisa de rotulo." + (
            f" **Mas ha pistas de {', '.join(outros)}: confirmar.**" if outros else "")
    if pistas:
        return f"**PROVAVELMENTE PRECISA do rotulo de IA** (pistas de {', '.join(sorted({p['tipo'] for p in pistas}))}). Confirmar antes de postar."
    return "Nenhuma pista de IA encontrada. Se houver voz, imagem ou video realista gerado por IA, ligue o rotulo mesmo assim."


# ----------------------------------------------------------------------------- pacote
def fala(video: Path, pasta: Path, srt: Path | None, modelo: str, idioma: str) -> tuple[str, str]:
    """(texto, de onde veio)"""
    srt = srt or (video.with_suffix(".srt") if video.with_suffix(".srt").exists() else None)
    if srt:
        return " ".join(b["texto"] for b in _ler_srt(srt)), f"legenda {Path(srt).name}"
    if not probe(video).get("audio"):
        return "", "video sem audio"
    tr = audio_tools.transcrever(video, modelo=modelo, idioma=idioma, cache=pasta / "transcricao.json")
    segs = [s for s in tr["segmentos"] if s.get("sem_fala", 0) < 0.6]
    return " ".join(s["texto"].strip() for s in segs), "transcricao automatica: conferir nomes"


def gerar(video: Path, proj: Path, srt: Path | None = None, ia: list[str] | None = None, modelo: str = "small",
          idioma: str = "pt") -> dict:
    video = Path(video).resolve()
    destino = proj / "04_entrega"
    pasta, k = destino / f"{video.stem}_publicacao", 1
    while pasta.exists():
        k += 1
        pasta = destino / f"{video.stem}_publicacao_{k:02d}"
    pasta.mkdir(parents=True)
    cs = capas(video, pasta)
    texto, origem = fala(video, pasta, srt, modelo, idioma)
    pistas = pistas_ia(video, proj)
    ver = veredito_ia(ia, pistas)
    L = [f"# Publicacao: {video.name}", "", "## Capa",
         "Ver `capas_folha.jpg` (o claro no meio e o que aparece na grade do perfil, 3:4).", ""]
    L += [f"{n}. `{Path(c['arquivo']).name}` ({c['t']:.1f} s)" for n, c in enumerate(cs, 1)]
    L += ["", "## Legenda do post", "", "<!-- Claude: escrever aqui 2 opcoes a partir da fala e do briefing. Primeira linha curta e com o "
          "gancho (o app corta por volta de 125 caracteres); so fatos que estao no video ou no briefing; chamada clara; "
          "3 a 5 hashtags especificas; arroba do cliente e dos parceiros. -->", "", "_(a escrever)_", "",
          "## Rotulo de IA", "", ver, ""]
    L += [f"- {p['tipo']}: \"{p['pista']}\" em {p['onde']}" for p in pistas]
    L += ["", "Conteudo realista feito com IA e sem rotulo deixa de ser recomendado; isso inclui voz clonada. O rotulo em si, segundo "
          f"o Instagram, nao reduz o alcance. Fonte: {REGRA_IA}", "", "## Antes de postar", "",
          "- [ ] capa escolhida e texto da capa dentro do recorte 3:4", "- [ ] legenda do post revisada (nomes, arrobas, preco, data)",
          "- [ ] rotulo de IA conferido", "- [ ] musica liberada para conta comercial", "- [ ] autorizacao de imagem das pessoas que aparecem",
          "", f"## Fala do video ({origem})", "", texto or "_(sem fala)_", ""]
    (pasta / "publicacao.md").write_text("\n".join(L), encoding="utf-8")
    salvar_json(pasta / "publicacao.json", {"video": str(video), "capas": cs, "ia": {"veredito": ver, "pistas": pistas}, "fala": texto})
    log(f"{len(cs)} capas e publicacao.md -> {pasta}")
    return {"pasta": str(pasta), "capas": [c["arquivo"] for c in cs], "folha": str(pasta / "capas_folha.jpg"), "rotulo_ia": ver,
            "pistas_ia": pistas, "escrever": str(pasta / "publicacao.md")}
