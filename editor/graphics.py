"""MOTION GRAPHICS DESIGNER: titulos, lower thirds, logo/marca d'agua e cartela final.

Os graficos sao desenhados com Pillow em alta resolucao (PNG com alfa, tipografia real do sistema
ou da marca) e animados no FFmpeg com expressoes de easing (fade + subida suave, sem exageros).
"""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import zona
from .common import ROOT

FONTES_SIS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def fonte(nome: str, tam: int) -> ImageFont.FreeTypeFont:
    for cand in (Path(nome), ROOT / nome, ROOT / "config" / "fontes" / nome, FONTES_SIS / nome):
        if cand.exists():
            return ImageFont.truetype(str(cand), tam)
    try:
        return ImageFont.truetype(nome, tam)
    except OSError:
        return ImageFont.truetype(str(FONTES_SIS / "segoeui.ttf"), tam)


def _hex(c: str, a: int = 255) -> tuple:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def _texto_com_sombra(base: Image.Image, xy, txt, fnt, cor, sombra=True, espac=0, anchor="la"):
    if sombra:
        camada = Image.new("RGBA", base.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(camada)
        d.text((xy[0], xy[1] + max(2, fnt.size // 28)), txt, font=fnt, fill=(0, 0, 0, 200), anchor=anchor,
               spacing=espac)
        camada = camada.filter(ImageFilter.GaussianBlur(max(2, fnt.size // 14)))
        base.alpha_composite(camada)
    ImageDraw.Draw(base).text(xy, txt, font=fnt, fill=cor, anchor=anchor, spacing=espac)


def _quebrar(txt: str, fnt, larg_max: int) -> str:
    palavras, linhas, atual = txt.split(), [], ""
    for p in palavras:
        teste = (atual + " " + p).strip()
        if fnt.getlength(teste) <= larg_max or not atual:
            atual = teste
        else:
            linhas.append(atual)
            atual = p
    if atual:
        linhas.append(atual)
    return "\n".join(linhas)


def area_visivel(pos: dict) -> tuple[int, int, int, int]:
    """Retangulo do grafico no quadro, sem a sombra e a folga do PNG."""
    im = Image.open(pos["png"]).convert("RGBA").getchannel("A")
    x0, y0, x1, y1 = im.point(lambda v: 255 if v > 205 else 0).getbbox() or im.getbbox() or (0, 0, 1, 1)
    return pos["x"] + x0, pos["y"] + y0, pos["x"] + x1, pos["y"] + y1


def titulo(W: int, H: int, texto: str, sub: str | None, g: dict, destino: Path) -> dict:
    """Titulo central (terco medio). Retorna caminho + posicao de repouso."""
    base = min(W, H)
    f1 = fonte(g["fonte_titulo"], int(base * (0.15 if H > W else 0.10)))
    f2 = fonte(g.get("fonte_subtitulo", "seguisb.ttf"), int(base * (0.055 if H > W else 0.042)))
    yc = float(g.get("titulo_y", 0.20 if H > W else 0.42))
    t1 = _quebrar(texto, f1, int(W * 0.84))
    if zona.vale_para(W, H):  # se o bloco desce ate a altura dos botoes do Reels, diminui a letra (mesma quebra)
        alt = ImageDraw.Draw(Image.new("L", (1, 1))).multiline_textbbox((0, 0), t1, font=f1, spacing=6)[3] + (base * 0.12 if sub else 0)
        if max(H * zona.PADRAO["topo"], H * yc - alt / 2) + alt > H * (zona.PADRAO["direita_desde"] - 0.01):
            f1 = fonte(g["fonte_titulo"], int(f1.size * 0.72 / 0.84))
            t1 = _quebrar(texto, f1, int(W * 0.72))
    img = Image.new("RGBA", (W, int(H * 0.5)), (0, 0, 0, 0))
    cy = img.height // 2 - (int(base * 0.03) if sub else 0)
    _texto_com_sombra(img, (W // 2, cy), t1, f1, _hex(g["cor_primaria"]), g.get("sombra", True), 6, anchor="mm")
    if sub:
        bb = ImageDraw.Draw(img).multiline_textbbox((W // 2, cy), t1, font=f1, anchor="mm")
        y2 = bb[3] + int(base * 0.035)
        _texto_com_sombra(img, (W // 2, y2), sub.upper(), f2, _hex(g["cor_destaque"]), g.get("sombra", True),
                          anchor="mt")
        # filete fino de destaque
        ImageDraw.Draw(img).line([(W // 2 - base * 0.06, bb[3] + base * 0.018), (W // 2 + base * 0.06,
                                  bb[3] + base * 0.018)], fill=_hex(g["cor_destaque"], 230), width=max(2, base // 400))
    img = img.crop(img.getbbox() or (0, 0, 1, 1))
    pad = int(base * 0.02)
    out = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (0, 0, 0, 0))
    out.alpha_composite(img, (pad, pad))
    out.save(destino)
    topo = int(H * zona.PADRAO["topo"]) if zona.vale_para(W, H) else 0  # titulo de 2-3 linhas nao sobe para a interface
    return {"png": str(destino), "x": (W - out.width) // 2, "y": max(topo, int(H * yc - out.height / 2))}


def lower_third(W: int, H: int, nome: str, cargo: str | None, g: dict, destino: Path, safe_inf: float) -> dict:
    base = min(W, H)
    f1 = fonte(g["fonte_titulo"], int(base * 0.048))
    f2 = fonte(g.get("fonte_subtitulo", "seguisb.ttf"), int(base * 0.036))  # semibold: legivel no celular
    w1 = int(f1.getlength(nome))
    w2 = int(f2.getlength(cargo or ""))
    largura = max(w1, w2) + int(base * 0.06)
    altura = int(base * (0.138 if cargo else 0.085))
    img = Image.new("RGBA", (largura, altura), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    barra = max(4, base // 180)
    d.rectangle([0, 0, barra, altura], fill=_hex(g["cor_destaque"]))
    x = barra + int(base * 0.022)
    linhas = [(nome, f1, int(altura * 0.08), g["cor_primaria"])] + ([(cargo, f2, int(altura * 0.57), g["cor_destaque"])] if cargo else [])
    # sombra macia em volta das duas linhas: letra pequena e colorida some na pele e em fundo claro
    halo = Image.new("RGBA", img.size, (0, 0, 0, 0))
    for txt, f, y, _ in linhas:
        ImageDraw.Draw(halo).text((x, y), txt, font=f, fill=(0, 0, 0, 190), stroke_width=max(2, base // 360), stroke_fill=(0, 0, 0, 190))
    img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(base / 270)))
    for txt, f, y, cor in linhas:
        _texto_com_sombra(img, (x, y), txt, f, _hex(cor), True)
    img.save(destino)
    return {"png": str(destino), "x": int(W * 0.07), "y": int(H * (1 - safe_inf) - altura)}


def logo(W: int, H: int, arquivo: str, g: dict, destino: Path, safe_inf: float) -> dict:
    im = Image.open(arquivo).convert("RGBA")
    larg = int(W * float(g.get("logo_largura", 0.16)))
    im = im.resize((larg, max(1, int(im.height * larg / im.width))), Image.LANCZOS)
    op = float(g.get("logo_opacidade", 0.9))
    if op < 1:
        a = im.getchannel("A").point(lambda v: int(v * op))
        im.putalpha(a)
    im.save(destino)
    m = int(min(W, H) * 0.05)
    pos = g.get("logo_posicao", "inf_dir")
    x = W - im.width - m if "dir" in pos else m
    if zona.vale_para(W, H):  # longe dos botoes e da borda do Reels
        x = int(W * (1 - zona.PADRAO["direita"])) - im.width if "dir" in pos else int(W * 0.065)
    y = int(H * (1 - safe_inf)) - im.height if "inf" in pos else int(H * (zona.PADRAO["topo"] + 0.005 if zona.vale_para(W, H) else 0.06))
    return {"png": str(destino), "x": x, "y": y}


def cartela(W: int, H: int, logo_arq: str | None, texto: str | None, g: dict, destino: Path) -> dict:
    """Cartela final (vinheta de encerramento): fundo escuro elegante, logo e texto/CTA."""
    img = Image.new("RGBA", (W, H), (12, 12, 14, 255))
    base = min(W, H)
    y = H // 2
    if logo_arq:
        lg = Image.open(logo_arq).convert("RGBA")
        lw = int(W * 0.42 if W < H else W * 0.26)
        lg = lg.resize((lw, int(lg.height * lw / lg.width)), Image.LANCZOS)
        img.alpha_composite(lg, ((W - lg.width) // 2, H // 2 - lg.height // 2 - (int(base * 0.05) if texto else 0)))
        y = H // 2 + lg.height // 2 + int(base * 0.02)
    if texto:
        f = fonte(g["fonte_texto"], int(base * 0.058))
        _texto_com_sombra(img, (W // 2, y), _quebrar(texto, f, int(W * 0.8)), f, _hex(g["cor_primaria"]), False,
                          anchor="mt" if logo_arq else "mm")
    img.convert("RGB").save(destino)
    return {"png": str(destino)}


def filtro_overlay(idx_in: int, base: str, saida: str, gfx: dict, fps: int) -> str:
    """Overlay animado. Animacoes: fade_subida (padrao), fade, fixo."""
    t0, t1 = float(gfx["inicio"]), float(gfx["fim"])
    fi, fo = float(gfx.get("fade_in", 0.45)), float(gfx.get("fade_out", 0.35))
    anim = gfx.get("animacao", "fade_subida")
    x, y = gfx["x"], gfx["y"]
    lab = f"g{idx_in}"
    pre = f"[{idx_in}:v]format=rgba"
    if anim != "fixo":
        pre += (f",fade=t=in:st={t0:.3f}:d={fi:.3f}:alpha=1,fade=t=out:st={max(t0, t1 - fo):.3f}:d={fo:.3f}:alpha=1")
    pre += f"[{lab}]"
    if anim == "fade_subida":
        dy = int(gfx.get("deslocamento", 28))
        p = f"clip((t-{t0:.3f})/{fi * 1.6:.3f},0,1)"
        yexpr = f"{y}+{dy}*pow(1-{p},3)"
    else:
        yexpr = str(y)
    ov = (f"[{base}][{lab}]overlay=x={x}:y='{yexpr}':eval=frame:enable='between(t,{t0:.3f},{t1:.3f})'"
          f":shortest=0[{saida}]")
    return pre + ";" + ov
