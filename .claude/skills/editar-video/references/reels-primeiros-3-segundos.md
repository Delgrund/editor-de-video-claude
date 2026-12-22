# Reels: os primeiros 3 segundos

Use em todo reel, short ou anúncio curto (`genero: reels`, ou qualquer 9:16 com menos de ~90 s), ANTES de
fechar o plano. A pergunta que decide: **"nos primeiros 3 segundos, alguém fica convencido de que precisa
ver até o fim?"** Efeito, quantidade de gráfico e acabamento vêm depois disso.

Ideia adaptada do Herk Edit Kit (nateherkai/herk-edit-kit, MIT), ajustada ao nosso trabalho e às nossas
regras: nada de fala inventada, de voz por IA ou de prova fabricada.

## 1. Defina a promessa e onde ela se paga

Antes de montar, escreva no briefing (campo `notas` ou `gancho`):

- **Promessa:** que motivo concreto para ficar o começo dá (um resultado, uma contradição, um "como", um
  detalhe que surpreende). Nada de mistério vago ("você não vai acreditar").
- **Pagamento:** em que segundo do vídeo essa promessa se cumpre, com imagem ou fala REAL do material.
  Promessa que o material não cumpre não entra.
- No máximo **uma pergunta aberta principal** por vez; feche-a antes do CTA. Um pedido de comentário não
  é resposta.

## 2. Monte TRÊS aberturas diferentes

Com o mesmo material verdadeiro, monte 3 começos que mudam de verdade (não só a ordem de dois planos):

| Tipo | Exemplo gastronomia | Exemplo casamento | Exemplo comercial |
|---|---|---|---|
| Resultado primeiro | o prato pronto, o corte do sushi | o beijo / a entrada | o produto em uso |
| Ação no meio | a chama do maçarico, o molho caindo | a noiva se arrumando, as mãos | a mão montando, o antes |
| Expressão humana | o chef provando, alguém reagindo | o pai chorando | o cliente sorrindo |

Compare os três pelo primeiro segundo e pelo terceiro: o tema fica claro? Existe um motivo para continuar?
Funciona **sem som**? Escolha um e **registre o porquê** no briefing. Não escolha pelo efeito mais barulhento.

## 3. Regras do começo

- **O primeiro quadro já significa algo.** Nada de preto, logo solto, cartela vazia ou respiro antes.
- **Até o 3º segundo aparece um segundo estado** (outro plano, a revelação, a mudança) que confirma a promessa.
- **Funciona mudo:** muita gente assiste sem som. Se o gancho é a fala, a legenda precisa estar na tela
  desde o primeiro quadro, curta e fora da boca.
- **Primeira palavra inteira:** se a abertura tem impacto sonoro, a primeira sílaba da fala não pode
  ficar mascarada. Ouça.
- **Sem efeito obrigatório:** nada de flash, "STOP" ou zoom de 0,3 s em todo reel. Um resultado bonito e
  quieto muitas vezes segura mais que uma montagem barulhenta.
- **Ritmo por sequência, não por metrônomo:** um grupo rápido de descobertas, uma pequena espera, o
  pagamento. Plano longo vale quando a ação ou a expressão está acontecendo.

## 4. Confira no arquivo final

- Abra os quadros do arquivo ENTREGUE em 0,0 s, 1,0 s, 2,0 s e 3,0 s (`ffmpeg -ss <t> -frames:v 1`) e
  leia com Read: o que alguém entende em cada um, sem som?
- O QC já acusa legenda sobre a boca (pior no primeiro segundo), quadro solto ou preto nas emendas e
  legenda com pouco contraste: zere esses avisos no começo antes de entregar.
- Na entrega, diga qual abertura foi escolhida, o porquê, e onde a promessa se paga (timecode).
- Não prometa resultado de alcance: "viralizar" é aposta, não coisa que a edição garante.
