# Preset de legenda `legenda-creme-extrabold`

Poppins ExtraBold (OFL), creme `#F3E5C3`, caixa baixa, tracking fechado. Nao e padrao de nenhum perfil.

```yaml
legendas: {preset: legenda-creme-extrabold}
# com destaque opcional:
legendas: {preset: legenda-creme-extrabold, destaque: [pode, agora]}
```

Ordem das camadas: padrao < gerais < perfil < cliente < **preset** < projeto. O preset nao define `ativo`.

`editor/subtitles.py` aceita em `legendas`: `caixa`, `cor`, `espacamento`, `contorno`, `sombra`, `desfoque`,
`escala_fonte`, `destaque`, `destaque_cor`, `destaque_escala`. Sem essas chaves a saida nao muda.

Limites: uma palavra pode aparecer sozinha quando ha pausa; o SRT mantem a caixa original; a fonte precisa
estar instalada no Windows (o instalador faz isso).
