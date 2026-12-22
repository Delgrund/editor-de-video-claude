"""PROFESSIONAL VIDEO EDITOR (montagem): briefing + tomadas pontuadas + musica -> EDL (timeline em JSON).

A EDL e independente de formato: o enquadramento 9:16 / 16:9 / 1:1 e calculado na renderizacao a partir
do centro de interesse (cx, cy) de cada clipe. A EDL pode ser revisada/editada a mao (ou pelo Claude)
antes de renderizar.
"""
from __future__ import annotations

import datetime as dt
import random
from pathlib import Path

import numpy as np

from . import audio_tools
from .selector import _corr, melhor_janela, utilizavel

MOMENTOS_PADRAO = {
    "casamento": ["preparacao", "chegada", "cerimonia", "votos", "aliancas", "beijo", "saida", "festa", "danca"],
    "aniversario": ["decoracao", "chegada", "abracos", "convidados", "familia", "brincadeiras", "parabens", "bolo", "festa"],
    "gastronomia": ["ambiente", "ingredientes", "preparo", "chef", "finalizacao", "prato", "degustacao"],
}


def _ts(t: dict) -> float:
    c = t.get("criacao")
    try:
        base = dt.datetime.fromisoformat(str(c).replace("Z", "+00:00")).timestamp() if c else 0.0
    except ValueError:
        base = 0.0
    return base + t["inicio"]


def _duracoes_sem_musica(dur: float, cfg: dict, seed: int = 7) -> list[float]:
    r = cfg["ritmo"]
    rnd = random.Random(seed)
    fronteiras, t = [0.0], 0.0
    k = 0
    while t < dur - r["plano_min"]:
        m = r["plano_medio"] * (0.6 if (r.get("abertura_rapida") and k < 3) else 1.0)
        d = float(np.clip(m * (1 + rnd.uniform(-r["variacao"], r["variacao"])), r["plano_min"], r["plano_max"]))
        t = min(t + d, dur)
        fronteiras.append(round(t, 3))
        k += 1
    if dur - fronteiras[-1] > 0.01:
        fronteiras[-1] = dur
    return fronteiras


def _ordenar(escolhidas: list[dict], ordem: str, cfg: dict) -> list[dict]:
    if not escolhidas:
        return []
    momentos = MOMENTOS_PADRAO.get(cfg.get("_genero") or "", [])

    def chave_momento(t):
        mo = t.get("anotacao", {}).get("momento")
        return momentos.index(mo) if mo in momentos else len(momentos)

    anot = lambda t, k: t.get("anotacao", {}).get(k)  # noqa: E731
    ganchos = [t for t in escolhidas if anot(t, "gancho")]
    finais = [t for t in escolhidas if anot(t, "final") or anot(t, "tipo") in ("final", "heroi", "prato")]
    if ordem == "cronologica":
        tem_ts = any(t.get("criacao") for t in escolhidas)
        meio = [t for t in escolhidas if t not in ganchos[:1] and t not in finais[:1]]
        meio.sort(key=(lambda t: _ts(t)) if tem_ts else chave_momento)
        return ganchos[:1] + meio + finais[:1]
    # variedade: gancho (maior impacto) primeiro, heroi no fim, meio alternando visualmente
    resto = sorted(escolhidas, key=lambda t: -t["impacto"])
    gancho = ganchos[0] if ganchos else resto[0]
    resto.remove(gancho)
    final = finais[0] if finais and finais[0] is not gancho else (max(resto, key=lambda t: t["nota_auto"]) if resto else None)
    if final in resto:
        resto.remove(final)
    seq = [gancho]
    while resto:
        ult = seq[-1]
        prox = min(resto, key=lambda t: _corr(t["hist"], ult["hist"]) + (0.5 if t["midia"] == ult["midia"] else 0)
                   - 0.3 * t["nota_auto"])
        seq.append(prox)
        resto.remove(prox)
    if final:
        seq.append(final)
    return seq


