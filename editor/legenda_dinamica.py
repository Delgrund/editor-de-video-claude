"""LEGENDAS DINAMICAS: blocos curtos, entrada palavra a palavra e aparencias nomeadas, em ASS ou faixa RGBA.

Liga-se por `legendas: {modo: dinamico}` (subtitles.gerar chama este modulo). Sem isso nada muda.

Aparencias (combinaveis por trecho; ver docs/legendas-dinamicas.md):
  creme-pesado     Poppins ExtraBold creme, minusculas, tracking fechado, sombra suave, entrada acumulativa,
                   fantasma horizontal borrado na troca de bloco.
  branco-fantasma  Poppins Medium branca, maior e mais baixa; cada palavra entra com copias laranja (em cima) e
                   rosa (embaixo) que convergem e somem; numero sozinho rola como contador.
  chave-editorial  palavras de ligacao pequenas em cima; a palavra-chave em serifada italica amarela, ~2,6x maior,
                   em linha propria sobreposta a base da de cima.

Como cada efeito e uma CAMADA/EVENTO separado, o texto principal nunca leva blur: so a sombra e os fantasmas.
Tempo por palavra: vem da transcricao (campos "i" e "f" de cada palavra). Palavra sem tempo recebe tempo
distribuido pelo numero de letras dentro do trecho conhecido (distribuir_tempos / completar_tempos).
"""
from __future__ import annotations

import copy
import re
from functools import lru_cache
from pathlib import Path

from .common import ROOT

PASTA_FONTES = ROOT / "config" / "fontes"
FONTES_ARQ = {
    "Inter ExtraBold": "inter/Inter-ExtraBold.ttf",
    "Inter SemiBold": "inter/Inter-SemiBold.ttf",
    "Instrument Serif": "instrumentserif/InstrumentSerif-Italic.ttf",
    "Poppins ExtraBold": "poppins/Poppins-ExtraBold.ttf",
    "Poppins Medium": "poppins/Poppins-Medium.ttf",
    "Playfair Display": "playfair/PlayfairDisplay-Italic[wght].ttf",
}
# fracao da altura do quadro em que fica a BASE do texto. Zona segura do 9:16: nada abaixo de 1 - base nem acima de topo.
ANCORAS = {"alto": 0.30, "meio": 0.52, "terco_inferior": 0.72, "baixo": 0.77}
ZONA = {"topo": 0.13, "base": 0.22}
ADIANTO = 0.03          # a palavra aparece 30 ms antes do inicio medido (o olho aceita adiantar, nao atrasar)

APARENCIAS: dict[str, dict] = {
    "creme-pesado": {
        "layout": "linha", "fonte": "Poppins ExtraBold", "cor": "#F3E5C3", "escala": 1.04, "tracking": -0.05,
        "caixa": "baixa", "max_palavras": 3, "ancora": "terco_inferior", "entrada_ms": 90, "saida_ms": 110,
        "sombra": {"blur": 8, "alfa": "A0", "dx": 0, "dy": 6},
        "fantasma": {"tipo": "horizontal", "dx": 10, "blur": 6, "alfa": "60", "ms": 180},
    },
    "branco-fantasma": {
        "layout": "linha", "fonte": "Poppins Medium", "cor": "#FFFFFF", "escala": 1.30, "tracking": 0.0,
        "caixa": "baixa", "max_palavras": 3, "ancora": "baixo", "entrada_ms": 110, "saida_ms": 100,
        "numero_sozinho": True, "contador": True,
        "sombra": {"blur": 7, "alfa": "B0", "dx": 0, "dy": 5},
        "fantasma": {"tipo": "cromatico", "dy": 11, "cima": "#FF8A1F", "baixo": "#FF3D8B", "alfa": "78",
                     "blur": 1.2, "ms": 260},
    },
    "chave-editorial": {
        "layout": "chave", "fonte": "Poppins Medium", "cor": "#FFFFFF", "escala": 0.72, "tracking": 0.0,
        "caixa": "baixa", "max_palavras": 3, "ancora": 0.32, "entrada_ms": 100, "saida_ms": 110,
        "chave": {"fonte": "Playfair Display", "cor": "#FFD21F", "fator": 2.6, "sobreposicao": 0.62,
                  "largura_max": 0.86, "entrada_ms": 140, "auto": True, "min_letras": 5},
        "sombra": {"blur": 5, "alfa": "58", "dx": 0, "dy": 4},
    },
}


