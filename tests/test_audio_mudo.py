"""Material sem som nenhum nao pode derrubar o render na etapa de loudness."""
import soundfile as sf

from editor import render
from editor.common import run


def test_mixagem_muda_passa_sem_loudnorm(tmp_path):
    pre = tmp_path / "mix_pre.wav"
    run(["ffmpeg", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "3", "-c:a", "pcm_s24le", pre])
    final, _ = render._normalizar(tmp_path, pre, {"lufs": -14, "true_peak": -1.5})
    y, sr = sf.read(str(final))
    assert sr == 48000 and abs(len(y) / sr - 3) < 0.01 and not y.any()
