"""Cartazes cinéticos. Pillow cria as máscaras, FFmpeg recebe uma faixa com alfa."""
from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter

from . import legenda_dinamica as ld
from .common import ffmpeg
from .subtitles import _ts_srt

NOME = "cinetica-gradiente-v1"
FONTE = ld.FONTES_ARQ["Poppins ExtraBold"]
LIGACOES = frozenset("""
a o as os um uma uns umas à às ao aos de do da dos das dum duma em no na nos nas num numa
nuns numas por pelo pela pelos pelas para pra pro pros pras com sem sob sobre desde entre
até após ante contra perante trás durante mediante conforme exceto salvo segundo fora apesar dentre
delas deles nele nela daquele naquela nesta neste dessa deste nessa nesses e ou mas que se como
porque pois eu tu ele ela nós vocês
eles elas esse essa esses essas este esta isto isso aquele aquela meu minha seus suas meus
minhas me te lhe nos vos mais muito também já aqui depois fui sou é foi ser ter
""".split())


def limpar(texto):
    return re.sub(r"^[^\w]+|[^\w]+$", "", texto.lower().strip())


# Termos válidos quando não há alternativa mais informativa no bloco.
FRACAS = frozenset("""
vim veio viemos vêm vir vamos vai ir ido foram era estava estou está estamos são sendo
tem tenho tinha fazer faço fez fazia fiz fazemos fizemos dar deu dá ficar fica ficou
comecei começou começar gente coisa coisas tipo assim então junto bastante menos idade
""".split())


def destaque(frase):
    """Marca explícita, conteúdo, comprimento e, por fim, a última ocorrência."""
    candidatos = []
    for i, w in enumerate(frase):
        termo = limpar(w["p"])
        if termo and termo not in LIGACOES:
            candidatos.append((bool(w.get("chave")), termo not in FRACAS, len(termo), i))
    return max(candidatos)[-1] if candidatos else None


def _dividir(grupo, limite):
    # Partição de custo mínimo. Evita órfãs e deixa as preposições com o complemento.
    n = len(grupo)
    custo = [0.] * (n + 1)
    fim = [0] * n
    for i in range(n - 1, -1, -1):
        opcoes = []
        for j in range(i + 1, min(n, i + limite) + 1):
            trecho = grupo[i:j]
            k = destaque(trecho)
            penalidade = (j - i - 4)**2 + 8 * (j == i + 1) + 40 * (k is None)
            penalidade += 8 * (trecho[-1]["p"] in LIGACOES) + 6 * (sum(bool(w.get("chave")) for w in trecho) > 1)
            if k is not None:
                penalidade += 2 * (len(trecho) - k - 1)
            opcoes.append((penalidade + custo[j], j))
        custo[i], fim[i] = min(opcoes)
    i = 0
    while i < n:
        yield grupo[i:fim[i]]
        i = fim[i]


def blocos(pal, cfg, duracao):
    c = cfg["cinetica"]
    limite = int(c["max_palavras"])
    if limite < 1:
        raise ValueError("max_palavras deve ser positivo")
    quebras = c.get("quebras", [])
    grupos = []
    atual = []
    for w in ld.marcar_chaves(ld.completar_tempos(pal), cfg):
        if w["i"] >= duracao:
            break
        original = w["p"].strip()
        w["p"] = limpar(original)
        if not w["p"]:
            continue
        if atual and (any(atual[-1]["i"] < q <= w["i"] for q in quebras) or atual[-1].get("g") != w.get("g")
                      or w["i"] - atual[-1]["f"] > .38):
            grupos.extend(_dividir(atual, limite))
            atual = []
        atual.append(w)
        if original.endswith((".", "!", "?", ";", ":")) or (original.endswith(",") and destaque(atual) is not None):
            grupos.extend(_dividir(atual, limite))
            atual = []
    grupos.extend(_dividir(atual, limite))
    saida = []
    for i, grupo in enumerate(grupos):
        prox = grupos[i+1][0]["i"] if i+1 < len(grupos) else duracao
        fim = min(prox, duracao, max(grupo[-1]["f"] + .16, grupo[-1]["i"] + .24))
        if fim > grupo[0]["i"]:
            saida.append(dict(i=grupo[0]["i"], f=fim, palavras=grupo, chave=destaque(grupo)))
    return saida