# Versão opt-in. Não muda a composição de projetos salvos com o preset original.
VISUAL_2 = {
    "creme-pesado": {
        "fonte": "Inter ExtraBold", "cor": "#FFF0CE", "escala": 0.94, "tracking": -0.085,
        "ancora": 0.69, "entrada_ms": 42, "saida_ms": 35,
        "sombra": {"blur": 18, "alfa": "55", "dx": 0, "dy": 5},
        "fantasma": {"tipo": "horizontal", "dx": 7, "blur": 5, "alfa": "86", "ms": 75},
    },
    "branco-fantasma": {
        "escala": 1.56, "tracking": 0, "ancora": 0.78, "numero_sozinho": False,
        "duas_linhas": True,
        "fantasma": {"tipo": "rastro", "dy": 0.48, "ms": 410,
                     "cores": ["#FFBD00", "#FF8A00", "#F24914", "#ED185B", "#BA1997"]},
    },
    "chave-editorial": {
        "fonte": "Inter SemiBold", "escala": 0.99, "tracking": -0.065, "ancora": 0.78,
        "entrada_ms": 45, "saida_ms": 40, "max_palavras": 4,
        "chave": {"fonte": "Instrument Serif", "cor": "#FFEA00", "fator": 1.73, "tracking": -0.045,
                  "sobreposicao": 0.80, "largura_max": 0.85, "entrada_ms": 60, "auto": False,
                  "min_letras": 5, "manter_ligacao": True},
        "sombra": {"blur": 16, "alfa": "69", "dx": 0, "dy": 5},
    },
}


# ----------------------------------------------------------------------------- tempos por palavra
def distribuir_tempos(textos: list[str], ini: float, fim: float) -> list[tuple[float, float]]:
    """Reparte [ini, fim] entre as palavras em proporcao ao numero de letras (+1 pela respiracao).
    E o que se usa quando so se conhece o tempo do bloco/segmento, nao o de cada palavra."""
    pesos = [len(t.strip(".,!?;:")) + 1 for t in textos]
    total = float(sum(pesos)) or 1.0
    out, t = [], float(ini)
    for p in pesos:
        d = (fim - ini) * p / total
        out.append((round(t, 3), round(t + d, 3)))
        t += d
    return out


def completar_tempos(pal: list[dict]) -> list[dict]:
    """Palavras sem "i"/"f" ganham tempo distribuido entre a palavra anterior com tempo e a proxima com tempo
    (ou entre "seg_i" e "seg_f", se a palavra os trouxer). Nao altera as que ja tem tempo."""
    out = [dict(w) for w in pal]
    k = 0
    while k < len(out):
        if out[k].get("i") is not None and out[k].get("f") is not None:
            k += 1
            continue
        j = k
        while j < len(out) and (out[j].get("i") is None or out[j].get("f") is None):
            j += 1
        grupo = out[k:j]
        ini = grupo[0].get("seg_i")
        fim = grupo[-1].get("seg_f")
        if ini is None:
            ini = out[k - 1]["f"] if k > 0 else 0.0
        if fim is None:
            fim = out[j]["i"] if j < len(out) else ini + 0.35 * len(grupo)
        for w, (a, b) in zip(grupo, distribuir_tempos([w["p"] for w in grupo], ini, max(fim, ini + 0.05))):
            w["i"], w["f"] = a, b
        k = j
    return out


# ----------------------------------------------------------------------------- configuracao
def _limpa(p: str) -> str:
    return p.strip(".,!?;:\"'()").lower()


def _hex_ass(hexa: str) -> str:
    h = hexa.lstrip("#")
    return f"{h[4:6]}{h[2:4]}{h[0:2]}".upper()          # BGR


def resolver_aparencias(cfg_leg: dict) -> dict[str, dict]:
    """APARENCIAS + `legendas.aparencias` (variantes: {nome: {base: creme-pesado, cor: '#C8FF00', escala: 2.0}})."""
    aps = copy.deepcopy(APARENCIAS)
    if cfg_leg.get("versao_visual") == 2:
        for nome, ajustes in VISUAL_2.items():
            aps[nome].update(copy.deepcopy(ajustes))
    for nome, ov in (cfg_leg.get("aparencias") or {}).items():
        base = copy.deepcopy(aps.get(ov.get("base", nome)) or {})
        if not base:
            raise ValueError(f"Aparencia '{nome}': base '{ov.get('base')}' nao existe. Disponiveis: {sorted(aps)}")
        for k, v in ov.items():
            if k == "base":
                continue
            if isinstance(v, dict) and isinstance(base.get(k), dict):
                base[k] = {**base[k], **v}
            else:
                base[k] = v
        aps[nome] = base
    return aps


