---
name: editar-video
description: Edita videos reais do comeco ao fim (catalogo, analise, selecao das melhores tomadas, montagem no ritmo da musica, cor, audio, legendas, graficos, render, QC e entrega em 9:16/16:9/1:1). Use quando o usuario pedir para editar, montar, cortar ou finalizar um video, reels, filme de casamento, video de gastronomia, aniversario/evento ou comercial a partir de uma pasta de arquivos brutos.
argument-hint: <pasta dos arquivos> [briefing em texto ou arquivo .yaml] [formato 9:16,16:9,1:1] [duracao em s]
---

# /editar-video — diretor de pos-producao

Voce coordena o editor local em `editor/` (Python + FFmpeg). Tudo roda no PC do usuario; **nada de material
de cliente sai da maquina** e **os originais nunca sao alterados** (o sistema recusa escrever na pasta de entrada).

Python: sempre `.venv\Scripts\python.exe` na raiz do projeto.
Projetos ficam em `%USERPROFILE%\Videos\Edicao_Projetos\<projeto>` (chave `workspace` da configuracao).

Argumentos recebidos: `$ARGUMENTS`

## Fluxo obrigatorio

0. **Ler a memoria antes de planejar.** `observacoes` de `config/preferencias_gerais.yaml` E de `config/clientes/<cliente>.yaml`
   (o codigo nao le esse campo, e ao carregar um substitui o outro), mais o `memoria.md` dos projetos anteriores do cliente ou do genero.
   Ao entregar ou receber correcao, atualizar o `memoria.md` do projeto: pedido, motivo dito, versao; inferencia vai marcada como inferencia.
1. **Entender o pedido.** Extraia de `$ARGUMENTS` (e pergunte so o que faltar e for essencial): pasta de entrada,
   genero (`gastronomia`, `casamento`, `aniversario`, `comercial`, `reels`, `autoral`), cliente, formatos,
   duracao, musica, titulo/subtitulo, CTA, nomes para lower thirds.
2. **Escrever o briefing** em `%USERPROFILE%\Videos\Edicao_Projetos\_briefings\<slug>.yaml` (modelo abaixo).
3. **Analisar sem renderizar:**
   `.venv\Scripts\python.exe -m editor editar --entrada "<pasta>" --briefing "<briefing.yaml>" --somente-plano`
4. **Revisao visual (sua parte criativa):** abra com Read as imagens `01_analise\folhas\folha_*.jpg` do projeto.
   Cada miniatura tem id da tomada, tempo, nota automatica e problemas detectados. Identifique:
   gancho de abertura, momentos-chave (pessoas importantes, emocao, detalhes do produto/prato), plano final,
   tomadas a excluir (desfoque real, bastidor, repeticao, gente de olho fechado, conteudo constrangedor).
   **Reel/short/anuncio curto:** antes de fechar as anotacoes, siga `references/reels-primeiros-3-segundos.md`
   (promessa e onde ela se paga, TRES aberturas comparadas, funciona mudo) e registre a escolha no briefing.
   Se houver fala relevante, transcreva os candidatos (ver "Transcrever um clipe").
   Grave `01_analise\anotacoes.json`:
   ```json
   {"m008_s01": {"nota": 10, "gancho": true, "obrigatorio": true, "momento": "decoracao", "texto": "..."},
    "m030_s01": {"nota": 10, "final": true, "obrigatorio": true},
    "m010_s02": {"excluir": true, "texto": "desfocado"},
    "m025_s04": {"nota": 7, "audio": "mudo"},
    "m012_s01": {"audio": "voz"}}
   ```
   `audio`: `mudo` | `ambiente` | `voz` (voz = depoimento: recebe tratamento de voz, faz ducking na musica e gera legenda).
5. **Replanejar e renderizar:**
   `.venv\Scripts\python.exe -m editor planejar --projeto <slug>` e confira `02_plano\edl_atual.json`
   (ordem, duracoes, velocidade, audio de cada clipe). Ajuste a EDL a mao se precisar e entao:
   `.venv\Scripts\python.exe -m editor renderizar --projeto <slug>` (adicione `--rapido` para previa via GPU AMD).
   Ou, sem revisao intermediaria, rode o passo 3 sem `--somente-plano`.