@dataclass
class Camada:
    imagem: Image.Image
    x: int
    y: int
    inicio: float
    principal: bool
    duracao: float = .175


def _mascara(texto, tamanho, tracking):
    fonte = ld._fonte_pil(FONTE, tamanho)
    passos = [fonte.getlength(l) + tamanho * tracking for l in texto]
    img = Image.new("L", (math.ceil(sum(passos)) + tamanho, 2 * tamanho))
    desenho = ImageDraw.Draw(img)
    x = tamanho / 3
    for letra, passo in zip(texto, passos):
        desenho.text((round(x), 0), letra, font=fonte, fill=255)
        x += passo
    caixa = img.getbbox()
    if not caixa:
        raise ValueError(f"Texto sem glifos visíveis: {texto!r}")
    recorte = img.crop(caixa)
    recorte.info["baseline"] = fonte.getmetrics()[0] - caixa[1]
    return recorte


def _gradiente(mascara, cores):
    w, h = mascara.size
    paleta = np.array([ImageColor.getrgb(c) for c in cores])
    x = np.linspace(0, 1, w)[None, :]
    y = np.linspace(0, 1, h)[:, None]
    t = .86*x + .14*y + .065*np.sin(8*x + 4*y)
    rgb = np.stack([np.interp(t, np.linspace(0, 1, len(c)), c) for c in paleta.T], axis=-1)
    img = Image.fromarray(rgb.astype("uint8"))
    img.putalpha(mascara)
    return img


