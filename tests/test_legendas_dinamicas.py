"""Legendas dinamicas (editor/legenda_dinamica.py): tempos por palavra, blocos, marcacao, eventos ASS e uma prova no libass."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from editor import legenda_dinamica as L, prefs, subtitles  # noqa: E402
from editor.common import ffmpeg  # noqa: E402

W, H = 1080, 1920


def _pal(texto: str, t0: float = 0.0, passo: float = 0.3, g=1) -> list[dict]:
    return [{"p": p, "i": round(t0 + passo * k, 3), "f": round(t0 + passo * k + 0.25, 3), "g": g}
            for k, p in enumerate(texto.split())]


def _gera(tmp_path, pal, cfg, dur=30.0):
    ass, srt = tmp_path / "d.ass", tmp_path / "d.srt"
    n = subtitles.gerar(pal, W, H, {"modo": "dinamico", **cfg}, ass, srt, dur)
    return n, ass.read_text(encoding="utf-8"), srt.read_text(encoding="utf-8")


def _eventos(ass: str) -> list[dict]:
    out = []
    for ln in ass.splitlines():
        if ln.startswith("Dialogue:"):
            c, a, z, est, _n, _l, _r, _v, _e, txt = ln[len("Dialogue: "):].split(",", 9)
            out.append({"camada": int(c), "estilo": est, "texto": txt})
    return out


# ------------------------------------------------------------------ tempos por palavra
def test_distribuir_tempos_proporcional_e_contiguo():
    t = L.distribuir_tempos(["a", "casa", "grande"], 10.0, 12.0)
    assert t[0][0] == 10.0 and t[-1][1] == pytest.approx(12.0, abs=0.01)
    assert all(abs(a[1] - b[0]) < 0.01 for a, b in zip(t, t[1:]))          # sem buracos
    assert (t[2][1] - t[2][0]) > (t[1][1] - t[1][0]) > (t[0][1] - t[0][0])  # mais letras, mais tempo


def test_completar_tempos_so_preenche_o_que_falta():
    pal = [{"p": "oi", "i": 1.0, "f": 1.3}, {"p": "tudo", "i": None, "f": None}, {"p": "bem", "i": None, "f": None},
           {"p": "ok", "i": 3.0, "f": 3.2}]
    out = L.completar_tempos(pal)
    assert out[0]["i"] == 1.0 and out[3]["i"] == 3.0                         # as com tempo nao mudam
    assert 1.3 <= out[1]["i"] < out[1]["f"] <= out[2]["i"] + 0.01 and out[2]["f"] <= 3.0 + 0.01
    assert pal[1]["i"] is None                                               # entrada original intacta


# ------------------------------------------------------------------ blocos
def test_blocos_curtos_e_pontuacao():
    bl = L.blocos_dinamicos(_pal("eu nasci no japao e vim pro brasil. depois comecei a fazer sushi"), W, H, {})
    assert all(1 <= len(b["palavras"]) <= 3 for b in bl)
    assert [b["texto"] for b in bl if b["texto"].endswith("brasil.")]       # a frase fecha o bloco no ponto
    assert not any("brasil." in b["texto"] and "depois" in b["texto"] for b in bl)
    assert sum(len(b["palavras"]) for b in bl) == 13                         # nenhuma palavra some


def test_palavra_longa_fica_sozinha_e_pausa_quebra():
    bl = L.blocos_dinamicos(_pal("eu tenho certificados de sushi"), W, H, {})
    assert ["certificados"] in [[w["p"] for w in b["palavras"]] for b in bl]
    pal = _pal("fiquei la") + _pal("depois voltei", t0=3.0)                  # pausa de ~2,5 s
    pal = [dict(w, i=w["i"]) for w in pal]
    bl = L.blocos_dinamicos(pal, W, H, {})
    assert bl[0]["texto"] == "fiquei la" and bl[0]["motivo"] == "pausa"


def test_largura_real_quebra_o_bloco():
    pal = _pal("extraordinariamente espetacularmente".split()[0] + " bom bom")
    larg = L.largura("extraordinariamente bom bom", "Poppins ExtraBold", 96, -5)
    assert larg > W * 0.80                                                    # a regra de largura e que decide aqui
    bl = L.blocos_dinamicos(_pal("xxxxxxxx yyyyyyyy zzzzzzzz"), W, H, {"largura_max": 0.40})
    assert len(bl) >= 2


def test_equilibra_tres_mais_um():
    bl = L.blocos_dinamicos(_pal("a b c d. e f"), W, H, {})
    assert [len(b["palavras"]) for b in bl][:2] == [2, 2]


def test_palavra_chave_longa_fica_sozinha_sem_linha_pequena(tmp_path):
    pal = L.marcar_chaves(_pal("eu fui aperfeicoando"), {"chaves": ["aperfeicoando"]})
    _n, ass, _s = _gera(tmp_path, pal, {"estilo_dinamico": "chave-editorial"})
    assert [e["estilo"].rsplit("_", 1)[1] for e in _eventos(ass) if e["camada"] == 2][-1] == "k"


def test_numero_sozinho_no_branco_fantasma_e_chave_fecha_bloco():
    cfg = {"estilo_dinamico": "branco-fantasma"}
    bl = L.blocos_dinamicos(_pal("uns 8 a 9 anos"), W, H, cfg)
    assert ["8"] in [[w["p"] for w in b["palavras"]] for b in bl] and ["9"] in [[w["p"] for w in b["palavras"]] for b in bl]
    pal = L.marcar_chaves(_pal("eu gostando de tudo"), {"chaves": ["gostando"]})
    bl = L.blocos_dinamicos(pal, W, H, {"estilo_dinamico": "chave-editorial"})
    assert bl[0]["texto"] == "eu gostando" and bl[0]["motivo"] == "chave"      # a chave fecha o bloco


def test_trecho_troca_estilo_e_quebra_bloco():
    cfg = {"trechos": [{"de": 0, "ate": 0.55, "estilo": "creme-pesado"}, {"de": 0.55, "ate": 99, "estilo": "branco-fantasma"}]}
    bl = L.blocos_dinamicos(_pal("um dois tres quatro"), W, H, cfg)
    assert bl[0]["estilo"] == "creme-pesado" and bl[-1]["estilo"] == "branco-fantasma"
    assert all(len({w["i"] < 0.55 for w in b["palavras"]}) == 1 for b in bl)  # nenhum bloco atravessa a troca
    with pytest.raises(ValueError):
        L.blocos_dinamicos(_pal("a b"), W, H, {"estilo_dinamico": "nao-existe"})


# ------------------------------------------------------------------ palavra-chave
def test_marcar_chaves_por_palavra_tempo_e_trecho():
    pal = _pal("casa verde casa azul casa branca")                            # 'casa' em 0,0 / 0,6 / 1,2
    out = L.marcar_chaves(pal, {"chaves": ["verde", "casa@1.2"]})
    assert [w["p"] for w in out if w.get("chave")] == ["verde", "casa"] and out[4].get("chave")
    assert not pal[1].get("chave")                                            # nao altera a entrada
    out = L.marcar_chaves(pal, {"trechos": [{"de": 0.5, "ate": 1.0, "estilo": "chave-editorial", "chaves": ["casa"]}]})
    assert [w["i"] for w in out if w.get("chave")] == [0.6]


def test_variante_por_configuracao():
    aps = L.resolver_aparencias({"aparencias": {"lime": {"base": "creme-pesado", "cor": "#C8FF00", "escala": 2.0}}})
    assert aps["lime"]["cor"] == "#C8FF00" and aps["lime"]["fonte"] == "Poppins ExtraBold"
    assert aps["creme-pesado"]["cor"] == "#F3E5C3"                             # a original nao muda
    with pytest.raises(ValueError):
        L.resolver_aparencias({"aparencias": {"x": {"base": "inexistente"}}})


# ------------------------------------------------------------------ eventos ASS
def test_creme_eventos_camadas_e_blur_so_nos_auxiliares(tmp_path):
    n, ass, srt = _gera(tmp_path, _pal("eu fui gostando de tudo isso"), {})
    ev = _eventos(ass)
    assert "WrapStyle: 2" in ass and n == srt.count(" --> ") and n >= 2
    principais = [e for e in ev if e["camada"] == 2]
    assert principais and all("\\blur" not in e["texto"] for e in principais)   # o texto principal nunca borra
    assert all("\\blur" in e["texto"] and "\\1c&H000000&" in e["texto"] for e in ev if e["camada"] == 0)   # sombra
    fantasmas = [e for e in ev if e["camada"] == 1]
    assert fantasmas and all("\\move(" in e["texto"] and "\\blur" in e["texto"] for e in fantasmas)
    # entrada acumulativa: no 1o passo so a 1a palavra rampa e as outras ficam escondidas, mas ocupando o lugar
    p1 = principais[0]["texto"]
    assert re.search(r"\\alpha&HFF&\\t\(0,\d+,\\alpha&H00&\)\}eu", p1) and p1.count("\\alpha&HFF&}") >= 1
    assert any("\\fad(0," in e["texto"] for e in principais)                  # fade de saida no ultimo passo


def test_creme_estilo_ass_fonte_cor_tracking(tmp_path):
    _n, ass, _s = _gera(tmp_path, _pal("oi tudo bem"), {})
    sty = next(ln for ln in ass.splitlines() if ln.startswith("Style: Dyn_creme-pesado"))
    campos = sty.split(",")
    assert campos[1] == "Poppins ExtraBold" and campos[3] == "&H00C3E5F3"
    assert float(campos[13]) < -3                                              # tracking fechado
    assert int(campos[2]) > 96                                                  # fontsize ASS = altura de linha > em


def test_branco_fantasma_ghosts_laranja_em_cima_e_rosa_embaixo(tmp_path):
    _n, ass, _s = _gera(tmp_path, _pal("eu fui gostando"), {"estilo_dinamico": "branco-fantasma"})
    ev = [e for e in _eventos(ass) if e["camada"] == 1]
    assert len(ev) == 6                                                         # 2 copias por palavra
    laranja = [e for e in ev if "&H1F8AFF&" in e["texto"]]
    rosa = [e for e in ev if "&H8B3DFF&" in e["texto"]]
    assert len(laranja) == len(rosa) == 3
    y0 = lambda e: float(re.search(r"\\move\([\d.]+,([\d.]+),[\d.]+,([\d.]+)", e["texto"]).group(1))   # noqa: E731
    y1 = lambda e: float(re.search(r"\\move\([\d.]+,([\d.]+),[\d.]+,([\d.]+)", e["texto"]).group(2))   # noqa: E731
    assert all(y0(e) < y1(e) for e in laranja) and all(y0(e) > y1(e) for e in rosa)   # convergem para a palavra
    assert all("\\blur1.2" in e["texto"] for e in ev)                           # blur minimo: nada de sujeira
    assert all("\\blur" not in e["texto"] for e in _eventos(ass) if e["camada"] == 2)


def test_numero_sozinho_rola_como_contador(tmp_path):
    _n, ass, _s = _gera(tmp_path, _pal("ha 30 anos"), {"estilo_dinamico": "branco-fantasma"})
    nums = [re.search(r"\}(\d+)$", e["texto"]).group(1) for e in _eventos(ass)
            if e["camada"] == 2 and re.search(r"\}\d+$", e["texto"])]
    vals = [int(v) for v in nums]
    assert vals[-1] == 30 and vals == sorted(vals) and len(set(vals)) >= 5       # sobe ate o valor e assenta


def test_chave_editorial_linhas_fontes_e_tamanho(tmp_path):
    pal = L.marcar_chaves(_pal("eu fui gostando"), {"chaves": ["gostando"]})
    _n, ass, _s = _gera(tmp_path, pal, {"estilo_dinamico": "chave-editorial"})
    ev = _eventos(ass)
    k = [e for e in ev if e["estilo"].endswith("_k") and e["camada"] == 2]
    p = [e for e in ev if e["estilo"].endswith("_p") and e["camada"] == 2]
    assert len(k) == 1 and k[0]["texto"].endswith("}gostando") and "\\fad(" in k[0]["texto"]
    assert len(p) == 2 and all("gostando" not in e["texto"] for e in p)    # ligacao pequena, so na linha de cima
    sty = {ln.split(",")[0].split(": ")[1]: ln.split(",") for ln in ass.splitlines() if ln.startswith("Style:")}
    ks, ps = sty["Dyn_chave-editorial_k"], sty["Dyn_chave-editorial_p"]
    assert ks[1] == "Playfair Display" and ks[8] == "-1" and ks[3] == "&H001FD2FF"   # serifada italica amarela
    assert 2.0 <= int(ks[2]) / int(ps[2]) <= 3.2                                # 2-3x a pequena
    y = lambda e: float(re.search(r"\\pos\([\d.]+,([\d.]+)\)", e["texto"]).group(1))     # noqa: E731
    assert y(p[0]) < y(k[0])                                                    # linha pequena acima da chave


def test_ancora_por_trecho_e_zona_segura(tmp_path):
    pal = _pal("um dois tres") + _pal("quatro cinco seis", t0=5.0)
    cfg = {"trechos": [{"de": 5.0, "ate": 99, "ancora": "alto"}], "ancora": "terco_inferior"}
    _n, ass, _s = _gera(tmp_path, pal, cfg)
    ys = {}
    for e in _eventos(ass):
        if e["camada"] == 2:
            ys.setdefault("a" if "um" in e["texto"] or "dois" in e["texto"] else "b", float(re.search(r"\\pos\([\d.]+,([\d.]+)\)", e["texto"]).group(1)))
    assert ys["a"] == pytest.approx(H * 0.72, abs=1) and ys["b"] < ys["a"]
    _n, ass, _s = _gera(tmp_path, _pal("embaixo demais"), {"ancora": 0.99})   # pede abaixo da interface: e puxado para cima
    assert all(float(re.search(r"\\pos\([\d.]+,([\d.]+)\)", e["texto"]).group(1)) <= H * (1 - 0.22) + 1
               for e in _eventos(ass) if e["camada"] == 2)


def test_srt_mantem_texto_original_e_preset_carrega():
    cfg = prefs.carregar(extra={"legendas": {"preset": "legendas-dinamicas"}})
    assert cfg["legendas"]["modo"] == "dinamico" and "preset:legendas-dinamicas" in cfg["_camadas"]
    for f in L.FONTES_ARQ.values():
        assert (L.PASTA_FONTES / f).exists(), f


def test_modo_classico_nao_muda(tmp_path):
    pal = _pal("eu fui gostando")
    n = subtitles.gerar(pal, W, H, {"fonte": "Segoe UI Semibold"}, tmp_path / "a.ass", tmp_path / "a.srt", 9.0)
    assert n >= 1 and "WrapStyle: 0" in (tmp_path / "a.ass").read_text(encoding="utf-8")


# ------------------------------------------------------------------ libass de verdade
def test_libass_desenha_os_tres_estilos(tmp_path):
    """Gera o ASS e pede ao FFmpeg (libass) um quadro: onde a legenda esta, o quadro deixa de ser liso."""
    import numpy as np
    from PIL import Image
    pal = L.marcar_chaves(_pal("voce pode aperfeicoar", passo=0.3), {"chaves": ["aperfeicoar"]})
    for estilo, t in (("creme-pesado", 1.0), ("branco-fantasma", 1.0), ("chave-editorial", 0.85)):
        ass, srt = tmp_path / f"{estilo}.ass", tmp_path / f"{estilo}.srt"
        subtitles.gerar(pal, W, H, {"modo": "dinamico", "estilo_dinamico": estilo}, ass, srt, 5.0)
        png = tmp_path / f"{estilo}.png"
        subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "color=c=0x202020:s=1080x1920:d=3,format=yuv420p", "-vf", f"ass={ass.name}", "-ss", str(t),
                        "-frames:v", "1", "-update", "1", str(png)], cwd=tmp_path, check=True)
        img = np.asarray(Image.open(png).convert("L")).astype(int)
        assert (img > 0x60).sum() > 800, estilo                                # ha texto claro desenhado


def test_v2_opt_in_tracking_e_troca_de_ancora(tmp_path):
    cfg = prefs.carregar(extra={"legendas": {"preset": "legendas-dinamicas-v2"}})["legendas"]
    assert cfg["versao_visual"] == 2
    cfg["trechos"] = [{"de": .3, "ancora": "alto"}]
    n, ass, _ = _gera(tmp_path, _pal("duas cenas"), cfg)
    assert n == 2 and "Inter ExtraBold" in ass
    assert all(r"\fsp-" in e["texto"] for e in _eventos(ass))
    _, antigo, _ = _gera(tmp_path, _pal("duas cenas"), {})
    assert "Poppins ExtraBold" in antigo and r"\fsp-" not in antigo


def test_v2_rastro_duas_linhas_e_rolete(tmp_path):
    cfg = {"versao_visual": 2, "estilo_dinamico": "branco-fantasma"}
    n, ass, _ = _gera(tmp_path, _pal("anos de idade"), cfg)
    assert n == 1
    ev = _eventos(ass)
    assert len([e for e in ev if e["camada"] == 1]) == 30
    assert len(set(re.findall(r"\\pos\(540.0,([\d.]+)\)", ass))) == 2
    n, ass, _ = _gera(tmp_path, _pal("que em 2"), cfg)
    assert n == 1 and ass.count(r"\clip(") == 2
    assert all(r"\1c" not in e["texto"] for e in _eventos(ass) if e["camada"] == 2)


def test_v2_chave_longa_preserva_ligacao_e_tamanho_independente(tmp_path):
    cfg = {"versao_visual": 2, "estilo_dinamico": "chave-editorial",
           "chaves": ["extraordinariamente", "nível"]}
    n, ass, srt = _gera(tmp_path, _pal("é extraordinariamente outro nível"), cfg)
    assert n == 2 and "é extraordinariamente" in srt
    tamanhos = [int(l.split(",")[2]) for l in ass.splitlines() if ",Instrument Serif," in l]
    assert len(tamanhos) == 2 and tamanhos[0] < tamanhos[1]
    assert r"\fscx92" not in ass
    _, sem, _ = _gera(tmp_path, _pal("sem destaque"), {**cfg, "chaves": []})
    assert "Instrument Serif" not in sem


def test_v2_sem_artigo_instantaneo_antes_de_palavra_longa():
    bl = L.blocos_dinamicos(_pal("depois fomos para um restaurante"), W, H, {"versao_visual": 2})
    assert [b["texto"] for b in bl] == ["depois fomos", "para um", "restaurante"]


def test_v2_palavra_larga_nao_reduz_o_bloco_seguinte(tmp_path):
    _, ass, _ = _gera(tmp_path, _pal("anticonstitucionalissimamente fim"), {"versao_visual": 2})
    tamanhos = [int(l.split(",")[2]) for l in ass.splitlines() if ",Inter ExtraBold," in l]
    assert len(tamanhos) == 2 and tamanhos[0] < tamanhos[1]
