---
name: storyboard-e-sincronizacao
description: "Transformar roteiros em storyboards de Reels em motion e sincronizar cenas, textos e legendas com a narração. Use para planejar tomadas e transições, definir tempos por cena, preparar prompts visuais, ajustar o vídeo ao áudio final e atualizar a sincronização após revisões."
---

# Storyboard e sincronização

Converta o roteiro em cenas executáveis e uma timeline coerente com o áudio. Use os arquivos reais do projeto e preserve escolhas e aprovações já registradas.

## Entradas

Leia projeto.md, roteiro aprovado, identidade visual e mídias existentes, quando disponíveis. Confira proporção, resolução, duração e fps. Se o formato estiver ausente, proponha 9:16, 1080 × 1920 e 30 fps como padrões ajustáveis.

Se a aprovação do roteiro for necessária pelo fluxo combinado, use o rascunho apenas para planejamento provisório até a aprovação. Quando o pedido autorizar produção direta, avance conforme esse escopo. Diferencie tempos estimados e medidos no registro de produção.

## Planejar cenas

Leia [references/timeline-e-materiais.md](references/timeline-e-materiais.md) para a estrutura da timeline, os prompts e as revisões.

Para cada trecho, defina o objetivo narrativo, a composição, o que se move, a duração, o texto visível e a transição. Use a relação entre as cenas para guiar o olhar e fazer a história progredir. Varie ritmo conforme o texto, preservando tempo de leitura e compreensão.

Escolha uma técnica principal compatível com as ferramentas disponíveis. Remotion pode compor cenas e legendas. OneTake, Lemo-Opuscar, Animation Base e Gbro podem orientar cenas específicas quando suas instruções e dependências estiverem acessíveis. Confira a licença antes de escolher OneTake para uso comercial. Evite carregar ferramentas que a cena não requer.

Produza storyboard.md com identificadores estáveis de cena, intervalos, narração, textos, ação, transição, técnica, materiais e estado. Apresente uma prévia visual se as ferramentas permitirem e ela ajudar a validar escolhas. Use o plano aprovado para orientar a implementação.

## Narração e tempos

Quando houver áudio final, meça duração e obtenha timestamps por ferramenta disponível. Consulte timestamps do provedor, transcrição ou alinhamento entre texto e áudio. Confira as palavras reconhecidas com o roteiro aprovado, principalmente nomes, datas e números.

Use o conector ElevenLabs se estiver configurado e a geração fizer parte do pedido. Confira ferramentas e voz disponíveis, autorização do texto e consumo previsto conforme o serviço. Preserve o áudio aprovado em mudanças visuais.

Sem áudio final, entregue a timeline como estimativa. Sincronização palavra a palavra depende de dados temporais verificados. Para áudio recebido, ajuste cenas, pausas e legendas à duração medida, mantendo o fps real do projeto. Registre como cada conjunto de tempos foi obtido.

## Materiais e implementação

No modo manual com ChatGPT ou Flow, entregue prompts copiáveis por cena e peça os arquivos resultantes com identificadores correspondentes. Inclua quadros inicial e final somente quando fizerem parte do plano e forem aceitos pelo modelo escolhido. Ao receber vídeos, meça a duração real e adapte a montagem. Execute as etapas independentes durante a espera quando isso ajudar.

Se tiver acesso ao projeto e a execução estiver autorizada, aplique a timeline usando a representação já existente. Reutilize os formatos aceitos pelo renderizador. Confira transições e amostras de sincronização no início, meio e fim.

## Passagem para revisão

Salve storyboard, timeline, legendas e referência ao áudio efetivamente usado quando houver acesso a arquivos. Atualize projeto.md com materiais faltantes e status medido ou estimado. Em chat sem arquivos, entregue as informações em blocos copiáveis. Informe o que está implementado e o que permanece como planejamento.
