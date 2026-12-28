import wave

import numpy as np
import pytest

from gascoustic.audio.signal import Resampler, spl, spl_a, write_wav


def sine(f, rate, seconds=1.0, rms=1.0):
    return np.sqrt(2) * rms * np.sin(2 * np.pi * f * np.arange(int(rate * seconds)) / rate)


def test_levels():
    assert spl(sine(1000, 48000)) == pytest.approx(93.98, abs=0.02)
    assert spl_a(sine(1000, 48000), 48000) == pytest.approx(93.98, abs=0.1)
    assert spl_a(sine(100, 48000), 48000) == pytest.approx(93.98 - 19.1, abs=0.3)  # A-weighting at 100 Hz


@pytest.mark.parametrize("rate", [20000, 32000, 96000])
def test_resampler_in_pieces(rate):
    x = sine(1000, rate)
    r = Resampler(rate, 48000)
    y = np.concatenate([r(c)[0] for c in np.array_split(x, 37)])
    z = y[4800:-4800]
    X = np.abs(np.fft.rfft(z * np.hanning(len(z))))
    f = np.fft.rfftfreq(len(z), 1 / 48000)
    assert f[np.argmax(X)] == pytest.approx(1000, abs=2)
    assert z.std() == pytest.approx(1.0, rel=0.02)
    assert X[np.abs(f - 1000) > 50].max() < 1e-3 * X.max()  # no images, no clicks between pieces


def test_wav(tmp_path):
    f = tmp_path / "a.wav"
    scale = write_wav(f, sine(440, 48000, rms=3.0), 48000)
    with wave.open(str(f)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2")
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (48000, 1, 2)
    assert np.abs(x / 32767 * scale).max() == pytest.approx(3 * np.sqrt(2), rel=0.01)
