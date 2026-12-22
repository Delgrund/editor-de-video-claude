"""Testes dos seis recursos de 18/12/2026: seguir a pessoa, cortes de video longo, melhor tomada, zona segura,
sincronia por audio e pacote de publicacao. Material sintetico, sem clientes."""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from editor import cortes, graphics, prefs, publicacao, render, seguir, sincronia, subtitles, tomadas, zona  # noqa: E402
from editor.common import probe, run  # noqa: E402


def _fala(*frases, passo=0.3, gap=0.8):
    """Transcricao no formato do Whisper: cada palavra dura `passo`, com `gap` entre frases."""
    t, segs = 0.0, []
    for f in frases:
        ws = []
        for p in f.split():
            ws.append({"p": p, "i": round(t, 3), "f": round(t + passo * 0.9, 3), "prob": 0.95})
            t += passo
        segs.append({"inicio": ws[0]["i"], "fim": ws[-1]["f"], "texto": f, "palavras": ws, "sem_fala": 0.0})
        t += gap
    return {"idioma": "pt", "segmentos": segs}, t


def _r(cx, w=0.08):
    return (cx - w / 2, 0.25, w, 0.16)


# ------------------------------------------------------------------ seguir
LARG = seguir.tamanho(1920, 1080, 1080, 1920)[0]


def test_seguir_fica_parado_com_a_pessoa_parada():
    rng = np.random.default_rng(0)
    tr = seguir.planejar([[_r(0.5 + rng.normal(0, 0.006))] for _ in range(60)], np.zeros(60), LARG, 1.0)
    assert np.ptp(tr["cx"]) < 0.004  # tremor da deteccao nao vira movimento


def test_seguir_acompanha_sem_perder_o_rosto_nem_dar_tranco():
    pos = np.concatenate([np.full(20, 0.25), np.linspace(0.25, 0.75, 25), np.full(20, 0.75)])
    tr = seguir.planejar([[_r(p)] for p in pos], np.zeros(len(pos)), LARG, 1.0)
    assert np.abs(np.array(tr["cx"]) - pos).max() < LARG / 2 - 0.04
    assert np.abs(np.diff(tr["cx"])).max() < 0.05


def test_seguir_falha_de_deteccao_corte_seco_e_sem_rosto():
    r = [[_r(0.3)] if k % 4 else [] for k in range(30)] + [[_r(0.7)]] * 30
    dif = np.zeros(60)
    dif[30] = 80
    tr = seguir.planejar(r, dif, LARG, 1.0)
    assert tr["cortes"] == [30] and abs(tr["cx"][29] - 0.3) < 0.02 and abs(tr["cx"][30] - 0.7) < 0.02
    assert seguir.planejar([[]] * 50 + [[_r(0.5)]] * 5, np.zeros(55), LARG, 1.0) is None


def test_seguir_grupo_que_cabe_fica_junto():
    tr = seguir.planejar([[_r(0.42), _r(0.56)]] * 20, np.zeros(20), LARG, 1.0)
    assert abs(tr["cx"][0] - 0.49) < 0.01


def test_seguir_no_render(tmp_path):
    """Barra clara andando num 16:9: no 9:16 ela tem de ficar perto do centro o tempo todo."""
    src = tmp_path / "f.mp4"
    run(["ffmpeg", "-f", "lavfi", "-i", "color=c=0x202020:s=1280x720:r=30:d=4", "-f", "lavfi", "-i", "color=c=white:s=40x720:r=30:d=4",
         "-filter_complex", "[0][1]overlay=x='200+200*t':shortest=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", src])
    cx = [(220 + 200 * k * 0.2) / 1280 for k in range(21)]
    tr = {"t0": 0.0, "passo": 0.2, "cx": cx, "cy": [0.5] * 21}
    c = {"id": "c1", "tipo": "video", "fonte": str(src), "inicio": 0.5, "duracao": 3.0, "cx": 0.5, "cy": 0.5, "audio": "mudo", "seguir": tr,
         "metricas": {"luma": 0.4, "rgb_neutro": [.4, .4, .4], "frac_neutro": 0.0, "ruido": 0.0, "alto": 0.0, "rostos": 0}}
    s = render.render_segmento(c, 0, 540, 960, 30, prefs.carregar(), 0.4, tmp_path, 0.0, tmp_path, None)
    assert s["seguiu"] and not s.get("fundo_desfocado")
    arq = next(tmp_path.glob("seg_000*.m*"))
    v = probe(arq)["video"]
    assert (v["w"], v["h"]) == (540, 960)
    q = np.frombuffer(run(["ffmpeg", "-i", arq, "-f", "rawvideo", "-pix_fmt", "gray", "-"], texto=False).stdout, np.uint8).reshape(-1, 960, 540)
    x = np.array([np.average(np.arange(540), weights=np.maximum(0, f[480].astype(float) - 90)) for f in q])
    assert len(q) == 90 and np.abs(x - 270).max() < 8


