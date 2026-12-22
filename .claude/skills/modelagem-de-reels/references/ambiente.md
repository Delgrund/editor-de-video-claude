# Ambiente de análise de mídia

## Requisitos

O ambiente opcional de análise usa Python 3.10 ou mais novo e os pacotes de requirements.txt.

| Pacote | Uso |
|---|---|
| yt-dlp | Obter mídia acessível e legendas quando o serviço permitir |
| faster-whisper | Transcrever áudio local e obter tempos de segmentos ou palavras |
| Pillow | Montar folhas de contato com identificação e timestamps |
| numpy | Processar dados numéricos e amostras |
| imageio-ffmpeg | Disponibilizar um executável FFmpeg para processamento de mídia |
| Playwright | Observar páginas e prévias quando necessário |

Downloads do YouTube podem precisar de Node.js ou outro runtime JavaScript compatível com a versão atual do yt-dlp. Confira a documentação e o erro real para configurar esse componente. O setup Python instala os pacotes de requirements.txt. Python, Node.js e dependências de sistema precisam estar disponíveis no ambiente.

O modelo do faster-whisper é baixado na primeira utilização. Escolha modelo, idioma e dispositivo conforme os recursos disponíveis. Confira transcrições antes de usar palavras e números no estudo. Chromium é opcional para operações de navegador e pode ser instalado pela opção --install-browser.

## Windows

Execute a partir da pasta de trabalho do vídeo, usando o caminho real da skill.

```powershell
py -3 "CAMINHO-DA-SKILL/scripts/setup.py"
```

Isso cria .venv-modelagem na pasta atual e instala as dependências nesse ambiente. Escolha uma instalação Python 3.10+ se o comando py apontar para uma versão antiga. Para conferir um ambiente existente, use

```powershell
py -3 "CAMINHO-DA-SKILL/scripts/setup.py" --check
```

Para instalar o navegador quando uma operação o exigir, execute o setup com --install-browser. O interpretador do ambiente fica em .venv-modelagem/Scripts/python.exe. Execute os comandos e scripts de análise com esse interpretador.

## Linux e macOS

```sh
sh "CAMINHO-DA-SKILL/setup.sh"
```

O wrapper exige python3 com versão 3.10+. Se estiver ausente ou antigo, configure uma instalação compatível antes de continuar. O interpretador criado fica em .venv-modelagem/bin/python. Use --venv seguido de um caminho para escolher outro ambiente. O setup pode exigir acesso à internet para baixar os pacotes.

## Uso no aplicativo

A importação do ZIP adiciona as instruções e os arquivos da skill. Para preparar e usar as dependências, a conversa precisa de execução Python, acesso a arquivos e acesso de rede quando necessário. Confira essas capacidades antes de executar o setup. Informe a falha concreta se o aplicativo impedir downloads, execução ou acesso ao vídeo.

Use as ferramentas instaladas conforme as necessidades do vídeo. Obtenha duração e quadros com FFmpeg, transcreva com faster-whisper e monte folhas de contato com Pillow quando essas operações forem necessárias. Com imageio-ffmpeg, localize o executável por imageio_ffmpeg.get_ffmpeg_exe(). O pacote não garante um comando ffprobe separado. Passe o caminho do FFmpeg explicitamente a ferramentas que não o encontrem.

O agente ainda precisa observar as cenas e preparar as anotações para scripts/medir_referencia.py. O setup prepara o ambiente de ferramentas. A análise completa depende da execução e da interpretação do material.
