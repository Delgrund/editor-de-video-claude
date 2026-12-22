---
name: preferencias-de-edicao
description: Registra e aplica as preferencias de edicao do usuario (gerais, por genero ou por cliente) a partir de correcoes e feedback, como "gostei mais quente", "cortes mais lentos no casamento", "o cliente X nao quer legenda". Use sempre que o usuario corrigir ou comentar uma edicao, ou pedir para lembrar um estilo.
argument-hint: <correcao ou preferencia em linguagem natural>
---

# Preferencias de edicao (aprendizado persistente)

Camadas (a ultima vence): codigo `editor/prefs.py:PADRAO` < `config/preferencias_gerais.yaml`
< `config/perfis/<genero>.yaml` < `config/clientes/<cliente>.yaml` < briefing do projeto.

## Como registrar
1. Decida o **escopo**: vale para tudo (`geral`), para um genero (`perfil:casamento`) ou so para um cliente
   (`cliente:<slug>`). Na duvida entre geral e especifico, pergunte. Exigencia de cliente nunca vai para `geral`.
2. Traduza o feedback em chave/valor. Exemplos:
   | feedback | escopo | chave | valor |
   |---|---|---|---|
   | "cortes mais lentos nos casamentos" | perfil:casamento | ritmo.plano_medio | 4.0 |
   | "cor mais quente na gastronomia" | perfil:gastronomia | cor.alvo_rg | 1.05 |
   | "menos saturado" | geral | cor.intensidade | 0.7 |
   | "musica mais baixa sob a voz" | geral | audio.ducking_reducao_db | 16 |
   | "legenda em maiusculas" | geral | legendas.maiusculas | true |
   | "cliente X: logo no canto superior" | cliente:x | graficos.logo_posicao | sup_dir |
   | "Whisper erra 'Rizzoto'" | cliente:x | legendas.glossario | {"rizoto": "Rizzoto"} |
3. Grave:
   `.venv\Scripts\python.exe -m editor preferencia --escopo <escopo> --chave <chave> --valor "<valor>" --motivo "<frase do usuario>"`
   (cria o arquivo do cliente se nao existir; tudo fica logado em `config/historico_correcoes.md`).
4. Para aplicar ao projeto atual, gere **nova versao** (planejar + renderizar). Nunca altere uma versao
   aprovada (`aprovacoes.json`); o sistema bloqueia.
5. Chaves disponiveis: veja `PADRAO` em `editor/prefs.py`.
