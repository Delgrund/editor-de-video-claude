"""Testes funcionais (executam FFmpeg/OpenCV/librosa de verdade).

Rodar:  .venv\\Scripts\\python.exe -m pytest tests -v
Os materiais sinteticos sao gerados em uma pasta temporaria (nao usam material de clientes).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from editor import analyzer, audio_tools, prefs, qc, render, selector, subtitles  # noqa: E402
from editor.common import garantir_nao_original, probe  # noqa: E402
from tests import fixtures  # noqa: E402


@pytest.fixture(scope="session")
def base(tmp_path_factory):
    d = tmp_path_factory.mktemp("editor")
    fixtures.clipes_sinteticos(d / "brutos")
    fixtures.sync_flash_bip(d / "sync" / "sync.mp4")
    fixtures.trilha(d / "trilha" / "trilha.wav", bpm=120, dur=30)
    return d


def test_prefs_camadas(tmp_path, monkeypatch):
    monkeypatch.setattr(prefs, "CONFIG", tmp_path)
    (tmp_path / "perfis").mkdir()
    (tmp_path / "perfis" / "x.yaml").write_text("ritmo: {plano_medio: 9}\n", encoding="utf-8")
    prefs.definir("cliente:c1", "ritmo.plano_medio", "4.5", "teste")
    cfg = prefs.carregar("x", "c1")
    assert cfg["ritmo"]["plano_medio"] == 4.5          # cliente vence perfil
    assert cfg["ritmo"]["plano_min"] == prefs.PADRAO["ritmo"]["plano_min"]
    assert "cliente:c1" in cfg["_camadas"]
    assert "teste" in (tmp_path / "historico_correcoes.md").read_text(encoding="utf-8")


def test_protecao_originais(tmp_path):
    with pytest.raises(PermissionError):
        garantir_nao_original(tmp_path / "saida", [tmp_path])


def test_analise_detecta_problemas(base):
    proj = base / "proj"
    cat = analyzer.catalogar(base / "brutos", proj)
    assert cat["resumo"]["video"] == 5
    an = analyzer.analisar(cat, proj)
    cfg = prefs.carregar()
    tomadas = selector.pontuar(an["tomadas"], cfg)
    por_nome = {}
    for t in tomadas:
        nome = Path(next(m["arquivo"] for m in cat["midias"] if m["id"] == t["midia"])).stem
        por_nome.setdefault(nome, t)
    assert "desfocado" in por_nome["desfocado"]["problemas"]
    assert "subexposto" in por_nome["escuro"]["problemas"]
    assert por_nome["normal"]["nota_auto"] > por_nome["desfocado"]["nota_auto"]
    folhas = analyzer.folhas_de_contato(tomadas, proj / "folhas")
    assert folhas and folhas[0].exists()


def test_batidas(base):
    m = audio_tools.analisar_musica(base / "trilha" / "trilha.wav", base / "trilha")
    assert abs(m["bpm"] - 120) / 120 < 0.03
    fr = audio_tools.grade_de_cortes(m, 0.0, 12.0, 1.0, False)
    assert fr[0] == 0.0 and fr[-1] == 12.0
    passo = 60 / m["bpm"]
    for c in fr[1:-1]:  # cortes caem em batidas
        assert min(abs(c - b) for b in m["batidas"]) < 0.02
    assert all(b - a >= passo * 0.9 for a, b in zip(fr, fr[1:]))


def test_legendas_blocos(tmp_path):
    pal = [{"p": w, "i": i * 0.4, "f": i * 0.4 + 0.35} for i, w in enumerate("ola tudo bem com voce hoje. tchau".split())]
    n = subtitles.gerar(pal, 1080, 1920, {"max_palavras": 3, "palavra_ativa": True}, tmp_path / "a.ass",
                        tmp_path / "a.srt", 10)
    assert n >= 2
    srt = (tmp_path / "a.srt").read_text(encoding="utf-8")
    assert "00:00:00,000 -->" in srt and "hoje." in srt


@pytest.mark.parametrize("formato", ["9:16", "16:9", "1:1"])
def test_render_sincronia_e_formatos(base, formato):
    """Monta 3 trechos do video flash+bip (com cortes) e mede a sincronia A/V na saida final."""
    src = str(base / "sync" / "sync.mp4")
    cfg = prefs.carregar()
    cfg["exportacao"].update({"preset": "veryfast", "stems": False, "srt": False})
    cfg["audio"]["audio_clipes"] = "voz"
    met = {"luma": 0.2, "rgb_neutro": [40, 40, 40], "frac_neutro": 0.5, "ruido": 0.0, "alto": 0.0}
    clipes = []
    for i, (a, d) in enumerate([(0.0, 3.0), (4.0, 2.5), (7.0, 2.5)]):
        clipes.append({"id": f"c{i}", "tipo": "video", "fonte": src, "inicio": a, "fim": a + d, "duracao": d,
                       "velocidade": 1.0, "cx": 0.5, "cy": 0.5, "audio": "ambiente", "metricas": met,
                       "transicao": {"tipo": "corte", "dur": 0}})
    cfg["audio"]["ambiente_db"] = 0.0
    cfg["cor"]["auto_exposicao"] = False
    cfg["cor"]["auto_wb"] = False
    cfg["cor"]["preset"] = "neutro"
    edl = {"projeto": "teste", "fps": 30, "duracao": 8.0, "clipes": clipes, "musica": None, "narracao": None,
           "graficos": [{"tipo": "titulo", "texto": "Teste", "sub": "sub", "inicio": 0.2, "fim": 2.0}],
           "legendas": {"ativo": False},
           "transicoes": {"abrir_do_preto": False, "fechar_no_preto": False}}
    proj = base / "proj_render"
    rel = render.renderizar(edl, proj, cfg, formato, "v001")
    out = Path(rel["arquivo"])
    p = probe(out)
    W, H = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}[formato]
    assert (p["video"]["w"], p["video"]["h"]) == (W, H)
    assert abs(p["duracao"] - 8.0) < 0.1
    s = qc.medir_sincronia_flash_bip(out)
    assert s["desvio_max_ms"] is not None and s["desvio_max_ms"] <= 34, s  # <= 1 quadro a 30 fps
    q = qc.inspecionar(out, cfg, {"formato": formato, "fps": 30, "duracao": 8.0})
    assert not [x for x in q["problemas"] if x["grav"] == "alta"]


def _tremor(arq: Path) -> float:
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(arq))
    prev, difs = None, []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(cv2.resize(fr, (480, 270)), cv2.COLOR_BGR2GRAY).astype("float32")
        if prev is not None:
            (dx, dy), _ = cv2.phaseCorrelate(prev, g)
            difs.append((dx * dx + dy * dy) ** 0.5)
        prev = g
    return float(np.mean(difs))


def test_estabilizacao(base):
    src = base / "brutos" / "tremido.mp4"
    cfg = prefs.carregar()
    met = {"luma": 0.4, "rgb_neutro": [100, 100, 100], "frac_neutro": 0.1, "ruido": 0.0, "alto": 0.0}
    c = {"id": "c0", "tipo": "video", "fonte": str(src), "inicio": 0.5, "fim": 4.5, "duracao": 4.0, "velocidade": 1.0,
         "cx": 0.5, "cy": 0.5, "audio": "mudo", "metricas": met, "estabilizar": True}
    pasta = base / "estab"
    pasta.mkdir(exist_ok=True)
    seg = render.render_segmento(c, 0, 1920, 1080, 30, cfg, None, pasta, 0.0, pasta, None)
    antes, depois = _tremor(src), _tremor(seg["video"])
    assert seg["estabilizado"] and depois < antes * 0.5, (antes, depois)


def _edl(duracoes):
    return {"clipes": [{"id": f"c{i + 1:02d}", "tipo": "video", "duracao": d}
                       for i, d in enumerate(duracoes)]}


def test_qc_plano_ritmo_sem_variacao():
    cfg = {"ritmo": {"plano_min": 1.0, "plano_max": 6.0}, "qc": {"variacao_ritmo_min": 0.15}}
    # oito planos praticamente iguais: o guia diz que ritmo constante cansa
    r = qc.inspecionar_plano(_edl([3.0, 3.0, 3.1, 2.9, 3.0, 3.0, 3.05, 2.95]), cfg)
    assert any(p["item"] == "ritmo sem variacao" for p in r["problemas"])
    assert r["variacao_ritmo"] < 0.15


def test_qc_plano_ritmo_variado_passa():
    cfg = {"ritmo": {"plano_min": 1.0, "plano_max": 6.0}, "qc": {"variacao_ritmo_min": 0.15}}
    r = qc.inspecionar_plano(_edl([1.2, 4.5, 2.0, 5.5, 1.5, 3.0, 5.0, 1.3]), cfg)
    assert not any(p["item"] == "ritmo sem variacao" for p in r["problemas"])
    assert r["aprovado_plano"]


def test_qc_plano_limites_do_perfil():
    cfg = {"ritmo": {"plano_min": 1.5, "plano_max": 4.0}, "qc": {"variacao_ritmo_min": 0.15}}
    r = qc.inspecionar_plano(_edl([0.8, 2.0, 6.5, 3.0, 1.0, 2.5]), cfg)
    itens = {p["item"]: p for p in r["problemas"]}
    assert "plano mais curto que o perfil" in itens
    assert "plano mais longo que o perfil" in itens
    assert "c03" in itens["plano mais longo que o perfil"]["detalhe"]
    assert not r["aprovado_plano"]  # plano longo demais e gravidade media


def test_qc_plano_vazio_nao_quebra():
    r = qc.inspecionar_plano({"clipes": []}, {"ritmo": {}, "qc": {}})
    assert r["aprovado_plano"] and r["n_clipes"] == 0


def test_rotulos_do_perfil_so_registram_na_edl(tmp_path, monkeypatch):
    """familia_visual, receita e voz_prioridade entram na EDL como registro; o resto do plano nao muda um byte."""
    import json
    from editor import cli
    fixtures.clipes_sinteticos(tmp_path / "material")
    real = prefs.carregar
    rotulos = ("familia_visual", "receita")

    def com(ws):
        return lambda *a, **k: {**real(*a, **k), "workspace": str(ws)}

    def sem(ws):
        def f(*a, **k):
            cfg = real(*a, **k)
            cfg = {x: y for x, y in cfg.items() if x not in rotulos}
            cfg["audio"] = {x: y for x, y in cfg["audio"].items() if x != "voz_prioridade"}
            return {**cfg, "workspace": str(ws)}
        return f

    edls = {}
    for nome, fab in (("com", com), ("sem", sem)):
        ws = tmp_path / nome
        monkeypatch.setattr(prefs, "carregar", fab(ws))
        cli.main(["editar", "--entrada", str(tmp_path / "material"), "--genero", "casamento", "--nome", "teste",
                  "--formato", "9:16", "--duracao", "8", "--somente-plano"])
        txt = (ws / "teste" / "02_plano" / "edl_atual.json").read_text(encoding="utf-8")
        edls[nome] = json.loads(txt.replace(str(ws).replace("\\", "\\\\"), "WS"))
    reg = edls["com"].pop("perfil_registrado")
    assert reg["familia_visual"] == "analogica" and reg["receita"] == "cinematografico"
    assert reg["voz_prioridade"][0] == "fala_espontanea_do_video"
    assert "perfil_registrado" not in edls["sem"]
    assert edls["com"] == edls["sem"]                  # fora o registro, a EDL e identica


def test_legenda_sem_preset_nao_muda_e_preset_creme(tmp_path):
    """Sem as chaves novas o estilo ASS e o de sempre; o preset legenda-creme-extrabold aplica fonte, cor e caixa baixa."""
    pal = [{"p": "Você", "i": 0.2, "f": 0.6, "g": 1}, {"p": "pode", "i": 0.6, "f": 1.4, "g": 1}]
    subtitles.gerar(pal, 1080, 1920, {"fonte": "Segoe UI Semibold"}, tmp_path / "a.ass", tmp_path / "a.srt", 3.0)
    ass = (tmp_path / "a.ass").read_text(encoding="utf-8")
    assert ("Style: Leg,Segoe UI Semibold,92,&H00FFFFFF,&H00FFFFFF,&H00101010,&H78000000,0,0,0,0,100,100,0,0,1,6,3,2,"
            "145,145,499,1") in ass
    assert "Dialogue: 0,0:00:00.20,0:00:01.40,Leg,,0,0,0,,Você pode" in ass
    cfg = prefs.carregar(extra={"legendas": {"preset": "legenda-creme-extrabold", "destaque": ["pode"]}})
    assert "preset:legenda-creme-extrabold" in cfg["_camadas"] and cfg["legendas"]["ativo"] == "auto"   # o preset nao liga nem desliga a legenda
    subtitles.gerar(pal, 1080, 1920, cfg["legendas"], tmp_path / "b.ass", tmp_path / "b.srt", 3.0)
    b = (tmp_path / "b.ass").read_text(encoding="utf-8")
    assert "Style: Leg,Poppins ExtraBold,103,&H00C3E5F3,&H00C3E5F3,&H00101010,&H78000000,0,0,0,0,100,100,-2,0,1,0,3,2," in b
    assert "você {\\c&H004BB8F2\\fscx112\\fscy112}pode{\\c&H00C3E5F3\\fscx100\\fscy100}" in b
    assert (tmp_path / "b.srt").read_text(encoding="utf-8").count("Você pode") == 1   # o SRT nao muda de caixa
