"""Limpeza de fala: tira silencios longos, hesitacoes ("hã", "éé") e retomadas (frase repetida) de depoimentos,
entrevistas e falas para a camera. Tudo local (FFmpeg + faster-whisper).

Como decide os cortes
- Silencio: envelope de energia do audio (10 ms). O limiar se adapta ao ruido de fundo de cada gravacao.
  Pausas maiores que `silencio_min` encolhem para `pausa` (o respiro natural fica).
- Hesitacao: palavras de hesitacao reconhecidas pelo Whisper. As bordas do corte vao para o "vale" de energia
  mais proximo, para nao comer o comeco/fim da palavra vizinha.
- Retomada: quando uma frase e logo repetida (a pessoa errou e recomecou), fica so a ultima tentativa.
- Repeticao: palavra ou grupo de ate 3 palavras repetido colado ("estrategia estrategia"); sai a primeira.
  Enfase comum em portugues ("muito muito", "não não", "o que que") fica.
  O Whisper as vezes junta tentativas; por isso cada retomada aparece no relatorio para conferencia.

Saidas (nunca sobrescreve; nunca escreve no original): <workspace>/<projeto>/03_render/limpeza/vNNN/
  cortes.json (tudo que saiu, com motivo e texto) · relatorio.md · <nome>_limpo.mp4 (ou .wav) ·
  <nome>_limpo.fcpxml (cortes sobre o ORIGINAL, para ajustar no DaVinci/Final Cut).
"""
from __future__ import annotations

import difflib
import re
import subprocess
import unicodedata
from pathlib import Path

import numpy as np

from .common import ffmpeg, fmt_tc, garantir_nao_original, log, probe, proxima_versao, run, salvar_json

SR = 16000
HOP = 0.01  # s por amostra do envelope

# Por idioma: em portugues "um", "é" e "ah" sao palavras de verdade ("um pouquinho", "é bom") e NAO entram.
HESITACOES = {
    "pt": {"hã", "ã", "ãh", "ahn", "ãhn", "hum", "hmm", "hm", "humm", "eh", "éé", "ééé", "mm", "mhm"},
    "en": {"uh", "uhm", "um", "umm", "er", "erm", "ah", "eh", "hmm", "hm", "mm", "mhm"},
    "es": {"eh", "ehm", "em", "mmm", "hmm", "hm", "mm"},
}
# frase curta de correcao entre duas tentativas ("Não, perdi.", "Desculpa.", "De novo.")
CORRECAO = {"não", "nao", "perdi", "perai", "peraí", "espera", "desculpa", "desculpe", "errei", "novo", "opa", "calma"}