def _apoio(mascara, margem):
    img = Image.new("RGBA", (mascara.width + 2*margem, mascara.height + 2*margem))
    img.paste((0, 0, 0, 110), (margem, margem + margem//4), mascara)
    img = img.filter(ImageFilter.GaussianBlur(margem / 3))
    letras = Image.new("RGBA", mascara.size, "white")
    letras.putalpha(mascara)
    img.alpha_composite(letras, (margem, margem))
    return img


def _encaixe(principal, apoios, acima, pt):
    """Distância entre os contornos por coluna, ignorando os vazios das letras."""
    tinta = np.asarray(principal.imagem.getchannel("A")) > 96
    borda = (principal.y + tinta.argmax(0) if acima else
             principal.y + tinta.shape[0] - tinta[::-1].argmax(0))
    livres = []
    for mascara, x, y in apoios:
        a = max(x, principal.x)
        b = min(x + mascara.width, principal.x + tinta.shape[1])
        if a >= b:
            continue
        cols = slice(a-principal.x, b-principal.x)
        apoio = np.asarray(mascara)[:, a-x:b-x] > 96
        validas = apoio.any(0) & tinta[:, cols].any(0)
        dist = (borda[cols] - (y + mascara.height - apoio[::-1].argmax(0)) if acima else
                y + apoio.argmax(0) - borda[cols])
        if validas.any():
            livres.append(dist[validas].min())
    passo = min(round(.45*pt), min(livres, default=0) + round(.055*pt))
    return int(passo if acima else -passo)


def compor(bloco, indice, W, H, c):
    """Cria uma camada por palavra. Coordenadas se referem à tinta visível."""
    ps, k = bloco["palavras"], bloco["chave"]
    pos = c["posicoes"][indice % len(c["posicoes"])]
    y = round(H * c["centros"][pos])
    cor = c["familias"][indice % len(c["familias"])]
    tracking = c["tracking"]
    camadas = []
    x0, x1, topo, base = int(.08*W), int(.92*W), y, y
    tam = .26 * W
    if k is not None:
        palavra = ps[k]["p"]
        teste = _mascara(palavra, 120, tracking)
        alvo = W * c["largura"] * c["variacao"][indice % len(c["variacao"])]
        tam = min(120 * alvo / teste.width, .62*W, .36*H)
        mask = _mascara(palavra, max(8, round(tam)), tracking)
        img = _gradiente(mask, c["gradientes"][cor])
        x0 = round((W - img.width) / 2 + W * (.032 if indice % 2 else -.032))
        if img.width <= W:
            x0 = max(0, min(x0, W - img.width))
        x1 = x0 + img.width
        topo = y - img.height//2
        base = topo + img.height
        camadas.append(Camada(img, x0, topo, ps[k]["i"], True))
    linhas = [(ps[:k], True), (ps[k+1:], False)] if k is not None else [(ps, True)]
    margem = max(2, round(.012*W))
    for linha, acima in linhas:
        if not linha:
            continue
        txt = [w["p"] for w in linha]
        letras = c.get("tracking_apoio", -.012)
        intervalo = c.get("espaco_apoio", .26)
        largura = sum(_mascara(p, 100, letras).width for p in txt) + 100*intervalo*(len(txt)-1)
        pt = max(8, round(min(.145*W, max(.095*W, tam*.53), .88*W*100/largura, .18*H)))
        masks = [_mascara(p, pt, letras) for p in txt]
        espaco = round(pt * intervalo)
        total = sum(m.width for m in masks) + espaco*(len(masks)-1)
        x = x0 if (indice % 2 == 0) == acima else x1 - total
        x = max(round(.025*W), min(x, round(.975*W)-total))
        apoios = []
        for mask in masks:
            yy = (topo if acima else base + round(.75*pt)) - mask.info["baseline"]
            apoios.append((mask, x, yy))
            x += mask.width + espaco
        ajuste = _encaixe(camadas[0], apoios, acima, pt) if k is not None else 0
        for w, (mask, x, yy) in zip(linha, apoios):
            camadas.append(Camada(_apoio(mask, margem), x-margem, yy+ajuste-margem, w["i"], False))
    # Evita cortar o apoio no topo. A linha central pode ter um limite por cena.
    minimo = round(H * c.get("limite_superior", {}).get(pos, .025))
    deslocamento = max(0, minimo - min(l.y for l in camadas))
    deslocamento = min(deslocamento, H - max(l.y + l.imagem.height for l in camadas))
    for l in camadas:
        l.y += deslocamento
        l.duracao = max(.01, min(c["entrada_ms"]/1000, (bloco["f"]-l.inicio)*.65))
    if bloco.get("rostos"):
        _afastar(camadas, bloco["rostos"], W, H, c)
    return camadas


def medir_rostos(video, W, H, fps, duracao, inicio=0):
    """Lê a montagem já enquadrada. Faixas verticais por quadro, com folga para cabelo e queixo."""
    from .analyzer import _faces
    escala = min(1, 640/max(W, H))
    w, h = round(W*escala), round(H*escala)
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-ss", str(inicio), "-t", str(duracao),
           "-i", str(video), "-vf", f"fps={fps},scale={w}:{h}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    faixas = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while dados := proc.stdout.read(w*h*3):
            img = np.frombuffer(dados, np.uint8).reshape(h, w, 3)
            faixas.append([(max(0, round((y-.23*alt)*H)), min(H, round((y+1.12*alt)*H)))
                           for _, y, _, alt, _ in _faces(img)])
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, cmd)
    return faixas


def _transformacao(camada, p, W, H, c):
    # O apoio cresce menos para preservar os espaços durante o pop.
    pop = c["pop"] if camada.principal else min(.025, c["pop"])
    escala = 1 + pop * (math.sin(math.pi*p) - 2.5*(1-p)**3)
    sprite = camada.imagem
    w, h = max(1, round(sprite.width*escala)), max(1, round(sprite.height*escala))
    x = camada.x + (sprite.width-w)//2
    y = camada.y + (sprite.height-h)//2
    if camada.principal and camada.x < W*.05:
        x -= round(W*.28*(1-p)**3)
    else:
        y += round(H*(.065 if camada.principal else .025)*(1-p)**3)
    return x, y, w, h


def _afastar(camadas, rostos, W, H, c):
    """Um deslocamento por bloco, incluindo o percurso da entrada e todas as faces."""
    percurso = [_transformacao(l, p/20, W, H, c) for l in camadas for p in range(21)]
    topo = min(y for _, y, _, _ in percurso)
    base = max(y+h for _, y, _, h in percurso)
    if not any(topo < b and base > a for a, b in rostos):
        return
    margem = round(.01*H)
    minimo, maximo = margem-topo, H-margem-base
    if minimo > maximo:
        return
    # Se não houver um vão livre, minimizar a interseção mantendo o cartaz inteiro.
    candidatos = {min(maximo, max(minimo, dy)) for dy in
                  [0, minimo, maximo] + [v for a, b in rostos for v in (a-base, b-topo)]}
    def custo(dy):
        coberto = sum(max(0, min(base+dy, b)-max(topo+dy, a)) for a,b in rostos)
        return coberto, abs(dy)
    delta = min(candidatos, key=custo)
    for camada in camadas:
        camada.y += delta


def quadro(camadas, t, W, H, c):
    img = Image.new("RGBA", (W, H))
    for camada in camadas:
        if t < camada.inicio:
            continue
        sprite = camada.imagem
        p = min(1., (t - camada.inicio) / camada.duracao)
        if p < 1:
            x, y, w, h = _transformacao(camada, p, W, H, c)
            sprite = sprite.resize((w, h), Image.Resampling.BICUBIC)
            # O borrão acompanha apenas o deslocamento inicial. Filtrar com alfa pré-multiplicado.
            raio = W * c.get("blur_entrada", 0) * (1-p)**3
            if camada.principal and raio > .4:
                sprite = sprite.convert("RGBa").filter(ImageFilter.BoxBlur(float(raio))).convert("RGBA")
        else:
            x, y = camada.x, camada.y
        img.alpha_composite(sprite, (x,y))
    return img


def gerar(pal, W, H, cfg, video: Path, srt: Path, duracao, fps):
    """Uma faixa ARGB lossless com alfa, independente do número de palavras."""
    bs = blocos(pal, cfg, duracao)
    c = cfg["cinetica"]
    if not c["posicoes"] or not c["familias"] or not c["variacao"]:
        raise ValueError("Configure posicoes, familias e variacao no preset cinético")
    if not all(c["gradientes"].get(f) for f in c["familias"]):
        raise ValueError("Família de gradiente sem cores")
    faixas = cfg.get("_rostos_cinetica", [])
    linhas = []
    for n, b in enumerate(bs, 1):
        b["rostos"] = [r for quadro in faixas[int(b["i"]*fps):math.ceil(b["f"]*fps)] for r in quadro]
        texto = " ".join(w["p"] for w in b["palavras"])
        linhas.append(f"{n}\n{_ts_srt(b['i'])} --> {_ts_srt(b['f'])}\n{texto}\n")
    srt.write_text("\n".join(linhas), encoding="utf8")
    if not bs:
        return 0
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-n", "-f", "rawvideo", "-pix_fmt", "rgba",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-c:v", "qtrle", "-pix_fmt", "argb", str(video)]
    vazio = bytes(W*H*4)
    instante = 0
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for i, b in enumerate(bs):
            camadas = compor(b, i, W, H, c)
            estavel = None
            fim_movimento = max(l.inicio + l.duracao for l in camadas)
            while instante < math.ceil(b["f"] * fps):
                t = instante / fps
                if t < b["i"]:
                    buf = vazio
                elif estavel is not None:
                    buf = estavel
                else:
                    buf = quadro(camadas, t, W, H, c).tobytes()
                    if t >= fim_movimento:
                        estavel = buf
                proc.stdin.write(buf)
                instante += 1
        proc.stdin.close()
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, cmd)
    return len(bs)