def _trechos(cfg_leg: dict) -> list[dict]:
    return sorted((dict(t) for t in (cfg_leg.get("trechos") or [])), key=lambda t: float(t.get("de", 0)))


def estilo_em(t: float, cfg_leg: dict, trechos: list[dict] | None = None) -> str:
    for tr in (trechos if trechos is not None else _trechos(cfg_leg)):
        if float(tr.get("de", 0)) <= t < float(tr.get("ate", 1e9)) and tr.get("estilo"):
            return tr["estilo"]
    return cfg_leg.get("estilo_dinamico", "creme-pesado")


def ancora_em(t: float, cfg_leg: dict, ap: dict, trechos: list[dict] | None = None):
    for tr in (trechos if trechos is not None else _trechos(cfg_leg)):
        if float(tr.get("de", 0)) <= t < float(tr.get("ate", 1e9)) and tr.get("ancora") is not None:
            return tr["ancora"]
    return cfg_leg.get("ancora") or ap["ancora"]


def marcar_chaves(pal: list[dict], cfg_leg: dict) -> list[dict]:
    """Marca w["chave"]=True: (1) palavras da lista `chaves` ('palavra' = todas as ocorrencias; 'palavra@12.4' = a mais
    proxima de 12,4 s, ate 0,6 s); (2) `chaves` dentro de um trecho; (3) palavras que ja vierem com "chave": True."""
    pal = [dict(w) for w in pal]
    alvos: list[tuple[str, float | None, float | None, float | None]] = []   # (palavra, tempo, de, ate)

    def _add(lista, de=None, ate=None):
        for c in lista or []:
            palavra, _, t = str(c).partition("@")
            alvos.append((_limpa(palavra), float(t) if t else None, de, ate))
    _add(cfg_leg.get("chaves"))
    for tr in _trechos(cfg_leg):
        _add(tr.get("chaves"), float(tr.get("de", 0)), float(tr.get("ate", 1e9)))
    for palavra, t, de, ate in alvos:
        cand = [w for w in pal if _limpa(w["p"]) == palavra and (de is None or de <= w["i"] < ate)]
        if t is not None:
            cand = [w for w in cand if abs(w["i"] - t) <= 0.6]
            cand = sorted(cand, key=lambda w: abs(w["i"] - t))[:1]
        for w in cand:
            w["chave"] = True
    return pal


# ----------------------------------------------------------------------------- medidas e blocos
@lru_cache(maxsize=64)
def _fonte_pil(arq: str, tam: int):
    from PIL import ImageFont
    return ImageFont.truetype(str(PASTA_FONTES / arq), tam)


def largura(texto: str, fonte: str, tam: float, tracking_px: float = 0.0) -> float:
    """Largura real (px) do texto na fonte e tamanho dados, com o tracking aplicado."""
    f = _fonte_pil(FONTES_ARQ[fonte], max(8, int(round(tam))))
    return float(f.getlength(texto)) + tracking_px * len(texto)


def tamanho_ass(fonte: str, em: float) -> int:
    """libass trata Fontsize como ALTURA DE LINHA (ascendente + descendente), nao como o em da fonte. Poppins tem
    linha de ~1,40 em: sem esta conversao o texto sai 30% menor que o medido por `largura`."""
    asc, desc = _fonte_pil(FONTES_ARQ[fonte], 100).getmetrics()
    return int(round(em * (asc + desc) / 100.0))


def _caixa(texto: str, caixa: str) -> str:
    t = texto.replace("{", "(").replace("}", ")").replace("\\", "")
    return t.lower() if caixa == "baixa" else t.upper() if caixa == "alta" else t


def _tam(ap: dict, H: int, W: int) -> float:
    """em (px) da aparencia: 4,8% da altura (vertical) x escala."""
    base = H * (0.048 if H > W else 0.060)
    return base * float(ap["escala"])


def _eh_numero(p: str) -> bool:
    return bool(re.fullmatch(r"\d{1,6}", _limpa(p)))


def _linhas(textos, ap, tam, limite):
    """Índices das linhas. A segunda só entra quando a primeira estoura."""
    def cabe(lista):
        return largura(" ".join(lista), ap["fonte"], tam, ap["tracking"] * tam) <= limite

    if cabe(textos):
        return [len(textos)]
    if ap.get("duas_linhas"):
        for k in range(len(textos) - 1, 0, -1):
            if cabe(textos[:k]) and cabe(textos[k:]):
                return [k, len(textos)]
    return []


