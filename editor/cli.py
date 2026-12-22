"""Linha de comando do editor. Uso:  .venv\\Scripts\\python.exe -m editor <comando> [opcoes]

Comandos:
  diagnostico                      verifica ferramentas, modelos, GPU e encoders
  editar      --entrada --briefing --genero --formato ...   pipeline completo (catalogo -> entrega)
  analisar    --entrada --projeto [--genero]                 catalogo + analise + folhas de contato
  planejar    --projeto [--genero]                           (re)gera a EDL a partir da analise
  renderizar  --projeto --edl [--formato] [--rapido]         renderiza uma EDL existente
  qc          --video [--formato --duracao]                  controle de qualidade de um arquivo
  preferencia --escopo --chave --valor [--motivo]            grava preferencia persistente
  aprovar     --projeto --versao                             trava uma versao aprovada (somente leitura)
  capcut      --projeto [--versao] [--formato]               rascunho nativo editavel do CapCut
  limpar-fala --entrada [--projeto] [--pausa]                tira silencios, ruidos, hesitacoes e retomadas
  cortes      --entrada [--projeto] [--aprovar 1,3]          video longo -> trechos com nota -> reels
  melhor-tomada --entrada [--roteiro]                        junta a melhor tomada de cada frase do roteiro
  sincronizar --referencia --outros a b c                    alinha cameras/gravador pelo audio
  publicar    --video [--projeto]                            capa, texto da fala e checagem do rotulo de IA
  analisar-referencia --referencia [--projeto]               mede a edicao de um video e salva a receita
  copiar-edicao --entrada (--referencia | --receita) [...]   aplica a edicao da referencia ao seu material
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

import yaml

from . import analyzer, fcpxml, planner, prefs, qc, render, selector
from .common import (ROOT, garantir_nao_original, ler_json, log, proxima_versao, run, salvar_json, slug)


def _briefing(arg: str | None) -> dict:
    if not arg:
        return {}
    p = Path(arg)
    if p.exists() and p.is_file():
        txt = p.read_text(encoding="utf-8")
        if p.suffix.lower() in (".yaml", ".yml"):
            return yaml.safe_load(txt) or {}
        if p.suffix.lower() == ".json":
            return json.loads(txt)
        return {"texto": txt}
    try:
        d = yaml.safe_load(arg)
        if isinstance(d, dict):
            return d
    except yaml.YAMLError:
        pass
    return {"texto": arg}


def _proj(cfg: dict, nome: str) -> Path:
    p = Path(cfg["workspace"]) / slug(nome)
    for sub in ("00_catalogo", "01_analise", "02_plano", "03_render", "04_entrega"):
        (p / sub).mkdir(parents=True, exist_ok=True)
    return p


def _quadros(an: dict, proj: Path) -> dict:
    out = {}
    for mid in an["midias"]:
        c = ler_json(proj / "00_catalogo" / "analise" / f"{mid}.json")
        if c and "quadros" in c:
            out[mid] = c["quadros"]
    return out


def etapa_analise(entrada: Path, proj: Path, cfg: dict) -> tuple[dict, dict, list]:
    garantir_nao_original(proj, [entrada])
    cat = analyzer.catalogar(entrada, proj)
    an = analyzer.analisar(cat, proj)
    tomadas = selector.selecionar(an, cfg, proj)
    ordem = sorted(tomadas, key=lambda t: (t["midia"], t["inicio"]))
    folhas = analyzer.folhas_de_contato(ordem, proj / "01_analise" / "folhas", titulo=proj.name)
    log(f"Folhas de contato: {len(folhas)} em {proj / '01_analise' / 'folhas'}")
    return cat, an, tomadas


def etapa_plano(proj: Path, cfg: dict, briefing: dict, cat: dict, an: dict, tomadas: list) -> tuple[dict, Path]:
    cfg["_proj"] = str(proj)
    edl = planner.planejar(tomadas, _quadros(an, proj), cat, briefing, cfg, an["midias"])
    v = proxima_versao(proj / "03_render")
    arq = salvar_json(proj / "02_plano" / f"edl_{v}.json", edl)
    salvar_json(proj / "02_plano" / "edl_atual.json", edl)
    log(f"EDL {v}: {len(edl['clipes'])} clipes, {edl['duracao']:.1f}s, musica={'sim' if edl['musica'] else 'nao'}")
    return edl, arq


def etapa_render(edl: dict, proj: Path, cfg: dict, formatos: list[str], rapido: bool, versao: str | None = None) -> list:
    aprov = ler_json(proj / "aprovacoes.json", {}) or {}
    versao = versao or proxima_versao(proj / "03_render")
    if versao in aprov:
        raise PermissionError(f"Versao {versao} esta APROVADA e travada. Gere uma nova versao.")
    salvar_json(proj / "03_render" / versao / "edl.json", edl)
    resultados = []
    for f in formatos:
        rel = render.renderizar(edl, proj, cfg, f, versao, rapido=rapido)
        esp = {"formato": f, "fps": edl["fps"], "duracao": edl["duracao"], "legenda": cfg.get("legendas"),
               "srt": rel.get("extras", {}).get("srt"),
               "cortes": [c["timeline_inicio"] for c in edl["clipes"][1:] if c.get("timeline_inicio")],
               "areas_texto": rel.get("areas_texto")}
        q = qc.inspecionar(Path(rel["arquivo"]), cfg, esp)
        # autocorrecao: loudness fora do alvo -> renormaliza so o audio (sem re-renderizar video)
        if any(p["item"] in ("loudness", "true peak") for p in q["problemas"]):
            log("QC: corrigindo loudness...")
            corrigir_loudness(Path(rel["arquivo"]), cfg)
            q = qc.inspecionar(Path(rel["arquivo"]), cfg, esp)
        if cfg["exportacao"].get("fcpxml"):
            rel["fcpxml"] = str(fcpxml.exportar(edl, Path(rel["arquivo"]).with_suffix(".fcpxml"), f))
        rel["qc"] = {"aprovado_tecnico": q["aprovado_tecnico"], "problemas": q["problemas"], "ok": q["ok"],
                     "loudness": q.get("loudness"), "folha": q["folha_contato"],
                     "tiras_emendas": q.get("tiras_emendas")}
        resultados.append(rel)
    salvar_json(proj / "03_render" / versao / "resumo.json", resultados)
    return resultados


def corrigir_loudness(arq: Path, cfg: dict) -> None:
    tmp = arq.with_name(arq.stem + "_tmp.mp4")
    ca = cfg["audio"]
    run(["ffmpeg", "-i", arq, "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-af",
         f"loudnorm=I={ca['lufs']}:TP={ca['true_peak']}:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "320k",
         "-shortest", "-movflags", "+faststart", tmp])
    os.replace(tmp, arq)


def cmd_editar(a) -> dict:
    briefing = _briefing(a.briefing)
    genero = a.genero or briefing.get("genero")
    cliente = a.cliente or briefing.get("cliente")
    extra = {}
    if a.duracao:
        briefing["duracao"] = a.duracao
    if a.formato:
        briefing["formatos"] = [f.strip() for f in a.formato.split(",")]
    if a.musica:
        briefing["musica"] = a.musica
    cfg = prefs.carregar(genero, cliente, extra)
    nome = a.nome or briefing.get("projeto") or Path(a.entrada).name
    cfg["_nome"] = slug(nome)
    proj = _proj(cfg, nome)
    salvar_json(proj / "02_plano" / "briefing.json", briefing)
    log(f"Projeto: {proj}  | camadas de preferencia: {cfg['_camadas']}")
    cat, an, tomadas = etapa_analise(Path(a.entrada), proj, cfg)
    edl, arq_edl = etapa_plano(proj, cfg, briefing, cat, an, tomadas)
    if a.somente_plano:
        return {"projeto": str(proj), "edl": str(arq_edl)}
    res = etapa_render(edl, proj, cfg, edl["formatos"], a.rapido, versao=arq_edl.stem.split("_")[-1])
    resumo = {"projeto": str(proj), "edl": str(arq_edl), "entregas": [
        {"formato": r["formato"], "arquivo": r["arquivo"], "qc_ok": r["qc"]["aprovado_tecnico"],
         "problemas": r["qc"]["problemas"], "desempenho": r["desempenho"], "loudness": r["qc"]["loudness"]}
        for r in res]}
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    return resumo


def cmd_analisar(a):
    briefing = {}
    cfg = prefs.carregar(a.genero, a.cliente)
    proj = _proj(cfg, a.projeto or Path(a.entrada).name)
    etapa_analise(Path(a.entrada), proj, cfg)
    print(json.dumps({"projeto": str(proj), "folhas": str(proj / "01_analise" / "folhas"),
                      "selecao": str(proj / "01_analise" / "selecao.json")}, ensure_ascii=False, indent=2))
    return briefing


def _carregar_proj(a) -> tuple[Path, dict, dict]:
    proj = Path(a.projeto)
    if not proj.exists():
        proj = Path(prefs.carregar()["workspace"]) / slug(a.projeto)
    briefing = ler_json(proj / "02_plano" / "briefing.json", {}) or {}
    cfg = prefs.carregar(a.genero or briefing.get("genero"), a.cliente or briefing.get("cliente"))
    cfg["_nome"] = proj.name
    return proj, cfg, briefing


def cmd_planejar(a):
    proj, cfg, briefing = _carregar_proj(a)
    cat = ler_json(proj / "00_catalogo" / "catalogo.json")
    an = ler_json(proj / "01_analise" / "analise.json")
    tomadas = selector.selecionar(an, cfg, proj)
    edl, arq = etapa_plano(proj, cfg, briefing, cat, an, tomadas)
    print(json.dumps({"edl": str(arq), "clipes": len(edl["clipes"]), "duracao": edl["duracao"]}, indent=2))


def cmd_renderizar(a):
    proj, cfg, _ = _carregar_proj(a)
    edl = ler_json(Path(a.edl) if a.edl else proj / "02_plano" / "edl_atual.json")
    formatos = [f.strip() for f in a.formato.split(",")] if a.formato else edl["formatos"]
    res = etapa_render(edl, proj, cfg, formatos, a.rapido)
    print(json.dumps([{k: r[k] for k in ("formato", "arquivo", "qc", "desempenho")} for r in res],
                     ensure_ascii=False, indent=2, default=str))


def cmd_qc(a):
    cfg = prefs.carregar(a.genero)
    esp = {"formato": a.formato, "duracao": a.duracao, "fps": a.fps}
    r = qc.inspecionar(Path(a.video), cfg, {k: v for k, v in esp.items() if v})
    if a.sync:
        r["sincronia_flash_bip"] = qc.medir_sincronia_flash_bip(Path(a.video))
    print(json.dumps({k: r[k] for k in r if k != "probe"}, ensure_ascii=False, indent=2, default=str))


def cmd_preferencia(a):
    print(json.dumps(prefs.definir(a.escopo, a.chave, a.valor, a.motivo or ""), ensure_ascii=False, indent=2,
                     default=str))


def cmd_aprovar(a):
    proj, _, _ = _carregar_proj(a)
    aprov = ler_json(proj / "aprovacoes.json", {}) or {}
    arquivos = list((proj / "04_entrega").glob(f"*_{a.versao}_*.mp4"))
    for f in arquivos:
        os.chmod(f, stat.S_IREAD)
    import datetime as dt
    aprov[a.versao] = {"quando": dt.datetime.now().isoformat(timespec="seconds"), "arquivos": [str(f) for f in arquivos]}
    salvar_json(proj / "aprovacoes.json", aprov)
    print(f"Versao {a.versao} aprovada e travada: {len(arquivos)} arquivo(s) somente leitura.")


def cmd_capcut(a):
    from . import capcut
    proj, cfg, _ = _carregar_proj(a)
    versoes = sorted(d.name for d in (proj / "03_render").iterdir() if (d / "edl.json").exists())
    versao = a.versao or versoes[-1]
    edl = ler_json(proj / "03_render" / versao / "edl.json")
    formatos = [f.strip() for f in a.formato.split(",")] if a.formato else edl["formatos"]
    pastas = [str(capcut.exportar(edl, proj, cfg, f, versao)) for f in formatos]
    print(json.dumps({"versao": versao, "rascunhos": pastas}, ensure_ascii=False, indent=2))


def cmd_limpar_fala(a):
    from . import limpeza
    entrada = Path(a.entrada)
    cfg = prefs.carregar(a.genero, a.cliente)
    proj = _proj(cfg, a.projeto or entrada.stem)
    plano = limpeza.limpar(entrada, proj, modelo=a.modelo, idioma=a.idioma, usar_whisper=not a.sem_whisper,
                           somente_plano=a.somente_plano, silencio_min=a.silencio_min, pausa=a.pausa,
                           limiar_db=a.limiar_db, tirar_hesitacoes=not a.sem_hesitacoes,
                           tirar_retomadas=not a.sem_retomadas, tirar_repeticoes=not a.sem_repeticoes,
                           zoom_cfg={**cfg["zoom"], **({"emendas": False} if a.sem_zoom else {})},
                           zoom_maximo=cfg.get("zoom_maximo"), zoom_in=a.zoom_in, zoom_out=a.zoom_out)
    rem = plano["removido"]
    print(json.dumps({"pasta": plano["pasta"], "saida": plano.get("saida"),
                      "duracao": f"{plano['duracao_original']:.1f}s -> {plano['duracao_final']:.1f}s",
                      "cortes": {m: sum(1 for r in rem if r["motivo"] == m) for m in ("silencio", "ruido", "hesitacao", "retomada", "repeticao")},
                      "zooms": sum(1 for z in plano.get("zoom", {}).get("trechos", []) if z),
                      "revisao": plano.get("revisao")},
                     ensure_ascii=False, indent=2))


def cmd_cortes(a):
    from . import cortes, limpeza
    cfg = prefs.carregar(a.genero, a.cliente)
    if not a.aprovar:
        if not a.entrada:
            raise SystemExit("Informe --entrada <video longo> (ou --projeto e --aprovar 1,3 para montar).")
        proj = _proj(cfg, a.projeto or f"{Path(a.entrada).stem}_cortes")
        garantir_nao_original(proj, [Path(a.entrada).resolve().parent])
        r = cortes.candidatos(Path(a.entrada), proj, a.modelo, a.idioma, a.dur_min, a.dur_max, a.quantos, a.vocabulario)
        print((Path(r["pasta"]) / "candidatos.md").read_text(encoding="utf-8"))
        print(json.dumps({"projeto": str(proj), "frases": str(Path(r["pasta"]) / "frases.md"),
                          "editar": str(Path(r["pasta"]) / "candidatos.json")}, ensure_ascii=False, indent=2))
        return
    proj = _proj(cfg, a.projeto or (f"{Path(a.entrada).stem}_cortes" if a.entrada else ""))
    dados = ler_json(proj / "02_plano" / "cortes" / "candidatos.json")
    if not dados:
        raise SystemExit(f"Sem candidatos em {proj}. Rode primeiro: cortes --entrada <video> --projeto {proj.name}")
    entrada = Path(dados["entrada"])
    trans = ler_json(Path(dados["transcricao"]))
    frases, env = cortes.frases_inteiras(trans), limpeza.envelope_db(limpeza.ler_audio(entrada))
    por_n = {int(c["n"]): c for c in dados["candidatos"]}
    pedidos = sorted(por_n) if a.aprovar == "todos" else [int(x) for x in a.aprovar.split(",")]
    if faltam := [n for n in pedidos if n not in por_n]:
        raise SystemExit(f"Corte(s) inexistente(s): {faltam}. Existem: {sorted(por_n)}")
    cfg["legendas"] = {**cfg["legendas"], "palavra_ativa": cfg["legendas"].get("palavra_ativa") or a.karaoke}
    saida = []
    for n in pedidos:
        edl = cortes.planejar_corte(por_n[n], entrada, trans, frases, env, cfg, a.formato, not a.sem_enxugar, not a.sem_seguir)
        pasta = proj / "cortes" / edl["projeto"]
        versao = proxima_versao(pasta / "03_render")
        leg = salvar_json(pasta / "02_plano" / f"legenda_{versao}.json", cortes.palavras_na_saida(trans, edl.pop("_manter")))
        edl["legendas"]["transcricao"] = str(leg)
        if a.sem_legenda:
            edl["legendas"]["ativo"] = False
        salvar_json(pasta / "02_plano" / f"edl_{versao}.json", edl)
        log(f"Corte {n}: {edl['duracao']:.1f} s, {len(edl['clipes'])} trechos, {'segue a pessoa' if edl['seguindo'] else 'enquadramento fixo'}")
        r = etapa_render(edl, pasta, cfg, [a.formato], a.rapido, versao)[0]
        saida.append({"corte": n, "arquivo": r["arquivo"], "duracao": edl["duracao"], "segue_pessoa": edl["seguindo"],
                      "qc_ok": r["qc"]["aprovado_tecnico"], "problemas": r["qc"]["problemas"], "folha": r["qc"]["folha"]})
    print(json.dumps(saida, ensure_ascii=False, indent=2))


def cmd_melhor_tomada(a):
    from . import tomadas
    cfg = prefs.carregar(a.genero, a.cliente)
    proj = _proj(cfg, a.projeto or Path(a.entrada).stem)
    r = tomadas.montar(Path(a.entrada), proj, Path(a.roteiro) if a.roteiro else None, a.trocar, a.modelo, a.idioma,
                       a.somente_plano)
    print(json.dumps(r, ensure_ascii=False, indent=2))


def cmd_sincronizar(a):
    from . import sincronia
    proj = _proj(prefs.carregar(), a.projeto or f"{Path(a.referencia).stem}_sincronia")
    r = sincronia.sincronizar(Path(a.referencia), [Path(x) for x in a.outros], proj, Path(a.audio_de) if a.audio_de else None)
    print(json.dumps(r, ensure_ascii=False, indent=2))


def cmd_publicar(a):
    from . import publicacao
    cfg = prefs.carregar()
    ent = Path(a.video).resolve().parent  # video ja entregue por um projeto: o pacote fica ao lado dele
    proj = ent.parent if not a.projeto and ent.name == "04_entrega" else _proj(cfg, a.projeto or Path(a.video).stem)
    r = publicacao.gerar(Path(a.video), proj, Path(a.srt) if a.srt else None, a.ia, cfg["legendas"]["modelo_whisper"], a.idioma)
    print(json.dumps(r, ensure_ascii=False, indent=2))


def cmd_analisar_referencia(a):
    from . import referencia
    ref = Path(a.referencia)
    cfg = prefs.carregar()
    proj = _proj(cfg, a.projeto or f"referencia_{ref.stem}")
    rec = referencia.analisar_referencia(ref, proj / "01_analise" / "referencia" / slug(ref.stem))
    print(json.dumps({"receita": str(proj / "01_analise" / "referencia" / slug(ref.stem) / "receita.json"),
                      "folha": rec["folha"], "resumo": rec["resumo"], "musica": rec["musica"]}, ensure_ascii=False, indent=2))


def cmd_copiar_edicao(a):
    from . import referencia
    if not a.referencia and not a.receita:
        raise SystemExit("Informe --referencia <video> ou --receita <receita.json>.")
    genero, cliente = a.genero, a.cliente
    cfg = prefs.carregar(genero, cliente)
    nome = a.nome or f"{Path(a.entrada).name}_copia"
    cfg["_nome"] = slug(nome)
    proj = _proj(cfg, nome)
    log(f"Copiar edicao -> projeto {proj}")
    if a.receita:
        receita = ler_json(Path(a.receita))
        arq_receita = Path(a.receita)
    else:
        ref = Path(a.referencia)
        pasta_ref = proj / "01_analise" / "referencia" / slug(ref.stem)
        receita = referencia.analisar_referencia(ref, pasta_ref)
        arq_receita = pasta_ref / "receita.json"
    briefing: dict = {"receita_arquivo": str(arq_receita)}
    if a.duracao:
        briefing["duracao"] = a.duracao
    w, h = (int(x) for x in receita["formato"].split("x"))
    briefing["formatos"] = ([f.strip() for f in a.formato.split(",")] if a.formato
                            else ["9:16" if w < h else "16:9" if w > h else "1:1"])
    if a.musica:
        briefing["musica"] = a.musica
    elif a.musica_da_referencia:
        if not a.referencia:
            raise SystemExit("--musica-da-referencia precisa de --referencia.")
        mus = proj / "02_plano" / "musica_da_referencia.wav"
        run(["ffmpeg", "-i", a.referencia, "-vn", "-ac", "2", "-ar", "48000", mus])
        briefing["musica"], briefing["musica_inicio"] = str(mus), 0.0
        log("AVISO: musica da referencia usada so para previa/estudo - para publicar, troque por trilha licenciada.")
    salvar_json(proj / "02_plano" / "briefing.json", briefing)
    cat, an, tomadas = etapa_analise(Path(a.entrada), proj, cfg)
    if not a.sem_cor:
        cfg["cor"]["preset"] = "neutro"  # o "look" passa a vir da referencia (LUT)
    edl, arq_edl = etapa_plano(proj, cfg, {**briefing, "receita": receita}, cat, an, tomadas)
    edl["briefing"] = briefing
    copia = {"receita": str(arq_receita), "planos_referencia": len(receita["planos"]), "planos_novos": len(edl["clipes"])}
    if not a.sem_cor:
        stats = referencia.estatisticas_clipes(edl)
        lut = referencia.lut_transferencia(stats, receita["cor"], proj / "02_plano" / f"cor_referencia_{arq_edl.stem}.cube",
                                           forca=a.forca_cor)
        cfg["cor"]["lut"] = str(lut)
        copia.update({"lut": str(lut), "cor_material": stats, "cor_referencia": receita["cor"]})
    edl["copia"] = copia
    salvar_json(arq_edl, edl)
    salvar_json(proj / "02_plano" / "edl_atual.json", edl)
    if len(edl["clipes"]) < len(receita["planos"]):
        log(f"AVISO: {len(edl['clipes'])} planos no novo video x {len(receita['planos'])} na referencia "
            "(a musica/duracao acabou antes ou faltou material).")
    reuso = len(edl["clipes"]) - len({c.get("tomada") for c in edl["clipes"]})
    if reuso > 0:
        log(f"AVISO: {reuso} tomada(s) reaproveitada(s) em outro trecho para manter o ritmo (pouco material).")
    if a.somente_plano:
        print(json.dumps({"projeto": str(proj), "edl": str(arq_edl), **copia}, ensure_ascii=False, indent=2, default=str))
        return
    res = etapa_render(edl, proj, cfg, edl["formatos"], a.rapido, versao=arq_edl.stem.split("_")[-1])
    comp = None
    if a.referencia and res:
        novo = Path(res[0]["arquivo"])
        comp = str(referencia.comparacao(Path(a.referencia), novo, novo.with_name(novo.stem + "_comparacao_referencia.mp4")))
    print(json.dumps({"projeto": str(proj), "edl": str(arq_edl), "comparacao": comp,
                      "planos": f"{len(receita['planos'])} na referencia -> {len(edl['clipes'])} no novo",
                      "entregas": [{"formato": r["formato"], "arquivo": r["arquivo"], "qc_ok": r["qc"]["aprovado_tecnico"],
                                    "problemas": r["qc"]["problemas"]} for r in res]}, ensure_ascii=False, indent=2))


def cmd_diagnostico(a):
    import platform
    import psutil
    from .common import MODELOS, ffmpeg
    out = {"python": sys.version.split()[0], "so": platform.platform(), "cpu_nucleos": psutil.cpu_count(),
           "ram_gb": round(psutil.virtual_memory().total / 2 ** 30, 1), "ffmpeg": ffmpeg()}
    enc = run(["ffmpeg", "-encoders"], quiet=False).stdout
    out["encoders"] = {e: (e in enc) for e in ("libx264", "libx265", "h264_amf", "hevc_amf", "av1_amf", "prores_ks")}
    try:
        run(["ffmpeg", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=1", "-c:v", "h264_amf", "-f", "null", "-"])
        out["gpu_amf_funciona"] = True
    except Exception as e:
        out["gpu_amf_funciona"] = False
        out["gpu_erro"] = str(e)[-200:]
    out["modelo_rostos"] = (MODELOS / "face_detection_yunet_2023mar.onnx").exists()
    out["modelos_whisper"] = [p.name for p in (MODELOS / "whisper").glob("models--*")] if (MODELOS / "whisper").exists() else []
    out["perfis"] = prefs.perfis_disponiveis()
    out["workspace"] = prefs.carregar()["workspace"]
    print(json.dumps(out, ensure_ascii=False, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="editor", description="Editor de video automatizado")
    sp = ap.add_subparsers(dest="cmd", required=True)
    e = sp.add_parser("editar")
    e.add_argument("--entrada", required=True, help="pasta com videos, audios, logos, referencias")
    e.add_argument("--briefing", help="arquivo .yaml/.json/.txt ou texto livre")
    e.add_argument("--genero", help=f"perfil: {', '.join(prefs.perfis_disponiveis())}")
    e.add_argument("--cliente")
    e.add_argument("--formato", help="ex.: 9:16,16:9,1:1")
    e.add_argument("--duracao", type=float)
    e.add_argument("--musica")
    e.add_argument("--nome")
    e.add_argument("--rapido", action="store_true", help="previa rapida com GPU (h264_amf)")
    e.add_argument("--somente-plano", action="store_true", help="para apos gerar a EDL (revisao antes de renderizar)")
    e.set_defaults(f=cmd_editar)
    n = sp.add_parser("analisar")
    n.add_argument("--entrada", required=True)
    n.add_argument("--projeto")
    n.add_argument("--genero")
    n.add_argument("--cliente")
    n.set_defaults(f=cmd_analisar)
    for nome, fn in (("planejar", cmd_planejar), ("renderizar", cmd_renderizar), ("aprovar", cmd_aprovar)):
        x = sp.add_parser(nome)
        x.add_argument("--projeto", required=True)
        x.add_argument("--genero")
        x.add_argument("--cliente")
        if nome == "renderizar":
            x.add_argument("--edl")
            x.add_argument("--formato")
            x.add_argument("--rapido", action="store_true")
        if nome == "aprovar":
            x.add_argument("--versao", required=True)
        x.set_defaults(f=fn)
    q = sp.add_parser("qc")
    q.add_argument("--video", required=True)
    q.add_argument("--formato")
    q.add_argument("--duracao", type=float)
    q.add_argument("--fps", type=float)
    q.add_argument("--genero")
    q.add_argument("--sync", action="store_true", help="medir sincronia em video de teste flash+bip")
    q.set_defaults(f=cmd_qc)
    p = sp.add_parser("preferencia")
    p.add_argument("--escopo", required=True, help="geral | perfil:<nome> | cliente:<slug>")
    p.add_argument("--chave", required=True)
    p.add_argument("--valor", required=True)
    p.add_argument("--motivo")
    p.set_defaults(f=cmd_preferencia)
    cc = sp.add_parser("capcut", help="exporta rascunho nativo editavel do CapCut (feche o CapCut antes)")
    cc.add_argument("--projeto", required=True)
    cc.add_argument("--versao")
    cc.add_argument("--formato")
    cc.add_argument("--genero")
    cc.add_argument("--cliente")
    cc.set_defaults(f=cmd_capcut)
    lf = sp.add_parser("limpar-fala", help="tira silencios, hesitacoes e retomadas de uma fala/depoimento")
    lf.add_argument("--entrada", required=True, help="video ou audio com fala")
    lf.add_argument("--projeto", help="nome do projeto no workspace (padrao: nome do arquivo)")
    lf.add_argument("--pausa", type=float, default=0.25, help="respiro mantido no lugar de cada silencio (s)")
    lf.add_argument("--silencio-min", type=float, default=0.45, help="so encurta pausas maiores que isso (s)")
    lf.add_argument("--limiar-db", type=float, help="limiar de silencio em dBFS (padrao: automatico)")
    lf.add_argument("--sem-hesitacoes", action="store_true")
    lf.add_argument("--sem-retomadas", action="store_true")
    lf.add_argument("--sem-repeticoes", action="store_true", help="nao corta palavra repetida colada")
    lf.add_argument("--sem-zoom", action="store_true", help="nao troca o enquadramento nas emendas que pulam")
    lf.add_argument("--zoom-in", type=float, nargs="+", metavar="S", help="aproxima devagar no plano que contem o instante (s do original)")
    lf.add_argument("--zoom-out", type=float, nargs="+", metavar="S", help="afasta devagar no plano que contem o instante (s do original)")
    lf.add_argument("--sem-whisper", action="store_true", help="so silencios (mais rapido)")
    lf.add_argument("--modelo", default="small", help="modelo do Whisper (tiny/base/small/medium)")
    lf.add_argument("--idioma", default="pt")
    lf.add_argument("--somente-plano", action="store_true", help="gera cortes.json, relatorio e fcpxml sem renderizar")
    lf.add_argument("--genero")
    lf.add_argument("--cliente")
    lf.set_defaults(f=cmd_limpar_fala)
    co = sp.add_parser("cortes", help="video longo -> trechos com nota -> reels (rode sem --aprovar para ver a lista)")
    co.add_argument("--entrada")
    co.add_argument("--projeto")
    co.add_argument("--aprovar", help="numeros da lista a montar (ex.: 1,3) ou 'todos'")
    co.add_argument("--formato", default="9:16")
    co.add_argument("--dur-min", type=float, default=20)
    co.add_argument("--dur-max", type=float, default=60)
    co.add_argument("--quantos", type=int, default=8)
    co.add_argument("--vocabulario", help="nomes proprios para o Whisper acertar")
    co.add_argument("--sem-enxugar", action="store_true", help="mantem pausas e hesitacoes")
    co.add_argument("--sem-seguir", action="store_true", help="nao acompanha a pessoa no recorte")
    co.add_argument("--sem-legenda", action="store_true")
    co.add_argument("--karaoke", action="store_true", help="destaca a palavra falada na legenda")
    co.add_argument("--rapido", action="store_true")
    co.add_argument("--modelo", default="small")
    co.add_argument("--idioma", default="pt")
    co.add_argument("--genero")
    co.add_argument("--cliente")
    co.set_defaults(f=cmd_cortes)
    mt = sp.add_parser("melhor-tomada", help="roteiro gravado varias vezes: escolhe e junta a melhor tomada de cada frase")
    mt.add_argument("--entrada", required=True)
    mt.add_argument("--roteiro", help=".txt com o roteiro (sem ele, as frases sao deduzidas da gravacao)")
    mt.add_argument("--trocar", nargs="+", metavar="FRASE=TOMADA", help="ex.: 3=2 usa a tomada 2 na frase 3; 5=0 tira a frase 5")
    mt.add_argument("--projeto")
    mt.add_argument("--modelo", default="small")
    mt.add_argument("--idioma", default="pt")
    mt.add_argument("--somente-plano", action="store_true")
    mt.add_argument("--genero")
    mt.add_argument("--cliente")
    mt.set_defaults(f=cmd_melhor_tomada)
    si = sp.add_parser("sincronizar", help="alinha cameras e gravador externo pelo audio")
    si.add_argument("--referencia", required=True, help="o arquivo que manda no tempo")
    si.add_argument("--outros", required=True, nargs="+")
    si.add_argument("--audio-de", help="qual arquivo tem o melhor som (padrao: gravador de audio, ou a referencia)")
    si.add_argument("--projeto")
    si.set_defaults(f=cmd_sincronizar)
    pu = sp.add_parser("publicar", help="opcoes de capa, texto da fala para a legenda do post e checagem do rotulo de IA")
    pu.add_argument("--video", required=True)
    pu.add_argument("--projeto")
    pu.add_argument("--srt", help="legenda do video (padrao: .srt ao lado; sem ela, transcreve)")
    pu.add_argument("--ia", nargs="*", default=None, metavar="TIPO",
                    help="o que foi feito com IA: voz, musica, video, imagem (sem valores = nada)")
    pu.add_argument("--idioma", default="pt")
    pu.set_defaults(f=cmd_publicar)
    ar = sp.add_parser("analisar-referencia", help="mede a edicao de um video de referencia e salva a receita")
    ar.add_argument("--referencia", required=True)
    ar.add_argument("--projeto")
    ar.set_defaults(f=cmd_analisar_referencia)
    ce = sp.add_parser("copiar-edicao", help="aplica a edicao de um video de referencia ao seu material")
    ce.add_argument("--entrada", required=True, help="pasta com o SEU material")
    ce.add_argument("--referencia", help="video de referencia")
    ce.add_argument("--receita", help="receita.json ja salva (reaproveitar sem analisar de novo)")
    ce.add_argument("--musica", help="trilha (licenciada) para o novo video")
    ce.add_argument("--musica-da-referencia", action="store_true", help="usa o audio da referencia (so previa/estudo)")
    ce.add_argument("--duracao", type=float)
    ce.add_argument("--formato")
    ce.add_argument("--forca-cor", type=float, default=0.6, help="0 a 1: quanto puxar a cor para a da referencia")
    ce.add_argument("--sem-cor", action="store_true", help="nao copia a cor (usa o look do perfil)")
    ce.add_argument("--nome")
    ce.add_argument("--genero")
    ce.add_argument("--cliente")
    ce.add_argument("--rapido", action="store_true")
    ce.add_argument("--somente-plano", action="store_true")
    ce.set_defaults(f=cmd_copiar_edicao)
    d = sp.add_parser("diagnostico")
    d.set_defaults(f=cmd_diagnostico)
    a = ap.parse_args(argv)
    # o ffmpeg roda em outra pasta: caminho relativo precisa virar absoluto aqui
    for k in ("entrada", "referencia", "receita", "roteiro", "musica"):
        v = getattr(a, k, None)
        if v and Path(v).exists():
            setattr(a, k, str(Path(v).resolve()))
    a.f(a)


if __name__ == "__main__":
    main()
