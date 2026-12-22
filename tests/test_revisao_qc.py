"""Melhorias de 17/12/2026 (ideias do Herk Edit Kit, escritas aqui): palavra repetida colada, pagina de revisao
de cortes, piscadas e tiras nas emendas, legenda sobre a boca/contraste, fade final sem comer a ultima palavra."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from editor import limpeza, qc, render, revisao, subtitles  # noqa: E402
from editor.common import run  # noqa: E402


def _palavras(texto: str, t0: float, passo: float = 0.3) -> list[dict]:
    return [{"p": p, "i": round(t0 + k * passo, 3), "f": round(t0 + k * passo + 0.25, 3), "prob": 0.9}
            for k, p in enumerate(texto.split())]


def _trans(texto: str, t0: float = 0.0, passo: float = 0.3) -> dict:
    return {"segmentos": [{"inicio": t0, "fim": t0 + 9, "palavras": _palavras(texto, t0, passo)}]}


# ----------------------------------------------------------------------------- repeticao colada
def test_palavra_repetida_sai_a_primeira():
    r = limpeza.repeticoes(_trans("a estratégia estratégia é o começo"))
    assert len(r) == 1 and r[0]["motivo"] == "repeticao" and r[0]["texto"] == "estratégia"
    assert r[0]["inicio"] == 0.3 and r[0]["fim"] == 0.6  # do inicio da 1a ate o inicio da 2a
    assert r[0]["fica"].startswith("estratégia é")


def test_grupo_repetido_e_enfase_que_fica():
    r = limpeza.repeticoes(_trans("então a gente a gente vai começar"))
    assert [x["texto"] for x in r] == ["a gente"]
    assert limpeza.repeticoes(_trans("foi muito muito bom, não não, o que que é")) == []


def test_repeticao_com_pausa_longa_nao_e_gaguejo():
    trans = {"segmentos": [{"inicio": 0, "fim": 5, "palavras": [
        {"p": "Fotografia.", "i": 0.0, "f": 0.6}, {"p": "Fotografia", "i": 1.5, "f": 2.1}]}]}
    assert limpeza.repeticoes(trans) == []


def test_planejar_inclui_repeticao_e_relatorio():
    dur = 4.0
    env = np.full(int(dur / limpeza.HOP), -20.0)
    plano = limpeza.planejar(dur, env, _trans("eu eu sou fotógrafa"), tirar_hesitacoes=False, tirar_retomadas=False)
    assert any(r["motivo"] == "repeticao" for r in plano["removido"])
    assert "Palavras repetidas coladas: 1" in limpeza.relatorio(plano, "x.mp4")
    plano = limpeza.planejar(dur, env, _trans("eu eu sou fotógrafa"), tirar_hesitacoes=False, tirar_retomadas=False,
                             tirar_repeticoes=False)
    assert not any(r["motivo"] == "repeticao" for r in plano["removido"])


# ----------------------------------------------------------------------------- pagina de revisao
def test_tempo_editado_e_pagina(tmp_path):
    manter = [{"inicio": 0.0, "fim": 2.0}, {"inicio": 3.0, "fim": 5.0}]
    removido = [{"inicio": 2.0, "fim": 3.0, "motivo": "retomada", "texto": "frase <errada>"},
                {"inicio": 5.0, "fim": 6.0, "motivo": "silencio"}]
    assert revisao.tempo_editado(1.0, manter) == 1.0
    assert revisao.tempo_editado(2.5, manter) == 2.0   # dentro do corte -> a emenda
    assert revisao.tempo_editado(4.0, manter) == 3.0
    orig, edit = tmp_path / "bruto.mp4", tmp_path / "v001" / "limpo.mp4"
    edit.parent.mkdir()
    pag = revisao.gerar(tmp_path / "v001" / "revisao.html", orig, manter, removido, edit, "Teste")
    h = pag.read_text(encoding="utf-8")
    assert 'src="../bruto.mp4"' in h and 'src="limpo.mp4"' in h
    assert '"listados": [0]' in h            # silencio fica so na linha do tempo
    assert "frase <errada>" in h and "</script>" in h and h.count("</script>") == 1


# ----------------------------------------------------------------------------- piscadas e emendas
def test_piscadas_acha_quadro_preto_e_ignora_corte_normal():
    cinza = np.full((10, 12, 16), 120, np.uint8)
    claro = np.full((10, 12, 16), 200, np.uint8)
    preto = np.zeros((1, 12, 16), np.uint8)
    q = np.concatenate([cinza, preto, cinza, claro])  # quadro preto no 10; corte normal no 21
    p = qc.piscadas(q, 30.0, cortes=[10 / 30])
    assert len(p) == 1 and p[0]["quadro"] == 10 and p[0]["tipo"] == "quadro preto" and p[0]["na_emenda"]


def _video(destino: Path, filtro: str, dur: float) -> Path:
    run(["ffmpeg", "-f", "lavfi", "-i", filtro, "-t", str(dur), "-pix_fmt", "yuv420p", "-c:v", "libx264",
         "-preset", "ultrafast", destino])
    return destino


def test_qc_no_video_tiras_e_piscada(tmp_path):
    a = _video(tmp_path / "a.mp4", "color=c=gray:s=180x320:r=30", 1)
    b = _video(tmp_path / "b.mp4", "color=c=black:s=180x320:r=30", 1 / 30)
    lista = tmp_path / "l.txt"
    lista.write_text(f"file '{a.as_posix()}'\nfile '{b.as_posix()}'\nfile '{a.as_posix()}'\n", encoding="utf-8")
    v = tmp_path / "v.mp4"
    run(["ffmpeg", "-f", "concat", "-safe", "0", "-i", lista, "-c", "copy", v])
    quadros, fps = qc._quadros_cinza(v)
    p = qc.piscadas(quadros, fps, [1.0])
    assert any(x["tipo"] == "quadro preto" and x["na_emenda"] for x in p)
    tiras = qc.tiras_emendas(v, [1.0, 1.5, 0.5], tmp_path / "tiras.jpg", por_pagina=2)
    assert [t.name for t in tiras] == ["tiras_01.jpg", "tiras_02.jpg"] and all(t.stat().st_size > 1000 for t in tiras)


# ----------------------------------------------------------------------------- legendas
def test_area_legenda_fica_na_faixa_de_baixo():
    x0, y0, x1, y1 = subtitles.area_legenda(1080, 1920, "uma legenda curta")
    tam, margem = subtitles._geometria(1080, 1920)
    assert 0 < x0 < 540 < x1 < 1080 and y1 <= 1920 - margem + tam and y0 < y1 and y0 > 1920 * 0.55


def _srt(destino: Path, texto: str) -> Path:
    destino.write_text(f"1\n00:00:00,200 --> 00:00:01,500\n{texto}\n", encoding="utf-8")
    return destino


def test_contraste_da_legenda(tmp_path):
    claro = _video(tmp_path / "claro.mp4", "color=c=0xEEEEEE:s=540x960:r=30", 2)
    escuro = _video(tmp_path / "escuro.mp4", "color=c=0x202830:s=540x960:r=30", 2)
    r = qc.checar_legendas(claro, _srt(tmp_path / "claro.srt", "fundo claro"))
    assert r["amostras"] == 1 and len(r["baixo_contraste"]) == 1 and r["baixo_contraste"][0]["razao"] < 3
    r = qc.checar_legendas(escuro, _srt(tmp_path / "escuro.srt", "fundo escuro"))
    assert r["amostras"] == 1 and r["baixo_contraste"] == [] and r["sobre_boca"] == []


# ----------------------------------------------------------------------------- fade final
def test_fade_final_comeca_depois_da_voz():
    assert render.fade_final_audio(30.0, 0.8, 25.0) == (29.2, 0.8, False)     # voz acabou antes: fade normal
    st, d, inv = render.fade_final_audio(30.0, 0.8, 29.6)                     # voz ate 29,6 s
    assert st == 29.65 and abs(d - 0.35) < 1e-6 and not inv
    st, d, inv = render.fade_final_audio(30.0, 0.8, 29.95)                    # colada no fim: fade minimo + aviso
    assert inv and d == 0.15 and st == 29.85


def test_fim_da_voz(tmp_path):
    sr = 48000
    t = np.arange(int(2.0 * sr)) / sr
    x = np.concatenate([0.3 * np.sin(2 * np.pi * 220 * t), np.zeros(sr)]).astype(np.float32)
    sf.write(tmp_path / "voz.wav", x, sr)
    assert abs(render.fim_da_voz(tmp_path / "voz.wav") - 2.0) < 0.03
