#!/usr/bin/env python3
r"""Scratch voice for Windows: the Cinematic Skill's `tts_say.py` only knows macOS `say` and
espeak-ng, and neither exists here. This reads the take with the voice Windows already has
(SAPI, via System.Speech) and puts a real silence between lines, which is what
`split_takes.py` cuts on.

Used as the --cmd of tts_say.py (one call per take):

  .venv\Scripts\python.exe scripts/tts_say.py --project P --cmd \
    '.venv\Scripts\python.exe .claude/skills/cinematic-film/scripts/tts_windows.py --txt {txt} --out {out}'

Or on its own:  tts_windows.py --txt take.txt --out take.wav [--voice Maria] [--rate -1] [--pause 650]

--rate is SAPI's scale (-10..10, 0 is about 200 wpm; -1 or -2 gives the 150-170 wpm of a
documentary). --list shows the installed voices. Written for this project: the final voice is
meant to come from a real TTS or a person, this is only the scratch track that times the film.
"""
import argparse
import pathlib
import subprocess
import sys
import tempfile

PS = "powershell.exe"


def powershell(script):
    r = subprocess.run([PS, "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"SAPI failed:\n{(r.stderr or r.stdout)[-1500:]}")
    return r.stdout


def speak(text, out, voice, rate):
    pick = f'$s.SelectVoice("{voice}");' if voice else ""
    body = text.replace('"', '""')
    powershell(
        'Add-Type -AssemblyName System.Speech;'
        '$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;'
        f'{pick}'
        f'$s.Rate = {int(rate)};'
        f'$s.SetOutputToWaveFile("{out}");'
        f'$s.Speak("{body}");'
        '$s.Dispose()'
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--txt", help="text file; one line per paragraph (as tts_say.py writes it)")
    ap.add_argument("--out", help="WAV to write")
    ap.add_argument("--voice", default=None, help="SAPI voice name (--list shows them)")
    ap.add_argument("--rate", type=int, default=-1, help="SAPI rate, -10..10 (default -1)")
    ap.add_argument("--pause", type=int, default=650, help="silence between lines, ms")
    ap.add_argument("--list", action="store_true", help="list the installed voices and exit")
    a = ap.parse_args()

    if a.list:
        print(powershell('Add-Type -AssemblyName System.Speech;'
                         '(New-Object System.Speech.Synthesis.SpeechSynthesizer)'
                         '.GetInstalledVoices().VoiceInfo | Format-Table Name, Culture, Gender'))
        return
    if not a.txt or not a.out:
        sys.exit("--txt and --out are required (or --list)")

    lines = [l.strip() for l in pathlib.Path(a.txt).read_text(encoding="utf-8").split("\n\n") if l.strip()]
    if not lines:
        sys.exit(f"{a.txt} has no text")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        parts = []
        gap = tmp / "gap.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        "anullsrc=r=48000:cl=mono", "-t", f"{a.pause / 1000:.3f}", str(gap)], check=True)
        for i, line in enumerate(lines):
            raw = tmp / f"{i:03d}_raw.wav"
            speak(line, raw, a.voice, a.rate)
            part = tmp / f"{i:03d}.wav"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw),
                            "-ar", "48000", "-ac", "1", str(part)], check=True)
            if parts:
                parts.append(gap)
            parts.append(part)
        listing = tmp / "list.txt"
        listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
        out = pathlib.Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                        "-i", str(listing), "-ar", "48000", "-ac", "1", str(out)], check=True)
    print(f"{len(lines)} lines -> {a.out}")


if __name__ == "__main__":
    main()