def _perfil_registrado(cfg: dict) -> dict:
    """Rotulos do perfil que o codigo le so para REGISTRAR na EDL (nenhum filtro, corte, cor ou audio os usa):
    familia_visual e receita (perfil) e a ordem de preferencia das fontes de voz (audio.voz_prioridade).
    Sem nenhum deles na configuracao, a EDL fica exatamente como era."""
    reg = {k: cfg[k] for k in ("familia_visual", "receita") if cfg.get(k)}
    voz = cfg.get("audio", {}).get("voz_prioridade")
    if voz:
        reg["voz_prioridade"] = list(voz)
    return {"perfil_registrado": reg} if reg else {}


def planejar(tomadas: list[dict], quadros_por_midia: dict, catalogo: dict, briefing: dict, cfg: dict,
             analise_midias: dict) -> dict:
    fps = int(cfg["fps"])
    dur_alvo = float(briefing.get("duracao") or cfg["duracao"])
    midias = {m["id"]: m for m in catalogo["midias"]}
    # ---------- trilha
    musica = None
    mus_arq = briefing.get("musica")
    if not mus_arq:
        cand = [m for m in catalogo["midias"] if m["tipo"] == "audio" and m.get("papel") == "musica"]
        mus_arq = cand[0]["arquivo"] if cand else None
    narr = [m for m in catalogo["midias"] if m["tipo"] == "audio" and m.get("papel") == "narracao"]
    if briefing.get("narracao"):
        from .common import probe as _probe
        narr = [{"arquivo": str(briefing["narracao"]), "probe": _probe(briefing["narracao"])}]
    if narr:
        nd = narr[0]["probe"]["duracao"] + float(briefing.get("narracao_inicio", 0.6))
        dur_alvo = max(dur_alvo, nd + 1.5) if briefing.get("duracao_pela_narracao", True) else dur_alvo
    cfg_ritmo = cfg["ritmo"]
    receita = briefing.get("receita")  # "copiar edicao": ritmo/transicoes/perfil vindos de um video de referencia
    if receita:
        from . import referencia
        dur_alvo = float(briefing.get("duracao") or receita["duracao"])
    if mus_arq and receita:
        mus = audio_tools.analisar_musica(Path(mus_arq), Path(cfg["_proj"]) / "01_analise")
        ini = briefing.get("musica_inicio")
        if ini is None:
            ini = audio_tools.escolher_trecho(mus, dur_alvo, "energia")
        ini = float(ini)
        if (receita.get("musica") or {}).get("batidas") and receita["musica"].get("sincronizada"):
            fronteiras, ini = referencia.fronteiras_musica(receita, mus, ini, float(briefing.get("duracao") or 0) or None)
        else:
            dur_alvo = min(dur_alvo, mus["duracao"] - ini)
            fronteiras = referencia.fronteiras(receita, dur_alvo, mus, ini)
        dur_alvo = fronteiras[-1]
        musica = {"arquivo": mus_arq, "inicio": round(ini, 3), "bpm": mus["bpm"], "volume_db": cfg["audio"]["musica_db"],
                  "fade_in": 0.0 if ini < 0.05 else 0.3, "fade_out": cfg["audio"]["fade_musica_fim"]}
    elif receita:
        fronteiras = referencia.fronteiras(receita, dur_alvo)
        dur_alvo = fronteiras[-1]
    elif mus_arq:
        mus = audio_tools.analisar_musica(Path(mus_arq), Path(cfg["_proj"]) / "01_analise")
        modo = "inicio" if cfg.get("_genero") in ("casamento", "autoral") else "energia"
        ini = audio_tools.escolher_trecho(mus, dur_alvo, modo)
        # termina num tempo forte
        fortes = [t - ini for t in mus["tempos_fortes"] if t - ini > dur_alvo * 0.9]
        if fortes and fortes[0] <= dur_alvo * 1.12:
            dur_alvo = round(fortes[0], 3)
        dur_alvo = min(dur_alvo, mus["duracao"] - ini)
        fronteiras = audio_tools.grade_de_cortes(mus, ini, dur_alvo, cfg_ritmo["plano_medio"],
                                                 cfg_ritmo.get("abertura_rapida", True))
        musica = {"arquivo": mus_arq, "inicio": round(ini, 3), "bpm": mus["bpm"], "volume_db": cfg["audio"]["musica_db"],
                  "fade_in": 0.3 if modo == "energia" else 1.0, "fade_out": cfg["audio"]["fade_musica_fim"]}
        # funde planos muito curtos
        fr = [fronteiras[0]]
        for b in fronteiras[1:]:
            if b - fr[-1] < cfg_ritmo["plano_min"] and b != fronteiras[-1]:
                continue
            fr.append(b)
        fronteiras = fr if len(fr) > 1 else _duracoes_sem_musica(dur_alvo, cfg)
    else:
        fronteiras = _duracoes_sem_musica(dur_alvo, cfg)
    # cartela final ocupa o fim da timeline
    g = cfg["graficos"]
    logos = [m for m in catalogo["midias"] if m["tipo"] == "logo"]
    dur_cartela = 2.2 if (g.get("cartela_final") and (logos or briefing.get("cta")) and not receita) else 0.0
    if receita and receita.get("final_cartela") and (logos or briefing.get("cta")) and len(fronteiras) > 3:
        # a referencia fecha numa cartela (preto + logo): o ultimo plano vira a cartela do cliente, mesmo tempo
        dur_cartela = round(fronteiras[-1] - fronteiras[-2], 3)
        fronteiras = fronteiras[:-1]
    elif dur_cartela:
        corte = dur_alvo - dur_cartela
        fronteiras = [b for b in fronteiras if b < corte - cfg_ritmo["plano_min"] * 0.6] + [round(corte, 3)]
    # plano final (heroi) mais longo: funde os ultimos intervalos ate ~1.6x o plano medio
    final_anot = any(t.get("anotacao", {}).get("final") for t in tomadas)
    if final_anot and len(fronteiras) > 3 and not receita:
        alvo_final = cfg_ritmo["plano_medio"] * 1.6
        while len(fronteiras) > 3 and fronteiras[-1] - fronteiras[-2] < alvo_final:
            fronteiras.pop(-2)
    slots = [(a, b) for a, b in zip(fronteiras[:-1], fronteiras[1:])]
    n = len(slots)
    # ---------- escolha das tomadas
    usaveis = [t for t in tomadas if utilizavel(t)]
    obrig = [t for t in usaveis if t.get("anotacao", {}).get("obrigatorio")]
    pool = sorted([t for t in usaveis if t not in obrig], key=lambda t: -t["nota_auto"])
    escolhidas = list(obrig)
    por_midia: dict[str, int] = {}
    for t in escolhidas:
        por_midia[t["midia"]] = por_midia.get(t["midia"], 0) + 1
    # diversidade: no maximo ~2 segmentos do mesmo arquivo, evita vizinhos visualmente iguais
    n_midias = len({t['midia'] for t in usaveis})
    lim_midia = 1 if n_midias >= n else int(np.ceil(n / max(1, n_midias))) + 1
    # anotadas (nota >= 7) entram antes das demais, depois por nota automatica
    pool.sort(key=lambda t: (-(t.get("anotacao", {}).get("nota", 0) >= 7), -t["nota_auto"]))
    for t in pool:
        if len(escolhidas) >= n:
            break
        if por_midia.get(t["midia"], 0) >= lim_midia:
            continue
        if any(_corr(t["hist"], e["hist"]) > 0.97 and e["midia"] == t["midia"] for e in escolhidas):
            continue
        escolhidas.append(t)
        por_midia[t["midia"]] = por_midia.get(t["midia"], 0) + 1
    if receita and 0 < len(escolhidas) < n:
        # copiar edicao: o ritmo da referencia manda -> reaproveita tomadas (outro trecho de cada uma, ver abaixo)
        base = sorted(escolhidas, key=lambda t: -t["nota_auto"])
        while len(escolhidas) < n:
            escolhidas.append(base[len(escolhidas) % len(base)])
    if len(escolhidas) < n:  # material insuficiente: alonga os planos
        n = max(1, len(escolhidas))
        passo = (fronteiras[-1]) / n
        slots = [(round(i * passo, 3), round((i + 1) * passo, 3)) for i in range(n)]
    seq = _ordenar(escolhidas[:n], cfg["selecao"]["ordem"], cfg)
    trans_rec = None
    if receita:
        seq = referencia.casar_tomadas(seq, receita, [b - a for a, b in slots])
        trans_rec = referencia.transicoes_da_receita(receita, [b - a for a, b in slots])
        # na referencia o ponto de troca e o MEIO do dissolve; o render comeca o dissolve na fronteira ->
        # adianta a fronteira em meia transicao para o meio cair no mesmo quadro da referencia
        fr = [slots[0][0]] + [b for _, b in slots]
        for k in range(1, len(slots)):
            t = trans_rec[k]
            if t["tipo"] != "corte" and t["dur"] > 0:
                fr[k] = round(max(fr[k - 1] + 0.2, fr[k] - t["dur"] / 2), 3)
        slots = list(zip(fr[:-1], fr[1:]))
    # ---------- clipes
    cl = cfg["camera_lenta"]
    clipes = []
    rnd = random.Random(11)
    usos: dict[str, int] = {}
    for k, ((a, b), t) in enumerate(zip(slots, seq)):
        dur = b - a
        vel = 1.0
        if (cl.get("auto") and k > 0 and not t.get("still") and t["fps_origem"] >= cl["fps_min_origem"]
                and t["dur"] >= dur * 1.0 / cl["fator"] * 0.5 and rnd.random() < cl["proporcao"]
                and t["mov"] < 0.06):
            vel = float(cl["fator"])
        dur_fonte = dur * vel
        if dur_fonte > t["dur"] - 0.1 and vel < 1:
            vel, dur_fonte = 1.0, dur
        if not t.get("still") and dur_fonte + 0.4 > t["dur"]:
            # tomada mais curta que a posicao (+ folga da transicao): desacelera ate 0,6x em vez de faltar imagem
            vel = max(0.6, min(1.0, (t["dur"] - 0.4) / dur)) if t["dur"] > 0.6 else 1.0
            dur_fonte = dur * vel
        q = quadros_por_midia.get(t["midia"])
        ini, fim = melhor_janela(t, dur_fonte, q)
        uso = usos.get(t["id"], 0)
        usos[t["id"]] = uso + 1
        if uso and not t.get("still"):
            # tomada repetida: pega outro trecho dela (avanca e da a volta), para nao repetir a mesma imagem
            folga = max(0.0, t["fim"] - t["inicio"] - dur_fonte)
            ini = round(t["inicio"] + ((ini - t["inicio"]) + uso * max(dur_fonte, 0.5)) % (folga + 1e-6), 3)
            fim = round(ini + dur_fonte, 3)
        if t.get("still"):
            ini, fim = 0.0, dur
        m = midias[t["midia"]]
        a_anot = t.get("anotacao", {})
        audio = a_anot.get("audio") or cfg["audio"]["audio_clipes"]
        if vel != 1.0:
            audio = "mudo"
        clipes.append({
            "id": f"c{k + 1:02d}", "tomada": t["id"], "fonte": m["arquivo"], "tipo": "still" if t.get("still") else "video",
            "inicio": ini, "fim": round(fim, 3), "timeline_inicio": round(a, 3), "duracao": round(dur, 3),
            "velocidade": vel, "cx": round(t["cx"], 3), "cy": round(t["cy"], 3), "hdr": t.get("hdr", False),
            "audio": audio, "transicao": (trans_rec[k] if trans_rec and k < len(trans_rec) else
                                          {"tipo": cfg["transicoes"]["padrao"], "dur": cfg["transicoes"]["duracao"]}),
            "estabilizar": bool(cfg.get("estabilizacao", {}).get("auto") and "tremido" in t.get("problemas", [])),
            "nota": t["nota_auto"], "metricas": {k2: t[k2] for k2 in ("luma", "rgb_neutro", "frac_neutro", "ruido", "alto", "rostos")},
        })
        if a_anot.get("zoom"):  # "in", "out", "fechado" ou {"tipo", "forca", "fx", "fy"} (ver editor/zoom.py)
            clipes[-1]["zoom"] = a_anot["zoom"]
        if a_anot.get("seguir"):  # recorte que acompanha a pessoa (ver editor/seguir.py)
            clipes[-1]["seguir"] = True
    if clipes:
        clipes[0]["transicao"] = {"tipo": "corte", "dur": 0}
    if dur_cartela:
        clipes.append({"id": f"c{len(clipes) + 1:02d}", "tipo": "cartela", "timeline_inicio": round(dur_alvo - dur_cartela, 3),
                       "duracao": round(dur_cartela, 3), "logo": logos[0]["arquivo"] if logos else None,
                       "texto": briefing.get("cta"), "audio": "mudo",
                       "transicao": ({"tipo": receita["planos"][-1]["transicao"]["tipo"],
                                      "dur": min(0.6, receita["planos"][-1]["transicao"]["dur"] or 0)}
                                     if receita and receita.get("final_cartela") else {"tipo": "dissolver", "dur": 0.4})})
    # ---------- graficos
    graficos = []
    if briefing.get("titulo") and g.get("titulo_inicio", True):
        ti = float(briefing.get("titulo_inicio", 0.35))
        graficos.append({"tipo": "titulo", "texto": briefing["titulo"], "sub": briefing.get("subtitulo"),
                         "inicio": ti, "fim": ti + float(briefing.get("titulo_dur", min(3.0, dur_alvo * 0.3))),
                         "animacao": g.get("animacao", "fade_subida")})
    for lt in briefing.get("lower_thirds", []) or []:
        graficos.append({"tipo": "lower_third", "texto": lt["nome"], "sub": lt.get("cargo"),
                         "inicio": float(lt.get("inicio", 4.0)), "fim": float(lt.get("inicio", 4.0)) + float(lt.get("dur", 3.5)),
                         "animacao": g.get("animacao", "fade_subida")})
    if logos and g.get("marca_dagua"):
        graficos.append({"tipo": "logo", "arquivo": logos[0]["arquivo"], "inicio": 0.0,
                         "fim": dur_alvo - dur_cartela, "animacao": "fade"})
    narracao = None
    if narr:
        narracao = {"arquivo": narr[0]["arquivo"], "timeline_inicio": float(briefing.get("narracao_inicio", 0.6)),
                    "volume_db": cfg["audio"]["voz_db"]}
    leg = cfg["legendas"]["ativo"]
    if leg == "auto":
        leg = bool(narracao) or any(c.get("audio") == "voz" for c in clipes)
    return {
        "versao_edl": 1, "projeto": cfg.get("_nome"), "genero": cfg.get("_genero"), "cliente": cfg.get("_cliente"),
        "fps": fps, "duracao": round(dur_alvo, 3), "formatos": briefing.get("formatos") or cfg["formato"],
        "clipes": clipes, "musica": musica, "narracao": narracao, "graficos": graficos,
        "legendas": {"ativo": bool(leg)},
        "transicoes": {"abrir_do_preto": (receita.get("abre_do_preto", False) if receita
                                          else cfg["transicoes"]["abrir_do_preto"]),
                       "fechar_no_preto": (receita.get("fecha_no_preto", False) if receita
                                           else cfg["transicoes"]["fechar_no_preto"]),
                       "duracao_fade_final": cfg["transicoes"]["duracao_fade_final"]},
        "briefing": briefing,
        **_perfil_registrado(cfg),
    }
