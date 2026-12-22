# Timeline, prompts e alterações

## Identificação e unidades

Reutilize os identificadores do roteiro. Divida um trecho em tomadas apenas quando necessário e mantenha o vínculo com a fala original. Registre tempos em segundos ou milissegundos, identificando a unidade. Na implementação, adote a unidade nativa do projeto e converta explicitamente.

Em uma timeline baseada em frames, use intervalos com início incluído e fim excluído. Arredonde limites compartilhados de forma consistente. Calcule a duração por fim − início e use frames / fps para a duração em segundos. Preserve o fps configurado, inclusive taxas fracionárias suportadas pelo projeto.

A composição principal precisa cobrir todo o vídeo. Sobreposições entre camadas, áudio e transições devem ser explícitas. Revise lacunas e trechos sem áudio ou imagem para confirmar a intenção.

## Conteúdo por cena

Inclua identificador, início, fim, fala associada, objetivo, composição, movimento, texto na tela, transição, materiais necessários e fonte dos tempos. Na implementação, mantenha uma referência ao arquivo utilizado e às propriedades relevantes, como recorte ou velocidade.

Para legendas, use o formato do projeto existente. Remotion pode exigir seu próprio tipo de dados. SRT e VTT são opções de intercâmbio quando o destino os aceita. Confira palavras acentuadas, pontuação, agrupamento por sentido, pausas e tempo de leitura. Verifique a posição dos textos em relação à interface do aplicativo de destino.

## Prompts manuais

Para imagens, forneça assunto, ação, composição, direção visual, cores, iluminação quando relevante, proporção e continuidade com cenas adjacentes. Oriente a produção de textos precisos no compositor quando isso facilitar a revisão.

Para animação, inclua movimento de câmera, ação dos elementos, estado inicial, estado final, direção da transição e duração desejada. Descreva como usar os arquivos de referência. Informe o nome esperado do material e a cena correspondente. A duração desejada deve ser comparada com as opções reais da ferramenta.

## Atualização após revisões

Mudança no áudio exige conferir transcrição e tempos das cenas afetadas. Mudança de fps exige rever a conversão para frames. Mudança visual exige atualizar somente os materiais e as propriedades afetadas. Preserve as versões e aprovações necessárias para retomar a produção.

Para entregar à revisão, identifique exportação ou projeto a renderizar, áudio final, timeline usada, legendas, especificações e pendências. Se revisao-e-entrega estiver acessível, encaminhe esse conjunto de materiais. Esses arquivos devem permitir revisão independente.
