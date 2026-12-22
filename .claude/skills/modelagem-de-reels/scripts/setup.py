"""Prepara um ambiente Python local para as ferramentas de análise de mídia."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import venv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--venv', type=Path, default=Path.cwd() / '.venv-modelagem')
    parser.add_argument('--check', action='store_true', help='Confere o ambiente existente')
    parser.add_argument('--install-browser', action='store_true', help='Instala Chromium do Playwright')
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.exit(2, 'Use Python 3.10 ou mais novo para executar este setup.\n')
    environment = args.venv.resolve()
    python = environment / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    requirements = Path(__file__).resolve().parent.parent / 'requirements.txt'
    packages = requirements.read_text(encoding='utf-8').split()
    try:
        if not args.check:
            if environment.exists() and not (environment / 'pyvenv.cfg').is_file():
                parser.exit(2, 'Escolha uma pasta nova ou um ambiente virtual existente para --venv.\n')
            venv.EnvBuilder(with_pip=True).create(environment)
            subprocess.run([str(python), '-m', 'pip', 'install', '-r', str(requirements)], check=True)
            if args.install_browser:
                subprocess.run([str(python), '-m', 'playwright', 'install', 'chromium'], check=True)
        if not python.is_file():
            parser.exit(2, f'Ambiente ausente em {environment}. Execute sem --check para criar.\n')
        check = (
            'import importlib.metadata as m, json, sys; '
            'print(json.dumps({p: m.version(p) for p in sys.argv[1:]}))'
        )
        result = subprocess.run([str(python), '-c', check, *packages], check=True, capture_output=True, text=True)
        print(json.dumps({'python': str(python), 'pacotes': json.loads(result.stdout)}, ensure_ascii=False, indent=2))
    except (OSError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            print(error.stderr, file=sys.stderr)
        parser.exit(2, f'Falha no setup: {error}\n')


if __name__ == '__main__':
    main()