6. **Inspecionar o resultado.** Leia o JSON final (QC por formato) e abra com Read a folha
   `04_entrega\*_qc_folha.jpg` e as tiras das emendas `*_qc_emendas_NN.jpg` (3 quadros de cada lado de cada corte;
   a linha vermelha e o corte). O QC acusa sozinho: quadro solto/preto/flash, legenda sobre a boca/queixo,
   legenda branca sobre fundo claro. Verifique enquadramento (rostos cortados?), cor coerente entre planos,
   titulos legiveis, legendas na area segura. Se a peca tem grafico, passe o checklist
   `references/graficos-sem-cara-de-ia.md` nos stills. Corrija (anotacoes/EDL/preferencias) e renderize nova versao
   — **nunca sobrescreva versoes**; cada render gera `vNNN` novo.
7. **Entregar:** informe caminhos de `04_entrega` (MP4 por formato, `.srt`, `.fcpxml`, pasta `_stems`),
   duracao, loudness medido, problemas do QC e o que ainda pede olho humano.

## Modelo de briefing (YAML)
```yaml
projeto: Nome do Projeto
genero: gastronomia            # perfil em config/perfis
cliente: restaurante_x         # opcional: config/clientes/restaurante_x.yaml
titulo: "Titulo na tela"       # opcional
subtitulo: "Linha de apoio"
titulo_inicio: 0.4             # s
duracao: 30
formatos: ["9:16", "16:9", "1:1"]
musica: C:\caminho\trilha.mp3  # licenciada; se ausente usa audio da pasta (papel=musica)
narracao: C:\caminho\locucao.wav  # opcional
narracao_inicio: 0.6
cta: "Reserve: @restaurante"   # texto da cartela final
lower_thirds: [{nome: "Chef Ana", cargo: "Chef executiva", inicio: 6, dur: 3.5}]
vocabulario: "nomes proprios para o Whisper acertar"
```

## Comandos uteis
- Diagnostico do ambiente: `.venv\Scripts\python.exe -m editor diagnostico`
- So outro formato da mesma EDL: `... renderizar --projeto <slug> --formato 1:1`
- QC de qualquer video: `... qc --video <mp4> --formato 9:16 --duracao 30`
- Transcrever um clipe: `.venv\Scripts\python.exe -c "from editor.audio_tools import transcrever; print(transcrever(r'<arquivo>'))"`
- Projeto editavel no CapCut (CapCut FECHADO): `... capcut --projeto <slug> [--versao vNNN] [--formato 9:16]`
  -> aparece na tela inicial do CapCut como `<projeto> 9x16 vNNN`
- Aprovar/travar versao: `... aprovar --projeto <slug> --versao v002`
- COPIAR A EDICAO de um video de referencia (usuario manda um Reel e diz "edita igual a esse"):
  `... copiar-edicao --entrada <pasta material> --referencia <video ref> [--musica <trilha licenciada>]`
  Mede cortes/dissolves/mergulhos, duracao dos planos (em batidas, se a ref corta na musica), perfil de cada plano
  (claro/escuro, parado/mexido) e a cor; escolhe a tomada certa para cada posicao, gera LUT de cor (forca 0,6,
  pretos/brancos e cores saturadas protegidos) e entrega MP4 + `_comparacao_referencia.mp4` (lado a lado).
  `--musica-da-referencia` so para previa/estudo (direitos). Receita reaproveitavel: `--receita receita.json`.
  NAO copia: textos/legendas, efeitos, velocidade, enquadramento. Sempre mostrar a comparacao ao usuario.