def blocos_dinamicos(pal: list[dict], W: int, H: int, cfg_leg: dict) -> list[dict]:
    """Agrupa em blocos de 1 a 3 palavras (maioria 2-3). Quebra por: limite de palavras do estilo, pausa, pontuacao,
    largura REAL renderizada, palavra longa (fica sozinha), numero sozinho (branco-fantasma), palavra-chave (fecha o
    bloco, no chave-editorial), troca de estilo/trecho e troca de tomada ("g")."""
    aps = resolver_aparencias(cfg_leg)
    trechos = _trechos(cfg_leg)
    pausa = float(cfg_leg.get("pausa", 0.35))
    longa = int(cfg_leg.get("palavra_longa", 9))
    max_larg = W * float(cfg_leg.get("largura_max", 0.80))
    blocos: list[dict] = []
    cur: list[dict] = []
    cur_est = None
    motivo = ""

    def fecha(m: str):
        nonlocal cur, cur_est
        if cur:
            blocos.append({"palavras": cur, "estilo": cur_est, "motivo": m})
        cur, cur_est = [], None

    for w in pal:
        est = estilo_em(w["i"], cfg_leg, trechos)
        if est not in aps:
            raise ValueError(f"Estilo '{est}' desconhecido. Disponiveis: {sorted(aps)}")
        ap = aps[est]
        if cur:
            prev = cur[-1]
            textos = [_caixa(x["p"], ap["caixa"]) for x in cur + [w]]
            tam = _tam(ap, H, W)
            motivo = ""
            if est != cur_est:
                motivo = "estilo"
            elif cfg_leg.get("versao_visual") == 2 and any(
                    prev["i"] < float(tr[k]) <= w["i"] for tr in trechos for k in ("de", "ate") if k in tr):
                motivo = "trecho"
            elif prev.get("g") != w.get("g"):
                motivo = "tomada"
            elif prev["p"].rstrip().endswith((".", "!", "?", ";", ":")):
                motivo = "pontuacao"
            elif prev["p"].rstrip().endswith(",") and len(cur) >= 2:
                motivo = "pontuacao"
            elif w["i"] - prev["f"] > pausa:
                motivo = "pausa"
            elif len(cur) >= int(ap["max_palavras"]):
                motivo = "max"
            elif ap["layout"] == "chave" and prev.get("chave"):
                motivo = "chave"
            elif w.get("chave") and ap.get("chave", {}).get("manter_ligacao"):
                pass  # A chave tem linha e largura próprias.
            elif len(_limpa(w["p"])) >= longa or len(_limpa(prev["p"])) >= longa:
                motivo = "longa"
            elif ap.get("numero_sozinho") and (_eh_numero(w["p"]) or _eh_numero(prev["p"])):
                motivo = "numero"
            elif not _linhas(textos, ap, tam, max_larg):
                motivo = "largura"
            if motivo:
                fecha(motivo)
        cur.append(w)
        cur_est = est
    fecha("fim")
    # equilibra "3 + 1" em "2 + 2" quando a quebra foi so o limite de palavras
    for k in range(len(blocos) - 1):
        a, b = blocos[k], blocos[k + 1]
        if (a["motivo"] == "max" and a["estilo"] == b["estilo"] and len(a["palavras"]) == 3 and len(b["palavras"]) == 1
                and (b["motivo"] in ("pontuacao", "pausa", "fim", "estilo")
                     or (cfg_leg.get("versao_visual") == 2 and b["motivo"] == "longa")) and not a["palavras"][-1].get("chave")
                and aps[a["estilo"]]["layout"] == "linha" and not aps[a["estilo"]].get("numero_sozinho")
                and not aps[a["estilo"]].get("duas_linhas")
                and len(_limpa(a["palavras"][-1]["p"])) < longa and len(_limpa(b["palavras"][0]["p"])) < longa):
            b["palavras"].insert(0, a["palavras"].pop())
            a["motivo"] = "max2"
    out = []
    for k, b in enumerate(blocos):
        ps = b["palavras"]
        i, f = ps[0]["i"], ps[-1]["f"] + float(cfg_leg.get("segura", 0.14))
        prox = blocos[k + 1]["palavras"][0]["i"] if k + 1 < len(blocos) else None
        if prox is not None and f > prox - 0.02:
            f = prox - 0.02
        f = max(f, i + 0.45) if prox is None else max(f, min(i + 0.45, prox - 0.02))
        out.append({"i": i, "f": f, "palavras": ps, "estilo": b["estilo"], "motivo": b["motivo"],
                    "texto": " ".join(x["p"] for x in ps)})
    return out


