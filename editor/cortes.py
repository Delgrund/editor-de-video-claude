"""CORTES DE VIDEO LONGO: entrevista, depoimento, discurso ou podcast -> lista de trechos com nota -> reels.

Duas etapas, com a escolha humana no meio:
  1. candidatos(): transcreve (local) e grava em 02_plano/cortes/
       frases.md         todas as frases numeradas, com tempo (para ler e escolher)
       candidatos.json   trechos sugeridos com nota; ESTE e o arquivo que se edita
       candidatos.md     a mesma lista, legivel
  2. montar(): cada trecho escolhido vira um reel completo (pausas enxutas, recorte que segue a pessoa, legenda,
     loudness, QC) em <projeto>/cortes/<NN_titulo>/04_entrega/.

A nota automatica e so uma PENEIRA por sinais do texto (nao entende ironia, emocao nem contexto). Quem decide le as
frases: o Claude reavalia com as 5 notas abaixo e o usuario aprova. Pesos adaptados da rubrica do
AgriciDaniel/claude-shorts (MIT).
"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from . import audio_tools, limpeza, seguir
from .common import fmt_tc, log, parse_formato, probe, run, salvar_json, slug

PESOS = {"gancho": 0.30, "sozinho": 0.25, "emocao": 0.20, "conteudo": 0.15, "fecho": 0.10}

_GANCHO = re.compile(r"\b(nunca|ninguém|ninguem|segredo|erro|errad[oa]|verdade|maior|pior|melhor|primeir[oa]|únic[oa]|"
                     r"imagin[ae]|sabe|descobri|problema|medo|por que|porque|mas)\b", re.I)
_FRACO = re.compile(r"^(então|entao|bom|é|e|aí|ai|né|tá|ok|oi|olá|ola|bem|assim|tipo|daí|ou)\b", re.I)
_DEPENDE = re.compile(r"^(ele|ela|eles|elas|isso|isto|esse|essa|aquilo|aquele|aquela|lá|também|tambem|além disso)\b|"
                      r"\b(como eu (disse|falei)|voltando|que eu falei antes)\b", re.I)
_EMOCAO = re.compile(r"\b(am[oa]r?|chor\w+|emo\w+|feliz|orgulho|medo|saudade|sonho|vida|família|familia|filh[oa]s?|mãe|"
                     r"pai|obrigad[oa]|gratidão|incrível|apaixon\w+|coração|deus|difícil|dor)\b", re.I)


# conversa com a equipe antes/depois do take: nao pode ir para o corte
_BASTIDOR = re.compile(r"\b(foi show|ficou show|falei bonit\w+|de novo|tá gravando|ta gravando|pode ir|pode falar|corta|"
                       r"vamos de novo|errei|perdi|repete|repetir|primeira parte|valeu gente)\b", re.I)


# ----------------------------------------------------------------------------- frases
def frases_inteiras(trans: dict, emenda: float = 0.8, max_dur: float = 25.0) -> list[dict]:
    """O Whisper parte frases longas em varios segmentos: junta ate a pontuacao final (ou uma pausa)."""
    out: list[dict] = []
    for f in limpeza._frases(trans):
        a = out[-1] if out else None
        if (a and not re.search(r"[.!?…]$", a["texto"]) and f["inicio"] - a["fim"] <= emenda
                and f["fim"] - a["inicio"] <= max_dur):
            out[-1] = {"inicio": a["inicio"], "fim": f["fim"], "texto": f"{a['texto']} {f['texto']}", "tokens": a["tokens"] + f["tokens"]}
        else:
            out.append(dict(f))
    return out


# ----------------------------------------------------------------------------- nota
def nota_final(notas: dict) -> float:
    return round(sum(PESOS[k] * float(notas.get(k, 0)) for k in PESOS), 1)


def peneira(texto: str, primeira: str, ultima: str, dur: float, respiro: float) -> dict:
    """Cinco notas 0-100 por sinais do texto."""
    lim = lambda v: int(min(100, max(0, v)))  # noqa: E731
    n = max(1, len(texto.split()))
    gancho = 45 + 20 * ("?" in primeira) + 12 * min(2, len(_GANCHO.findall(primeira))) + 10 * bool(re.search(r"\d", primeira))
    gancho -= 25 * bool(_FRACO.search(primeira)) + 10 * (len(primeira.split()) > 22)
    sozinho = 75 - 35 * bool(_DEPENDE.search(primeira)) - 15 * bool(_FRACO.search(primeira)) - 45 * bool(_BASTIDOR.search(texto))
    emocao = 35 + 900 * len(_EMOCAO.findall(texto)) / n + 8 * texto.count("!")
    conteudo = 40 + 12 * min(3.5, n / max(dur, 1)) + 6 * min(3, len(re.findall(r"\d+", texto)))
    fecho = (60 if re.search(r"[.!?]$", ultima.strip()) else 15) + min(25, 25 * respiro) - 25 * ultima.strip().endswith("...")
    return {"gancho": lim(gancho), "sozinho": lim(sozinho), "emocao": lim(emocao), "conteudo": lim(conteudo), "fecho": lim(fecho)}


def sugerir(frases: list[dict], dur_min: float = 20, dur_max: float = 60, quantos: int = 8) -> list[dict]:
    """Janelas de frases inteiras, as melhores primeiro, sem sobreposicao."""
    cand = []
    for a in range(len(frases)):
        for b in range(a, len(frases)):
            d = frases[b]["fim"] - frases[a]["inicio"]
            if d > dur_max:
                break
            if d < dur_min:
                continue
            respiro = frases[b + 1]["inicio"] - frases[b]["fim"] if b + 1 < len(frases) else 1.0
            txt = " ".join(f["texto"] for f in frases[a:b + 1])
            nt = peneira(txt, frases[a]["texto"], frases[b]["texto"], d, respiro)
            cand.append({"frases": [a + 1, b + 1], "inicio": frases[a]["inicio"], "fim": frases[b]["fim"],
                         "duracao": round(d, 1), "nota": nota_final(nt), "notas": nt, "texto": txt})
    cand.sort(key=lambda c: (-c["nota"], c["duracao"]))
    out: list[dict] = []
    for c in cand:
        if all(c["fim"] <= o["inicio"] or c["inicio"] >= o["fim"] for o in out):
            out.append(c)
        if len(out) >= quantos:
            break
    return out


# ----------------------------------------------------------------------------- etapa 1
def candidatos(entrada: Path, proj: Path, modelo: str = "small", idioma: str = "pt", dur_min: float = 20,
               dur_max: float = 60, quantos: int = 8, vocabulario: str | None = None) -> dict:
    entrada = Path(entrada).resolve()
    if not probe(entrada).get("audio"):
        raise ValueError(f"{entrada.name} nao tem audio.")
    cache = proj / "01_analise" / "transcricoes" / f"{entrada.stem}_{modelo}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    trans = audio_tools.transcrever(entrada, modelo=modelo, idioma=idioma, prompt=vocabulario, cache=cache)
    frases = frases_inteiras(trans)
    pasta = proj / "02_plano" / "cortes"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "frases.md").write_text(
        f"# Frases de {entrada.name}\n\n" + "\n".join(
            f"{k}. [{fmt_tc(f['inicio'])}-{fmt_tc(f['fim'])}] {f['texto']}" for k, f in enumerate(frases, 1)) + "\n",
        encoding="utf-8")
    sug = sugerir(frases, dur_min, dur_max, quantos)
    for k, c in enumerate(sug, 1):
        c.update({"n": k, "titulo": " ".join(c["texto"].split()[:6]).strip(".,!?"), "gancho_tela": "", "motivo": "",
                  "avaliado_por": "peneira automatica"})
    dados = {"entrada": str(entrada), "transcricao": str(cache), "candidatos": sug}
    arq = pasta / "candidatos.json"
    if arq.exists():  # nunca apagar uma selecao ja avaliada
        k = 1
        while (bk := pasta / f"candidatos_anterior_{k:02d}.json").exists():
            k += 1
        arq.replace(bk)
    salvar_json(arq, dados)
    (pasta / "candidatos.md").write_text(tabela(dados), encoding="utf-8")
    log(f"{len(frases)} frases, {len(sug)} trechos sugeridos -> {pasta}")
    return {"pasta": str(pasta), "frases": len(frases), "candidatos": sug}


def tabela(dados: dict) -> str:
    L = [f"# Cortes sugeridos: {Path(dados['entrada']).name}", "",
         "| # | Tempo | Dur. | Nota | Gancho | Sozinho | Emocao | Conteudo | Fecho | Comeca com |", "|---|---|---|---|---|---|---|---|---|---|"]
    for c in dados["candidatos"]:
        n = c["notas"]
        ini = " ".join(c["texto"].split()[:12]).replace("|", "/")
        L.append(f"| {c['n']} | {fmt_tc(c['inicio'])}-{fmt_tc(c['fim'])} | {c['duracao']:.0f} s | {c['nota']} | {n['gancho']} | "
                 f"{n['sozinho']} | {n['emocao']} | {n['conteudo']} | {n['fecho']} | {ini}... |")
    return "\n".join(L) + "\n"


# ----------------------------------------------------------------------------- etapa 2
def limites(c: dict, frases: list[dict], env: np.ndarray, dur: float) -> tuple[float, float]:
    """Inicio e fim no vale de energia junto das frases, com um respiro que nao invade a fala vizinha."""
    if c.get("frases"):
        a, b = (int(x) for x in c["frases"])
        if not 1 <= a <= b <= len(frases):
            raise ValueError(f"corte {c.get('n')}: frases {a}-{b} nao existem (1 a {len(frases)})")
        ini, fim = frases[a - 1]["inicio"], frases[b - 1]["fim"]
        antes = frases[a - 2]["fim"] if a > 1 else 0.0
        depois = frases[b]["inicio"] if b < len(frases) else dur
    else:
        ini, fim, antes, depois = float(c["inicio"]), float(c["fim"]), 0.0, dur
    i = max(antes, ini - 0.12)
    f = min(depois, fim + 0.45, dur)
    return (limpeza.vale(env, i, 0.06) if i > 0.06 else 0.0), max(f, fim)


def palavras_na_saida(trans: dict, manter: list[dict], glossario: dict | None = None) -> dict:
    """Transcricao (formato do Whisper) com os tempos ja na linha do tempo do corte."""
    ws, t = [], 0.0
    pal = [w for s in trans["segmentos"] for w in s.get("palavras", [])]
    for m in manter:
        for w in pal:
            meio = (w["i"] + w["f"]) / 2
            if m["inicio"] <= meio < m["fim"]:
                i, f = max(w["i"], m["inicio"]), min(w["f"], m["fim"])
                ws.append({**w, "i": round(t + i - m["inicio"], 3), "f": round(t + f - m["inicio"], 3)})
        t += m["fim"] - m["inicio"]
    return {"idioma": trans.get("idioma", "pt"), "duracao": round(t, 3),
            "segmentos": [{"inicio": 0.0, "fim": round(t, 3), "texto": " ".join(w["p"] for w in ws), "palavras": ws, "sem_fala": 0.0}]}


def metricas(arquivo: Path, ini: float, fim: float, hdr: bool = False, n: int = 6) -> dict:
    """Cor e luz medidas no trecho (as mesmas chaves que o analyzer da a uma tomada)."""
    from .analyzer import TONEMAP, _metricas_quadro
    ds = []
    for k in range(n):
        t = ini + (fim - ini) * (k + 0.5) / n
        cp = run(["ffmpeg", "-ss", f"{t:.3f}", "-i", arquivo, "-frames:v", 1, "-vf", ("" if not hdr else TONEMAP + ",") + "scale=480:-2",
                  "-f", "image2pipe", "-c:v", "png", "-"], texto=False)
        img = cv2.imdecode(np.frombuffer(cp.stdout, np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            ds.append(_metricas_quadro(img, None, True)[0])
    m = {k: float(np.median([d[k] for d in ds])) for k in ("luma", "frac_neutro", "ruido", "alto", "cx", "cy")}
    m["rgb_neutro"] = [float(x) for x in np.mean([d["rgb_neutro"] for d in ds], axis=0)]
    m["rostos"] = float(np.mean([d.get("rostos", 0) for d in ds]))
    return m


def altura_titulo(arquivo: Path, ini: float, dur: float, alt: float) -> float:
    """Centro vertical do gancho: em cima, se nao cobrir o rosto; senao no peito, entre o queixo e a legenda."""
    if alt < 0.985:
        return 0.2
    rostos, _ = seguir._amostras(arquivo, ini, dur, 0.5)
    caixas = [r for q in rostos for r in q]
    if not caixas:
        return 0.2
    maior = max(r[2] * r[3] for r in caixas)
    caixas = [r for r in caixas if r[2] * r[3] > 0.35 * maior]
    topo, queixo = min(r[1] - 0.25 * r[3] for r in caixas), max(r[1] + r[3] for r in caixas)
    if topo > 0.13 + 0.17:
        return 0.2
    return round(min(0.56, max(0.45, queixo + 0.12)), 3)


def planejar_corte(c: dict, entrada: Path, trans: dict, frases: list[dict], env: np.ndarray, cfg: dict, formato: str,
                   enxugar: bool = True, seguir_pessoa: bool = True) -> dict:
    p = probe(entrada)
    v = p["video"]
    ini, fim = limites(c, frases, env, p["duracao"])
    manter = [{"inicio": round(ini, 3), "fim": round(fim, 3)}]
    removido: list[dict] = []
    if enxugar:
        a, b = int(ini / limpeza.HOP), int(fim / limpeza.HOP)
        sub = {"segmentos": [{"palavras": [{**w, "i": w["i"] - ini, "f": w["f"] - ini} for s in trans["segmentos"]
                                           for w in s.get("palavras", []) if w["i"] >= ini - 0.02 and w["f"] <= fim + 0.02]}]}
        plano = limpeza.planejar(fim - ini, env[a:b], sub, limiar_db=limpeza.limiar_auto(env))
        manter = [{"inicio": round(m["inicio"] + ini, 3), "fim": round(m["fim"] + ini, 3)} for m in plano["manter"]] or manter
        removido = [{**r, "inicio": round(r["inicio"] + ini, 3), "fim": round(r["fim"] + ini, 3)} for r in plano["removido"]]
        # respiro no fim: a ultima palavra nao pode ficar colada no fade
        ultima = max((w["f"] for s in trans["segmentos"] for w in s.get("palavras", []) if w["f"] <= fim + 0.02), default=fim)
        manter[-1]["fim"] = round(max(manter[-1]["fim"], min(fim, ultima + 0.4)), 3)
    fps = int(cfg.get("fps", 30))
    for m in manter:  # duracao em quadros inteiros: imagem, som e legenda nao derivam entre si
        m["fim"] = round(m["inicio"] + max(1, round((m["fim"] - m["inicio"]) * fps)) / fps, 4)
    W, H = parse_formato(formato)
    tr = seguir.trilha(entrada, ini, fim - ini + 0.5, W, H, cfg.get("seguir")) if seguir_pessoa else None
    met = metricas(entrada, ini, fim, bool(v.get("hdr")))
    clipes, t = [], 0.0
    for k, m in enumerate(manter, 1):
        d = round(m["fim"] - m["inicio"], 4)
        clipes.append({"id": f"c{k:02d}", "tipo": "video", "fonte": str(entrada), "inicio": m["inicio"], "duracao": d,
                       "timeline_inicio": round(t, 4), "velocidade": 1.0, "audio": "voz", "cx": met["cx"], "cy": met["cy"],
                       "metricas": met, "transicao": {"tipo": "corte", "dur": 0}, **({"seguir": tr} if tr else {})})
        t += d
    graf = []
    if c.get("gancho_tela"):
        graf.append({"tipo": "titulo", "texto": c["gancho_tela"], "inicio": 0.0, "fim": min(3.0, t), "fade_in": 0.2,
                     "y": altura_titulo(entrada, manter[0]["inicio"], min(3.0, t), seguir.tamanho(v["w"], v["h"], W, H)[1])})
    return {"projeto": slug(f"{int(c['n']):02d}_{c.get('titulo') or 'corte'}")[:48].strip("_"), "fps": fps, "duracao": round(t, 4),
            "formatos": [formato], "clipes": clipes, "musica": None, "graficos": graf,
            "legendas": {"ativo": True}, "briefing": {}, "removido": removido, "corte": c, "seguindo": bool(tr),
            "transicoes": {"abrir_do_preto": False, "fechar_no_preto": False}, "_manter": manter}