# ------------------------------------------------------------------ cortes
def test_cortes_juntam_frase_partida_e_nao_se_sobrepoem():
    t, _ = _fala("eu sempre quis saber como", "funciona a luz natural.", "Então vamos ver.", gap=0.3)
    f = cortes.frases_inteiras(t)
    assert len(f) == 2 and f[0]["texto"].endswith("natural.")
    t, _ = _fala(*[f"esta é a frase número {k} da entrevista de hoje." for k in range(40)])
    s = cortes.sugerir(cortes.frases_inteiras(t), 15, 30, 5)
    assert len(s) >= 3 and all(15 <= c["duracao"] <= 30 for c in s)
    s.sort(key=lambda c: c["inicio"])
    assert all(a["fim"] <= b["inicio"] for a, b in zip(s, s[1:]))


def test_cortes_bastidor_perde_para_conteudo():
    boa = cortes.peneira("Qual é o maior erro? Nunca confiar.", "Qual é o maior erro?", "Nunca confiar.", 20, 1)
    ruim = cortes.peneira("Então isso foi show! Vamos de novo.", "Então isso foi show!", "Vamos de novo.", 20, 1)
    assert cortes.nota_final(boa) > cortes.nota_final(ruim) + 15
    assert abs(sum(cortes.PESOS.values()) - 1) < 1e-9


def test_cortes_limites_e_legenda_na_linha_do_corte():
    t, dur = _fala("primeira frase aqui.", "segunda frase aqui.", "terceira frase aqui.")
    fr = cortes.frases_inteiras(t)
    i, f = cortes.limites({"frases": [2, 2]}, fr, np.full(int(dur * 100), -50.0), dur)
    assert fr[0]["fim"] <= i <= fr[1]["inicio"] and fr[1]["fim"] < f <= fr[2]["inicio"]
    with pytest.raises(ValueError):
        cortes.limites({"frases": [2, 9]}, fr, np.zeros(500), dur)
    tr = cortes.palavras_na_saida(t, [{"inicio": i, "fim": i + 0.75}, {"inicio": fr[2]["inicio"], "fim": dur}])
    ws = tr["segmentos"][0]["palavras"]
    assert ws[0]["p"] == "segunda" and ws[0]["i"] < 0.2 and all(a["f"] <= b["i"] + 1e-6 for a, b in zip(ws, ws[1:]))


# ------------------------------------------------------------------ tomadas
def test_tomada_completa_vence_e_ordem_e_a_do_roteiro():
    t, dur = _fala("a entrega é grátis para todo o bairro.", "nós temos três lojas na...", "nós é temos três lojas lojas na cidade.",
                   "nós temos três lojas na cidade.")
    ws = tomadas._palavras(t)
    rot = tomadas.ler_roteiro("# titulo\n1. Nós temos três lojas na cidade. A entrega é grátis para todo o bairro.\nNunca gravada esta linha aqui.")
    assert len(rot) == 3
    ops = [[tomadas.avaliar(x, ws, dur) for x in tomadas.achar(f, ws)] for f in rot]
    esc = tomadas.escolher(ops)
    assert ops[0][esc[0]]["fidelidade"] == 1.0 and ops[0][esc[0]]["inicio"] > 8 and esc[2] is None
    tre = tomadas.trechos([o[e] for o, e in zip(ops, esc) if e is not None], ws, np.full(int(dur * 100) + 50, -50.0), dur, 30)
    assert len(tre) == 2 and tre[0]["inicio"] > tre[1]["inicio"]
    assert all(abs((m["fim"] - m["inicio"]) * 30 - round((m["fim"] - m["inicio"]) * 30)) < 0.01 for m in tre)


