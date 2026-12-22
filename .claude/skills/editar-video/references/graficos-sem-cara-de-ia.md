# Graficos sem cara de IA - checklist de revisao

Adaptado para video a partir do "craft floor" e das referencias `animate`, `typeset` e `colorize` do
Impeccable (pbakaus/impeccable, licenca Apache 2.0), com o que ja aprendemos nos nossos projetos.

**Quando usar:** em toda peca com grafico, antes de mostrar ao usuario. Isso vale para cartela, lower third,
legenda, b-roll em canvas, abertura/encerramento, Remotion, HyperFrames, cinematic-film e talking-head-b-roll.
Olhe os stills (folha de contato e um quadro "parado" de cada grafico) e responda item por item.

**Regra que vence todas:** o briefing e a marca do cliente vencem este checklist. Os itens abaixo sao padroes
a evitar *quando ninguem pediu*. Se o briefing pede (ex.: numeracao 01-06 e rotulo acima da pergunta, num curso),
mantenha e anote que foi pedido.

## 1. Vicios que denunciam "feito por IA" (evitar se ninguem pediu)

- [ ] **Barra colorida num lado so de um cartao arredondado** (borda esquerda, sombra interna, pseudo-elemento).
      Use borda inteira, fundo tingido ou um icone/rotulo na frente. *O cartao de exemplo da talking-head-b-roll
      tem exatamente isso: reescreva.*
- [ ] **Texto com degrade.** Destaque com peso, tamanho ou a cor de destaque da marca.
- [ ] **Vidro/desfoque como enfeite** (painel "glass" sem motivo). Desfoque so quando conta algo: fundo do
      falante atras da cartela, foco mudando.
- [ ] **Brilho colorido sem deslocamento** (halo neon em volta). Sombra real tem deslocamento e desfoque suave.
- [ ] **Neon sobre preto por padrao.** Claro ou escuro se escolhe pela cena e pela marca, nao pelo "genero".
- [ ] **Modelo "numero gigante + rotulo pequeno + estatisticas"** como estrutura. No video um numero na tela
      pode valer, desde que entre na palavra falada e a animacao explique o numero (comparacao, escala), e nao
      so o mostre.
- [ ] **Rotulo pequeno acima do titulo** ("kicker") e **numeracao 01/02/03** sem que a sequencia importe.
- [ ] **Grade de cartoes iguais** (icone + titulo + texto, todos do mesmo tamanho). Cartao dentro de cartao: nunca.
- [ ] **Emoji ou simbolo Unicode no lugar de icone.** Icone de uma biblioteca ou SVG proprio, todos com o mesmo
      traco e peso.
- [ ] **Monoespacada como fantasia de "tecnologico".** Ela serve para codigo, numero tabular ou medida.
- [ ] **Recorte geometrico (circulo, poligono) fingindo contorno organico** de pessoa ou produto. Faca a mascara
      de verdade (alpha) ou use um recorte.
- [ ] **Sparkline, anel de progresso ou retangulo arredondado com sombra** ocupando o lugar do conteudo.

## 2. Tipografia

- [ ] **Fonte com motivo.** A fonte da marca, quando existe. Fonte do sistema (Arial, Impact, Segoe,
      Bahnschrift) como "voz" de uma peca autoral e preguica: baixe uma vez uma fonte livre e guarde no projeto.
      E so a fonte, nenhum dado de cliente sai da maquina. A Bahnschrift continua valida quando combina com a
      marca.
- [ ] **Hierarquia visivel num relance:** titulo, apoio, rotulo e numero se distinguem por tamanho/peso com
      saltos claros, nao por 2 px de diferenca. No maximo 2 familias.
- [ ] **Medida:** no 9:16, linha de legenda/apoio com no maximo ~24-32 caracteres. Titulo sem viuva (palavra
      sozinha na ultima linha).
- [ ] **Espacamento entre letras** nunca abaixo de -0,04 em; maiusculas pequenas ganham espaco positivo.
- [ ] **Numeros tabulares** em contagem, placar e preco, para que os algarismos nao "dancem" enquanto contam.
- [ ] **Texto real e o mais longo:** teste o nome mais comprido e a frase mais longa da peca.

## 3. Cor e contraste

- [ ] **Contraste:** texto normal >= 4,5:1 contra o que estiver atras; texto grande >= 3:1. Medir no quadro
      mais claro do video, nao no mais escuro.
- [ ] **Texto secundario sobre cor** puxa o tom daquela cor (ou do texto principal), nunca um cinza neutro.
- [ ] **A paleta da marca inteira e nada alem dela.** Uma cor de destaque usada com parcimonia vale mais que
      cinco.
- [ ] **Legivel sobre qualquer imagem:** texto sobre video sempre tem placa, faixa ou sombra pesada.

## 4. Movimento

- [ ] **Um momento principal bem feito** por grafico, nao varios efeitos espalhados nem a mesma entrada
      (fade + subida) repetida em tudo.
- [ ] **A duracao vem da distancia e do peso:** 0,15-0,3 s para algo pequeno, 0,3-0,5 s para transicoes,
      0,5-0,8 s para a entrada principal. A curva desacelera forte no fim (tipo expo.out). Detalhes na skill
      `motion-designer`.
- [ ] **Va alem de posicao e opacidade quando fizer sentido:** mascara, recorte (clip-path), desfoque e sombra
      animados. Um traco que se desenha (DrawSVG, skills gsap-*) e melhor que um fade.
- [ ] **Escalonamento** so quando aparece uma lista, com atraso total curto.
- [ ] **Parado enquanto se le:** durante a leitura o grafico fica quieto (no maximo um brilho lento).
- [ ] **O fato entra na palavra:** numero e conclusao ficam legiveis na palavra falada, nao antes (ver
      talking-head-b-roll, "visual timing").

## 5. Espaco e composicao

- [ ] **Grupos apertados, separacao generosa;** mais espaco acima de um titulo que abaixo.
- [ ] **Area segura do formato:** no 9:16, nada sob a interface do Instagram/TikTok. Margem minima de 5% nas
      bordas.
- [ ] **Nada sobre o rosto:** grafico, chip e lower third ficam longe da cabeca, considerando o push-in.
- [ ] **Tudo que o briefing pediu esta la** e se acha em segundos.

## Como registrar

Na entrega, diga em uma linha que o checklist foi passado e liste o que ficou de fora porque o briefing pediu
(ex.: "numeracao 01-06 e rotulo acima da pergunta: pedidos no briefing").
