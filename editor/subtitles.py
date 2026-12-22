"""AUTO SUBTITLE GENERATOR: palavras com timestamps -> blocos legiveis -> ASS (queimado) + SRT (sidecar).

Regras de leitura: blocos curtos, quebra em pontuacao e pausas, duracao minima, area segura
(no 9:16 a legenda fica acima da interface do Instagram).
"""
from __future__ import annotations

from pathlib import Path


def blocos(pal: list[dict], max_palavras: int, max_chars: int, pausa: float = 0.45, dur_min: float = 0.7) -> list[dict]:
    """Agrupa palavras em blocos legiveis.

    Cada palavra pode trazer "g" = identificador do trecho de audio (tomada) de onde veio.
    Palavras de tomadas diferentes NUNCA entram no mesmo bloco: sem isso, a ultima frase de
    um depoimento e a primeira palavra do depoimento seguinte apareciam juntas na tela, e a
    legenda do proximo take comecava antes do seu corte.
    """
    out, atual = [], []
    for i, w in enumerate(pal):
        atual.append(w)
        txt = " ".join(x["p"] for x in atual)
        prox = pal[i + 1] if i + 1 < len(pal) else None
        fim_frase = w["p"].endswith((".", "!", "?", ";", ":")) or (w["p"].endswith(",") and len(atual) >= 2)
        troca_tomada = prox is not None and prox.get("g") != w.get("g")
        quebra = (len(atual) >= max_palavras or len(txt) >= max_chars or fim_frase or troca_tomada
                  or (prox is not None and prox["i"] - w["f"] > pausa) or prox is None)
        if quebra:
            out.append({"i": atual[0]["i"], "f": atual[-1]["f"], "palavras": list(atual), "texto": txt,
                        "g": atual[0].get("g")})
            atual = []
    for k, b in enumerate(out):  # duracao minima e emendas curtas
        prox = out[k + 1] if k + 1 < len(out) else None
        prox_i = prox["i"] if prox else None
        if b["f"] - b["i"] < dur_min:
            b["f"] = b["i"] + dur_min if prox_i is None else min(b["i"] + dur_min, prox_i - 0.02)
        # so emenda blocos da mesma tomada: nao segurar a legenda por cima do take seguinte
        if prox_i is not None and prox.get("g") == b.get("g") and 0 < prox_i - b["f"] < 0.25:
            b["f"] = prox_i - 0.02
        if prox_i is not None and b["f"] > prox_i - 0.02:
            b["f"] = prox_i - 0.02
    return out


