---
name: analisar-material
description: Cataloga e analisa uma pasta de videos/fotos brutos (cenas, foco, exposicao, cor, ruido, movimento, rostos, audio, duplicatas) e gera folhas de contato e um ranking das melhores tomadas, sem editar nada. Use quando o usuario pedir para examinar, triar, selecionar as melhores tomadas ou avaliar a qualidade de material bruto.
argument-hint: <pasta> [genero]
---

# Analisar material bruto

1. Rode: `.venv\Scripts\python.exe -m editor analisar --entrada "<pasta>" --projeto <slug> [--genero <perfil>]`
   (na raiz do projeto).
2. Resultados em `%USERPROFILE%\Videos\Edicao_Projetos\<slug>\`:
   - `00_catalogo\catalogo.json` — arquivos, codecs, HDR, fps, rotacao, data de gravacao
   - `00_catalogo\analise\mNNN.json` — series por quadro (nitidez, luma, saturacao, movimento, rostos)
   - `01_analise\selecao.json` — tomadas ordenadas por nota, problemas e se sao utilizaveis
   - `01_analise\folhas\folha_*.jpg` — folhas de contato (abra com Read e avalie visualmente)
3. Problemas detectados automaticamente: `desfocado`, `subexposto`, `superexposto`, `tremido`, `curto`,
   `dominante_de_cor`, `ruido`, `repetido` (quase igual a outra tomada melhor).
   Atencao: `dominante_de_cor` costuma ser falso positivo em luz quente intencional (madeira, por do sol) — confira na imagem.
4. Ao relatar ao usuario: total de material, melhores tomadas (com o porque), o que e inutilizavel,
   momentos encontrados e lacunas de cobertura (ex.: faltou plano geral, faltou detalhe do prato).
5. Se o usuario quiser seguir para a edicao, grave `01_analise\anotacoes.json` (formato na skill `editar-video`).

Para falas: transcreva so os clipes candidatos com
`.venv\Scripts\python.exe -c "from editor.audio_tools import transcrever; print(transcrever(r'<arquivo>'))"`.