# ----------------------------------------------------------------------------- audio
def ler_audio(arquivo: Path) -> np.ndarray:
    raw = subprocess.run([ffmpeg(), "-nostdin", "-loglevel", "error", "-i", str(arquivo), "-vn", "-ac", "1",
                          "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def envelope_db(audio: np.ndarray) -> np.ndarray:
    """RMS em dBFS, janela de 20 ms a cada 10 ms."""
    hop, win = int(SR * HOP), int(SR * 0.02)
    if len(audio) < win:
        audio = np.pad(audio, (0, win - len(audio)))
    n = 1 + (len(audio) - win) // hop
    idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
    rms = np.sqrt(np.mean(audio[idx] ** 2, axis=1) + 1e-12)
    return 20 * np.log10(rms + 1e-9)


def limiar_auto(env: np.ndarray) -> float:
    """6 dB acima do piso de ruido (p10), mas no maximo 35 dB abaixo da fala (p95).

    Silencio digital (zeros) nao puxa o limiar para baixo: o envelope e limitado em -80 dBFS."""
    env = np.maximum(env, -80.0)
    piso, fala = float(np.percentile(env, 10)), float(np.percentile(env, 95))
    return max(piso + 6.0, fala - 35.0)


def silencios(env: np.ndarray, limiar: float, minimo: float, blip: float = 0.06) -> list[tuple[float, float]]:
    """Trechos abaixo do limiar com duracao >= minimo. Picos de ruido < `blip` dentro de um silencio sao ignorados."""
    baixo = env < limiar
    # fecha "buracos" curtos de som (cliques, respiracao muito curta) dentro do silencio
    k = max(1, int(round(blip / HOP)))
    i = 0
    n = len(baixo)
    while i < n:
        if not baixo[i]:
            j = i
            while j < n and not baixo[j]:
                j += 1
            if j - i < k and i > 0 and j < n:
                baixo[i:j] = True
            i = j
        else:
            i += 1
    out, i = [], 0
    while i < n:
        if baixo[i]:
            j = i
            while j < n and baixo[j]:
                j += 1
            ini, fim = i * HOP, j * HOP + 0.02
            if fim - ini >= minimo:
                out.append((round(ini, 3), round(fim, 3)))
            i = j
        else:
            i += 1
    return out


def vale(env: np.ndarray, t: float, janela: float = 0.08) -> float:
    """Instante de menor energia perto de t (para cortar entre palavras e nao dentro delas)."""
    a, b = max(0, int((t - janela) / HOP)), min(len(env), int((t + janela) / HOP) + 1)
    if b <= a:
        return t
    return round((a + int(np.argmin(env[a:b]))) * HOP + 0.01, 3)


# ----------------------------------------------------------------------------- texto
def _norm(p: str) -> str:
    p = unicodedata.normalize("NFC", p.lower())
    return re.sub(r"[^\wà-ú…]+", "", p)


def _tokens(texto: str) -> list[str]:
    return [t for t in (_norm(x) for x in texto.split()) if t]


def hesitacoes(trans: dict, env: np.ndarray | None = None, idioma: str = "pt") -> list[dict]:
    lista = HESITACOES.get(idioma, HESITACOES["pt"])
    out = []
    for s in trans.get("segmentos", []):
        for w in s.get("palavras", []):
            n = _norm(w["p"]) or "-"
            # alongamentos ("éééé", "ããã", "hmmm") tambem sao hesitacao
            if n in lista or re.fullmatch(r"(é|ã|e)\1+h?", n) or re.fullmatch(r"h?m{2,}", n):
                ini, fim = w["i"], w["f"]
                if env is not None:
                    ini, fim = vale(env, ini), vale(env, fim)
                if fim - ini > 0.05:
                    out.append({"inicio": ini, "fim": fim, "motivo": "hesitacao", "texto": w["p"].strip()})
    return out


# repeticao que e enfase ou fala normal em portugues ("muito muito", "não não", "o que que e")
ENFASE = {"muito", "não", "nao", "sim", "bem", "já", "ja", "nunca", "sempre", "tá", "ta", "bom", "isso", "mais",
          "super", "que", "vai", "pronto", "calma", "corre", "olha", "ó", "oi"}


def repeticoes(trans: dict, env: np.ndarray | None = None, max_n: int = 3, gap: float = 0.6) -> list[dict]:
    """Palavra (ou grupo de ate 3 palavras) repetida colada: "estratégia estratégia", "a gente a gente".

    Sai a PRIMEIRA ocorrencia (do inicio dela ate o inicio da segunda), com as bordas nos vales do audio.
    Repeticao de enfase ("muito muito", "não não") fica. Cada uma aparece no relatorio para conferir.
    """
    ws = [w for s in trans.get("segmentos", []) for w in s.get("palavras", [])]
    tk = [_norm(w["p"]) for w in ws]
    out, k = [], 0
    while k < len(ws):
        achou = False
        for n in range(max_n, 0, -1):
            a, b = tk[k:k + n], tk[k + n:k + 2 * n]
            if len(b) < n or not all(a) or a != b:
                continue
            if n == 1 and a[0] in ENFASE:
                continue
            if ws[k + n]["i"] - ws[k + n - 1]["f"] > gap:
                continue
            ini, fim = ws[k]["i"], ws[k + n]["i"]
            if env is not None:
                ini, fim = vale(env, ini - 0.02), vale(env, fim - 0.02)
            if fim - ini > 0.05:
                out.append({"inicio": ini, "fim": fim, "motivo": "repeticao",
                            "texto": " ".join(w["p"].strip() for w in ws[k:k + n]),
                            "fica": " ".join(w["p"].strip() for w in ws[k + n:k + 2 * n + 3])})
            k += n
            achou = True
            break
        if not achou:
            k += 1
    return out


def _frases(trans: dict) -> list[dict]:
    """Segmentos do Whisper divididos em frases (pontuacao final), com tempos das palavras."""
    frases = []
    for s in trans.get("segmentos", []):
        atual: list[dict] = []
        for w in s.get("palavras", []):
            atual.append(w)
            if re.search(r"[.!?…]$", w["p"].strip()):
                frases.append(atual)
                atual = []
        if atual:
            frases.append(atual)
    return [{"inicio": f[0]["i"], "fim": f[-1]["f"], "texto": " ".join(w["p"].strip() for w in f),
             "tokens": _tokens(" ".join(w["p"] for w in f))} for f in frases if f]


def retomadas(trans: dict, env: np.ndarray | None = None, similaridade: float = 0.6, max_gap: float = 6.0) -> list[dict]:
    """Frase A seguida de B que recomeca do mesmo jeito -> remove A (fica a ultima tentativa).

    Criterios: as primeiras palavras de B repetem as de A (falso comeco curto), ou A e B sao muito parecidas
    (frase inteira refeita). B precisa comecar ate `max_gap` s depois do fim de A.
    """
    fr = _frases(trans)
    out = []
    for k, a in enumerate(fr[:-1]):
        b, corr = fr[k + 1], None
        # pula uma frase curta de correcao entre as tentativas ("Não, perdi.") e remove junto
        if len(b["tokens"]) <= 4 and set(b["tokens"]) & CORRECAO and k + 2 < len(fr):
            corr, b = b, fr[k + 2]
        if not a["tokens"] or not b["tokens"] or b["inicio"] - a["fim"] > max_gap:
            continue
        n = min(len(a["tokens"]), len(b["tokens"]))
        pref = 0
        while pref < n and a["tokens"][pref] == b["tokens"][pref]:
            pref += 1
        sim = difflib.SequenceMatcher(None, a["tokens"], b["tokens"][: len(a["tokens"]) + 2]).ratio()
        # frase abandonada (reticencias ou seguida de correcao): basta parecer menos com a seguinte
        abandonada = bool(corr) or a["texto"].rstrip().endswith(("...", "…"))
        falso_comeco = len(a["tokens"]) <= 5 and pref >= max(2, len(a["tokens"]) - 1)
        refeita = len(a["tokens"]) >= 3 and pref >= 1 and (
            sim >= similaridade or (abandonada and pref >= 2 and sim >= 0.35))
        if falso_comeco or refeita:
            ini, fim = a["inicio"], b["inicio"]
            if env is not None:
                ini, fim = vale(env, ini - 0.04), vale(env, fim - 0.04)
            texto = a["texto"] + (f" {corr['texto']}" if corr else "")
            out.append({"inicio": ini, "fim": fim, "motivo": "retomada", "texto": texto,
                        "fica": b["texto"], "similaridade": round(sim, 2)})
    return out


# ----------------------------------------------------------------------------- plano de cortes
def _unir(trechos: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(trechos):
        if out and a <= out[-1][1] + 1e-3:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in out]


def planejar(dur: float, env: np.ndarray, trans: dict | None = None, silencio_min: float = 0.45, pausa: float = 0.25,
             limiar_db: float | None = None, tirar_hesitacoes: bool = True, tirar_retomadas: bool = True,
             tirar_repeticoes: bool = True,
             trecho_min: float = 0.2, idioma: str = "pt", ruido_max: float = 0.6) -> dict:
    lim = limiar_auto(env) if limiar_db is None else limiar_db
    remover: list[dict] = []
    meia = pausa / 2
    for a, b in silencios(env, lim, max(silencio_min, pausa + 0.05)):
        # mantem meio respiro de cada lado (no inicio/fim do arquivo, corta tudo)
        ra = 0.0 if a <= 0.05 else a + meia
        rb = dur if b >= dur - 0.06 else b - meia
        if rb - ra > 0.04:
            remover.append({"inicio": round(ra, 3), "fim": round(min(rb, dur), 3), "motivo": "silencio"})
    if trans and tirar_hesitacoes:
        remover += hesitacoes(trans, env, idioma)
    if trans and tirar_retomadas:
        remover += retomadas(trans, env)
    if trans and tirar_repeticoes:
        remover += repeticoes(trans, env)
    tiras = _unir([(r["inicio"], r["fim"]) for r in remover])
    manter, t = [], 0.0
    for a, b in tiras:
        if a - t >= trecho_min:
            manter.append((round(t, 3), round(a, 3)))
        t = max(t, b)
    if dur - t >= trecho_min:
        manter.append((round(t, 3), round(dur, 3)))
    if trans:
        # ruido solto (manuseio da camera, batida) entre silencios: trecho curto sem nenhuma palavra do Whisper
        meios = [(w["i"] + w["f"]) / 2 for s in trans.get("segmentos", []) for w in s.get("palavras", [])]
        filtrado = []
        for a, b in manter:
            if b - a < ruido_max and not any(a - 0.05 <= m <= b + 0.05 for m in meios):
                remover.append({"inicio": a, "fim": b, "motivo": "ruido"})
            else:
                filtrado.append((a, b))
        manter = filtrado
    total = sum(b - a for a, b in manter)
    return {"duracao_original": round(dur, 3), "duracao_final": round(total, 3), "limiar_db": round(lim, 1),
            "parametros": {"silencio_min": silencio_min, "pausa": pausa, "hesitacoes": tirar_hesitacoes,
                           "retomadas": tirar_retomadas, "repeticoes": tirar_repeticoes},
            "manter": [{"inicio": a, "fim": b} for a, b in manter],
            "removido": sorted(remover, key=lambda r: r["inicio"])}


# ----------------------------------------------------------------------------- render
def renderizar(entrada: Path, plano: dict, destino: Path, tem_video: bool, hdr: bool = False) -> Path:
    """Junta os trechos mantidos. Fade de 8 ms em cada emenda de audio (sem clique)."""
    from . import zoom
    partes, rot = [], []
    f = 0.008
    tom = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
           "zscale=t=bt709:m=bt709:r=tv,format=yuv420p" if hdr else "format=yuv420p")
    zooms = (plano.get("zoom") or {}).get("trechos") or []
    com_zoom = tem_video and any(zooms)
    if com_zoom:
        v = probe(entrada)["video"]
        w, h, fps = v["w"], v["h"], v["fps"] or 30
    for k, m in enumerate(plano["manter"]):
        a, b = m["inicio"], m["fim"]
        d = b - a
        partes.append(f"[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS,afade=t=in:d={f},afade=t=out:st={max(0, d - f):.3f}:d={f}[a{k}]")
        if tem_video:
            video = f"[0:v]trim={a}:{b},setpts=PTS-STARTPTS"
            if com_zoom:  # cor antes do zoom lento (o filtro trabalha em 8 bits) e todos os trechos no mesmo formato
                mov = zoom.filtro(zooms[k], w, h, round(d * fps)) if zooms[k] else ""
                video += f",{tom}" + (f",{mov},scale={w}:{h}:flags=lanczos" if mov else "") + ",setsar=1"
            partes.append(f"{video}[v{k}]")
            rot.append(f"[v{k}][a{k}]")
        else:
            rot.append(f"[a{k}]")
    n = len(plano["manter"])
    if tem_video:
        grafo = (";".join(partes) + f";{''.join(rot)}concat=n={n}:v=1:a=1"
                 + ("[vo][ao]" if com_zoom else f"[vc][ao];[vc]{tom}[vo]"))
        cmd = ["ffmpeg", "-i", entrada, "-/filter_complex", None, "-map", "[vo]", "-map", "[ao]",
               "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
               "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-movflags", "+faststart",
               destino]
    else:
        grafo = ";".join(partes) + f";{''.join(rot)}concat=n={n}:v=0:a=1[ao]"
        cmd = ["ffmpeg", "-i", entrada, "-/filter_complex", None, "-map", "[ao]", "-c:a", "pcm_s24le",
               "-ar", "48000", destino]
    script = destino.with_suffix(".filtro.txt")
    script.write_text(grafo, encoding="utf-8")
    cmd[cmd.index(None)] = script
    run(cmd, desc=f"Renderizando {destino.name} ({n} trechos)")
    script.unlink()
    return destino


def _edl(entrada: Path, plano: dict, fps: float, projeto: str) -> dict:
    clipes, t = [], 0.0
    for k, m in enumerate(plano["manter"], 1):
        d = m["fim"] - m["inicio"]
        clipes.append({"id": f"c{k:03d}", "tipo": "video", "fonte": str(entrada), "inicio": m["inicio"],
                       "duracao": d, "timeline_inicio": t})
        t += d
    return {"fps": int(round(fps or 30)), "duracao": t, "projeto": projeto, "clipes": clipes}


def relatorio(plano: dict, nome: str) -> str:
    rem = plano["removido"]
    cont = {m: sum(1 for r in rem if r["motivo"] == m) for m in ("silencio", "ruido", "hesitacao", "retomada", "repeticao")}
    soma = {m: sum(r["fim"] - r["inicio"] for r in rem if r["motivo"] == m) for m in cont}
    L = [f"# Limpeza de fala: {nome}", "",
         f"- Duracao: {fmt_tc(plano['duracao_original'])} -> {fmt_tc(plano['duracao_final'])} "
         f"({plano['duracao_original'] - plano['duracao_final']:.1f} s a menos)",
         f"- Limiar de silencio: {plano['limiar_db']} dBFS · pausa mantida: {plano['parametros']['pausa']} s",
         f"- Silencios encurtados: {cont['silencio']} ({soma['silencio']:.1f} s)",
         f"- Ruidos soltos sem fala: {cont['ruido']} ({soma['ruido']:.1f} s)",
         f"- Hesitacoes: {cont['hesitacao']} ({soma['hesitacao']:.1f} s)",
         f"- Retomadas: {cont['retomada']} ({soma['retomada']:.1f} s)",
         f"- Palavras repetidas coladas: {cont['repeticao']} ({soma['repeticao']:.1f} s)", ""]
    z = plano.get("zoom")
    if z:
        L[-1:] = [f"- Zoom: {sum(1 for x in z['trechos'] if x)} de {len(z['trechos'])} trechos com zoom, em {z['planos']} "
                  f"planos (teto de nitidez {z['limite']}x)", *(f"- AVISO: {a}" for a in z["avisos"]), ""]
        saida, linhas = 0.0, []
        for m, x in zip(plano["manter"], z["trechos"]):
            if x:
                linhas.append(f"- {fmt_tc(saida)} (original {fmt_tc(m['inicio'])}): {x['tipo']} {x['de']:.2f} -> {x['ate']:.2f}")
            saida += m["fim"] - m["inicio"]
        if linhas:
            L += ["## Zooms (tempo no video limpo)", "", *linhas, ""]
    if cont["retomada"]:
        L += ["## Retomadas (CONFERIR: o Whisper as vezes junta tentativas)", ""]
        for r in rem:
            if r["motivo"] == "retomada":
                L.append(f"- {fmt_tc(r['inicio'])}-{fmt_tc(r['fim'])} saiu: \"{r['texto']}\" | ficou: \"{r['fica']}\"")
        L.append("")
    if cont["repeticao"]:
        L += ["## Palavras repetidas (CONFERIR: pode ser enfase)", ""]
        for r in rem:
            if r["motivo"] == "repeticao":
                L.append(f"- {fmt_tc(r['inicio'])} saiu: \"{r['texto']}\" | segue: \"{r['fica']}\"")
        L.append("")
    if cont["hesitacao"]:
        L += ["## Hesitacoes", ""] + [f"- {fmt_tc(r['inicio'])} \"{r['texto']}\"" for r in rem if r["motivo"] == "hesitacao"] + [""]
    L += ["Para desfazer um corte: ajuste no .fcpxml (DaVinci/Final Cut) ou rode de novo com --sem-retomadas / "
          "--sem-repeticoes / --sem-hesitacoes / --sem-zoom / outro --pausa. Revisao: revisao.html nesta pasta."]
    return "\n".join(L) + "\n"


def limpar(entrada: Path, proj: Path, modelo: str = "small", idioma: str = "pt", usar_whisper: bool = True,
           somente_plano: bool = False, zoom_cfg: dict | None = None, zoom_maximo: dict | None = None,
           zoom_in: list[float] | None = None, zoom_out: list[float] | None = None, **kw) -> dict:
    """zoom_cfg: preferencias de zoom (None = sem zoom). zoom_in/zoom_out: instantes do original com zoom lento."""
    from . import audio_tools, fcpxml, zoom
    entrada = Path(entrada).resolve()
    p = probe(entrada)
    if not p.get("audio"):
        raise ValueError(f"{entrada.name} nao tem audio.")
    tem_video = bool(p.get("video")) and not p.get("imagem")
    base = proj / "03_render" / "limpeza"
    versao = proxima_versao(base)
    pasta = base / versao
    garantir_nao_original(pasta, [entrada, entrada.parent])
    pasta.mkdir(parents=True)
    log(f"Limpeza de fala: {entrada.name} -> {pasta}")
    audio = ler_audio(entrada)
    env = envelope_db(audio)
    trans = None
    if usar_whisper and (kw.get("tirar_hesitacoes", True) or kw.get("tirar_retomadas", True)):
        cache = proj / "01_analise" / "transcricoes" / f"{entrada.stem}_{modelo}.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        trans = audio_tools.transcrever(entrada, modelo=modelo, idioma=idioma, cache=cache)
    plano = planejar(p["duracao"], env, trans, idioma=idioma, **kw)
    plano.update({"entrada": str(entrada), "versao": versao})
    if tem_video and zoom_cfg is not None and (zoom_cfg.get("emendas") or zoom_in or zoom_out):
        v = p["video"]
        medidas = zoom.medir(entrada, plano["manter"], v["w"], v["h"], v["fps"])
        plano["zoom"] = zoom.planejar(plano["manter"], medidas, zoom.teto(*(v["w"], v["h"]) * 3, zoom_maximo),
                                      zoom_cfg, zoom_in, zoom_out,
                                      zoom.fins_de_frase(plano["manter"], trans))
    salvar_json(pasta / "cortes.json", plano)
    (pasta / "relatorio.md").write_text(relatorio(plano, entrada.name), encoding="utf-8")
    nome = re.sub(r"[^\w-]+", "_", entrada.stem).strip("_") or "fala"
    if tem_video:
        fcpxml.exportar(_edl(entrada, plano, p["video"]["fps"], f"{nome} limpo"), pasta / f"{nome}_limpo.fcpxml",
                        f"{p['video']['w']}x{p['video']['h']}")
    if not somente_plano:
        destino = pasta / f"{nome}_limpo.{'mp4' if tem_video else 'wav'}"
        renderizar(entrada, plano, destino, tem_video, hdr=bool(tem_video and p["video"].get("hdr")))
        plano["saida"] = str(destino)
        plano["duracao_saida"] = round(probe(destino)["duracao"], 3)
    from . import revisao
    plano["revisao"] = str(revisao.gerar(pasta / "revisao.html", entrada, plano["manter"], plano["removido"],
                                         Path(plano["saida"]) if plano.get("saida") else None,
                                         f"Revisao de cortes: {entrada.name} ({versao})"))
    salvar_json(pasta / "cortes.json", plano)
    plano["pasta"] = str(pasta)
    return plano
