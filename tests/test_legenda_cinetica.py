"""Regressão do preset cinético, incluindo composição real com o FFmpeg."""
import json
from pathlib import Path

import numpy as np
import pytest

from editor import legenda_cinetica as lc, prefs, render
from editor.common import run


@pytest.fixture
def cfg():
    return prefs.carregar(extra={"legendas": {"preset": lc.NOME}})["legendas"]


def fala(texto):
    return [dict(p=p, i=i*.25, f=i*.25+.23, prob=1) for i, p in enumerate(texto.split())]


def test_blocos(cfg):
    pal = fala("Esse tipo de legenda! A edição começa com a gente e para você")
    original = [w.copy() for w in pal]
    bs = lc.blocos(pal, cfg, 6)
    assert pal == original
    assert [w["p"] for b in bs for w in b["palavras"]] == [lc.limpar(w["p"]) for w in pal]
    assert all(len(b["palavras"]) <= 5 for b in bs)
    assert bs[0]["chave"] == 3
    assert all(a["f"] <= b["i"] for a, b in zip(bs, bs[1:]))


def test_quebras(cfg):
    pal = fala("minha nova edição tem muita ação")
    cfg["cinetica"]["quebras"] = [.5]
    for w in pal[3:]:
        w["i"] += .6
        w["f"] += .6
    assert [b["i"] for b in lc.blocos(pal, cfg, 3)] == [0, .5, 1.35]


def test_chave_manual_e_preposicoes(cfg):
    cfg["chaves"] = ["com", "cor"]
    b = lc.blocos(fala("com bastante cor"), cfg, 2)[0]
    assert b["chave"] == 2
    assert lc.destaque(fala("a de para com pelos")) is None
    assert lc.destaque(fala("entre o sol")) == 2


def test_mascara_cor_ancora_e_tempo(cfg):
    c = cfg["cinetica"]
    b = lc.blocos(fala("essa edição"), cfg, 2)[0]
    centros = []
    for i in range(3):
        camadas = lc.compor(b, i, 360, 640, c)
        principal = camadas[0]
        centros.append(principal.y + principal.imagem.height/2)
        assert 210 < principal.imagem.width <= 360
        pixels = np.asarray(principal.imagem)
        tinta = pixels[pixels[:, :, 3] == 255, :3]
        assert np.ptp(tinta, axis=0).max() > 100
        assert (tinta[:, 2].mean() > tinta[:, 0].mean()) == (i % 2 == 0)
        assert lc.quadro(camadas, -.1, 360, 640, c).getbbox() is None
        assert lc.quadro(camadas, .1, 360, 640, c).getbbox()
        assert lc.quadro(camadas, .25, 360, 640, c).getbbox() != lc.quadro(camadas, .6, 360, 640, c).getbbox()
    assert centros[1] < centros[0] < centros[2]


def test_editor_com_faixa_e_srt(tmp_path):
    src = tmp_path / "fonte.mp4"
    run(["ffmpeg", "-f", "lavfi", "-i", "color=black:s=360x640:r=24:d=1.5",
         "-f", "lavfi", "-i", "sine=frequency=600:duration=1.5", "-c:v", "libx264", "-c:a", "aac", src])
    trans = tmp_path / "fala.json"
    trans.write_text(json.dumps({"segmentos": [{"palavras": fala("Com emoção!")}]}), encoding="utf8")
    cfg = prefs.carregar()
    cfg["exportacao"].update(preset="veryfast", stems=False, srt=True)
    clipe = dict(id="c1", tipo="video", fonte=str(src), inicio=0, fim=1.5, duracao=1.5,
                 velocidade=1, cx=.5, cy=.5, audio="voz", metricas=dict(luma=.46, rgb_neutro=[40]*3, ruido=0, alto=0), transicao=dict(tipo="corte", dur=0))
    edl = dict(projeto="teste", fps=24, duracao=1.5, clipes=[clipe], musica=None, narracao=None,
               graficos=[], legendas=dict(ativo=True, preset=lc.NOME, transcricao=str(trans)),
               transicoes=dict(abrir_do_preto=True, fechar_no_preto=False))
    rel = render.renderizar(edl, tmp_path/"teste", cfg, "360x640", "v001")
    out = Path(rel["arquivo"])
    assert "com emoção" in out.with_suffix(".srt").read_text(encoding="utf8")
    dados = run(["ffmpeg", "-i", out, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], texto=False).stdout
    f = np.frombuffer(dados, np.uint8).reshape(-1,640,360,3)
    assert len(f) == 36 and f[12].max() > 200 and f[-1].max() < 30

@pytest.mark.parametrize("frase,esperado", [
    ("depois viemos pro campo", "campo"), ("gente do mar", "mar"),
    ("a fazer bolo", "bolo"), ("junto com meus primos", "primos"),
    ("pra montar eles", "montar"), ("fui juntando uns recortes", "recortes"),
    ("eu comecei", "comecei"),
])
def test_forca_do_destaque(frase, esperado):
    ps = fala(frase)
    assert ps[lc.destaque(ps)]["p"] == esperado


def test_escolha_explicita_vence_termo_forte():
    ps = fala("viemos pro campo")
    ps[0]["chave"] = True
    assert lc.destaque(ps) == 0


@pytest.mark.parametrize("texto", ["pro campo", "depois eu fui", "fui juntando uns", "junto com meus"])
def test_espaco_visual_apoio(texto, cfg):
    ps = fala(texto + " bolo")
    bloco = dict(palavras=ps, chave=len(ps)-1, f=2)
    apoios = lc.compor(bloco, 0, 1080, 1920, cfg["cinetica"])[1:]
    for a, b in zip(apoios, apoios[1:]):
        # Descontar as margens transparentes e a sombra.
        xa = a.x + a.imagem.getchannel("R").getbbox()[2]
        xb = b.x + b.imagem.getchannel("R").getbbox()[0]
        assert xb-xa >= 20


def test_desvia_bloco_com_pop_sem_mascara(cfg):
    c = cfg["cinetica"]
    b = lc.blocos(fala("a fazer bolo"), cfg, 2)[0]
    antes = lc.compor(b, 0, 360, 640, c)
    b["rostos"] = [(290, 420), (315, 445)]
    depois = lc.compor(b, 0, 360, 640, c)
    assert len({d.y-a.y for d,a in zip(depois, antes)}) == 1
    for a,d in zip(antes, depois):
        assert a.imagem.tobytes() == d.imagem.tobytes()
    for t in np.arange(0, .85, 1/30):
        assert not np.asarray(lc.quadro(depois, t, 360, 640, c))[290:445,:,3].any()
