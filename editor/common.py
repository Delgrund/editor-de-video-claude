"""Utilitarios compartilhados: localizar FFmpeg, executar comandos, ffprobe, caminhos e versoes."""
from __future__ import annotations

import functools
import glob
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELOS = ROOT / "modelos"

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".mxf", ".m4v", ".mts", ".m2ts", ".webm", ".3gp"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aif", ".aiff"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}
DOC_EXT = {".txt", ".md", ".pdf", ".docx", ".yaml", ".yml", ".json"}
LUT_EXT = {".cube", ".3dl"}
FONT_EXT = {".ttf", ".otf"}


def _find_bin(name: str) -> str:
    p = shutil.which(name)
    if p:
        return p
    pats = [
        os.path.expandvars(rf"%LOCALAPPDATA%\Microsoft\WinGet\Links\{name}.exe"),
        os.path.expandvars(rf"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\ffmpeg-*\bin\{name}.exe"),
    ]
    for pat in pats:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    raise FileNotFoundError(f"{name} nao encontrado. Instale com: winget install Gyan.FFmpeg")


@functools.cache
def ffmpeg() -> str:
    return _find_bin("ffmpeg")


@functools.cache
def ffprobe() -> str:
    return _find_bin("ffprobe")


class ErroFFmpeg(RuntimeError):
    pass


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run(args: list, cwd: Path | None = None, desc: str = "", quiet: bool = True,
        texto: bool = True) -> subprocess.CompletedProcess:
    """Executa um comando (ffmpeg/ffprobe). Em erro, levanta ErroFFmpeg com o final do stderr.

    texto=False: stdout em bytes (quadros/imagens por pipe)."""
    args = [str(a) for a in args]
    if args[0] == "ffmpeg":
        args[0] = ffmpeg()
        args[1:1] = ["-hide_banner", "-nostdin", "-y"] + (["-loglevel", "error"] if quiet else [])
    elif args[0] == "ffprobe":
        args[0] = ffprobe()
    if desc:
        log(desc)
    t0 = time.time()
    if texto:
        cp = subprocess.run(args, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    else:
        cp = subprocess.run(args, cwd=str(cwd) if cwd else None, capture_output=True)
        cp.stderr = (cp.stderr or b"").decode("utf-8", "replace")
    if cp.returncode != 0:
        tail = "\n".join((cp.stderr or "").strip().splitlines()[-25:])
        raise ErroFFmpeg(f"Falha ({cp.returncode}) em: {' '.join(args[:6])}...\n{tail}")
    cp.elapsed = time.time() - t0  # type: ignore[attr-defined]
    return cp


def _fps(rate: str | None) -> float:
    if not rate or rate in ("0/0", "N/A"):
        return 0.0
    if "/" in rate:
        n, d = rate.split("/")
        return float(n) / float(d) if float(d) else 0.0
    return float(rate)


def probe(path: Path | str) -> dict:
    cp = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    data = json.loads(cp.stdout)
    fmt = data.get("format", {})
    out: dict = {"duracao": float(fmt.get("duration") or 0), "bytes": int(fmt.get("size") or 0),
                 "container": fmt.get("format_name"), "tags": fmt.get("tags", {})}
    v = next((s for s in data["streams"] if s["codec_type"] == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    if v:
        w, h = int(v.get("width", 0)), int(v.get("height", 0))
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(float(sd["rotation"]))
        if "rotate" in v.get("tags", {}):
            rot = int(v["tags"]["rotate"])
        if abs(rot) % 180 == 90:
            w, h = h, w
        trc = v.get("color_transfer", "")
        out["video"] = {
            "codec": v.get("codec_name"), "w": w, "h": h, "rotacao": rot,
            "fps": round(_fps(v.get("avg_frame_rate")) or _fps(v.get("r_frame_rate")), 3),
            "pix_fmt": v.get("pix_fmt"), "transfer": trc, "primaries": v.get("color_primaries", ""),
            "hdr": trc in ("smpte2084", "arib-std-b67"),
            "bits": 10 if "10" in (v.get("pix_fmt") or "") else 8,
            "duracao": float(v.get("duration") or out["duracao"] or 0),
        }
        if out["video"]["codec"] in ("png", "mjpeg", "bmp", "tiff", "webp") and out["duracao"] < 0.1:
            out["imagem"] = True
    if a:
        out["audio"] = {"codec": a.get("codec_name"), "canais": int(a.get("channels", 0)),
                        "sr": int(a.get("sample_rate", 0)), "duracao": float(a.get("duration") or out["duracao"] or 0)}
    ct = (out["tags"].get("creation_time") or out["tags"].get("com.apple.quicktime.creationdate")
          or (v or {}).get("tags", {}).get("creation_time"))
    out["criacao"] = ct
    return out


def classificar(p: Path) -> str:
    e = p.suffix.lower()
    n = p.stem.lower()
    if p.name.startswith(".") or p.name.startswith("~"):
        return "ignorado"
    if e in VIDEO_EXT:
        return "video"
    if e in AUDIO_EXT:
        return "audio"
    if e in LUT_EXT:
        return "lut"
    if e in FONT_EXT:
        return "fonte"
    if e in IMAGE_EXT:
        if "logo" in n or "marca" in n:
            return "logo"
        if "ref" in n or "referencia" in n or "moodboard" in n:
            return "referencia"
        return "imagem"
    if e in DOC_EXT:
        return "documento"
    return "ignorado"


def slug(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower() or "projeto"


def proxima_versao(pasta: Path) -> str:
    pasta.mkdir(parents=True, exist_ok=True)
    nums = [int(m.group(1)) for d in pasta.iterdir() if (m := re.fullmatch(r"v(\d{3})", d.name))]
    return f"v{(max(nums) + 1) if nums else 1:03d}"


def garantir_nao_original(destino: Path, originais: list[Path]) -> None:
    """Protecao: nunca escrever sobre um arquivo original nem dentro da pasta de entrada."""
    d = destino.resolve()
    for o in originais:
        o = o.resolve()
        if d == o or (o.is_dir() and o in d.parents):
            raise PermissionError(f"Recusado: {d} sobrescreveria/escreveria dentro do material original ({o}).")


def ler_json(p: Path, padrao=None):
    p = Path(p)
    if not p.exists():
        return padrao
    return json.loads(p.read_text(encoding="utf-8"))


def salvar_json(p: Path, data) -> Path:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return p


def fmt_tc(t: float) -> str:
    m, s = divmod(max(t, 0), 60)
    return f"{int(m):02d}:{s:05.2f}"


def parse_formato(f: str) -> tuple[int, int]:
    f = f.strip().lower()
    mapa = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350),
            "16:9-4k": (3840, 2160), "9:16-4k": (2160, 3840), "16:9-720": (1280, 720)}
    if f in mapa:
        return mapa[f]
    m = re.fullmatch(r"(\d+)x(\d+)", f)
    if m:
        return int(m.group(1)), int(m.group(2))
    raise ValueError(f"Formato desconhecido: {f}. Use 9:16, 16:9, 1:1, 4:5 ou LxA.")


def nome_formato(w: int, h: int) -> str:
    from math import gcd
    g = gcd(w, h)
    return f"{w // g}x{h // g}" if (w // g, h // g) not in ((9, 16), (16, 9), (1, 1), (4, 5)) else f"{w // g}-{h // g}"
