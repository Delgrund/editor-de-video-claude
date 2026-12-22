# Indicadores calculáveis

## Execução opcional

O script scripts/medir_referencia.py usa Python 3 e a biblioteca padrão. Recebe anotações em JSON e entrega um relatório JSON. Ele valida intervalos e calcula indicadores editoriais. Para usá-lo, é necessário obter duração, transcrição ou eventos pelas ferramentas disponíveis.

```text
python scripts/medir_referencia.py --entrada referencia.json --saida metricas.json
```

Resolva o caminho do script a partir da pasta real desta skill. O arquivo de saída deve ser diferente do arquivo de entrada.

## Dados de entrada

```json
{
  "referencia": "R01",
  "duracao_s": 12,
  "metodo": "Duração medida no arquivo. Falas revisadas no áudio. Eventos anotados ao assistir.",
  "falas": [
    {"inicio_s": 0, "fim_s": 3, "texto": "Uma ideia mudou o caminho."},
    {"inicio_s": 5, "fim_s": 10, "texto": "A escolha seguinte revelou uma possibilidade."}
  ],
  "eventos": [
    {"tempo_s": 2, "tipo": "texto", "descricao": "Palavra central entra"},
    {"tempo_s": 5, "tipo": "corte", "descricao": "Começa a próxima tomada"},
    {"tempo_s": 8, "tipo": "transformacao", "descricao": "Objeto vira o diagrama"}
  ]
}
```

duracao_s precisa ser positiva e finita. metodo deve registrar a procedência das anotações. falas e eventos são opcionais. A presença de uma lista vazia indica que a categoria foi analisada e nenhum item foi observado. A ausência da categoria indica que os dados estão indisponíveis.

Cada fala deve ter texto, início e fim dentro da duração, com fim maior que início. As falas podem se sobrepor quando houver vozes simultâneas. O tempo coberto considera a união dos intervalos. Sobreposições são informadas para revisão. Inclua o roteiro efetivamente falado, com números escritos como foram pronunciados quando precisar de uma contagem de palavras mais próxima da fala.

Categorias sugeridas de eventos são corte, texto, transformacao, camera e som. Um evento pontual não informa sua duração. Dois eventos da mesma categoria no mesmo instante precisam ser consolidados antes do cálculo. Eventos de categorias diferentes podem ocorrer juntos. Use apenas eventos dentro do vídeo, com tempo menor que sua duração.

## Interpretação

- Palavras por minuto do vídeo dividem as palavras pela duração total. Palavras por minuto nos intervalos transcritos usam o tempo coberto pelas falas, que pode incluir pausas internas.
- Tempo fora dos intervalos de fala corresponde às lacunas da anotação e só representa ausência de fala quando a transcrição cobre todo o vídeo. Música, efeitos e outras vozes podem continuar nesse período.
- Eventos por minuto são calculados por categoria. A duração média das tomadas usa exclusivamente os cortes anotados dentro do vídeo.
- O perfil por janelas agrupa inícios de fala e eventos para ajudar a localizar concentrações. Uma fala que atravessa duas janelas é contada na janela em que começa. Esse perfil deve ser combinado com a observação visual.
- O relatório sinaliza que falas ou eventos ausentes impedem o cálculo correspondente. Precisão das medidas depende das anotações fornecidas.

Para um novo roteiro, estime palavras por velocidade de fala × segundos disponíveis de fala / 60. Escolha a velocidade pelo público, voz e complexidade. Compare o áudio final com a estimativa antes de sincronizar cenas.
