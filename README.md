# Editor de Vídeo com Claude Code

Sistema local de pós-produção para Windows: recebe uma pasta de material bruto e um briefing e entrega o
vídeo renderizado (MP4 em 9:16, 16:9 e 1:1, legendas SRT, stems de áudio e projeto FCPXML), com controle de
qualidade automático. A análise, a transcrição e o render rodam no seu computador; o material não é enviado
a serviços externos pelo editor. (O Claude Code, que você usa para comandar, envia à Anthropic o que ele lê,
como as folhas de contato e as transcrições.)

## O que faz

- Cataloga e analisa o material (foco, exposição, cor, ruído, tremor, rostos, áudio, duplicatas)
- Seleciona as melhores tomadas e monta no ritmo da música
- Trata cor (inclusive HDR para SDR) e voz, faz ducking e ajusta o loudness
- Legenda com Whisper local, inclusive legendas dinâmicas
- Títulos, nome na tela, cartela final, zona segura do Reels
- Limpa falas (silêncios, hesitações, retomadas), corta vídeo longo em reels, escolhe a melhor tomada
- Sincroniza câmeras e gravador pelo som
- Copia o ritmo e a cor de um vídeo de referência

## Antes de tudo: Python, FFmpeg e Node.js

O editor não funciona sem estes programas no seu PC. Eles não vêm no repositório: o `instalar.bat` baixa o que
faltar (pelo `winget`), ou você pode instalar antes, pela página oficial:

| Programa | Para quê | Onde baixar |
|---|---|---|
| Python 3.14 | o editor inteiro | [python.org](https://www.python.org/downloads/) |
| FFmpeg | cortar, renderizar e exportar | [ffmpeg.org](https://ffmpeg.org/download.html) |
| Node.js (LTS) | motion design (Remotion e HyperFrames) | [nodejs.org](https://nodejs.org/) |

## Requisitos

- Windows 10 ou 11 de 64 bits, com `winget` (vem no "Instalador de Aplicativo" da Microsoft Store)
- Internet na instalação; cerca de 4 GB livres (8 GB com `-Completo -ComOuvir`)
- 8 GB de RAM ou mais (16 GB recomendado)
- [Claude Code](https://claude.com/claude-code) com uma conta Claude, para usar as skills
- GPU AMD é opcional (prévia mais rápida); sem ela, a prévia usa a CPU

## Instalação, do zero à primeira edição

1. **Baixe o projeto.** No GitHub, botão **Code > Download ZIP**, e extraia numa pasta de caminho curto e
   sem acentos, por exemplo `C:\editor-de-video`. (Com git: `git clone` para a mesma pasta.)
2. **Instale o Claude Code** seguindo [a página oficial](https://claude.com/claude-code) e faça login.
3. **Rode o instalador:** dois cliques em `instalar.bat`. Ele verifica ou instala Python 3.14, FFmpeg,
   Node.js, yt-dlp e Chrome; cria a `.venv`; baixa bibliotecas, modelos de IA e skills oficiais; instala as
   fontes das legendas; roda o diagnóstico e os testes. O Windows pode pedir confirmação nas instalações.
   Opções: `instalar.bat -Completo` (Whisper medium), `-ComOuvir` (análise de áudio da skill earshot),
   `-SemExtras` (só o editor em Python), `-SemTestes`.
4. **Abra a pasta no Claude Code** e separe o material bruto numa pasta.
5. **Edite:**

   ```
   /editar-video C:\videos\meu-material  gastronomia, 30s, 9:16, título "Novo cardápio"
   ```

Os projetos vão para `%USERPROFILE%\Videos\Edicao_Projetos`. Para mudar, defina `workspace` em
`config/preferencias_gerais.yaml` (use caminho sem acentos). Os originais nunca são alterados.

## Comandos principais

No terminal, a partir da pasta do projeto, sempre com o prefixo `.venv\Scripts\python.exe -m`:

| Comando | O que faz |
|---|---|
| `editor diagnostico` | verifica FFmpeg, GPU, modelos e perfis |
| `editor editar --entrada <pasta> [--genero --formato --duracao --musica]` | edição completa |
| `editor analisar --entrada <pasta> --projeto <nome>` | só catálogo, análise e folhas de contato |
| `editor planejar --projeto <nome>` / `editor renderizar --projeto <nome>` | refaz o plano / renderiza nova versão |
| `editor limpar-fala --entrada <video>` | tira silêncios, hesitações e retomadas |
| `editor cortes --entrada <video longo>` | propõe reels a partir de um vídeo longo |
| `editor melhor-tomada --entrada <video>` | melhor tomada de cada frase |
| `editor sincronizar --referencia <a> --outros <b>` | alinha câmeras e gravador |
| `editor copiar-edicao --entrada <pasta> --referencia <video>` | copia o ritmo e a cor de uma referência |
| `editor qc --video <mp4>` | controle de qualidade |
| `editor publicar --video <mp4>` | capas e pacote de publicação |
| `editor aprovar --projeto <nome> --versao v001` | trava uma versão aprovada |
| `editor capcut --projeto <nome>` | rascunho editável no CapCut (instalado à parte) |

Testes: `.venv\Scripts\python.exe -m pytest tests -v`

## Gêneros e preferências

Perfis em `config/perfis/`: aniversário, autoral, casamento, comercial, gastronomia e reels.
Ordem (a última vence): código < `config/preferencias_gerais.yaml` < perfil < cliente < briefing.
Para um cliente, copie `config/clientes/_modelo.yaml`. Suas configurações e clientes ficam fora do git.

## Skills incluídas

**Do editor:** `editar-video`, `analisar-material`, `preferencias-de-edicao`.

**De terceiros, no repositório:** `editing-videos`, `pixel2motion`, `remotion-motion-graphics`, `motion-designer`,
`motionmaxxing`, `watch`, `cinematic-film`, `earshot`, `real-sound`, `talking-head-b-roll`, `lower-thirds`,
`gsap-core`, `gsap-timeline`, `gsap-plugins`.

**Baixadas pelo instalador (HeyGen):** `hyperframes`, `hyperframes-cli`, `hyperframes-registry`, `media-use`,
`reverse-any-video`, `style-sampling`. Algumas pedem para registrar uso ou oferecem serviços em nuvem; com
material de cliente, não use os recursos de nuvem.

Alguns recursos opcionais de skills usam serviços externos (ElevenLabs, Gemini, bancos de som). Nenhum é
necessário para o editor.

## Arquitetura

| Módulo | Papel |
|---|---|
| `analyzer.py` | catálogo, proxies, cenas, métricas, rostos, folhas de contato |
| `selector.py` / `planner.py` | escolha das tomadas e montagem (EDL em JSON) |
| `audio_tools.py` | batidas, voz, Whisper |
| `color.py` / `graphics.py` | cor e gráficos |
| `subtitles.py` / `legenda_dinamica.py` | legendas |
| `render.py` / `qc.py` / `fcpxml.py` | render, controle de qualidade, exportação |

Legendas: [dinâmicas](docs/legendas-dinamicas.md) e [preset creme](docs/preset-legenda-creme.md).

Opcional: a legenda cinética com gradiente `cinetica-gradiente-v1` (palavra de destaque gigante, sempre na frente
da pessoa). Não é o padrão: peça pelo nome ou ponha `preset: cinetica-gradiente-v1` em `legendas`. Detalhes no
[guia da legenda cinética](docs/legenda-cinetica.md).

## Limitações

- A seleção automática mede qualidade técnica, não emoção. Revise o resultado.
- O recorte que segue a pessoa acompanha rostos; não sabe quem está falando.
- Margens da zona segura do Reels são aproximadas.
- FCPXML é gerado, mas não foi validado em Resolve ou Final Cut.
- Use apenas músicas que você tem direito de usar.

## Licença

Código do editor: [MIT](LICENSE). Terceiros: [docs/terceiros.md](docs/terceiros.md).

## Motion design

O pacote traz o conjunto de motion: letreiros, lower thirds, logos, colagem, animacao desenhada, documentario
narrado e Reels de storytelling, com uma base Remotion em `tools/remotion` e o HyperFrames. O guia de qual
skill usar esta em [docs/motion-design.md](docs/motion-design.md). O `onetake`, baixado pelo instalador, e
so para uso nao comercial.
