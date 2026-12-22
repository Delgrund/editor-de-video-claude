"""Pagina de revisao de cortes: um HTML local, sem internet, para aprovar o que saiu de uma fala.

Mostra a linha do tempo do ORIGINAL com o que ficou (verde) e o que saiu (cor por motivo), a lista de cortes
com o texto tirado, e os dois videos lado a lado. Clicar num corte toca, no original, o trecho que saiu com
1,5 s de contexto; e, no editado, a emenda correspondente, para ouvir se ficou natural.

Entrada: os trechos mantidos e os removidos no tempo do original (o mesmo formato do cortes.json da limpeza):
  manter   = [{"inicio": s, "fim": s}, ...]
  removido = [{"inicio": s, "fim": s, "motivo": "silencio|ruido|hesitacao|retomada|repeticao|...", "texto": "..."}]
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path

CORES = {"silencio": "#5b6472", "ruido": "#8a6d3b", "hesitacao": "#d08a2c", "retomada": "#d0453b",
         "repeticao": "#b03a8c", "corte": "#d0453b"}
# silencios sao muitos e obvios: ficam na linha do tempo, mas fora da lista (a menos que nao haja outro motivo)
LISTA_SEM = {"silencio"}


def tempo_editado(t: float, manter: list[dict]) -> float:
    """Onde o instante t do original cai no editado (soma dos trechos mantidos antes dele)."""
    acc = 0.0
    for m in manter:
        if t <= m["inicio"]:
            return acc
        if t < m["fim"]:
            return acc + t - m["inicio"]
        acc += m["fim"] - m["inicio"]
    return acc


def _src(video: Path | None, pagina: Path) -> str:
    if not video:
        return ""
    video = Path(video).resolve()
    try:
        return Path(os.path.relpath(video, pagina.parent)).as_posix()
    except ValueError:  # outro disco
        return video.as_uri()


def gerar(destino: Path, original: Path, manter: list[dict], removido: list[dict], editado: Path | None = None,
          titulo: str = "Revisao de cortes") -> Path:
    destino = Path(destino)
    dur = max([m["fim"] for m in manter] + [r["fim"] for r in removido] + [0.001])
    cortes = []
    for k, r in enumerate(sorted(removido, key=lambda r: r["inicio"])):
        cortes.append({"id": k, "inicio": round(r["inicio"], 3), "fim": round(r["fim"], 3),
                       "motivo": r.get("motivo", "corte"), "texto": r.get("texto", ""), "fica": r.get("fica", ""),
                       "em": round(tempo_editado(r["inicio"], manter), 3)})
    listados = [c for c in cortes if c["motivo"] not in LISTA_SEM] or cortes
    soma: dict[str, float] = {}
    for c in cortes:
        soma[c["motivo"]] = soma.get(c["motivo"], 0) + c["fim"] - c["inicio"]
    final = sum(m["fim"] - m["inicio"] for m in manter)
    dados = json.dumps({"dur": dur, "manter": manter, "cortes": cortes, "listados": [c["id"] for c in listados],
                        "cores": CORES}, ensure_ascii=False).replace("</", "<\\/")
    resumo = " · ".join(f"{m}: {sum(1 for c in cortes if c['motivo'] == m)} ({s:.1f} s)" for m, s in soma.items())
    pag = PAGINA.format(titulo=html.escape(titulo), orig=html.escape(_src(original, destino)),
                        edit=html.escape(_src(editado, destino)), dur=f"{dur:.1f}", final=f"{final:.1f}",
                        resumo=html.escape(resumo), dados=dados,
                        sem_editado="" if editado else '<p class="aviso">Sem video editado (so o plano): '
                                                       'a emenda nao pode ser ouvida.</p>')
    destino.write_text(pag, encoding="utf-8")
    return destino


PAGINA = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><title>{titulo}</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#16181c;color:#e6e6e6;margin:0;padding:20px 28px}}
h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#9aa0aa;font-size:13px;margin-bottom:14px}}
.videos{{display:flex;gap:16px}} .videos div{{flex:1}} video{{width:100%;max-height:52vh;background:#000;border-radius:6px}}
.rot{{font-size:12px;color:#9aa0aa;margin:4px 0}}
#linha{{position:relative;height:34px;background:#2b2f36;border-radius:4px;margin:16px 0 4px;cursor:pointer}}
#linha div{{position:absolute;top:0;bottom:0}} #cab{{position:absolute;top:-3px;bottom:-3px;width:2px;background:#fff}}
.leg span{{display:inline-block;margin-right:14px;font-size:12px}} .leg i{{display:inline-block;width:10px;height:10px;margin-right:4px;border-radius:2px}}
table{{border-collapse:collapse;width:100%;margin-top:14px;font-size:14px}}
td,th{{padding:7px 8px;border-bottom:1px solid #2b2f36;text-align:left;vertical-align:top}}
tr.c{{cursor:pointer}} tr.c:hover{{background:#22262c}} tr.ativo{{background:#2c333d}}
.tag{{font-size:11px;padding:2px 6px;border-radius:3px;color:#fff;white-space:nowrap}}
.tirado{{text-decoration:line-through;color:#f0b0aa}} .fica{{color:#9aa0aa}} .aviso{{color:#f0c060}}
kbd{{background:#2b2f36;padding:1px 5px;border-radius:3px}}
</style></head><body>
<h1>{titulo}</h1>
<div class="sub">Original {dur} s → editado {final} s · {resumo}<br>
Clique num corte: o original toca o que saiu (com contexto) e o editado toca a emenda. <kbd>↓</kbd>/<kbd>↑</kbd> passam de corte, <kbd>espaço</kbd> repete.</div>
{sem_editado}
<div class="videos">
 <div><div class="rot">ORIGINAL</div><video id="vo" src="{orig}" controls preload="auto"></video></div>
 <div><div class="rot">EDITADO</div><video id="ve" src="{edit}" controls preload="auto"></video></div>
</div>
<div id="linha"><span id="cab"></span></div>
<div class="leg" id="leg"></div>
<table><thead><tr><th>#</th><th>Original</th><th>Motivo</th><th>O que saiu</th><th>Segue</th></tr></thead><tbody id="tb"></tbody></table>
<script>
const D = {dados};
const vo = document.getElementById('vo'), ve = document.getElementById('ve'), linha = document.getElementById('linha');
const tc = s => {{ const m = Math.floor(s / 60); return m + ':' + (s - m * 60).toFixed(2).padStart(5, '0'); }};
const pct = t => (100 * t / D.dur) + '%';
for (const m of D.manter) {{ const d = document.createElement('div'); d.style.left = pct(m.inicio);
  d.style.width = pct(m.fim - m.inicio); d.style.background = '#3c8d5a'; linha.appendChild(d); }}
for (const c of D.cortes) {{ const d = document.createElement('div'); d.style.left = pct(c.inicio);
  d.style.width = 'max(2px,' + pct(c.fim - c.inicio) + ')'; d.style.background = D.cores[c.motivo] || '#d0453b';
  d.title = c.motivo + ' ' + tc(c.inicio) + ' ' + c.texto; d.onclick = e => {{ e.stopPropagation(); tocar(c.id); }};
  linha.appendChild(d); }}
const usados = [...new Set(D.cortes.map(c => c.motivo))];
document.getElementById('leg').innerHTML = '<span><i style="background:#3c8d5a"></i>ficou</span>' +
  usados.map(m => `<span><i style="background:${{D.cores[m] || '#d0453b'}}"></i>${{m}}</span>`).join('');
const tb = document.getElementById('tb'), esc = s => (s || '').replace(/[&<>]/g, x => ({{'&':'&amp;','<':'&lt;','>':'&gt;'}})[x]);
for (const id of D.listados) {{ const c = D.cortes[id]; const tr = document.createElement('tr'); tr.className = 'c'; tr.id = 'r' + id;
  tr.innerHTML = `<td>${{id + 1}}</td><td>${{tc(c.inicio)}}–${{tc(c.fim)}}<br><span class="fica">${{(c.fim - c.inicio).toFixed(2)}} s</span></td>` +
    `<td><span class="tag" style="background:${{D.cores[c.motivo] || '#d0453b'}}">${{c.motivo}}</span></td>` +
    `<td class="tirado">${{esc(c.texto) || '(sem fala)'}}</td><td class="fica">${{esc(c.fica)}}</td>`;
  tr.onclick = () => tocar(id); tb.appendChild(tr); }}
let parar = [], atual = -1;
function trecho(v, a, b) {{ if (!v.src || !v.duration && v.readyState === 0) return; v.currentTime = Math.max(0, a); v.play();
  parar.push(setInterval(() => {{ if (v.currentTime >= b) {{ v.pause(); }} }}, 30)); }}
function tocar(id) {{ parar.forEach(clearInterval); parar = []; vo.pause(); ve.pause(); atual = id;
  document.querySelectorAll('tr.ativo').forEach(r => r.classList.remove('ativo'));
  const r = document.getElementById('r' + id); if (r) {{ r.classList.add('ativo'); r.scrollIntoView({{block: 'nearest'}}); }}
  const c = D.cortes[id]; trecho(vo, c.inicio - 1.5, c.fim + 1.5);
  setTimeout(() => trecho(ve, c.em - 1.5, c.em + 1.5), (c.fim - c.inicio + 3.2) * 1000); }}
linha.onclick = e => {{ const r = linha.getBoundingClientRect(); vo.currentTime = D.dur * (e.clientX - r.left) / r.width; }};
vo.ontimeupdate = () => document.getElementById('cab').style.left = pct(vo.currentTime);
document.onkeydown = e => {{ const L = D.listados, i = L.indexOf(atual);
  if (e.key === 'ArrowDown') {{ e.preventDefault(); tocar(L[Math.min(L.length - 1, i + 1)]); }}
  else if (e.key === 'ArrowUp') {{ e.preventDefault(); tocar(L[Math.max(0, i - 1)]); }}
  else if (e.key === ' ' && atual >= 0) {{ e.preventDefault(); tocar(atual); }} }};
</script></body></html>
"""
