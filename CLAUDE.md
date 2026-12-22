# Editor de video automatizado — regras para o Claude

Sistema de pos-producao local (gastronomia, casamentos, eventos, comerciais, reels, autoral).
Comando principal: `/editar-video` (skill em `.claude/skills/editar-video`).

## Regras
- Python: `.venv\Scripts\python.exe`. Nao instalar nada global sem autorizacao. Instalacao: `instalar.ps1`.
- **Originais sao intocaveis.** Projetos e renders vao para a pasta `workspace`
  (padrao `%USERPROFILE%\Videos\Edicao_Projetos`; use caminho sem acentos, exigencia do OpenCV).
- Nunca sobrescrever versoes; versoes aprovadas (`aprovacoes.json`) ficam travadas.
- Material de clientes nao sai da maquina (Whisper e analise sao locais). Servicos externos so com autorizacao.
- OpenCV nao abre caminhos com acentos: use os helpers (`_imwrite`, `_modelo_ascii`).
- Preferencias: `config/` (gerais < perfis < clientes). Feedback do usuario -> skill `preferencias-de-edicao`.
- Nao declarar funcionalidade pronta sem teste: `.venv\Scripts\python.exe -m pytest tests -v`.
- Skills de terceiros que chamam `python3` devem usar `.venv\Scripts\python.exe`.

## Mapa
`editor/analyzer.py` (analise) · `selector.py` (selecao) · `planner.py` (montagem/EDL) ·
`audio_tools.py` (beat sync, voz, Whisper) · `color.py` (cor) · `graphics.py` (motion graphics) ·
`subtitles.py` e `legenda_dinamica.py` (legendas) · `render.py` (render/mix/export) · `qc.py` (controle de qualidade) ·
`fcpxml.py` (projeto editavel) · `prefs.py` (preferencias) · `cli.py` (comandos). Detalhes em `README.md`.

## Motion design
Antes de qualquer peca animada, ler `docs/motion-design.md` (qual skill usar e a base Remotion em `tools/remotion`).