- Limpar uma fala/depoimento ANTES de montar (silencios, ruidos soltos, hesitacoes, retomadas):
  `... limpar-fala --entrada <video> --projeto <slug>` -> `03_render\limpeza\vNNN\` (MP4 limpo, relatorio.md,
  cortes.json, .fcpxml sobre o original, `revisao.html`). Sempre mostrar ao usuario as RETOMADAS e as PALAVRAS
  REPETIDAS do relatorio para conferir, e entregar o `revisao.html`: pagina local com a linha do tempo, os
  cortes clicaveis (toca o que saiu e a emenda) e o original x editado lado a lado.
  ZOOM NA FALA (automatico; desligado em casamento e gastronomia): troca entre aberto e
  fechado (ate 1,15x, rosto no mesmo ponto) nas emendas em que a imagem mais PULA, de preferencia em fim de frase e
  com pelo menos 6 s entre trocas (trocar mais que isso fica pesado). Corte o bastidor ANTES. `--sem-zoom` desliga.
  Zoom lento e decisao sua, lendo a transcricao: `--zoom-in 145` (enfase/emocao) ou `--zoom-out 160` (revelar o
  ambiente), em segundos do ORIGINAL; ocupa o plano inteiro. Poucos por video, so quando a fala pede.
  Na montagem: campo `"zoom": "in" | "out" | "fechado"` no clipe da EDL ou em anotacoes.json. Nunca passa do
  teto de nitidez (`zoom_maximo`): 1080p horizontal em 9:16 nao tem folga e o zoom e recusado com aviso.
  Conversa de bastidor (equipe falando) NAO e detectada: cortar a mao ou pelo .fcpxml.
- VIDEO LONGO -> REELS (entrevista, discurso, curso, podcast): `... cortes --entrada <video> [--projeto <slug>]` transcreve e
  grava `02_plano\cortes\` (frases.md, candidatos.json/.md). A nota automatica e so peneira: LER `frases.md`, reescrever
  `candidatos.json` com os melhores trechos (`"frases": [de, ate]`, 5 notas, `titulo`, `gancho_tela` curto, `motivo`) e MOSTRAR
  a lista ao usuario. So depois do ok dele: `... cortes --projeto <slug> --aprovar 1,3` (recorte que segue a pessoa,
  pausas enxutas, legenda; `--karaoke`, `--sem-seguir`, `--sem-enxugar`). Cada corte sai em `cortes\<NN_titulo>\04_entrega`.
- SEGUIR A PESSOA em qualquer montagem: `"seguir": true` no clipe da EDL ou em anotacoes.json (video horizontal virando 9:16).
  Sem isso, 16:9 em 9:16 continua com fundo desfocado. Segue rosto; NAO sabe quem esta falando.
- ROTEIRO GRAVADO VARIAS VEZES: `... melhor-tomada --entrada <video> --roteiro roteiro.txt` junta a melhor tomada de cada frase
  na ordem do roteiro (`03_render\tomadas\vNNN`, relatorio.md com todas as tomadas). Mostrar as NAO ENCONTRADAS e as trocas
  possiveis (`--trocar 3=2`, `5=0` tira). Pedir o roteiro: sem ele, conversa de bastidor e frase pela metade entram. Nao ve
  expressao nem olhar. Depois, `limpar-fala` no resultado.
- DUAS CAMERAS / GRAVADOR EXTERNO: `... sincronizar --referencia <a> --outros <b> <c> [--audio-de <wav>]` ->
  `03_render\sincronia\vNNN` (sincronia.json, copia de cada camera com o melhor som alinhado, previas lado a lado). Conferir a
  previa (palma, boca). Arquivo sem trecho em comum sai como nao sincronizado.
- ANTES DE POSTAR: `... publicar --video <mp4 final> [--ia voz musica video imagem]` -> capas, `capas_folha.jpg` e `publicacao.md`.
  Escrever nele as 2 opcoes de legenda do post. Se houver voz clonada ou imagem/video realista de IA, avisar do rotulo.
- ZONA SEGURA do Reels: o QC mede titulos, lower thirds, logo e legenda, e gera `_qc_zona_segura.jpg` (vermelho = coberto pelo
  app). Em video pronto (Remotion, CapCut) o texto queimado nao e medido: OLHAR a folha. Anuncio: `zona_segura.base: 0.35`.
- Registrar preferencia do usuario: use a skill `preferencias-de-edicao`.

## Padrao de qualidade (nao negociavel)
- Sem transicoes aleatorias: corte seco por padrao; dissolve so entre secoes/encerramento.
- Cor: correcoes discretas, pele natural, saturacao <= 1.10, sem nitidez artificial.
- Audio: -14 LUFS / -1.5 dBTP para redes; voz sempre inteligivel (ducking da musica).
- Legendas curtas, area segura (9:16 acima da UI do Instagram).
- Graficos sem cara de IA: checklist `references/graficos-sem-cara-de-ia.md` em toda peca com motion
- Reels: `references/reels-primeiros-3-segundos.md` (a promessa dos 3 primeiros segundos e onde ela se paga)
- Fim do audio: o fade final comeca DEPOIS da ultima palavra (automatico); se o render avisar que a palavra
  ficou colada no fim, deixe respiro na montagem
  (o briefing/marca do cliente vence o checklist).
- Respeite `config/clientes/<cliente>.yaml` acima das preferencias gerais.
- Nao envie arquivos de clientes a servicos externos sem autorizacao explicita.
- Musica: use somente trilhas que o usuario forneceu/licenciou.

## Motion design
Antes de qualquer peca animada, ler `docs/motion-design.md` (qual skill usar e a base Remotion em `tools/remotion`).
