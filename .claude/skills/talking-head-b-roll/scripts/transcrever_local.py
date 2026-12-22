"""transcrever_local.py: o transcript.json da skill, feito com o NOSSO faster-whisper (local, nada sai da maquina).

Escrito para o editor (nao vem do repositorio iart-ai/motion-skills). Substitui o transcribe.mjs, que aqui
nao tem whisper.cpp e cuja opcao ElevenLabs foi desligada (material de cliente nao sai da maquina).

Uso (da raiz do editor):
    .venv\\Scripts\\python.exe .claude\\skills\\talking-head-b-roll\\scripts\\transcrever_local.py fala.mp4 [transcript.json] [--modelo medium]

Grava { video: {file, width, height, fps, duration}, engine, words: [{text, start, end}], lines: [{start, end, text}] }
e imprime as linhas com os tempos, igual ao transcribe.mjs. O inicio das palavras do Whisper costuma vir atrasado
(licao do editor): ao ancorar um destaque numa palavra, confira ouvindo.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(RAIZ))
from editor.audio_tools import transcrever  # noqa: E402

args = sys.argv[1:]
modelo = "medium"
if "--modelo" in args:
    i = args.index("--modelo"); modelo = args[i + 1]; del args[i:i + 2]
if not args:
    sys.exit(__doc__)
video = Path(args[0]).resolve()
saida = Path(args[1]) if len(args) > 1 else Path("transcript.json")

p = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
    "stream=codec_type,width,height,avg_frame_rate:stream_side_data=rotation:format=duration", "-of", "json", str(video)]))
vs = next(s for s in p["streams"] if s["codec_type"] == "video")
w, h = vs["width"], vs["height"]
rot = abs(int(float(next((d["rotation"] for d in vs.get("side_data_list", []) if "rotation" in d), 0))))
if rot in (90, 270):
    w, h = h, w
n, d = (vs.get("avg_frame_rate") or "30/1").split("/")
fps = round(int(n) / (int(d) or 1), 2)
dur = float(p["format"]["duration"])

t = transcrever(video, modelo=modelo)
words = [{"text": x["p"], "start": round(max(0, x["i"]), 2), "end": round(min(dur, x["f"]), 2)}
         for s in t["segmentos"] if s.get("sem_fala", 0) <= 0.8 for x in s["palavras"] if x["p"]]
if not words:
    sys.exit("nenhuma fala encontrada")

lines, cur = [], []
for i, x in enumerate(words):
    cur.append(x)
    nxt = words[i + 1] if i + 1 < len(words) else None
    if not nxt or re.search(r"[.?!…][\"”')\]]*$", x["text"]) or nxt["start"] - x["end"] > 1.2:
        lines.append({"start": cur[0]["start"], "end": x["end"], "text": " ".join(y["text"] for y in cur)})
        cur = []

saida.write_text(json.dumps({"video": {"file": video.name, "width": w, "height": h, "fps": fps, "duration": round(dur, 2)},
                             "engine": f"faster-whisper {modelo} (local)", "words": words, "lines": lines},
                            ensure_ascii=False, indent=1), encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
print(f"{video.name}: {w}x{h}, {fps} fps, {dur:.2f} s · {len(words)} palavras, {len(lines)} linhas -> {saida.resolve()}")
for l in lines:
    print(f"{l['start']:6.2f} -> {l['end']:6.2f}  {l['text']}")
