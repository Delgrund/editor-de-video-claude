# Componentes de terceiros e licencas

Conferido em 22/12/2026.

## Skills que vao no repositorio (`.claude/skills/`)

Cada pasta traz o proprio `LICENSE` (e `NOTICE`, quando existe). Copiadas so as pastas das skills.

| Skill | Origem @ commit | Licenca |
|---|---|---|
| editing-videos | kmilo93sd/agent-video-editor @ 8e32c0a | MIT (sons e graficos: CC0, ver `library/LICENSES.md` e `graphics/LICENSES.md`) |
| pixel2motion | nolangz/pixel2motion @ e9faedb | MIT |
| remotion-motion-graphics | fernandokaraka/remotion-motion-graphics-skill @ 1fc2869 | MIT |
| motion-designer | hughminhphan/motion-kit @ 6173e5c | MIT |
| motionmaxxing | Tejashmakwana/motionmaxxing @ 8c8ec0f | Apache-2.0 (inclui three.js e opentype.js, MIT; fonte Inter, OFL) |
| watch | bradautomates/claude-video @ 03ceb42 | MIT |
| cinematic-film | Moh4696/cinematic-skill @ bf43556 | MIT (`scripts/tts_windows.py` e nosso) |
| earshot, real-sound | Leonxlnx/earshot @ 7a7f7c5 | MIT |
| talking-head-b-roll, lower-thirds | iart-ai/motion-skills @ eaa7341 | MIT (adaptadas para rodar sem servicos pagos) |
| gsap-core, gsap-timeline, gsap-plugins | greensock/gsap-skills @ aed9cfd | MIT (so documentacao) |

`references/graficos-sem-cara-de-ia.md` (skill editar-video) e adaptado de pbakaus/impeccable (Apache-2.0).

## Fontes (`config/fontes/`)

Poppins, Playfair Display, Inter e Instrument Serif: SIL Open Font License 1.1 (texto em cada pasta).

## Baixados pelo instalador (nao vao no repositorio)

| Componente | Fonte oficial | Licenca | Por que nao vai aqui |
|---|---|---|---|
| Whisper small/medium (CTranslate2) | huggingface.co/Systran | MIT | tamanho |
| YuNet (rostos) | github.com/opencv/opencv_zoo | MIT | baixado da origem |
| GSAP 3.12.5 | npm / jsDelivr | GreenSock Standard "No Charge" | nao e licenca livre |
| Skills hyperframes*, media-use, reverse-any-video, style-sampling | github.com/heygen-com/hyperframes v0.9.30 | Apache-2.0 | baixadas da origem |
| HyperFrames 0.9.30 | npm | Apache-2.0 | dependencia |
| playwright-core 1.66.0 | npm | Apache-2.0 | dependencia |
| FFmpeg (build Gyan) | winget `Gyan.FFmpeg` | GPL-3.0 | programa separado, chamado por linha de comando |
| Python 3.14, Node.js, yt-dlp, Google Chrome | winget | PSF, MIT, Unlicense, proprietaria | programas separados |

Chrome e instalado so se faltar; o instalador aceita os termos do winget em seu nome.

## Bibliotecas Python (`requirements.txt`, via PyPI)

numpy, scipy, numba, soundfile, psutil (BSD); opencv-python (Apache-2.0; os pacotes incluem um FFmpeg LGPL);
scenedetect (BSD-3); librosa, soxr (ISC / LGPL-2.1); faster-whisper, PyYAML, pytest (MIT); Pillow (MIT-CMU);
pypdf, skia-python (BSD-3); earshot (MIT). Opcionais: torch (BSD-3), transformers (Apache-2.0).

## Uso comercial

Remotion (usado por `remotion-motion-graphics`, instalado em cada projeto) tem licenca propria: gratuito para
pessoas e empresas pequenas, pago acima disso. Veja remotion.dev/license.

## Motion design

| Skill | Origem @ commit | Licenca |
|---|---|---|
| pasteup | tmoody1973/pasteup @ 1e4bd86 | MIT |
| parallax-doc | sanskarprajapati/parallax-doc @ 6580f0a | MIT (fonte Cormorant, OFL) |
| kazi | syydaniel/kazi @ 1a4654c | MIT |
| paper-cut | aijiduonadegou/Paper-Cut @ 4b77204 | MIT |
| xingchen-vox-collage | Phantomlau3674/voxstylehub-steven @ 673d205 | MIT |
| claude-animation | buildwithhanif/claude-animation-skill @ 4ddb8c8 | MIT |
| motion-video-production | unclejobs-ai/motion-video-skill @ 5fe3cca | MIT |
| animation-studio | i-afaqrashid/claude-animation-studio @ 84498ea | MIT (fontes OFL; Permanent Marker, Apache-2.0) |
| elevenlabs-music, elevenlabs-sound-effects | elevenlabs/skills | MIT |
| animation-base | John Heibel | MIT |
| gbro-collage-broll | pyang5166/gbro-collage-broll | MIT |
| diretor-de-reels, modelagem-de-reels, roteiro-e-pesquisa, storyboard-e-sincronizacao, revisao-e-entrega | deste projeto | MIT |

Baixadas pelo instalador: lemo-opuscar (lemomo-ai/lemo-opuscar; licencas variam por arquivo), onetake
(feitangyuan/onetake, PolyForm Noncommercial: so uso nao comercial), remotion-* (remotion-dev/skills, sem
licenca declarada). Base `tools/remotion`: Remotion 4.0.541 (licenca propria) e React (MIT), via npm.
