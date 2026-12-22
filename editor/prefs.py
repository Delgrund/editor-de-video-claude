"""Sistema de preferencias persistentes em camadas.

Ordem de prioridade (a ultima vence):
  PADRAO (codigo) < config/preferencias_gerais.yaml < config/perfis/<genero>.yaml
  < config/clientes/<cliente>.yaml < briefing/linha de comando
"""
from __future__ import annotations

import copy
import datetime as dt
from pathlib import Path

import yaml

from .common import ROOT

CONFIG = ROOT / "config"

PADRAO: dict = {
    "workspace": str(Path.home() / "Videos" / "Edicao_Projetos"),
    "idioma": "pt",
    "formato": ["9:16"],
    "fps": 30,
    "duracao": 30,
    "ritmo": {"plano_medio": 2.0, "plano_min": 0.8, "plano_max": 5.0, "abertura_rapida": True,
              "batidas_por_corte": "auto", "variacao": 0.25},
    "selecao": {"peso_rostos": 0.15, "peso_movimento": 0.10, "peso_cor": 0.05, "evitar_mesma_fonte_seguida": True,
                "limiar_duplicata": 0.93, "ordem": "variedade", "max_usos_por_tomada": 1},
    "estabilizacao": {"auto": True, "suavizacao": 30, "zoom": 0},
    # zoom em fala (editor/zoom.py): emendas = disfarca o pulo dos cortes do limpar-fala trocando o enquadramento
    "zoom": {"emendas": True, "fechado": 1.15, "lento": 0.08, "lento_por_s": 0.02, "plano_min": 6.0, "salto_min": 6.0,
             "peso_meio_frase": 0.6},
    # o que a interface do Reels cobre, em fracao do quadro 9:16 (editor/zona.py). Anuncio: base 0.35
    "zona_segura": {"ativo": True, "topo": 0.13, "base": 0.22, "lado": 0.06, "direita": 0.13, "direita_desde": 0.45},
    # recorte que acompanha o rosto (editor/seguir.py): zona = quanto a pessoa anda antes de o quadro se mexer
    "seguir": {"zona": 0.14, "suave": 0.45, "min_rosto": 0.35},
    "camera_lenta": {"auto": True, "fator": 0.5, "fps_min_origem": 50, "proporcao": 0.3},
    "cor": {"auto_wb": True, "forca_wb": 0.6, "alvo_rg": 1.0, "alvo_bg": 1.0, "auto_exposicao": True,
            "luma_alvo": 0.46, "uniformizar": 0.5, "preset": "neutro", "intensidade": 1.0, "lut": None,
            "reducao_ruido": "auto", "nitidez": 0.0, "hdr_tonemap": "auto"},
    "audio": {"lufs": -14.0, "true_peak": -1.5, "musica_db": -8.0, "ambiente_db": -16.0, "voz_db": 0.0,
              "ducking": True, "ducking_reducao_db": 12.0, "reducao_ruido_voz": "leve",
              "micro_fade_ms": 25, "fade_musica_fim": 2.0, "audio_clipes": "ambiente"},
    "transicoes": {"padrao": "corte", "entre_secoes": "corte", "duracao": 0.5, "abrir_do_preto": False,
                   "fechar_no_preto": True, "duracao_fade_final": 0.8},
    "legendas": {"ativo": "auto", "modelo_whisper": "small", "estilo": "auto", "fonte": "Segoe UI Semibold",
                 "palavra_ativa": False, "max_palavras": 4, "maiusculas": False, "glossario": {}},
    "graficos": {"fonte_titulo": "segoeuib.ttf", "fonte_texto": "segoeui.ttf", "cor_primaria": "#FFFFFF",
                 "cor_destaque": "#E8C27A", "sombra": True, "animacao": "fade_subida",
                 "logo_posicao": "inf_dir", "logo_largura": 0.16, "logo_opacidade": 0.9,
                 "marca_dagua": False, "cartela_final": True, "titulo_inicio": True},
    "exportacao": {"codec": "h264", "crf": 17, "preset": "slow", "audio_kbps": 320, "master_prores": False,
                   "encoder_previa": "h264_amf", "fcpxml": True, "srt": True, "stems": True},
    "qc": {"tolerancia_duracao": 0.15, "tolerancia_lufs": 1.0, "max_desvio_av_ms": 45,
           "variacao_ritmo_min": 0.15},
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _yaml(p: Path) -> dict:
    if not p.exists():
        return {}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def perfis_disponiveis() -> list[str]:
    return sorted(p.stem for p in (CONFIG / "perfis").glob("*.yaml"))


def carregar(genero: str | None = None, cliente: str | None = None, extra: dict | None = None) -> dict:
    cfg = _merge(PADRAO, _yaml(CONFIG / "preferencias_gerais.yaml"))
    camadas = ["padrao", "preferencias_gerais"]
    if genero:
        p = CONFIG / "perfis" / f"{genero}.yaml"
        if not p.exists():
            raise FileNotFoundError(f"Perfil '{genero}' nao existe. Disponiveis: {perfis_disponiveis()}")
        cfg = _merge(cfg, _yaml(p))
        camadas.append(f"perfil:{genero}")
    if cliente:
        p = CONFIG / "clientes" / f"{cliente}.yaml"
        if p.exists():
            cfg = _merge(cfg, _yaml(p))
            camadas.append(f"cliente:{cliente}")
    nome_preset = ((extra or {}).get("legendas") or {}).get("preset") or (cfg.get("legendas") or {}).get("preset")
    if nome_preset:  # preset de legenda: vale por cima de perfil/cliente, e o projeto (extra) ainda vence
        cfg = _merge(cfg, _yaml(CONFIG / "presets" / f"{nome_preset}.yaml"))
        camadas.append(f"preset:{nome_preset}")
    if extra:
        cfg = _merge(cfg, extra)
        camadas.append("projeto")
    cfg["_camadas"] = camadas
    cfg["_genero"] = genero
    cfg["_cliente"] = cliente
    return cfg


def _arquivo_escopo(escopo: str) -> Path:
    if escopo == "geral":
        return CONFIG / "preferencias_gerais.yaml"
    tipo, _, nome = escopo.partition(":")
    if tipo == "perfil" and nome:
        return CONFIG / "perfis" / f"{nome}.yaml"
    if tipo == "cliente" and nome:
        return CONFIG / "clientes" / f"{nome}.yaml"
    raise ValueError("Escopo deve ser 'geral', 'perfil:<nome>' ou 'cliente:<slug>'")


def definir(escopo: str, chave: str, valor_txt: str, motivo: str = "") -> dict:
    """Grava uma preferencia (ex.: chave='cor.preset', valor='casamento') e registra no historico."""
    arq = _arquivo_escopo(escopo)
    data = _yaml(arq)
    valor = yaml.safe_load(valor_txt) if isinstance(valor_txt, str) else valor_txt
    cur = data
    partes = chave.split(".")
    for p in partes[:-1]:
        cur = cur.setdefault(p, {})
    antigo = cur.get(partes[-1])
    cur[partes[-1]] = valor
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    hist = CONFIG / "historico_correcoes.md"
    with hist.open("a", encoding="utf-8") as f:
        f.write(f"- {dt.datetime.now():%Y-%m-%d %H:%M} | {escopo} | `{chave}`: {antigo!r} -> {valor!r}"
                f"{' | ' + motivo if motivo else ''}\n")
    return {"arquivo": str(arq), "chave": chave, "antes": antigo, "depois": valor}
