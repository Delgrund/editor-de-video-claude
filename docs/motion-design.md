# Motion design no editor

Qual skill usar. Peca pelo nome ou descreva o que quer; o Claude escolhe por esta tabela.

| Preciso de | Skill |
|---|---|
| Letreiro, lower third, cartela, contador (MP4 ou fundo transparente) | `remotion-motion-graphics`, `lower-thirds` |
| Grafico sobre video de fala | `talking-head-b-roll` |
| Animar logo | `pixel2motion` |
| Vinheta, lancamento, promo de marca | `motionmaxxing`, `onetake` |
| Curvas e tempo de movimento (ler antes de animar) | `motion-designer`, `gsap-core`, `gsap-timeline`, `gsap-plugins` |
| Video inteiro em HTML | `hyperframes` e companhia |
| Video explicativo que bate na palavra falada | `kazi` |
| Documentario narrado, camera continua | `cinematic-film`, `parallax-doc` |
| Colagem de papel / recorte | `pasteup`, `paper-cut`, `xingchen-vox-collage`, `gbro-collage-broll` |
| Animacao desenhada, personagens | `claude-animation`, `animation-studio`, `animation-base` |
| Processo com aprovacoes e analise de referencia | `motion-video-production` |
| Escolher um estilo pronto | `lemo-opuscar` |
| Reels de storytelling, do roteiro a entrega | `diretor-de-reels`, `roteiro-e-pesquisa`, `storyboard-e-sincronizacao`, `modelagem-de-reels`, `revisao-e-entrega` |
| Som e musica | `real-sound`, `earshot`, `editing-videos` (CC0); `elevenlabs-*` (pago, com chave) |
| Referencia Remotion | `remotion-best-practices` |

## Base Remotion (`tools/remotion`)

    cd tools\remotion
    npm ci
    npm run exemplo     # renderiza out\titulo.mp4 (baixa o navegador do Remotion na primeira vez)
    npm run studio      # previa no navegador

Trabalho de verdade vai numa pasta do projeto em `Videos\Edicao_Projetos`, copiando esta base.

## Regras

- Com material de cliente, nada de recurso em nuvem (ElevenLabs, Gemini, OpenRouter) sem autorizacao.
- Sem efeito exagerado; conferir quadros antes de entregar.
- Dependencias proprias de cada skill (npm/pip) sao instaladas na primeira vez que ela for usada.
- Licencas: `onetake` e so para uso nao comercial (PolyForm Noncommercial); Remotion e pago para empresas maiores.