def _ts_ass(t: float) -> str:
    h, r = divmod(max(t, 0), 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _ts_srt(t: float) -> str:
    ms = int(round(max(t, 0) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _ass_cor(hexa: str) -> str:
    """'#F3E5C3' -> '&H00C3E5F3' (ASS usa BGR)."""
    h = hexa.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def _limpa(p: str) -> str:
    return p.strip(".,!?;:\"'()").lower()


def _geometria(W: int, H: int) -> tuple[int, int]:
    """(tamanho da fonte, margem inferior) - a MESMA conta do estilo ASS abaixo."""
    vertical = H > W
    return int(H * (0.048 if vertical else 0.060)), int(H * (0.26 if vertical else 0.07))


def _margem_lateral(W: int, H: int) -> float:
    """No 9:16 a legenda para antes dos botoes do Instagram (ver editor/zona.py)."""
    return 0.135 if H / W > 1.7 else 0.08


def area_legenda(W: int, H: int, texto: str) -> tuple[int, int, int, int]:
    """Retangulo aproximado (x0, y0, x1, y1) que a legenda ocupa no quadro (alinhada embaixo, centralizada).

    Usado pelo QC para ver se a legenda cobre a boca/queixo e medir o contraste com o fundo.
    """
    tam, margem_v = _geometria(W, H)
    larg_max = int(W * (1 - 2 * _margem_lateral(W, H)))
    larg = min(larg_max, int(len(texto) * tam * 0.56) + tam)
    linhas = max(1, -(-int(len(texto) * tam * 0.56) // larg_max))
    y1 = H - margem_v + tam // 6
    y0 = max(0, y1 - int(linhas * tam * 1.25))
    x0 = max(0, (W - larg) // 2)
    return x0, y0, min(W, x0 + larg), min(H, y1)


def gerar(pal: list[dict], W: int, H: int, cfg_leg: dict, ass_out: Path, srt_out: Path, dur_total: float, fps=30) -> int:
    if cfg_leg.get("modo") == "dinamico":       # legendas dinamicas: editor/legenda_dinamica.py
        from . import legenda_dinamica
        return legenda_dinamica.gerar(pal, W, H, cfg_leg, ass_out, srt_out, dur_total, fps)
    vertical = H > W
    maxp = int(cfg_leg.get("max_palavras", 4)) if vertical else 9
    maxc = 26 if vertical else 42
    bl = [b for b in blocos(pal, maxp, maxc) if b["i"] < dur_total]
    caixa = cfg_leg.get("caixa") or ("alta" if cfg_leg.get("maiusculas") else "original")
    caps = caixa == "alta"
    tam, margem_v = _geometria(W, H)
    fonte = cfg_leg.get("fonte", "Segoe UI Semibold")
    # chaves opcionais (preset de legenda); sem elas o estilo e exatamente o de sempre
    base_cor = _ass_cor(cfg_leg["cor"]) if cfg_leg.get("cor") else "&H00FFFFFF"
    espac = float(cfg_leg.get("espacamento", 0))
    contorno = float(cfg_leg["contorno"]) if "contorno" in cfg_leg else max(2, tam // 14)
    sombra = float(cfg_leg["sombra"]) if "sombra" in cfg_leg else max(1, tam // 30)
    tam_ass = int(tam * float(cfg_leg.get("escala_fonte", 1.0)))
    desfoque = float(cfg_leg.get("desfoque", 0))
    pre = f"{{\\blur{desfoque:g}}}" if desfoque > 0 else ""
    destaque = _ass_cor(cfg_leg["destaque_cor"]) if cfg_leg.get("destaque_cor") else "&H0058D5F5"  # amarelo suave
    esc_dest = int(round(float(cfg_leg.get("destaque_escala", 1.0)) * 100))
    dest_palavras = {_limpa(x) for x in (cfg_leg.get("destaque") or [])}

    def _fmt(w: dict) -> str:
        t = w["p"].upper() if caps else (w["p"].lower() if caixa == "baixa" else w["p"])
        if dest_palavras and _limpa(w["p"]) in dest_palavras:
            esc = f"\\fscx{esc_dest}\\fscy{esc_dest}" if esc_dest != 100 else ""
            t = f"{{\\c{destaque}{esc}}}{t}{{\\c{base_cor}\\fscx100\\fscy100}}"
        return t
    cab = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Leg,{fonte},{tam_ass},{base_cor},{base_cor},&H00101010,&H78000000,0,0,0,0,100,100,{espac:g},0,1,{contorno:g},{sombra:g},2,{int(W * _margem_lateral(W, H))},{int(W * _margem_lateral(W, H))},{margem_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    linhas = []
    srt = []
    for n, b in enumerate(bl, 1):
        f = min(b["f"], dur_total - 0.05)
        txt = " ".join(_fmt(w) for w in b["palavras"])
        srt.append(f"{n}\n{_ts_srt(b['i'])} --> {_ts_srt(f)}\n{b['texto']}\n")
        if cfg_leg.get("palavra_ativa") and len(b["palavras"]) > 1:
            ws = b["palavras"]
            for j, w in enumerate(ws):
                ini = b["i"] if j == 0 else w["i"]
                fim = f if j == len(ws) - 1 else ws[j + 1]["i"]
                partes = []
                for k, x in enumerate(ws):
                    p = x["p"].upper() if caps else (x["p"].lower() if caixa == "baixa" else x["p"])
                    partes.append(f"{{\\c{destaque}}}{p}{{\\c{base_cor}}}" if k == j else p)
                linhas.append(f"Dialogue: 0,{_ts_ass(ini)},{_ts_ass(fim)},Leg,,0,0,0,,{pre}{' '.join(partes)}")
        else:
            linhas.append(f"Dialogue: 0,{_ts_ass(b['i'])},{_ts_ass(f)},Leg,,0,0,0,,{pre}{txt}")
    ass_out.write_text(cab + "\n".join(linhas) + "\n", encoding="utf-8")
    srt_out.write_text("\n".join(srt), encoding="utf-8")
    return len(bl)
