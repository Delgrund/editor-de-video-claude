"""MELHOR TOMADA DE CADA FRASE: a pessoa grava o roteiro duas, tres vezes; aqui se escolhe uma versao de cada frase e
se junta tudo na ordem do roteiro. (O limpar-fala so compara frases vizinhas; aqui a busca e na gravacao inteira.)

Como escolhe
- Cada frase do roteiro e procurada na transcricao inteira, palavra por palavra (aceita variacao na fala).
- Nota da tomada: fidelidade ao roteiro, fluencia (sem hesitacao, repeticao nem pausa no meio), clareza da fala, e uma
  leve preferencia pela tomada mais tarde (a pessoa ja aqueceu).
- Emendar frases gravadas em seguida vale bonus: menos cortes e a fala continua natural.
Sem roteiro, as frases sao deduzidas da propria gravacao (a versao mais completa de cada grupo parecido); frase dita uma
vez so tambem entra, inclusive conversa de bastidor: conferir o relatorio. O metodo segue as regras de
take-selection.md do ghost-editor (MIT).

Nao avalia expressao nem olhar: o relatorio lista todas as tomadas com tempo para o olho humano trocar (--trocar 3=2).
Saida em 03_render/tomadas/vNNN/. Depois: limpar-fala no resultado.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

import numpy as np

from . import audio_tools, fcpxml, limpeza
from .common import fmt_tc, garantir_nao_original, ler_json, log, probe, proxima_versao, run, salvar_json

MINIMO = 0.62       # semelhanca minima para ser uma tomada da frase
BONUS_SEGUIDA = 0.10


# ----------------------------------------------------------------------------- frases do roteiro
def ler_roteiro(txt: str) -> list[str]:
    out = []
    for ln in txt.splitlines():
        ln = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", ln).strip()
        if not ln or ln.startswith("#"):
            continue
        out += [f.strip() for f in re.split(r"(?<=[.!?…])\s+", ln) if limpeza._tokens(f)]
    return out


def deduzir(frases: list[dict], limiar: float = 0.6) -> list[str]:
    """Agrupa frases parecidas; cada grupo vira uma frase do roteiro (a versao mais completa), na ordem em que surgiu."""
    grupos: list[list[dict]] = []
    for f in frases:
        tk = f["tokens"]
        if len(tk) < 3:
            continue
        for g in grupos:
            for o in g:
                n = min(len(tk), len(o["tokens"]))
                inteira = difflib.SequenceMatcher(None, tk, o["tokens"], autojunk=False).ratio() >= limiar
                comeco = n >= 3 and difflib.SequenceMatcher(None, tk[:n], o["tokens"][:n], autojunk=False).ratio() >= 0.8
                if inteira or comeco:
                    g.append(f)
                    break
            else:
                continue
            break
        else:
            grupos.append([f])
    return [max(g, key=lambda f: len(f["tokens"]))["texto"] for g in grupos]


# ----------------------------------------------------------------------------- busca
def _palavras(trans: dict) -> list[dict]:
    out = []
    for s in trans.get("segmentos", []):
        for w in s.get("palavras", []):
            if n := limpeza._norm(w["p"]):
                out.append({**w, "n": n})
    return out


def achar(frase: str, ws: list[dict], minimo: float = MINIMO) -> list[dict]:
    """Todas as tomadas da frase na gravacao, em ordem de tempo, sem sobreposicao."""
    alvo = limpeza._tokens(frase)
    n = len(alvo)
    tk = [w["n"] for w in ws]
    conj = set(alvo)
    cand = []
    for a in range(len(tk)):
        if tk[a] not in conj and (a + 1 >= len(tk) or tk[a + 1] not in conj):
            continue
        for m in range(max(1, int(n * 0.75)), int(n * 1.35) + 2):
            b = a + m
            if b > len(tk):
                break
            if len(conj.intersection(tk[a:b])) < 0.5 * len(conj):
                continue
            sm = difflib.SequenceMatcher(None, alvo, tk[a:b], autojunk=False)
            r = sm.ratio()
            if r < minimo:
                continue
            bl = [x for x in sm.get_matching_blocks() if x.size]
            # pontas que batem com o roteiro valem mais: nao comecar nem terminar em palavra de outra frase
            pontas = (bl[0].a == 0 and bl[0].b == 0) + (bl[-1].a + bl[-1].size == n and bl[-1].b + bl[-1].size == m)
            cand.append((r + 0.03 * pontas, r, a, b))
    cand.sort(key=lambda c: (-c[0], c[2]))
    out: list[dict] = []
    for _, r, a, b in cand:
        if all(b <= o["a"] or a >= o["b"] for o in out):
            out.append({"a": a, "b": b, "inicio": ws[a]["i"], "fim": ws[b - 1]["f"], "fidelidade": round(r, 3),
                        "texto": " ".join(w["p"].strip() for w in ws[a:b])})
    return sorted(out, key=lambda t: t["inicio"])


def avaliar(t: dict, ws: list[dict], dur: float, idioma: str = "pt") -> dict:
    pal = ws[t["a"]:t["b"]]
    sub = {"segmentos": [{"palavras": pal}]}
    tropecos = len(limpeza.hesitacoes(sub, None, idioma)) + len(limpeza.repeticoes(sub))
    pausas = sum(1 for x, y in zip(pal, pal[1:]) if y["i"] - x["f"] > 0.6)
    abandonada = pal[-1]["p"].strip().endswith(("...", "…"))
    clareza = float(np.mean([w.get("prob", 0.9) for w in pal]))
    nota = (0.55 * t["fidelidade"] + 0.25 * max(0.0, 1 - 0.35 * tropecos - 0.25 * pausas - 0.5 * abandonada)
            + 0.12 * clareza + 0.08 * t["inicio"] / max(dur, 1))
    return {**t, "nota": round(nota, 3), "tropecos": tropecos, "pausas": pausas, "clareza": round(clareza, 2)}


def _ligacao(u: dict | None, t: dict) -> float:
    if not u:
        return 0.0
    if t["a"] < u["b"] and u["a"] < t["b"]:
        return -0.5  # usaria a mesma fala duas vezes
    return BONUS_SEGUIDA if 0 <= t["a"] - u["b"] <= 1 and t["inicio"] - u["fim"] < 2.5 else 0.0


def escolher(opcoes: list[list[dict]], fixas: dict[int, int] | None = None) -> list[int | None]:
    """Melhor combinacao (programacao dinamica): nota de cada tomada + bonus quando a seguinte foi dita em seguida."""
    fixas = fixas or {}
    melhor: list[tuple[float, list[int | None], dict | None]] = [(0.0, [], None)]
    for k, ops in enumerate(opcoes):
        if fixas.get(k) == 0 or not ops:  # frase retirada ou nao gravada
            melhor = [(s, c + [None], u) for s, c, u in melhor]
            continue
        novo = []
        for j, t in enumerate(ops):
            if k in fixas and fixas[k] != j + 1:
                continue
            s, c, _ = max(((s + _ligacao(u, t), c, u) for s, c, u in melhor), key=lambda x: x[0])
            novo.append((s + t["nota"], c + [j], t))
        if not novo:
            raise ValueError(f"frase {k + 1}: a tomada {fixas[k]} nao existe (ha {len(ops)})")
        melhor = novo
    return max(melhor, key=lambda x: x[0])[1]


# ----------------------------------------------------------------------------- cortes
def trechos(tomadas: list[dict], ws: list[dict], env: np.ndarray, dur: float, fps: float) -> list[dict]:
    """Tempos de corte com respiro (0,12 s antes, 0,25 s depois), sem entrar na palavra vizinha. Seguidas = um trecho so."""
    out: list[dict] = []
    for t in tomadas:
        ant = ws[t["a"] - 1]["f"] if t["a"] else 0.0
        prox = ws[t["b"]]["i"] if t["b"] < len(ws) else dur
        ini = limpeza.vale(env, max(ant, t["inicio"] - 0.12), 0.03) if t["inicio"] > 0.15 else 0.0
        ini, fim = min(ini, t["inicio"]), max(t["fim"], min(prox, t["fim"] + 0.25, dur))
        if out and out[-1]["b"] == t["a"] and t["inicio"] - out[-1]["_fim"] < 2.5:
            out[-1].update({"fim": fim, "b": t["b"], "_fim": t["fim"]})
        else:
            out.append({"inicio": ini, "fim": fim, "b": t["b"], "_fim": t["fim"]})
    return [{"inicio": round(m["inicio"], 4), "fim": round(m["inicio"] + max(1, round((m["fim"] - m["inicio"]) * fps)) / fps, 4)}
            for m in out]


def renderizar(entrada: Path, manter: list[dict], destino: Path, p: dict, fps: float) -> Path:
    """Um arquivo por trecho e depois a juncao: os trechos podem vir fora da ordem da gravacao."""
    from .analyzer import TONEMAP
    v = p.get("video")
    tmp = destino.parent / "_trechos"
    tmp.mkdir(exist_ok=True)
    nomes = []
    for k, m in enumerate(manter):
        d = m["fim"] - m["inicio"]
        arq = tmp / f"t{k:03d}.mkv"
        af = f"aresample=48000,apad,atrim=0:{d:.4f},afade=t=in:d=0.008,afade=t=out:st={max(0, d - 0.008):.4f}:d=0.008"
        cmd = ["ffmpeg", "-ss", f"{m['inicio']:.4f}", "-i", entrada, "-t", f"{d:.4f}", "-af", af, "-c:a", "pcm_s24le"]
        if v:
            cmd += ["-vf", f"{TONEMAP if v.get('hdr') else 'format=yuv420p'},fps={fps},setsar=1", "-frames:v", round(d * fps),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
                    "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
        else:
            cmd += ["-vn"]
        run(cmd + [arq])
        nomes.append(f"file '{arq.name}'")
    lista = tmp / "lista.txt"
    lista.write_text("\n".join(nomes) + "\n", encoding="ascii")
    enc = (["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc",
            "bt709", "-colorspace", "bt709", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart"] if v else ["-c:a", "pcm_s24le"])
    run(["ffmpeg", "-f", "concat", "-safe", "0", "-i", lista.name, *enc, destino.resolve()], cwd=tmp,
        desc=f"Juntando {len(manter)} trechos")
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()
    return destino


def relatorio(nome: str, frases: list[str], opcoes: list[list[dict]], esc: list[int | None], deduzido: bool) -> str:
    L = [f"# Melhor tomada: {nome}", "", "Trocar: rode de novo com `--trocar FRASE=TOMADA` (ex.: `--trocar 3=2 5=0`; 0 tira a frase).", ""]
    if deduzido:
        L += ["**Sem roteiro:** as frases foram deduzidas da gravacao. Confira se entrou conversa de bastidor.", ""]
    if faltou := [k + 1 for k, o in enumerate(opcoes) if not o]:
        L += [f"**NAO ENCONTRADAS na gravacao (ficaram de fora): frases {', '.join(map(str, faltou))}.**", ""]
    for k, (f, ops, e) in enumerate(zip(frases, opcoes, esc), 1):
        L.append(f"## {k}. {f}")
        if not ops:
            L.append("- nao gravada")
        for j, t in enumerate(ops, 1):
            L.append(f"- {'**USADA** ' if e == j - 1 else ''}tomada {j} [{fmt_tc(t['inicio'])}-{fmt_tc(t['fim'])}] nota {t['nota']:.2f} "
                     f"(fiel {t['fidelidade']:.2f}, tropecos {t['tropecos']}, pausas {t['pausas']}): \"{t['texto']}\"")
        L.append("")
    return "\n".join(L)


# ----------------------------------------------------------------------------- comando
def ler_trocas(trocas: list[str] | None) -> dict[int, int]:
    out = {}
    for x in trocas or []:
        if not (m := re.fullmatch(r"(\d+)=(\d+)", x)):
            raise ValueError(f"--trocar {x!r}: use FRASE=TOMADA, ex.: 3=2")
        out[int(m[1]) - 1] = int(m[2])
    return out


def montar(entrada: Path, proj: Path, roteiro: Path | None = None, trocas: list[str] | None = None, modelo: str = "small",
           idioma: str = "pt", somente_plano: bool = False) -> dict:
    entrada = Path(entrada).resolve()
    p = probe(entrada)
    if not p.get("audio"):
        raise ValueError(f"{entrada.name} nao tem audio.")
    base = proj / "03_render" / "tomadas"
    pasta = base / proxima_versao(base)
    garantir_nao_original(pasta, [entrada, entrada.parent])
    cache = proj / "01_analise" / "transcricoes" / f"{entrada.stem}_{modelo}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    trans = ler_json(cache) or audio_tools.transcrever(entrada, modelo=modelo, idioma=idioma, cache=cache)
    from .cortes import frases_inteiras
    frases = ler_roteiro(roteiro.read_text(encoding="utf-8-sig")) if roteiro else deduzir(frases_inteiras(trans))
    if not frases:
        raise ValueError("Nenhuma frase encontrada (roteiro vazio ou gravacao sem fala).")
    ws = _palavras(trans)
    opcoes = [[avaliar(t, ws, p["duracao"], idioma) for t in achar(f, ws)] for f in frases]
    esc = escolher(opcoes, ler_trocas(trocas))
    usadas = [ops[e] for ops, e in zip(opcoes, esc) if e is not None]
    if not usadas:
        raise ValueError("Nenhuma frase do roteiro foi encontrada na gravacao.")
    fps = round((p.get("video") or {}).get("fps") or 30) or 30
    manter = trechos(usadas, ws, limpeza.envelope_db(limpeza.ler_audio(entrada)), p["duracao"], fps)
    pasta.mkdir(parents=True)
    plano = {"entrada": str(entrada), "frases": frases, "opcoes": opcoes, "escolhidas": esc, "manter": manter}
    salvar_json(pasta / "tomadas.json", plano)
    (pasta / "relatorio.md").write_text(relatorio(entrada.name, frases, opcoes, esc, roteiro is None), encoding="utf-8")
    nome = re.sub(r"[^\w-]+", "_", entrada.stem).strip("_") or "fala"
    out = {"pasta": str(pasta), "relatorio": str(pasta / "relatorio.md"), "frases": len(frases),
           "nao_encontradas": [k + 1 for k, o in enumerate(opcoes) if not o],
           "com_mais_de_uma_tomada": sum(len(o) > 1 for o in opcoes), "trechos": len(manter),
           "duracao": f"{p['duracao']:.1f}s -> {sum(m['fim'] - m['inicio'] for m in manter):.1f}s"}
    if p.get("video"):
        v = p["video"]
        fcpxml.exportar(limpeza._edl(entrada, {"manter": manter}, v["fps"], f"{nome} tomadas"), pasta / f"{nome}_tomadas.fcpxml",
                        f"{v['w']}x{v['h']}")
    if not somente_plano:
        out["saida"] = str(renderizar(entrada, manter, pasta / f"{nome}_tomadas.{'mp4' if p.get('video') else 'wav'}", p, fps))
    log(f"{len(usadas)} de {len(frases)} frases montadas")
    return out