# ----------------------------------------------------------------------------- ASS
def _ts(t: float) -> str:
    h, r = divmod(max(t, 0.0), 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _ms(x: float) -> int:
    return max(1, int(round(x * 1000)))


def _texto(palavras: list[str], modos: list[str], vis: str = "00", ms: int = 90, gms: int = 150) -> str:
    """Texto com UMA marca de alfa por palavra, sempre explicita. As palavras escondidas continuam ocupando o lugar
    delas (layout fixo: nada se mexe quando a palavra seguinte entra).
    modos: show | hide | ramp (FF -> vis em `ms`) | ghost (vis -> FF em `gms`)."""
    out = []
    for k, (w, m) in enumerate(zip(palavras, modos)):
        sep = " " if k else ""
        if m == "show":
            tag = f"\\alpha&H{vis}&"
        elif m == "hide":
            tag = "\\alpha&HFF&"
        elif m == "ramp":
            tag = f"\\alpha&HFF&\\t(0,{ms},\\alpha&H{vis}&)"
        else:
            tag = f"\\alpha&H{vis}&\\t(0,{gms},\\alpha&HFF&)"
        out.append(f"{{{tag}}}{sep}{w}")
    return "".join(out)


class _Ctx:
    def __init__(self, W: int, H: int, cfg_leg: dict, aps: dict[str, dict]):
        self.W, self.H, self.cfg, self.aps = W, H, cfg_leg, aps
        self.ev: list[tuple] = []
        self.espacamento: dict[str, float] = {}
        self.estilos: dict[str, str] = {}
        zona = {**ZONA, **(cfg_leg.get("zona") or {})}
        self.zona = zona

    def estilo(self, nome: str, fonte: str, tam: float, cor: str, tracking_px: float, italico: bool = False) -> str:
        if nome not in self.estilos:
            self.espacamento[nome] = tracking_px
            it = -1 if italico else 0
            self.estilos[nome] = (f"Style: {nome},{fonte},{tamanho_ass(fonte, tam)},&H00{_hex_ass(cor)},&H00{_hex_ass(cor)},"
                                  f"&H00000000,&H00000000,0,{it},0,0,100,100,{tracking_px:g},0,1,0,0,2,0,0,0,1")
        return nome

    def y(self, ancora, alt: float) -> float:
        frac = ANCORAS.get(ancora, None) if isinstance(ancora, str) else None
        if frac is None:
            frac = float(ancora)
        y = self.H * frac
        y = min(y, self.H * (1 - self.zona["base"]))
        return max(y, self.H * self.zona["topo"] + alt)

    def add(self, camada: int, t0: float, t1: float, estilo: str, tags: str, texto: str):
        if t1 - t0 >= 0.01:
            # O libass limita Spacing negativo no Style. A tag por evento aceita a medida.
            if self.cfg.get("versao_visual") == 2 and self.espacamento[estilo]:
                tags = f"\\fsp{self.espacamento[estilo]:.3f}" + tags
            self.ev.append((camada, t0, t1, estilo, f"{{{tags}}}{texto}"))


def _sombra(ctx: _Ctx, ap: dict, est: str, x: float, y: float, textos, modos, t0, t1, fad: str, ms: int):
    s = ap["sombra"]
    tags = f"\\an2\\pos({x + s['dx']:.1f},{y + s['dy']:.1f})\\blur{s['blur']}\\1c&H000000&{fad}"
    ctx.add(0, t0, t1, est, tags, _texto(textos, modos, vis=s["alfa"], ms=ms))


def _passo(ctx: _Ctx, ap: dict, est: str, x: float, y: float, textos, modos, t0, t1, ultimo: bool, saida_ms: int,
           entrada_ms: int):
    fad = f"\\fad(0,{saida_ms})" if ultimo else ""
    _sombra(ctx, ap, est, x, y, textos, modos, t0, t1, fad, entrada_ms)
    ctx.add(2, t0, t1, est, f"\\an2\\pos({x:.1f},{y:.1f}){fad}", _texto(textos, modos, ms=entrada_ms))


def _rastro(ctx, ap, est, textos, tempos, fim, ancora, tam):
    """Uma frase branca fixa. Cada palavra sobe e volta com ecos de cor defasados."""
    fan = ap["fantasma"]
    limite = ctx.W * float(ctx.cfg.get("largura_max", 0.80))
    cortes = _linhas(textos, ap, tam, limite) or [len(textos)]
    base = ctx.y(ancora, tam * (len(cortes) + 0.6))
    x = ctx.W / 2
    inicio = 0
    for linha, corte in enumerate(cortes):
        grupo = textos[inicio:corte]
        y = base - (len(cortes) - linha - 1) * tam * 1.12
        for j, palavra in enumerate(grupo):
            k = inicio + j
            t = tempos[k]
            dur = min(fan["ms"] / 1000, fim - t, tempos[k+1] - t if k+1 < len(tempos) else fim - t)
            dur = max(0, dur * 0.84)
            modos = ["hide"] * len(grupo)
            modos[j] = "show"
            altura = tam * fan["dy"]
            pico = t + dur * 0.55
            fim_efeito = t + dur
            if dur < 0.04:
                ctx.add(2, tempos[0], fim, est, f"\\an2\\pos({x:.1f},{y:.1f})", _texto(grupo, modos))
                continue
            numero = ap.get("contador") and _eh_numero(palavra)
            fases = [(t, pico, y, y - altura), (pico, fim_efeito, y - altura, y)]
            for passo, (a, b, origem, destino) in enumerate(fases):
                # As cópias se abrem em leque abaixo do branco e fecham na volta.
                for n, cor in enumerate(fan["cores"], 1):
                    distancia = altura * n / len(fan["cores"])
                    ya, yb = (origem, destino + distancia) if not passo else (origem + distancia, destino)
                    tags = f"\\an2\\move({x:.1f},{ya:.1f},{x:.1f},{yb:.1f})\\1c&H{_hex_ass(cor)}&"
                    ctx.add(1, a, b, est, tags, _texto(grupo, modos, "24"))
                # Na referência o algarismo se repete verticalmente como um rolete.
                # Preservar o valor evita mostrar uma idade/preço falso durante o movimento.
                if numero and not passo:
                    topo = round(y - 1.62 * tam)
                    fundo = round(y - 0.35 * tam)
                    janela = f"\\clip(0,{topo},{ctx.W},{fundo})"
                    for deslocamento in (0, tam * 0.85):
                        ya = origem + deslocamento
                        yb = destino + deslocamento - tam * 0.85
                        tags = f"\\an2\\move({x:.1f},{ya:.1f},{x:.1f},{yb:.1f}){janela}"
                        ctx.add(2, a, b, est, tags, _texto(grupo, modos))
                else:
                    tags = f"\\an2\\move({x:.1f},{origem:.1f},{x:.1f},{destino:.1f})"
                    ctx.add(2, a, b, est, tags, _texto(grupo, modos))
            # A palavra permanece branca, sem efeitos, até a troca da frase.
            antes = t if any(_eh_numero(p) for p in textos) else tempos[0]
            for a, b in ((antes, t), (fim_efeito, fim)):
                ctx.add(2, a, b, est, f"\\an2\\pos({x:.1f},{y:.1f})", _texto(grupo, modos))
        inicio = corte


def _emitir_linha(ctx: _Ctx, b: dict, ap: dict, ancora):
    W = ctx.W
    cx = W / 2
    tam = _tam(ap, ctx.H, W)
    textos = [_caixa(w["p"], ap["caixa"]) for w in b["palavras"]]
    n = len(textos)
    nome = f"Dyn_{b['estilo']}"
    if n == 1 and ctx.cfg.get("versao_visual") == 2:
        limite = W * float(ctx.cfg.get("largura_max", 0.80))
        medida = largura(textos[0], ap["fonte"], tam, ap["tracking"] * tam)
        if medida > limite:
            tam *= limite / medida
            nome += f"_{tam:.2f}"
    est = ctx.estilo(nome, ap["fonte"], tam, ap["cor"], ap["tracking"] * tam)
    y = ctx.y(ancora, tam * 1.3)
    t = [max(0.0, w["i"] - ADIANTO) for w in b["palavras"]]
    t[0] = max(0.0, b["i"] - ADIANTO)
    fim = b["f"]
    fi, fo = int(ap["entrada_ms"]), int(ap["saida_ms"])
    fan = ap.get("fantasma") or {}
    if fan.get("tipo") == "rastro":
        _rastro(ctx, ap, est, textos, t, fim, ancora, tam)
        return
    if ap.get("contador") and n == 1 and _eh_numero(textos[0]):
        alvo, passos = int(_limpa(textos[0])), 7
        dur = min(0.5, (fim - t[0]) * 0.6)
        for s in range(passos):
            a, c = t[0] + dur * s / passos, t[0] + dur * (s + 1) / passos
            val = round(alvo * (1 - (1 - (s + 1) / passos) ** 2))
            _passo(ctx, ap, est, cx, y, [str(val)], ["ramp" if s == 0 else "show"], a, c, False, fo, fi)
        _passo(ctx, ap, est, cx, y, textos, ["show"], t[0] + dur, fim, True, fo, fi)
        _fantasma_entrada(ctx, ap, est, cx, y, textos, 0, t[0] + dur, fan)     # o fantasma marca o assentar do numero
        return
    for j in range(n):
        t0, t1 = t[j], (t[j + 1] if j + 1 < n else fim)
        if ctx.cfg.get("versao_visual") != 2:
            t1 = max(t1, t0 + 0.05)
        modos = ["show"] * j + ["ramp"] + ["hide"] * (n - j - 1)
        _passo(ctx, ap, est, cx, y, textos, modos, t0, t1, j == n - 1, fo, fi)
        _fantasma_entrada(ctx, ap, est, cx, y, textos, j, t0, fan, fim if ctx.cfg.get("versao_visual") == 2 else float("inf"))
    if fan.get("tipo") == "horizontal":      # saida: o bloco inteiro deixa um fantasma que escorre para o lado
        d = fan["ms"] / 1000
        ms = _ms(d)
        tags = (f"\\an2\\move({cx:.1f},{y:.1f},{cx - fan['dx']:.1f},{y:.1f},0,{ms})\\blur{fan['blur']}"
                f"\\1c&H{_hex_ass(ap['cor'])}&")
        inicio = t[-1] if ctx.cfg.get("versao_visual") == 2 else t[0]
        ctx.add(1, max(inicio, fim - d), fim, est, tags, _texto(textos, ["ghost"] * n, vis=fan["alfa"], gms=ms))


def _fantasma_entrada(ctx: _Ctx, ap: dict, est: str, x: float, y: float, textos, j: int, t0: float, fan: dict, fim=float("inf")):
    if not fan:
        return
    d = fan["ms"] / 1000
    ms = _ms(d)
    n = len(textos)
    if fan["tipo"] == "horizontal":
        if j != 0:                                                 # so na troca de bloco (primeira palavra)
            return
        modos = ["ghost"] + ["hide"] * (n - 1)
        tags = (f"\\an2\\move({x + fan['dx']:.1f},{y:.1f},{x:.1f},{y:.1f},0,{ms})\\blur{fan['blur']}"
                f"\\1c&H{_hex_ass(ap['cor'])}&")
        ctx.add(1, t0, min(t0 + d, fim), est, tags, _texto(textos, modos, vis=fan["alfa"], gms=ms))
    else:                                                          # cromatico: copias vertical que convergem
        modos = ["hide"] * j + ["ghost"] + ["hide"] * (n - j - 1)
        for cor, dy in ((fan["cima"], -fan["dy"]), (fan["baixo"], fan["dy"])):
            tags = (f"\\an2\\move({x:.1f},{y + dy:.1f},{x:.1f},{y:.1f},0,{ms})\\blur{fan['blur']}"
                    f"\\1c&H{_hex_ass(cor)}&")
            ctx.add(1, t0, min(t0 + d, fim), est, tags, _texto(textos, modos, vis=fan["alfa"], gms=ms))


def _emitir_chave(ctx: _Ctx, b: dict, ap: dict, ancora):
    W = ctx.W
    cx = W / 2
    ch = ap["chave"]
    ps = b["palavras"]
    idx = next((k for k, w in enumerate(ps) if w.get("chave")), None)
    if idx is None and ch.get("auto"):
        cand = [(len(_limpa(w["p"])), k) for k, w in enumerate(ps) if len(_limpa(w["p"])) >= int(ch["min_letras"])]
        idx = max(cand)[1] if cand else None
    tam_p = _tam(ap, ctx.H, W)
    est_p = ctx.estilo(f"Dyn_{b['estilo']}_p", ap["fonte"], tam_p, ap["cor"], ap["tracking"] * tam_p)
    fi, fo = int(ap["entrada_ms"]), int(ap["saida_ms"])
    t = [max(0.0, w["i"] - ADIANTO) for w in ps]
    fim = b["f"]
    if idx is None:                                   # sem palavra-chave: so a linha pequena
        y = ctx.y(ancora, tam_p * 1.3)
        textos = [_caixa(w["p"], ap["caixa"]) for w in ps]
        n = len(textos)
        for j in range(n):
            t1 = t[j + 1] if j + 1 < n else fim
            _passo(ctx, ap, est_p, cx, y, textos, ["show"] * j + ["ramp"] + ["hide"] * (n - j - 1), t[j], t1,
                   j == n - 1, fo, fi)
        return
    chave = _caixa(ps[idx]["p"], ap["caixa"])
    tam_k = tam_p * float(ch["fator"])
    tracking = float(ch.get("tracking", 0))
    minimo = 8 if ch.get("manter_ligacao") else tam_p * 1.2
    while largura(chave, ch["fonte"], tam_k, tracking * tam_k) > W * float(ch["largura_max"]) and tam_k > minimo:
        tam_k *= 0.96                                  # palavra-chave larga demais: encolhe, nunca corta
    # Um estilo por tamanho evita reutilizar a medida da primeira chave do vídeo.
    sufixo = f"_{tam_k:.2f}" if ch.get("manter_ligacao") else ""
    est_k = ctx.estilo(f"Dyn_{b['estilo']}{sufixo}_k", ch["fonte"], tam_k, ch["cor"],
                       tracking * tam_k, italico=True)
    y_k = ctx.y(ancora, tam_k * 1.3)
    y_p = y_k - tam_k * float(ch["sobreposicao"])      # a base da linha pequena entra na area da chave
    pequenas = [_caixa(w["p"], ap["caixa"]) for k, w in enumerate(ps) if k != idx]
    tp = [t[k] for k in range(len(ps)) if k != idx]
    t_chave = t[idx]
    m = len(pequenas)
    for j in range(m):
        t1 = tp[j + 1] if j + 1 < m else fim
        _passo(ctx, ap, est_p, cx, y_p, pequenas, ["show"] * j + ["ramp"] + ["hide"] * (m - j - 1), tp[j], t1,
               j == m - 1, fo, fi)
    # palavra-chave: fade + entrada com escala leve; sombra propria
    s = ap["sombra"]
    kms = int(ch["entrada_ms"])
    sc = "\\fscx92\\fscy92\\t(0,{0},\\fscx100\\fscy100)".format(kms + 40)
    if ch.get("manter_ligacao"):
        sc = f"\\bord{tam_k * 0.011:.2f}\\3c&H{_hex_ass(ch['cor'])}&"
    sombra_sc = "" if ch.get("manter_ligacao") else sc
    fad = f"\\fad({kms},{fo})"
    ctx.add(0, t_chave, fim, est_k,
            f"\\an2\\pos({cx + s['dx']:.1f},{y_k + s['dy']:.1f})\\blur{s['blur'] + 2}\\1c&H000000&\\alpha&H{s['alfa']}&{sombra_sc}{fad}",
            chave)
    ctx.add(2, t_chave, fim, est_k, f"\\an2\\pos({cx:.1f},{y_k:.1f}){sc}{fad}", chave)


def gerar(pal: list[dict], W: int, H: int, cfg_leg: dict, ass_out: Path, srt_out: Path, dur_total: float, fps=30) -> int:
    """Mesma assinatura de subtitles.gerar. Devolve o numero de blocos."""
    if cfg_leg.get("estilo_dinamico") == "cinetica-gradiente-v1":
        from . import legenda_cinetica
        return legenda_cinetica.gerar(pal, W, H, cfg_leg, ass_out.with_suffix(".mov"), srt_out, dur_total, fps)
    aps = resolver_aparencias(cfg_leg)
    pal = marcar_chaves(completar_tempos(pal), cfg_leg)
    if cfg_leg.get("versao_visual") == 2:
        pal = [w for w in pal if w["i"] < dur_total - 0.05]
    blocos = [b for b in blocos_dinamicos(pal, W, H, cfg_leg) if b["i"] < dur_total]
    trechos = _trechos(cfg_leg)
    ctx = _Ctx(W, H, cfg_leg, aps)
    srt = []
    for n, b in enumerate(blocos, 1):
        b["f"] = min(b["f"], dur_total - 0.05)
        if cfg_leg.get("versao_visual") == 2 and n < len(blocos) and blocos[n]["i"] - b["i"] > ADIANTO:
            b["f"] = min(b["f"], blocos[n]["i"] - ADIANTO)
        ap = aps[b["estilo"]]
        anc = ancora_em(b["i"], cfg_leg, ap, trechos)
        (_emitir_chave if ap["layout"] == "chave" else _emitir_linha)(ctx, b, ap, anc)
        ms = lambda t: f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{int(t % 60):02d},{int(round(t % 1 * 1000)):03d}"  # noqa: E731
        srt.append(f"{n}\n{ms(b['i'])} --> {ms(b['f'])}\n{b['texto']}\n")
    cab = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
           "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
           "Alignment, MarginL, MarginR, MarginV, Encoding\n" + "\n".join(ctx.estilos.values()) +
           "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    linhas = [f"Dialogue: {c},{_ts(a)},{_ts(z)},{e},,0,0,0,,{tx}"
              for c, a, z, e, tx in sorted(ctx.ev, key=lambda e: (e[1], e[0]))]
    ass_out.write_text(cab + "\n".join(linhas) + "\n", encoding="utf-8")
    srt_out.write_text("\n".join(srt), encoding="utf-8")
    return len(blocos)