def test_tomada_troca_manual():
    t, dur = _fala("bom dia para todos vocês.", "bom dia para todos vocês.")
    ws = tomadas._palavras(t)
    ops = [[tomadas.avaliar(x, ws, dur) for x in tomadas.achar("Bom dia para todos vocês.", ws)]]
    assert tomadas.escolher(ops) == [1] and tomadas.escolher(ops, {0: 1}) == [0] and tomadas.escolher(ops, {0: 0}) == [None]
    with pytest.raises(ValueError):
        tomadas.escolher(ops, {0: 5})
    with pytest.raises(ValueError):
        tomadas.ler_trocas(["3-2"])


def test_tomadas_render_fora_de_ordem(tmp_path):
    src = tmp_path / "f.mp4"
    run(["ffmpeg", "-f", "lavfi", "-i", "color=c=red:s=320x180:r=30:d=2", "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=30:d=2", "-f", "lavfi",
         "-i", "sine=440:d=4", "-filter_complex", "[0][1]concat=n=2:v=1[v]", "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-pix_fmt",
         "yuv420p", src])
    d = tomadas.renderizar(src, [{"inicio": 2.5, "fim": 3.5}, {"inicio": 0.5, "fim": 1.5}], tmp_path / "s.mp4", probe(src), 30)
    q = np.frombuffer(run(["ffmpeg", "-i", d, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], texto=False).stdout, np.uint8).reshape(-1, 180, 320, 3)
    assert len(q) == 60 and q[10, 90, 160, 2] > 150 and q[50, 90, 160, 0] > 150
    assert abs(probe(d)["duracao"] - 2) < 0.05 and not (tmp_path / "_trechos").exists()


# ------------------------------------------------------------------ zona segura
def test_zona_so_no_9_16_e_o_que_cada_faixa_pega():
    assert zona.vale_para(1080, 1920) and not zona.vale_para(1080, 1350) and not zona.vale_para(1920, 1080)
    assert zona.conflitos((200, 600, 800, 800), 1080, 1920) == []
    assert "base" in zona.conflitos((200, 1450, 800, 1600), 1080, 1920)[0]
    assert "topo" in zona.conflitos((200, 100, 800, 300), 1080, 1920)[0]
    assert "botoes" in zona.conflitos((700, 1000, 1000, 1100), 1080, 1920)[0]
    assert zona.conflitos((700, 500, 1000, 600), 1080, 1920) == []  # em cima, a direita e livre
    assert zona.conferir([{"nome": "x", "area": (0, 0, 9, 9)}], 1080, 1920, {"ativo": False}) == []


def test_o_que_o_editor_desenha_cabe_na_zona(tmp_path):
    W, H = 1080, 1920
    g = prefs.carregar()["graficos"]
    png = tmp_path / "logo.png"
    cv2.imwrite(str(png), np.full((200, 400, 4), 255, np.uint8))
    safe = render._safe_inf(W, H)
    areas = [subtitles.area_legenda(W, H, "uma legenda bem comprida de teste"),
             graphics.area_visivel(graphics.titulo(W, H, "Um título grande que ocupa três linhas", None, g, tmp_path / "t.png")),
             graphics.area_visivel(graphics.titulo(W, H, "Um título no peito da pessoa", None, {**g, "titulo_y": 0.52}, tmp_path / "t2.png")),
             graphics.area_visivel(graphics.lower_third(W, H, "Ana Lima", "fotógrafa", g, tmp_path / "l.png", safe))]
    areas += [graphics.area_visivel(graphics.logo(W, H, str(png), {**g, "logo_opacidade": 1.0, "logo_posicao": p}, tmp_path / f"{p}.png", safe))
              for p in ("inf_dir", "inf_esq", "sup_dir", "sup_esq")]
    assert [zona.conflitos(a, W, H) for a in areas] == [[]] * len(areas)


def test_nome_na_tela_nao_bate_na_legenda(tmp_path):
    g = prefs.carregar()["graficos"]
    lt = graphics.area_visivel(graphics.lower_third(1080, 1920, "Ana Lima", "fotógrafa", g, tmp_path / "l.png",
                                                    render._safe_inf(1080, 1920, True)))
    leg = subtitles.area_legenda(1080, 1920, "x" * 26)  # o bloco mais comprido, em duas linhas
    assert lt[3] < leg[1] and zona.conflitos(lt, 1080, 1920) == []


