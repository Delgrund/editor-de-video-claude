# Escolha de ferramentas

As integrações abaixo dependem de acesso real no ambiente. Confira parâmetros e capacidades atuais antes de executar.

| Recurso | Aplicação | Dependências a verificar |
|---|---|---|
| Remotion | Composição de cenas, motion, sincronização e exportação | Skill acessível, projeto executável, Node.js, pacotes e navegador de renderização |
| OneTake | Motion contínuo e filmes de produto | Skill, scripts, bibliotecas e licença apropriada para o uso |
| Lemo-Opuscar | Direção e estilos de filmes feitos em código | Skill, biblioteca e ferramentas solicitadas pelo estilo |
| Animation Base | Animação de personagens em p5.js e p5.brush | Guia do projeto, Node.js, navegador e FFmpeg |
| Gbro | Conceitos e cenas de colagem editorial | Skill original, geração de imagens e caminho escolhido para vídeo |
| ElevenLabs | Narração e vozes | Conector autenticado ou integração API configurada, ferramenta de geração, voz e créditos |
| ChatGPT manual | Geração de imagens de referência ou cenas | Usuário gera e fornece o arquivo |
| Google Flow manual | Geração de imagens e animação | Usuário escolhe modelo e gera com seus limites disponíveis |
| Drive | Consulta ou organização de materiais | Permissões reais de leitura e escrita do conector |

## ElevenLabs

Prefira o conector já configurado quando ele expuser a ferramenta necessária. Liste ou consulte vozes disponíveis e confirme a escolha com o usuário. Gere o texto aprovado com pronúncia e intenção adequadas ao idioma. Se houver timestamps, salve-os junto do áudio. Verifique se alinhamento ou transcrição estão expostos antes de pedir essas funções ao conector. Uma API adicional pode ser necessária para capacidades ausentes.

Gerações podem consumir créditos. Siga as aprovações do usuário e as exigências do serviço. Não presuma que outra assinatura cobre esse consumo. Links temporários devem ser convertidos em arquivos do projeto quando houver ferramenta e autorização para obtê-los.

## Gbro com geração manual

Quando o usuário escolher ChatGPT ou Flow manual, declare esse modo e mantenha a progressão de aprovação do conceito e das imagens. Prepare a metáfora e a direção visual, depois os prompts de imagem. Após receber as imagens aprovadas, prepare o prompt de animação para o Flow, incluindo movimento, montagem dos elementos e duração desejada. Se o modelo não oferecer a duração planejada, adapte a montagem após medir o vídeo recebido.

Se a skill original exigir uma ferramenta exclusiva de outro ambiente, explique a dependência e execute o planejamento manual autorizado com estas instruções. Não execute os scripts de API do Gbro nesse modo. A mudança de provedor automático exige implementação e teste próprios.

## Renderização

Confirme o comando de renderização no projeto real e reutilize sua configuração. Verifique as fontes e mídias referenciadas, a taxa de quadros e as dimensões. FFmpeg pode ajudar a medir duração, inspecionar arquivos, extrair quadros e preparar áudio, se estiver disponível. Mantenha o projeto editável junto do resultado solicitado.
