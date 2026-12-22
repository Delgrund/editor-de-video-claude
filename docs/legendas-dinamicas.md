# Legendas dinamicas

Motor em `editor/legenda_dinamica.py`, usado quando `legendas.modo: dinamico`. Nao e padrao de nenhum perfil.

Presets em `config/presets/`: `legendas-dinamicas` (v1), `legendas-dinamicas-v2`, e os modelos individuais
`creme-pesado-v2`, `chave-editorial-v2` e `branco-fantasma-v2`. A v2 usa Inter ExtraBold/SemiBold, Instrument
Serif Italic e Poppins (todas OFL, em `config/fontes/`).

## Como ligar
```yaml
legendas:
  preset: legendas-dinamicas        # = modo dinamico + estilo creme-pesado (config/presets/legendas-dinamicas.yaml)
  estilo_dinamico: creme-pesado     # aparencia base do video
```
Tambem vale por video, em `edl["legendas"]` (o render repassa `modo, estilo_dinamico, trechos, chaves, aparencias, ancora`).
Projetos antigos nao mudam: sem `modo: dinamico` o codigo antigo roda igual (teste de regressao).

## Aparencias (nomes)
| nome | visual |
|---|---|
| `creme-pesado` | Poppins ExtraBold creme #F3E5C3, caixa baixa, tracking fechado, 1-3 palavras acumulando conforme a fala, sombra suave, fantasma horizontal borrado na entrada/saida. Base: terco inferior. |
| `branco-fantasma` | Poppins Medium branca, maior, mais baixa; copia laranja (acima) e rosa (abaixo) convergem para a palavra na entrada; numero sozinho rola como contador. Base: `baixo`. |
| `chave-editorial` | palavras de ligacao pequenas em branco + **palavra-chave** em Playfair Display Italic amarelo #FFD21F, ~2,6x maior, linha propria sobreposta a base da pequena. Base: `0.32`. |

Variantes sem codigo: `legendas.aparencias: {minha: {base: creme-pesado, cor: "#C8FF00", escala: 1.1}}` e depois usar `minha` em `estilo_dinamico` ou num trecho.

## Trocar de estilo / ancora por trecho
```yaml
legendas:
  modo: dinamico
  estilo_dinamico: creme-pesado
  trechos:
    - {de: 4.45, ate: 7.6,  estilo: branco-fantasma, ancora: baixo}
    - {de: 7.6,  ate: 14.55, estilo: chave-editorial, ancora: 0.32, chaves: [aperfeicoando, certificados]}
```
Tempos em segundos do video final. Nenhum bloco atravessa a fronteira de um trecho.

## Palavra-chave
`chaves: ["palavra"]` marca todas as ocorrencias; `"palavra@12.4"` so a mais proxima de 12,4 s (tolerancia 0,6 s);
`chaves` dentro de um trecho vale so nele; ou `chave: true` na palavra da transcricao. `auto` (maior palavra) vem ligado na v1.
A chave fecha o bloco. Sem chave marcada o bloco do `chave-editorial` mostra so a linha pequena.

## Ancora e zona segura (9:16)
`ancora` = fracao da altura onde fica a BASE do texto, ou nome: `alto` .30, `meio` .52, `terco_inferior` .72, `baixo` .77.
Para subir, diminua o numero; para descer, aumente. O motor sempre empurra para dentro da zona segura (topo 13 %, base 22 %).
Escolha a ancora por cena para nao cobrir rosto/avental.

## Tempos por palavra
Vem da transcricao (`i`, `f` de cada palavra). Palavra sem tempo: `completar_tempos` reparte o intervalo entre as vizinhas
proporcional a letras+1. Texto revisado: corrija as palavras mantendo os tempos. Entrada adiantada 0,03 s.

## Quebra de blocos
1-3 palavras; fecha em ponto/pontuacao, virgula (com >=2 palavras), pausa >0,35 s, palavra longa (>=9 letras) sozinha, numero
sozinho (`branco-fantasma`), chave, troca de estilo e largura real medida com a fonte (>80 % da largura). 3+1 vira 2+2.

## Fontes
`config/fontes/` (Poppins ExtraBold e Medium, Playfair Display Italic; OFL guardada). **Precisam estar instaladas na maquina que renderiza**
(libass acha por nome). Instalar para o usuario, sem admin: copiar para `%LOCALAPPDATA%\Microsoft\Windows\Fonts` e registrar em HKCU.

## Limites reais do ASS/libass
- `Fontsize` do ASS e altura de linha, nao em: o motor converte (`tamanho_ass`, Poppins ~1,40, Playfair ~1,35).
- Nao ha blur so no contorno: `\blur` borra o texto todo. Por isso o texto principal nunca leva blur; so sombra e fantasmas (camadas 0 e 1).
- Aberracao cromatica real (canais RGB deslocados) nao existe; sao duas copias coloridas semitransparentes, com blur 1,2.
- Palavras ainda nao ditas ficam no texto com alfa FF para o bloco nao "pular" ao centralizar.
- Fonte variavel Playfair: so a instancia Italic regular foi testada; negrito/pesos nao.
- Contador so para numero sozinho; no mais, a palavra apenas entra.
- Sem karaoke de cor nem pop de escala (a referencia nao tem); a chave faz fade com escala 92->100 %.
- Render e visual conferidos so em 1080x1920; outros formatos nao foram provados.

## Testes
`tests/test_legendas_dinamicas.py` (20): tempos, blocos, chaves, trechos, variantes, eventos/camadas, blur, ancora/zona segura,
fontes presentes, modo classico inalterado e quadro real no libass.
