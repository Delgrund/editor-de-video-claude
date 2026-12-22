# Legenda cinética com gradiente

Preset opcional `cinetica-gradiente-v1`. Não muda perfis nem os três modelos anteriores. Aplique a um vídeo com voz e legendas ativas. O editor lê os tempos do Whisper ou da transcrição revisada.

```yaml
legendas:
  ativo: true
  preset: cinetica-gradiente-v1
```

Em Python use `prefs.carregar(extra={"legendas": {"preset": "cinetica-gradiente-v1"}})`. O render também aceita o preset diretamente em `edl["legendas"]`. Se usar `subtitles.gerar` isoladamente, forneça `fps` e o caminho da faixa `legendas.mov` no argumento de saída visual. Este preset gera MOV e SRT. O SRT contém texto e tempos, sem animação.

## Seleção e composição

O motor reutiliza `completar_tempos` e `marcar_chaves` de `legenda_dinamica.py`. Separa por pontuação, troca de tomada, pausa maior que 380 ms ou cortes indicados em segundos. Em cada intervalo procura grupos de até cinco palavras, favorecendo quatro e penalizando palavras isoladas ou preposições no fim.

### Escolha do destaque

1. O motor ignora artigos, preposições e termos da lista `LIGACOES`. Se o bloco só tiver ligações, mostra o apoio branco.
2. A marcação explícita em `chaves` tem prioridade entre as candidatas. 
3. O motor prefere palavras de conteúdo a termos da lista `FRACAS`, que inclui formas genéricas como “viemos” e “fazer”, modificadores como “junto” e termos contextuais como “idade”. Assim, em “a fazer bolo” o destaque é “bolo”. Se só houver termos fracos elegíveis, ainda há destaque, como em “eu comecei”.
4. Na mesma categoria vence a palavra mais longa e, no empate, a última. É uma heurística lexical, sujeita a revisão de contexto. Não há análise gramatical completa.

A palavra gigante mantém tracking de −0,054 em. O apoio usa −0,012 em entre letras e 0,26 em entre as bordas visíveis das palavras. O pop do apoio fica limitado a 0,025 para preservar o intervalo. O encaixe vertical continua seguindo o contorno das letras.

### Posição e rosto

O render normal lê a montagem com FFmpeg e usa o detector local YuNet a cada quadro. O motor reserva uma faixa vertical para cada rosto, incluindo folga de 23% da altura do rosto acima e 12% abaixo. Verifica o percurso do pop e do deslize e desloca todas as camadas juntas pelo menor trajeto disponível. A posição fica fixa durante o bloco. O texto sempre fica na frente. Se nenhum vão comportar a composição, o motor minimiza a sobreposição. Se o detector não encontrar rosto, vale a posição solicitada. Ao chamar `subtitles.gerar` sem o render, informe `cfg_leg["_rostos_cinetica"] = legenda_cinetica.medir_rostos(video, W, H, fps, duracao)` para ativar a proteção.

Poppins ExtraBold já licenciada em `config/fontes/poppins`. O Pillow mede a tinta, alinha os apoios pela linha de base e aproxima as duas linhas pelos contornos de cada coluna. O destaque recebe um gradiente diagonal ondulado. A entrada combina deslocamento, escala e desfoque inicial, com corte seco na saída. O motor escreve quadros RGBA diretamente no FFmpeg, que comprime a faixa com QTRLE sem perda e preserva o alfa. Um único overlay evita uma sequência de PNGs em disco e dispensa simular o gradiente com faixas ASS.

## Personalização

Exemplo completo. `chaves` marca palavras à mão e `quebras` força cortes de bloco, em segundos; os dois são opcionais.

```yaml
legendas:
  ativo: true
  preset: cinetica-gradiente-v1
  chaves: [bolo]
  cinetica:
    quebras: [2.5, 5.0]
    familias: [azul, quente]
    posicoes: [meio, topo, baixo]
    centros: {topo: 0.19, meio: 0.63, baixo: 0.76}
    limite_superior: {meio: 0.53}
    largura: 0.87
    variacao: [1.0, 0.84, 0.96, 1.095, 0.91]
    tracking: -0.054
    tracking_apoio: -0.012
    espaco_apoio: 0.26
    entrada_ms: 175
    pop: 0.06
    blur_entrada: 0.009
```

As cores de cada família ficam em `cinetica.gradientes`, como listas de cores hexadecimais entre aspas. Posições e famílias se repetem na ordem indicada. Largura é fração do quadro multiplicada por cada fator de variação. O limite de altura evita que palavras curtas fiquem altas demais. Valores acima de 1 na largura resultante podem sangrar pelas bordas. O pop controla a escala e o desfoque é relativo à largura. Para subir o centro, ajuste também o limite superior. Não há recorte atrás da pessoa nem detecção de contraste.
