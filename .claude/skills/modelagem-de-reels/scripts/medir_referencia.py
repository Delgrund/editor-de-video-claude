"""Calcula indicadores a partir de anotações temporais de uma referência."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import statistics


def numero(valor, campo):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ValueError(f'{campo} deve ser um número')
    if not math.isfinite(valor):
        raise ValueError(f'{campo} deve ser finito')
    return float(valor)


def texto(valor, campo):
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError(f'{campo} deve ter texto')
    return valor.strip()


def lista(dados, campo):
    itens = dados.get(campo, [])
    if not isinstance(itens, list) or any(not isinstance(item, dict) for item in itens):
        raise ValueError(f'{campo} deve ser uma lista de objetos')
    return itens


def medir(dados):
    if not isinstance(dados, dict):
        raise ValueError('A entrada deve ser um objeto JSON')
    duracao = numero(dados.get('duracao_s'), 'duracao_s')
    if duracao <= 0:
        raise ValueError('duracao_s deve ser positiva')
    metodo = texto(dados.get('metodo'), 'metodo')
    falas = lista(dados, 'falas')
    eventos = lista(dados, 'eventos')
    intervalos = []
    palavras = 0
    for fala in falas:
        inicio = numero(fala.get('inicio_s'), 'inicio_s')
        fim = numero(fala.get('fim_s'), 'fim_s')
        if not 0 <= inicio < fim <= duracao:
            raise ValueError('Intervalo de fala fora da duração ou invertido')
        conteudo = texto(fala.get('texto'), 'texto da fala')
        palavras += len(re.findall(r"\w+(?:['’]\w+)*", conteudo, re.UNICODE))
        intervalos.append((inicio, fim))

    unidos = []
    sobreposicoes = 0
    for inicio, fim in sorted(intervalos):
        if unidos and inicio < unidos[-1][1]:
            sobreposicoes += 1
        if unidos and inicio <= unidos[-1][1]:
            unidos[-1][1] = max(unidos[-1][1], fim)
        else:
            unidos.append([inicio, fim])
    cobertura = sum(fim - inicio for inicio, fim in unidos)
    lacunas = []
    cursor = 0.0
    for inicio, fim in unidos:
        if inicio > cursor:
            lacunas.append({'inicio_s': cursor, 'fim_s': inicio})
        cursor = fim
    if cursor < duracao:
        lacunas.append({'inicio_s': cursor, 'fim_s': duracao})

    pontos = []
    vistos = set()
    for evento in eventos:
        tempo = numero(evento.get('tempo_s'), 'tempo_s')
        tipo = texto(evento.get('tipo'), 'tipo do evento').casefold()
        if not 0 <= tempo < duracao:
            raise ValueError('Evento fora da duração do vídeo')
        chave = (tempo, tipo)
        if chave in vistos:
            raise ValueError('Consolide eventos da mesma categoria no mesmo instante')
        vistos.add(chave)
        pontos.append((tempo, tipo))
    contagens = Counter(tipo for _, tipo in pontos)
    cortes = sorted(tempo for tempo, tipo in pontos if tipo == 'corte' and tempo > 0)
    limites = [0.0, *cortes, duracao]
    tomadas = [fim - inicio for inicio, fim in zip(limites, limites[1:])]

    janelas = []
    for indice in range(math.ceil(duracao / 5)):
        inicio = indice * 5
        fim = min(inicio + 5, duracao)
        janelas.append({
            'inicio_s': inicio,
            'fim_s': fim,
            'inicios_de_fala': sum(inicio <= t < fim for t, _ in intervalos) if 'falas' in dados else None,
            'eventos': dict(Counter(tipo for t, tipo in pontos if inicio <= t < fim)) if 'eventos' in dados else None,
        })

    resultado = {
        'referencia': dados.get('referencia'),
        'metodo': metodo,
        'duracao_s': duracao,
        'fala': None,
        'eventos': None,
        'perfil_janelas_5s': janelas,
    }
    if 'falas' in dados:
        resultado['fala'] = {
            'palavras_anotadas': palavras,
            'palavras_por_minuto_video': round(palavras * 60 / duracao, 3),
            'cobertura_intervalos_s': round(cobertura, 6),
            'palavras_por_minuto_intervalos': round(palavras * 60 / cobertura, 3) if cobertura else None,
            'tempo_fora_intervalos_s': round(duracao - cobertura, 6),
            'lacunas': lacunas,
            'intervalos_sobrepostos': sobreposicoes,
        }
    if 'eventos' in dados:
        resultado['eventos'] = {
            'contagens_por_tipo': dict(sorted(contagens.items())),
            'por_minuto_por_tipo': {tipo: round(n * 60 / duracao, 3) for tipo, n in sorted(contagens.items())},
            'tomadas_por_cortes_anotados': len(tomadas),
            'duracao_media_tomada_s': round(statistics.mean(tomadas), 6),
            'duracao_mediana_tomada_s': round(statistics.median(tomadas), 6),
        }
    return resultado


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--entrada', required=True, type=Path)
    parser.add_argument('--saida', required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.entrada.resolve() == args.saida.resolve():
            raise ValueError('Entrada e saída devem ter caminhos diferentes')
        dados = json.loads(args.entrada.read_text(encoding='utf-8-sig'))
        resultado = medir(dados)
        serializado = json.dumps(resultado, ensure_ascii=False, indent=2, allow_nan=False)
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        args.saida.write_text(serializado + '\n', encoding='utf-8')
    except (ValueError, OSError) as error:
        parser.exit(2, f'Erro: {error}\n')


if __name__ == '__main__':
    main()
