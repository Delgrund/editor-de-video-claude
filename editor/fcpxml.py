"""Exporta a EDL como FCPXML 1.9 (projeto editavel) referenciando os ORIGINAIS com pontos de entrada/saida.

Importavel no DaVinci Resolve (File > Import > Timeline) e no Final Cut Pro. Leva cortes, ordem, duracoes,
velocidade e a trilha musical; cor, reenquadramento, graficos e legendas NAO sao transferidos (use o SRT
gerado para legendas). CapCut nao importa FCPXML: para ele, use o MP4 + SRT + stems.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import quoteattr

from .common import parse_formato, probe


def _r(t: float, fps: int) -> str:
    f = round(t * fps)
    fr = Fraction(f, fps)
    return f"{fr.numerator}/{fr.denominator}s" if fr.denominator != 1 else f"{fr.numerator}s"


def _uri(p: str) -> str:
    return Path(p).resolve().as_uri()


def exportar(edl: dict, destino: Path, formato: str) -> Path:
    W, H = parse_formato(formato)
    fps = int(edl["fps"])
    assets, ids = [], {}

    def asset(arq: str, tem_video=True) -> str:
        if arq in ids:
            return ids[arq]
        rid = f"r{len(ids) + 2}"
        ids[arq] = rid
        p = probe(arq)
        assets.append(f'    <asset id="{rid}" name={quoteattr(Path(arq).name)} start="0s" duration="{_r(p["duracao"], fps)}" '
                      f'hasVideo="{1 if tem_video and p.get("video") else 0}" hasAudio="{1 if p.get("audio") else 0}" '
                      f'format="r1" audioSources="1" audioChannels="2">\n'
                      f'      <media-rep kind="original-media" src={quoteattr(_uri(arq))}/>\n    </asset>')
        return rid

    spine = []
    t = 0.0
    for c in edl["clipes"]:
        # posicoes em quadros inteiros (sem erro acumulado de arredondamento)
        ini_tl = float(c.get("timeline_inicio", t))
        t = round(ini_tl * fps) / fps
        dur = (round((ini_tl + c["duracao"]) * fps) - round(ini_tl * fps)) / fps
        if c["tipo"] == "cartela":
            spine.append(f'        <gap name="Cartela final" offset="{_r(t, fps)}" start="0s" duration="{_r(dur, fps)}"/>')
            t += dur
            continue
        rid = asset(c["fonte"])
        vel = float(c.get("velocidade", 1.0))
        dur_src = dur * vel
        filhos = ""
        if vel != 1.0:
            filhos = (f'\n          <timeMap><timept time="0s" value="{_r(c["inicio"], fps)}" interp="linear"/>'
                      f'<timept time="{_r(dur, fps)}" value="{_r(c["inicio"] + dur_src, fps)}" interp="linear"/></timeMap>')
        spine.append(f'        <asset-clip ref="{rid}" name="{c["id"]} {Path(c["fonte"]).name}" offset="{_r(t, fps)}" '
                     f'start="{_r(c["inicio"], fps)}" duration="{_r(dur, fps)}" tcFormat="NDF">{filhos}\n        </asset-clip>')
        t += dur
    mus = edl.get("musica")
    if mus and spine:
        rid = asset(mus["arquivo"], tem_video=False)
        musica = (f'\n          <asset-clip ref="{rid}" lane="-1" name="Trilha" offset="{{OFF}}" start="{_r(mus["inicio"], fps)}" '
                  f'duration="{_r(edl["duracao"], fps)}" audioRole="music"/>')
        # trilha como clipe conectado ao primeiro item do spine
        first = spine[0]
        off = first.split('start="')[1].split('"')[0] if "asset-clip" in first else "0s"
        musica = musica.replace("{OFF}", off)
        if first.endswith("</asset-clip>"):
            spine[0] = first[: -len("\n        </asset-clip>")] + musica + "\n        </asset-clip>"
        else:
            spine[0] = first[:-2] + ">" + musica + "\n        </gap>"
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.9">
  <resources>
    <format id="r1" name="FFVideoFormat{W}x{H}p{fps}" frameDuration="{_r(1 / fps, fps)}" width="{W}" height="{H}" colorSpace="1-1-1 (Rec. 709)"/>
{chr(10).join(assets)}
  </resources>
  <library>
    <event name={quoteattr(str(edl.get('projeto') or 'Editor'))}>
      <project name={quoteattr(f"{edl.get('projeto') or 'Edicao'} {formato}")}>
        <sequence format="r1" duration="{_r(t, fps)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
          <spine>
{chr(10).join(spine)}
          </spine>
        </sequence>
      </project>
    </event>
  </library>
</fcpxml>
"""
    destino.write_text(xml, encoding="utf-8")
    return destino
