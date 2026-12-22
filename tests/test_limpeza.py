"""Testes da limpeza de fala (silencios, hesitacoes, retomadas). Material sintetico, sem clientes."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from editor import limpeza  # noqa: E402
from editor.common import probe, run  # noqa: E402

# fala = 1 s de ruido modulado (~-20 dBFS); pausas entre as falas (s)
PAUSAS = [0.3, 1.5, 2.0, 0.2]


def _fala_sintetica(destino: Path, sr: int = 48000) -> tuple[Path, float]:
    rng = np.random.default_rng(1)
    partes = [np.zeros(int(0.8 * sr))]  # silencio inicial
    for k in range(len(PAUSAS) + 1):
        t = np.arange(sr) / sr
        partes.append(0.15 * rng.standard_normal(sr) * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)))
        if k < len(PAUSAS):
            partes.append(0.001 * rng.standard_normal(int(PAUSAS[k] * sr)))  # piso ~ -60 dB
    partes.append(np.zeros(int(0.6 * sr)))  # silencio final
    x = np.concatenate(partes).astype(np.float32)
    sf.write(destino, x, sr)
    return destino, len(x) / sr


def _palavras(texto: str, t0: float, passo: float = 0.3) -> list[dict]:
    return [{"p": p, "i": round(t0 + k * passo, 3), "f": round(t0 + k * passo + 0.25, 3), "prob": 0.9}
            for k, p in enumerate(texto.split())]


def test_silencios_encurtados(tmp_path):
    wav, dur = _fala_sintetica(tmp_path / "fala.wav")
    env = limpeza.envelope_db(limpeza.ler_audio(wav))
    plano = limpeza.planejar(dur, env, None, silencio_min=0.45, pausa=0.25)
    tirado = plano["duracao_original"] - plano["duracao_final"]
    # bordas: fica meio respiro (0,125 s) colado na fala; 2 pausas longas viram 0,25 s; as curtas ficam
    esperado = (0.8 - 0.125) + (1.5 - 0.25) + (2.0 - 0.25) + (0.6 - 0.125)
    assert abs(tirado - esperado) < 0.15, (tirado, esperado)
    assert len(plano["manter"]) == 3
    assert all(r["motivo"] == "silencio" for r in plano["removido"])


def test_ruido_solto_sem_fala_sai(tmp_path):
    wav, dur = _fala_sintetica(tmp_path / "fala.wav")
    env = limpeza.envelope_db(limpeza.ler_audio(wav))
    # "Whisper" ouviu palavras so nas 3 primeiras falas: as 2 ultimas viram ruido... mas so se forem curtas (<0,6 s)
    trans = {"segmentos": [{"inicio": 0, "fim": 6, "palavras": _palavras("um dois três", 1.2, 2.0)}]}
    plano = limpeza.planejar(dur, env, trans, tirar_hesitacoes=False, tirar_retomadas=False, ruido_max=0.6)
    assert not any(r["motivo"] == "ruido" for r in plano["removido"])          # falas de 1 s nao sao "ruido"
    plano = limpeza.planejar(dur, env, trans, tirar_hesitacoes=False, tirar_retomadas=False, ruido_max=3.0)
    assert any(r["motivo"] == "ruido" for r in plano["removido"])


def test_retomada_e_hesitacao():
    trans = {"segmentos": [
        {"inicio": 0, "fim": 1, "palavras": _palavras("Eu nasci em...", 0.0)},
        {"inicio": 1.2, "fim": 3, "palavras": _palavras("Eu nasci em Kanagawa, no Japão.", 1.2)},
        {"inicio": 4, "fim": 5, "palavras": _palavras("hã", 4.0)},
        {"inicio": 5, "fim": 7, "palavras": _palavras("Depois vim para o Brasil.", 5.0)},
        {"inicio": 7.5, "fim": 9, "palavras": _palavras("Comecei a fazer sushi.", 7.5)},
    ]}
    ret = limpeza.retomadas(trans)
    assert len(ret) == 1 and ret[0]["texto"].startswith("Eu nasci em") and "Kanagawa" in ret[0]["fica"]
    assert ret[0]["inicio"] == 0.0 and ret[0]["fim"] == 1.2
    hes = limpeza.hesitacoes(trans)
    assert [h["texto"] for h in hes] == ["hã"]


def test_portugues_um_nao_e_hesitacao_e_retomada_com_correcao():
    # caso real: "um pouquinho" e palavra; frase abandonada + "Não, perdi." + frase refeita
    trans = {"segmentos": [
        {"inicio": 0, "fim": 2, "palavras": _palavras("vai contar um pouquinho da história.", 0.0)},
        {"inicio": 3, "fim": 6, "palavras": _palavras("E aqui é o nosso restaurante, nós temos alguns pratos que são bem...", 3.0)},
        {"inicio": 7, "fim": 8, "palavras": _palavras("Não, perdi.", 7.5)},
        {"inicio": 9, "fim": 12, "palavras": _palavras("E aqui no restaurante a gente tem pratos bem tradicionais.", 9.0)},
    ]}
    assert limpeza.hesitacoes(trans, idioma="pt") == []
    assert [h["texto"] for h in limpeza.hesitacoes(trans, idioma="en")] == ["um"]
    ret = limpeza.retomadas(trans)
    assert len(ret) == 1 and ret[0]["inicio"] == 3.0 and ret[0]["fim"] == 9.0 and "perdi" in ret[0]["texto"]


def test_render_sincronizado_e_versionado(tmp_path):
    wav, dur = _fala_sintetica(tmp_path / "fala.wav")
    video = tmp_path / "entrada" / "depoimento.mp4"
    video.parent.mkdir()
    run(["ffmpeg", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d={dur}", "-i", wav, "-c:v", "libx264",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", video])
    tam = video.stat().st_size
    proj = tmp_path / "proj"
    plano = limpeza.limpar(video, proj, usar_whisper=False)
    saida = Path(plano["saida"])
    p = probe(saida)
    assert abs(p["duracao"] - plano["duracao_final"]) < 0.1
    assert abs(p["video"]["duracao"] - p["audio"]["duracao"]) < 0.08     # imagem e som com a mesma duracao
    assert (saida.parent / "depoimento_limpo.fcpxml").exists()
    assert (saida.parent / "relatorio.md").exists()
    assert video.stat().st_size == tam                                   # original intocado
    plano2 = limpeza.limpar(video, proj, usar_whisper=False, somente_plano=True)
    assert Path(plano2["pasta"]).name == "v002" and Path(plano["pasta"]).name == "v001"
