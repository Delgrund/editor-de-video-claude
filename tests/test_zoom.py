"""Testes do zoom em fala (editor/zoom.py). Material sintetico, sem clientes."""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from editor import limpeza, prefs, render, zoom  # noqa: E402
from editor.common import probe, run  # noqa: E402

ROSTO = (0.4, 0.2, 0.2, 0.2)


def _q(valor: int, rostos=(ROSTO,)) -> dict:
    return {"cinza": np.full((90, 160), valor, np.uint8), "rostos": list(rostos)}


def _medidas(valores, **kw):
    return [{"ini": _q(a, **kw), "fim": _q(b, **kw)} for a, b in valores]


def _manter(*durs):
    t, out = 0.0, []
    for d in durs:
        out.append({"inicio": t, "fim": t + d})
        t += d + 1.0
    return out


def test_teto_segue_a_resolucao():
    assert zoom.teto(1920, 1080, 1920, 1080, 1920, 1080) == 1.15
    assert zoom.teto(3840, 2160, 3840, 2160, 1920, 1080) == 2.0
    assert zoom.teto(3840, 2160, 3840, 2160, 3840, 2160) == 1.15
    assert zoom.teto(2160, 3840, 2160, 3840, 1080, 1920) == 2.0
    assert zoom.teto(3840, 2160, 1216, 2160, 1080, 1920) == 1.10
    assert zoom.teto(1920, 1080, 608, 1080, 1080, 1920) == 1.0  # recorte ja ampliado: sem zoom


def test_troca_so_na_emenda_que_pula():
    m = _manter(7, 7, 7, 7)
    med = _medidas([(50, 50), (52, 52), (90, 90), (130, 130)])  # parada, pula, pula
    z = zoom.planejar(m, med, 1.15)
    assert [bool(x) for x in z["trechos"]] == [False, False, True, False]
    assert z["trechos"][2]["de"] == 1.15
    assert not any(zoom.planejar(m, med, 1.15, {"emendas": False})["trechos"])


def test_plano_curto_e_sem_rosto_nao_trocam():
    m = _manter(7, 0.5, 7)
    z = zoom.planejar(m, _medidas([(50, 50), (90, 90), (130, 130)]), 1.15)
    assert z["planos"] == 2  # 0,5 s nao vira um plano sozinho
    z = zoom.planejar(m, _medidas([(50, 50), (90, 90), (130, 130)], rostos=()), 1.15)
    assert not any(z["trechos"])


def test_trocas_tem_respiro_e_preferem_fim_de_frase():
    durs, c = [2.0] * 20, zoom.PADRAO
    trocas = zoom.escolher_trocas(durs, [0.0] + [20.0] * 19, c)  # todas as emendas pulam
    assert trocas and all(b - a >= 3 for a, b in zip([0] + trocas, trocas))  # 6 s = 3 trechos
    fins = [True] * 20
    fins[4] = False  # no meio da frase: perde para a vizinha, mesmo pulando um pouco mais
    assert zoom.escolher_trocas(durs, [0.0] * 4 + [12.0, 10.0] + [0.0] * 14, c, fins) == [5]
    assert zoom.escolher_trocas(durs, [0.0] * 4 + [9.0] + [0.0] * 15, c, fins) == []


def test_fins_de_frase():
    trans = {"segmentos": [{"palavras": [{"p": " Oi.", "i": 0.1, "f": 0.4}, {"p": " eu", "i": 2.1, "f": 2.4},
                                         {"p": " vou", "i": 4.1, "f": 4.4}]}]}
    assert zoom.fins_de_frase(_manter(1, 1, 1), trans) == [True, True, False]
    assert zoom.fins_de_frase(_manter(1), None) is None


def test_rosto_nunca_e_cortado():
    assert zoom.cabe(1.15, 0.5, 0.3, [ROSTO]) == 1.15
    # ancorado na pessoa da esquerda; a da direita encosta na borda
    assert zoom.cabe(1.15, 0.2, 0.4, [(0.1, 0.3, 0.2, 0.2), (0.78, 0.3, 0.2, 0.2)]) < 1.06


def test_zoom_lento_continua_na_emenda_parada():
    m = _manter(3, 3)
    z = zoom.planejar(m, _medidas([(50, 50), (51, 51)]), 1.15, None, aproximar=[1.0])["trechos"]
    assert z[0]["de"] == 1.0 and z[0]["ate"] == z[1]["de"] and z[1]["ate"] == pytest.approx(1.08)
    z = zoom.planejar(m, _medidas([(50, 50), (51, 51)]), 1.15, None, afastar=[1.0, 3.5])
    assert z["trechos"][1]["ate"] == 1.0 and len(z["avisos"]) == 1  # 3,5 s caiu num corte


