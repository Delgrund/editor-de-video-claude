"""Testes do "copiar edicao" (analise de referencia -> receita -> aplicacao). Material sintetico."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from editor import referencia  # noqa: E402
from editor.common import probe, run  # noqa: E402
from tests import fixtures  # noqa: E402

# planos A..E: duracoes (s) e a transicao que ENTRA em cada plano
FONTES = ["testsrc2", "yuvtestsrc", "smptehdbars", "rgbtestsrc", "testsrc"]
DURS = [1.5, 1.2, 1.5, 1.3, 1.0]
TRANS = [None, ("corte", 0), ("fadeblack", 0.5), ("fade", 0.6), ("corte", 0)]


def _referencia(destino: Path) -> tuple[Path, list[float]]:
    """Monta a referencia com xfade; devolve os tempos esperados dos pontos de transicao (centro)."""
    ins, extra = [], []
    for k, (f, d) in enumerate(zip(FONTES, DURS)):
        dd = d + (TRANS[k + 1][1] if k + 1 < len(TRANS) else 0)  # sobra para a transicao seguinte
        ins += ["-f", "lavfi", "-i", f"{f}=s=360x640:r=30:d={dd}" if f != "mandelbrot" else f"mandelbrot=s=360x640:r=30,trim=duration={dd}"]
    fc, cur, t, esperados = [], "[0:v]", 0.0, []
    pre = [f"[{i}:v]format=yuv420p,setsar=1,fps=30,settb=AVTB[s{i}]" for i in range(len(FONTES))]
    cur = "[s0]"
    for k in range(1, len(FONTES)):
        t += DURS[k - 1]
        tipo, d = TRANS[k]
        out = f"[x{k}]"
        if tipo == "corte":
            fc.append(f"{cur}[s{k}]concat=n=2:v=1:a=0{out}")
            esperados.append((t - 0.04, t + 0.04))
        else:
            # o ponto de troca pode cair em qualquer lugar DENTRO da transicao (o fadeblack do FFmpeg nao e simetrico)
            fc.append(f"{cur}[s{k}]xfade=transition={tipo}:duration={d}:offset={t:.3f}{out}")
            esperados.append((t, t + d))
        cur = out
    run(["ffmpeg", *ins, "-filter_complex", ";".join(pre + fc), "-map", cur, "-c:v", "libx264", "-crf", "18",
         "-pix_fmt", "yuv420p", destino])
    return destino, esperados


@pytest.fixture(scope="module")
def ref(tmp_path_factory):
    d = tmp_path_factory.mktemp("ref")
    return _referencia(d / "referencia.mp4")


def test_detecta_cortes_mergulho_e_dissolve(ref, tmp_path):
    video, esperados = ref
    rec = referencia.analisar_referencia(video, tmp_path / "rec")
    tipos = [p["transicao"]["tipo"] for p in rec["planos"][1:]]
    assert tipos == ["corte", "mergulho_preto", "dissolver", "corte"], tipos
    tempos = [p["inicio"] for p in rec["planos"][1:]]
    for t, (a, b) in zip(tempos, esperados):
        assert a <= t <= b, (tempos, esperados)
    dissolve = rec["planos"][3]
    assert abs(dissolve["inicio"] - 4.5) <= 0.1, dissolve        # dissolve linear: troca no meio
    assert (tmp_path / "rec" / "receita.json").exists() and Path(rec["folha"]).exists()
    assert abs(rec["duracao"] - probe(video)["duracao"]) < 0.1


def test_fronteiras_por_batida_e_proporcionais():
    rec = {"duracao": 4.0, "musica": {"sincronizada": True},
           "planos": [{"dur": 1.0, "batidas": 2.0}, {"dur": 0.5, "batidas": 1.0}, {"dur": 2.5, "batidas": 5.0}]}
    mus = {"batidas": [0.25 + 0.6 * i for i in range(40)]}          # 100 BPM, primeira batida em 0,25 s
    fr = referencia.fronteiras(rec, 30.0, mus, ini_musica=0.25)
    assert fr == [0.0, 1.2, 1.8, 4.8]                                # 2, 1 e 5 batidas de 0,6 s
    rec["musica"] = None
    assert referencia.fronteiras(rec, 8.0) == [0.0, 2.0, 3.0, 8.0]   # sem musica: mesmas proporcoes


def test_fronteiras_musica_mesma_fase_e_outro_bpm():
    # referencia: batidas a cada 0,5 s comecando em 0,3 s; cortes fora da batida inclusive (fracao)
    rb = [0.3 + 0.5 * i for i in range(30)]
    rec = {"musica": {"sincronizada": True, "batidas": rb},
           "planos": [{"fim": 2.3}, {"fim": 3.05}, {"fim": 5.3}]}
    fr, ini = referencia.fronteiras_musica(rec, {"batidas": rb, "duracao": 20.0}, 0.0)
    assert ini == 0.0 and fr == [0.0, 2.3, 3.05, 5.3]                # mesma musica: igual a referencia
    nb = [1.0 + 0.75 * i for i in range(40)]                          # outra musica: 80 BPM, 1a batida em 1 s
    fr, ini = referencia.fronteiras_musica(rec, {"batidas": nb, "duracao": 40.0}, 1.0)
    # inicio do video 0,6 batida antes da batida -> musica comeca 0,6*0,75 s antes de 1,0
    assert abs(ini - 0.55) < 1e-3
    assert [round(b - a, 3) for a, b in zip(fr, fr[1:])] == [3.45, 1.125, 3.375]  # 4,6 / 1,5 / 4,5 batidas de 0,75 s


def test_casar_tomadas_por_perfil():
    rec = {"planos": [{"luma": 0.5, "movimento": 0.5}, {"luma": 0.1, "movimento": 0.0}, {"luma": 0.9, "movimento": 0.9},
                      {"luma": 0.4, "movimento": 0.4}]}
    seq = [{"id": n, "luma": l, "mov": m, "nota_auto": 0.5} for n, l, m in
           (("claro", 0.8, 0.9), ("escuro", 0.05, 0.01), ("medio1", 0.45, 0.45), ("medio2", 0.5, 0.5))]
    out = [t["id"] for t in referencia.casar_tomadas(seq, rec)]
    assert out[1] == "escuro" and out[2] == "claro"


def test_lut_identidade_e_limites(tmp_path):
    st = {"media": [50.0, 2.0, 5.0], "desvio": [20.0, 8.0, 10.0]}
    lut = referencia.lut_transferencia(st, st, tmp_path / "id.cube", forca=1.0, n=9)
    v = np.loadtxt(lut, skiprows=3)
    g = np.linspace(0, 1, 9)
    b_, g_, r_ = np.meshgrid(g, g, g, indexing="ij")
    esperado = np.stack([r_, g_, b_], -1).reshape(-1, 3)
    assert np.abs(v - esperado).max() < 0.01                         # mesma cor -> LUT neutro
    quente = {"media": [50.0, 30.0, 40.0], "desvio": [20.0, 8.0, 10.0]}
    v2 = np.loadtxt(referencia.lut_transferencia(st, quente, tmp_path / "q.cube", forca=1.0, n=9), skiprows=3)
    dif = np.abs(v2 - esperado)
    assert dif.mean() < 0.05 and dif.max() < 0.3                     # deslocamento limitado: nada de filtro exagerado
    meio = v2[len(v2) // 2]                                          # cinza medio (0,5): esquenta, mas pouco
    assert meio[0] > meio[2] and meio[0] - meio[2] < 0.2
    assert np.abs(v2[0]).max() < 0.02 and np.abs(v2[-1] - 1).max() < 0.02   # preto e branco continuam neutros


def test_copiar_edicao_ponta_a_ponta(ref, tmp_path, monkeypatch):
    from editor import cli, prefs
    video, _ = ref
    fixtures.clipes_sinteticos(tmp_path / "material")
    real = prefs.carregar
    monkeypatch.setattr(prefs, "carregar", lambda *a, **k: {**real(*a, **k), "workspace": str(tmp_path / "ws")})
    cli.main(["copiar-edicao", "--entrada", str(tmp_path / "material"), "--referencia", str(video), "--nome", "teste",
              "--formato", "9:16"])
    proj = tmp_path / "ws" / "teste"
    edl = json.loads((proj / "02_plano" / "edl_atual.json").read_text(encoding="utf-8"))
    rec = json.loads(Path(edl["copia"]["receita"]).read_text(encoding="utf-8"))
    # pouco material (desfocado/escuro saem): tomadas sao reaproveitadas em OUTRO trecho e o ritmo da referencia fica
    assert len(edl["clipes"]) == len(rec["planos"]) == 5
    assert [c["transicao"]["tipo"] for c in edl["clipes"]] == ["corte", "corte", "mergulho_preto", "dissolver", "corte"]
    # ponto de troca = inicio do clipe + meia transicao (o meio do dissolve/mergulho) == inicio do plano na referencia
    trocas = [c["timeline_inicio"] + c["transicao"]["dur"] / 2 for c in edl["clipes"]]
    assert all(abs(t - p["inicio"]) < 0.1 for t, p in zip(trocas, rec["planos"])), (trocas, rec["planos"])
    final_ = sorted((proj / "04_entrega").glob("teste_v*_9-16.mp4"))[0]
    pf = probe(final_)
    assert abs(pf["video"]["duracao"] - pf["audio"]["duracao"]) < 0.2              # imagem ate o fim do som
    janelas = [(c["fonte"], c["inicio"]) for c in edl["clipes"]]
    assert len(set(janelas)) == len(janelas)                          # nenhum trecho repetido
    assert Path(edl["copia"]["lut"]).exists()
    saidas = list((proj / "04_entrega").glob("*.mp4")) + list((proj / "03_render").rglob("*_comparacao_referencia.mp4"))
    assert any("comparacao" in s.name for s in saidas)
    final = [s for s in (proj / "04_entrega").glob("*.mp4")][0]
    assert abs(probe(final)["duracao"] - edl["duracao"]) < 0.3
    assert rec["planos"][2]["transicao"]["tipo"] == "mergulho_preto"
