"""Exporta a EDL como RASCUNHO NATIVO do CapCut Desktop (testado com CapCut 9.8, formato de rascunho 193.0.0).

O que vai para o CapCut (tudo editavel):
  - faixa de video com os cortes da edicao, velocidade e volume do som ambiente de cada clipe
  - midias "mezzanine": cada arquivo usado e renderizado INTEIRO (com sobras para recortar),
    ja convertido HDR->SDR e com a correcao de cor da edicao
  - faixa de musica (trecho escolhido + fades) e faixa de narracao
  - titulo, subtitulo e legendas como textos editaveis
  - cartela final como clipe de video
  - enquadramento por formato: 9:16 nativo, 1:1 por recorte guiado por rostos, 16:9 com fundo desfocado do CapCut

Nao vai: grafismos animados (o CapCut usa os proprios), ducking automatico, loudness final, LUT.

Seguranca: so CRIA pastas novas no diretorio de rascunhos; nunca altera rascunhos existentes.
O indice root_meta_info.json recebe a nova entrada apos backup (.bak_editor). Exige o CapCut FECHADO.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import time
import uuid
from pathlib import Path

from . import color
from .analyzer import TONEMAP
from .common import log, parse_formato, probe, run

RAIZ = Path(os.environ.get("LOCALAPPDATA", "")) / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft"
APPS = Path(os.environ.get("LOCALAPPDATA", "")) / "CapCut" / "Apps"
US = 1_000_000  # CapCut usa microssegundos


def _id() -> str:
    u = str(uuid.uuid4()).upper()
    return u[:24] + u[24:].lower()  # mesmo estilo dos ids do CapCut


def _us(t: float) -> int:
    return int(round(t * US))


def capcut_aberto() -> bool:
    import psutil
    return any((p.info["name"] or "").lower().startswith("capcut") for p in psutil.process_iter(["name"]))


def _fonte_capcut() -> str:
    versoes = sorted(APPS.glob("*/Resources/Font/SystemFont/CapCutSansText-Bold.otf"))
    return versoes[-1].as_posix() if versoes else "C:/Windows/Fonts/seguisb.ttf"


# ----------------------------------------------------------------------------- modelos
def _carregar_modelos() -> dict:
    """Pega modelos de material/segmento de um rascunho existente do proprio usuario (mesma versao do app)."""
    melhores = []
    for f in RAIZ.glob("*/draft_content.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        m = d.get("materials", {})
        tem = sum(bool(m.get(k)) for k in ("videos", "audios", "audio_fades", "speeds", "canvases"))
        melhores.append((tem, d.get("new_version", ""), f.stat().st_mtime, d))
    if not melhores:
        raise RuntimeError("Nenhum rascunho do CapCut encontrado para servir de modelo. Crie um projeto vazio no CapCut.")
    melhores.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    base = melhores[0][3]
    mods = {"base": base}
    for chave, (_, _, _, d) in [("todos", x) for x in melhores]:
        m = d["materials"]
        for tipo in ("videos", "audios", "audio_fades", "speeds", "canvases", "sound_channel_mappings",
                     "material_colors", "vocal_separations", "placeholder_infos", "beats", "texts"):
            if tipo not in mods and m.get(tipo):
                mods[tipo] = m[tipo][0]
        for tr in d["tracks"]:
            k = "seg_" + tr["type"]
            if k not in mods and tr["segments"]:
                mods[k] = tr["segments"][0]
                mods["track_" + tr["type"]] = {x: v for x, v in tr.items() if x != "segments"}
    falta = [k for k in ("videos", "audios", "speeds", "seg_video", "seg_audio") if k not in mods]
    if falta:
        raise RuntimeError(f"Rascunhos existentes nao tem modelos para: {falta}")
    return mods


# ----------------------------------------------------------------------------- midia
def preparar_midia(edl: dict, cfg: dict, destino: Path, relatorio: dict | None) -> dict:
    """Renderiza cada arquivo usado por inteiro (SDR + correcao de cor da edicao). Retorna {fonte: mezzanine}."""
    destino.mkdir(parents=True, exist_ok=True)
    corr_por_clipe = {s["clipe"]: s.get("correcao") for s in (relatorio or {}).get("segmentos", [])}
    lumas = [c["metricas"]["luma"] for c in edl["clipes"] if c.get("metricas")]
    luma_seq = sorted(lumas)[len(lumas) // 2] if lumas else None
    out = {}
    for c in edl["clipes"]:
        if c["tipo"] != "video" or c["fonte"] in out:
            continue
        src = Path(c["fonte"])
        mez = destino / f"{src.stem}_sdr.mp4"
        out[c["fonte"]] = mez
        if mez.exists():
            continue
        p = probe(src)
        corr = corr_por_clipe.get(c["id"]) or color.correcao_primaria(c["metricas"], cfg["cor"], luma_seq)
        vf = (TONEMAP if p["video"].get("hdr") else "format=yuv420p") + "," + color.cadeia_cor(corr, cfg["cor"], c["metricas"])
        run(["ffmpeg", "-i", src, "-vf", vf + ",format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "16",
             "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-c:a", "aac", "-b:a", "256k",
             "-movflags", "+faststart", mez], desc=f"  midia CapCut: {mez.name}")
    return out


def _cartela_mp4(png: Path, dur: float, destino: Path, fps: int) -> Path:
    out = destino / f"cartela_{png.stem.split('_')[-1]}.mp4"
    run(["ffmpeg", "-loop", "1", "-framerate", fps, "-t", f"{dur:.3f}", "-i", png, "-f", "lavfi", "-t", f"{dur:.3f}",
         "-i", "anullsrc=r=48000:cl=stereo", "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "16", "-c:a", "aac",
         "-shortest", out])
    return out


# ----------------------------------------------------------------------------- construtores
class _Rascunho:
    def __init__(self, mods: dict, W: int, H: int, fps: int):
        self.m = mods
        self.W, self.H, self.fps = W, H, fps
        base = copy.deepcopy(mods["base"])
        for k, v in base["materials"].items():
            if isinstance(v, list):
                base["materials"][k] = []
        base["tracks"] = []
        base["id"] = _id()
        base["name"] = ""
        base["canvas_config"] = {"ratio": "original", "width": W, "height": H, "background": None}
        base["fps"] = float(fps)
        base["cover"] = None
        base["static_cover_image_path"] = ""
        for k in ("keyframes",):
            base[k] = {t: [] for t in base.get(k, {})}
        self.d = base

    def _mat(self, tipo: str, **campos) -> str:
        obj = copy.deepcopy(self.m[tipo]) if tipo in self.m else {}
        obj.update(campos)
        obj["id"] = _id()
        self.d["materials"].setdefault(tipo, []).append(obj)
        return obj["id"]

    def _seg(self, tipo: str, material_id: str, ini_tl: float, dur_tl: float, ini_src: float | None, vel: float,
             refs: list[str], **campos) -> dict:
        s = copy.deepcopy(self.m["seg_" + tipo]) if ("seg_" + tipo) in self.m else copy.deepcopy(self.m["seg_video"])
        s.update({"id": _id(), "material_id": material_id, "extra_material_refs": refs,
                  "target_timerange": {"start": _us(ini_tl), "duration": _us(dur_tl)},
                  "source_timerange": None if ini_src is None else {"start": _us(ini_src), "duration": _us(dur_tl * vel)},
                  "speed": vel, "keyframe_refs": [], "common_keyframes": [], "group_id": "", "visible": True})
        s.update(campos)
        return s

    def faixa(self, tipo: str, segs: list[dict], nome: str = "") -> None:
        tr = copy.deepcopy(self.m.get("track_" + tipo, {"type": tipo, "flag": 0, "attribute": 0, "is_default_name": True}))
        tr.update({"id": _id(), "type": tipo, "segments": segs, "name": nome, "is_default_name": not nome})
        self.d["tracks"].append(tr)

    def video(self, arq: Path, ini_tl, dur_tl, ini_src, vel, volume, escala=1.0, ty=0.0, tx=0.0, fundo_blur=False):
        p = probe(arq)
        v = p["video"]
        mid = self._mat("videos", path=Path(arq).as_posix(), duration=_us(p["duracao"]), width=v["w"], height=v["h"],
                        material_name=Path(arq).name, has_audio=bool(p.get("audio")), type="video",
                        local_material_id=str(uuid.uuid4()), unique_id="", media_path="", reverse_path="",
                        intensifies_path="", intensifies_audio_path="", reverse_intensifies_path="")
        refs = [self._mat("speeds", speed=vel, mode=0, curve_speed=None),
                self._mat("placeholder_infos"),
                self._mat("canvases", type="canvas_blur" if fundo_blur else "canvas_color", blur=0.375 if fundo_blur else 0.0,
                          color="", image=""),
                self._mat("sound_channel_mappings"),
                self._mat("material_colors"),
                self._mat("vocal_separations")]
        clip = {"scale": {"x": escala, "y": escala}, "rotation": 0.0, "transform": {"x": tx, "y": ty},
                "flip": {"vertical": False, "horizontal": False}, "alpha": 1.0}
        return self._seg("video", mid, ini_tl, dur_tl, ini_src, vel, refs, volume=volume, last_nonzero_volume=1.0,
                         clip=clip, hdr_settings={"mode": 1, "intensity": 1.0, "nits": 1000})

    def audio(self, arq: Path, ini_tl, dur_tl, ini_src, volume, fade_in=0.0, fade_out=0.0, nome=None):
        p = probe(arq)
        mid = self._mat("audios", path=Path(arq).as_posix(), duration=_us(p["duracao"]), name=nome or Path(arq).stem,
                        type="extract_music", category_name="local_music", music_id=str(uuid.uuid4()), wave_points=[])
        refs = [self._mat("speeds", speed=1.0, mode=0, curve_speed=None), self._mat("placeholder_infos")]
        if fade_in or fade_out:
            refs.append(self._mat("audio_fades", type="audio_fade", fade_type=0, fade_in_duration=_us(fade_in),
                                  fade_out_duration=_us(fade_out)))
        if "beats" in self.m:
            refs.append(self._mat("beats"))
        refs += [self._mat("sound_channel_mappings"), self._mat("vocal_separations")]
        return self._seg("audio", mid, ini_tl, dur_tl, ini_src, 1.0, refs, volume=volume, last_nonzero_volume=1.0,
                         clip=None, uniform_scale=None, hdr_settings=None)

    def texto(self, txt: str, ini_tl, dur_tl, tamanho: float, y: float, cor=(1, 1, 1), negrito=True, borda=0.08,
              fonte: str = "", sombra=True, render_index=14000):
        conteudo = {"text": txt, "styles": [{
            "fill": {"alpha": 1.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": list(cor)}}},
            "font": {"path": fonte, "id": ""}, "size": tamanho, "bold": negrito, "italic": False, "underline": False,
            "strokes": [{"content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": [0, 0, 0]}}, "width": borda}]
            if borda else [],
            "range": [0, len(txt)]}]}
        campos = {"content": json.dumps(conteudo, ensure_ascii=False), "font_path": fonte, "font_size": tamanho,
                  "text_size": int(tamanho * 2.3), "has_shadow": sombra, "shadow_color": "#000000", "shadow_alpha": 0.6,
                  "border_color": "#000000", "border_width": borda, "text_color": "#FFFFFF", "alignment": 1,
                  "fixed_width": -1.0, "fixed_height": -1.0, "line_max_width": 0.86, "type": "text",
                  "use_effect_default_color": False, "words": {"start_time": [], "end_time": [], "text": []},
                  "current_words": {"start_time": [], "end_time": [], "text": []}}
        mid = self._mat("texts", **campos)
        clip = {"scale": {"x": 1.0, "y": 1.0}, "rotation": 0.0, "transform": {"x": 0.0, "y": y},
                "flip": {"vertical": False, "horizontal": False}, "alpha": 1.0}
        return self._seg("text", mid, ini_tl, dur_tl, None, 1.0, [], clip=clip, render_index=render_index,
                         uniform_scale={"on": True, "value": 1.0}, hdr_settings=None)


def _enquadrar(W, H, w, h, cx, cy, rostos) -> tuple[float, float, float, bool]:
    """Escala/deslocamento CapCut (unidade = meio canvas; y positivo = para cima) equivalentes ao render."""
    A, S = W / H, w / h
    if abs(A - S) < 0.01:
        return 1.0, 0.0, 0.0, False
    # CapCut encaixa ("contain") por padrao; calculamos a escala de "cover"
    if S > A:
        cw, ch = h * A, h
    else:
        cw, ch = w, w / A
    if (cw * ch) / (w * h) < 0.45:  # recorte agressivo demais: mantem inteiro sobre fundo desfocado
        return 1.0, 0.0, 0.0, True
    escala = (W / H) / S if S < A else S / (W / H)
    if S < A:  # fonte mais alta que o canvas (ex.: vertical em 1:1): desloca na vertical
        frac = 0.36 if rostos else 0.45
        y0 = min(max(cy * h - ch * frac, 0), h - ch)
        centro = y0 + ch / 2
        desloc_px = (h / 2 - centro) / ch * H  # em pixels do canvas
        return escala, -desloc_px / (H / 2), 0.0, False
    x0 = min(max(cx * w - cw / 2, 0), w - cw)
    centro = x0 + cw / 2
    desloc_px = (w / 2 - centro) / cw * W
    return escala, 0.0, desloc_px / (W / 2), False


# ----------------------------------------------------------------------------- principal
def exportar(edl: dict, proj: Path, cfg: dict, formato: str, versao: str, nome: str | None = None) -> Path:
    if capcut_aberto():
        raise RuntimeError("Feche o CapCut antes de exportar (ele reescreve o indice de projetos ao fechar).")
    W, H = parse_formato(formato)
    fps = int(edl["fps"])
    mods = _carregar_modelos()
    pasta_midia = proj / "05_capcut" / "midia"
    rel_path = next((proj / "03_render" / versao).glob("*/relatorio_render.json"), None)
    relatorio = json.loads(rel_path.read_text(encoding="utf-8")) if rel_path else None
    mez = preparar_midia(edl, cfg, pasta_midia, relatorio)
    r = _Rascunho(mods, W, H, fps)
    vol_amb = 10 ** (cfg["audio"]["ambiente_db"] / 20)
    segs_v = []
    for c in edl["clipes"]:
        if c["tipo"] == "cartela":
            png = next((proj / "03_render" / versao).glob(f"*/graficos/cartela_{W}x{H}.png"), None)
            if png is None:
                from . import graphics
                png = pasta_midia / f"cartela_{W}x{H}.png"
                graphics.cartela(W, H, c.get("logo"), c.get("texto"), cfg["graficos"], png)
            mp4 = _cartela_mp4(png, c["duracao"], pasta_midia, fps)
            segs_v.append(r.video(mp4, c["timeline_inicio"], c["duracao"], 0.0, 1.0, 0.0))
            continue
        arq = mez[c["fonte"]]
        pv = probe(arq)["video"]
        esc, ty, tx, blur = _enquadrar(W, H, pv["w"], pv["h"], c.get("cx", 0.5), c.get("cy", 0.5),
                                       c.get("metricas", {}).get("rostos", 0) > 0)
        vol = {"mudo": 0.0, "ambiente": vol_amb, "voz": 1.0}.get(c.get("audio", "mudo"), 0.0)
        segs_v.append(r.video(arq, c["timeline_inicio"], c["duracao"], c["inicio"], float(c.get("velocidade", 1.0)),
                              vol, esc, ty, tx, blur))
    r.faixa("video", segs_v)
    T = float(edl["duracao"])
    mus = edl.get("musica")
    if mus:
        vol = 10 ** (float(mus.get("volume_db", -8)) / 20)
        r.faixa("audio", [r.audio(Path(mus["arquivo"]), 0.0, T, float(mus["inicio"]), vol, float(mus.get("fade_in", 0.3)),
                                  float(mus.get("fade_out", 2.0)), "Trilha")], "Musica")
    n = edl.get("narracao")
    if n:
        dn = probe(n["arquivo"])["duracao"]
        ini = float(n["timeline_inicio"])
        r.faixa("audio", [r.audio(Path(n["arquivo"]), ini, min(dn, T - ini), 0.0, 1.0, 0.0, 0.0, "Narracao")], "Narracao")
    fonte = _fonte_capcut()
    vertical = H > W
    textos = []
    for g in edl.get("graficos", []):
        if g["tipo"] == "titulo":
            y = 0.60 if vertical else 0.16
            textos.append(r.texto(g["texto"], g["inicio"], g["fim"] - g["inicio"], 15.0 if vertical else 12.0, y, fonte=fonte))
            if g.get("sub"):
                textos.append(r.texto(g["sub"].upper(), g["inicio"], g["fim"] - g["inicio"], 5.5 if vertical else 4.5,
                                      y - (0.13 if vertical else 0.22), cor=(0.96, 0.84, 0.54), borda=0.05, fonte=fonte))
        elif g["tipo"] == "lower_third":
            textos.append(r.texto(f"{g['texto']}\n{g.get('sub') or ''}".strip(), g["inicio"], g["fim"] - g["inicio"],
                                  6.0, -0.55, fonte=fonte))
    if textos:
        r.faixa("text", textos, "Titulos")
    srt = next((proj / "03_render" / versao).glob("*/legendas.srt"), None)
    if srt and edl.get("legendas", {}).get("ativo"):
        legs = []
        for bloco in srt.read_text(encoding="utf-8").strip().split("\n\n"):
            linhas = bloco.strip().splitlines()
            if len(linhas) < 3:
                continue
            a, b = [x.strip() for x in linhas[1].split("-->")]
            ts = lambda s: int(s[:2]) * 3600 + int(s[3:5]) * 60 + float(s[6:].replace(",", "."))  # noqa: E731
            legs.append(r.texto(" ".join(linhas[2:]), ts(a), ts(b) - ts(a), 7.5 if vertical else 6.0,
                                -0.48 if vertical else -0.80, fonte=fonte, render_index=15000))
        if legs:
            r.faixa("text", legs, "Legendas")
    r.d["duration"] = _us(T)
    # ---------- pasta do rascunho
    nome = nome or f"{edl.get('projeto') or proj.name} {formato.replace(':', 'x')} {versao}"
    pasta = RAIZ / nome
    if pasta.exists():
        raise FileExistsError(f"Ja existe um rascunho chamado '{nome}' no CapCut. Nada foi alterado.")
    pasta.mkdir(parents=True)
    agora_us = int(time.time() * US)
    conteudo = json.dumps(r.d, ensure_ascii=False, separators=(",", ":"))
    (pasta / "draft_content.json").write_text(conteudo, encoding="utf-8")
    tl = pasta / "Timelines" / r.d["id"]
    tl.mkdir(parents=True)
    (tl / "draft_content.json").write_text(conteudo, encoding="utf-8")
    (pasta / "Timelines" / "project.json").write_text(json.dumps({
        "config": {"color_space": -1, "hdr_vivid": False, "mixed_track_mode_on": False,
                   "render_index_track_mode_on": False, "use_float_render": False},
        "create_time": agora_us, "id": _id(), "main_timeline_id": r.d["id"],
        "timelines": [{"create_time": agora_us, "id": r.d["id"], "is_marked_delete": False, "name": "Linha do tempo 01",
                       "update_time": agora_us}], "update_time": agora_us, "version": 0}), encoding="utf-8")
    draft_id = _id()
    materiais_meta = []
    for v in r.d["materials"]["videos"]:
        materiais_meta.append({"ai_group_type": "", "create_time": int(time.time()), "duration": v["duration"],
                               "enter_from": 0, "extra_info": Path(v["path"]).name, "file_Path": v["path"],
                               "height": v["height"], "id": str(uuid.uuid4()), "import_time": int(time.time()),
                               "import_time_ms": agora_us, "item_source": 1, "material_color_tag": "", "md5": "",
                               "metetype": "video", "roughcut_time_range": {"duration": v["duration"], "start": 0},
                               "sub_time_range": {"duration": -1, "start": -1}, "type": 0, "width": v["width"]})
    meta_modelo = next((json.loads(f.read_text(encoding="utf-8")) for f in RAIZ.glob("*/draft_meta_info.json")), {})
    meta = {k: v for k, v in meta_modelo.items()}
    meta.update({"draft_cover": "", "draft_fold_path": pasta.as_posix(), "draft_id": draft_id, "draft_name": nome,
                 "draft_root_path": RAIZ.as_posix(), "draft_materials": [{"type": 0, "value": materiais_meta},
                                                                         {"type": 1, "value": []}, {"type": 2, "value": []},
                                                                         {"type": 3, "value": []}, {"type": 6, "value": []},
                                                                         {"type": 7, "value": []}, {"type": 8, "value": []}],
                 "draft_materials_copied_info": [], "draft_segment_extra_info": [], "tm_draft_create": agora_us,
                 "tm_draft_modified": agora_us, "tm_duration": _us(T), "draft_timeline_materials_size_": 0,
                 "draft_enterprise_info": {"draft_enterprise_extra": "", "draft_enterprise_id": "",
                                           "draft_enterprise_name": "", "enterprise_material": []}})
    (pasta / "draft_meta_info.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (pasta / "draft_settings").write_text(f"[General]\ndraft_create_time={int(time.time())}\n"
                                          f"draft_last_edit_time={int(time.time())}\nreal_edit_seconds=0\n", encoding="utf-8")
    _registrar_no_indice(pasta, nome, draft_id, T)
    log(f"Rascunho CapCut criado: {pasta}")
    return pasta


def _registrar_no_indice(pasta: Path, nome: str, draft_id: str, T: float) -> None:
    idx = RAIZ / "root_meta_info.json"
    if not idx.exists():
        return
    bak = idx.with_suffix(".json.bak_editor")
    shutil.copy2(idx, bak)
    d = json.loads(idx.read_text(encoding="utf-8"))
    lista = d.get("all_draft_store", [])
    modelo = copy.deepcopy(lista[0]) if lista else {}
    agora = int(time.time() * US)
    modelo.update({"draft_cover": (pasta / "draft_cover.jpg").as_posix(), "draft_fold_path": pasta.as_posix(),
                   "draft_id": draft_id, "draft_name": nome, "draft_json_file": (pasta / "draft_content.json").as_posix(),
                   "draft_root_path": str(RAIZ), "tm_draft_create": agora, "tm_draft_modified": agora,
                   "tm_duration": _us(T), "draft_timeline_materials_size": 0, "draft_new_version": ""})
    lista.insert(0, modelo)
    d["all_draft_store"] = lista
    idx.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