def _cena(destino: Path, w: int, h: int, dur: float = 2.0) -> Path:
    """Quadrado branco centrado em (0,5; 0,4) e uma marca pequena em (0,8; 0,4)."""
    img = np.full((h, w, 3), 60, np.uint8)
    for cx, lado in ((0.5, h // 10), (0.8, h // 20)):
        x, y = int(cx * w), int(0.4 * h)
        cv2.rectangle(img, (x - lado, y - lado), (x + lado - 1, y + lado - 1), (255, 255, 255), -1)
    png = destino.with_suffix(".png")
    cv2.imencode(".png", img)[1].tofile(str(png))
    run(["ffmpeg", "-loop", 1, "-framerate", 30, "-t", dur, "-i", png, "-f", "lavfi", "-t", dur, "-i",
         "sine=f=300:r=48000", "-c:v", "libx264", "-crf", 10, "-pix_fmt", "yuv420p", "-c:a", "aac", destino])
    return destino


def _medir_quadrado(video: Path, w: int, h: int) -> list[tuple[float, float]]:
    """(centro x, largura) do quadrado grande em cada quadro, com precisao de subpixel."""
    cp = run(["ffmpeg", "-i", video, "-f", "rawvideo", "-pix_fmt", "gray", "-"], texto=False)
    out = []
    for q in np.frombuffer(cp.stdout, np.uint8).reshape(-1, h, w):
        linha = np.clip((q[int(0.4 * h)].astype(float) - 60) / 195, 0, 1)[: int(0.68 * w)]
        out.append((float((linha * np.arange(len(linha))).sum() / linha.sum()), float(linha.sum())))
    return out


@pytest.mark.parametrize("tipo", ["in", "out"])
def test_zoom_lento_liso_e_ancorado(tmp_path, tipo):
    W, H = 640, 360
    src = _cena(tmp_path / "c.mp4", W, H)
    z = zoom.do_clipe({"tipo": tipo, "forca": 0.1}, 2.0, 0.5, 0.4, 1.15)
    out = tmp_path / "z.mp4"
    run(["ffmpeg", "-i", src, "-an", "-vf", zoom.filtro(z, W, H, 60) + f",scale={W}:{H}", "-c:v", "libx264", "-crf", 10, out])
    med = _medir_quadrado(out, W, H)
    cx, larg = np.array([m[0] for m in med]), np.array([m[1] for m in med])
    assert np.ptp(cx) < 0.6                                        # ancora parada
    razao = larg[-1] / larg[0]
    assert razao == pytest.approx(1.1 if tipo == "in" else 1 / 1.1, abs=0.02)
    reta = np.polyval(np.polyfit(range(len(larg)), larg, 1), range(len(larg)))
    assert np.abs(larg - reta).max() < 0.6                         # sem degraus de pixel


def test_limpeza_com_zoom_mantem_tamanho_e_duracao(tmp_path):
    src = _cena(tmp_path / "c.mp4", 640, 360, 4.0)
    z = {"tipo": "fechado", "de": 1.15, "ate": 1.15, "fx": 0.5, "fy": 0.4}
    lento = {**z, "tipo": "in", "de": 1.0, "ate": 1.08}
    plano = {"manter": [{"inicio": 0.0, "fim": 1.0}, {"inicio": 1.5, "fim": 2.5}, {"inicio": 3.0, "fim": 4.0}],
             "zoom": {"trechos": [None, z, lento]}}
    out = limpeza.renderizar(src, plano, tmp_path / "o.mp4", True)
    p = probe(out)
    assert (p["video"]["w"], p["video"]["h"]) == (640, 360)
    assert abs(p["duracao"] - 3.0) < 0.08
    larg = [m[1] for m in _medir_quadrado(out, 640, 360)]
    assert larg[45] / larg[10] == pytest.approx(1.15, abs=0.03)
    assert larg[-2] / larg[10] == pytest.approx(1.08, abs=0.02)


def test_render_do_editor_aceita_zoom_no_clipe(tmp_path):
    src = _cena(tmp_path / "c.mp4", 1920, 1080)
    cfg = prefs.carregar()
    c = {"id": "c01", "tipo": "video", "fonte": str(src), "inicio": 0.0, "duracao": 1.0, "cx": 0.5, "cy": 0.4,
         "audio": "mudo", "metricas": {"luma": 0.46, "rgb_neutro": [0.5, 0.5, 0.5], "frac_neutro": 0.0, "ruido": 0.0,
                                       "alto": 0.0, "rostos": 1}}
    seg = render.render_segmento({**c, "zoom": "fechado"}, 0, 1920, 1080, 30, cfg, 0.46, tmp_path, 0.0, tmp_path, None)
    assert seg["zoom"]["de"] == 1.15
    v = probe(seg["video"])["video"]
    assert (v["w"], v["h"]) == (1920, 1080)
    # horizontal 1080p em 9:16 ja esta ampliado: o zoom e recusado e o clipe sai igual
    seg = render.render_segmento({**c, "zoom": "in"}, 1, 1080, 1920, 30, cfg, 0.46, tmp_path, 0.0, tmp_path, None)
    assert seg["zoom"] is None
    with pytest.raises(ValueError):
        render.render_segmento({**c, "zoom": "gira"}, 2, 1920, 1080, 30, cfg, 0.46, tmp_path, 0.0, tmp_path, None)


def test_perfis_de_camera_nao_trocam_enquadramento():
    assert prefs.carregar()["zoom"]["emendas"] is True
    assert prefs.carregar("casamento")["zoom"]["emendas"] is False
    assert prefs.carregar("gastronomia")["zoom"]["emendas"] is False