# ------------------------------------------------------------------ sincronia
def _ambiente(seg, semente=3):
    rng = np.random.default_rng(semente)
    y = rng.normal(0, 0.01, int(seg * 16000))
    for t in np.cumsum(rng.uniform(0.15, 0.9, int(seg * 2))):
        k, n = int(t * 16000), int(rng.uniform(0.05, 0.3) * 16000)
        if k + n < len(y):
            y[k:k + n] += rng.normal(0, rng.uniform(0.1, 0.4), n) * np.hanning(n)
    return y


def test_sincronia_acha_deslocamento_e_deriva():
    y, rng = _ambiente(150), np.random.default_rng(9)
    t = np.arange(120 * 16000) / 16000 * (1 + 8e-5) + 12.3456
    z = np.interp(t * 16000, np.arange(len(y)), y) * 0.3 + rng.normal(0, 0.02, len(t))
    r = sincronia.alinhar(y, z)
    assert r["sincronizado"] and abs(r["deslocamento"] - 12.3456) < 0.003 and abs(r["deriva"] - 8e-5) < 2e-5
    antes = sincronia.alinhar(y[16000 * 5:], y[:16000 * 40])  # o outro comecou a gravar antes
    assert antes["sincronizado"] and abs(antes["deslocamento"] + 5) < 0.002


def test_sincronia_recusa_som_diferente():
    assert not sincronia.alinhar(_ambiente(60), _ambiente(30, 77))["sincronizado"]


def test_sincronia_entrega_camera_com_som_do_gravador(tmp_path):
    import soundfile as sf
    proj, tmp_path = tmp_path / "proj", tmp_path / "brutos"
    tmp_path.mkdir()
    y = _ambiente(40)
    sf.write(str(tmp_path / "gravador.wav"), y, 16000)
    sf.write(str(tmp_path / "cam.wav"), y[int(6.5 * 16000):int(26.5 * 16000)] * 0.2, 16000)
    cam = tmp_path / "cam.mp4"
    run(["ffmpeg", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=20", "-i", tmp_path / "cam.wav", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a",
         "aac", "-shortest", cam])
    antes = cam.read_bytes()
    r = sincronia.sincronizar(cam, [tmp_path / "gravador.wav"], proj)
    assert r["som_de"].endswith("gravador.wav") and len(r["com_som_alinhado"]) == 1 and cam.read_bytes() == antes
    novo = sincronia.ler_audio(Path(r["com_som_alinhado"][0]))
    assert abs(sincronia.alinhar(y, novo)["deslocamento"] - 6.5) < 0.03
    assert abs(probe(Path(r["com_som_alinhado"][0]))["duracao"] - 20) < 0.1


# ------------------------------------------------------------------ publicacao
def test_rotulo_de_ia():
    assert publicacao.MARCAS["voz"].search("narracao_elevenlabs_v2.wav") and publicacao.MARCAS["video"].search("cena_kling_03.mp4")
    for inocente in ("https notts.mp4", "veocidade.mp4", "fluxo de caixa", "studio da Ana", "IMG_9801.MOV", "estudio.wav"):
        assert not any(rx.search(inocente) for rx in publicacao.MARCAS.values()), inocente
    p = [{"tipo": "voz", "pista": "tts", "onde": "x"}]
    assert "PROVAVELMENTE" in publicacao.veredito_ia(None, p) and "LIGAR" in publicacao.veredito_ia(["voz"], [])
    assert "confirmar" in publicacao.veredito_ia([], p) and "Nao precisa" in publicacao.veredito_ia([], [])


def test_pacote_de_publicacao(tmp_path):
    v = tmp_path / "reel.mp4"
    run(["ffmpeg", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=6", "-vf", "fade=t=in:d=0.8", "-c:v", "libx264", "-pix_fmt", "yuv420p", v])
    v.with_suffix(".srt").write_text("1\n00:00:00,500 --> 00:00:02,000\nolá, tudo bem\n", encoding="utf-8")
    a = publicacao.gerar(v, tmp_path / "proj", ia=["voz"])
    b = publicacao.gerar(v, tmp_path / "proj")
    assert a["pasta"] != b["pasta"] and len(a["capas"]) == 6 and "LIGAR" in a["rotulo_ia"]
    assert "olá, tudo bem" in Path(a["escrever"]).read_text(encoding="utf-8")
    for c in a["capas"]:
        img = cv2.imdecode(np.fromfile(c, np.uint8), 1)
        assert img.shape[:2] == (640, 360) and img.mean() > 25
