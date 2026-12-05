import numpy as np
from engine.tts.audio_checks import audio_warnings, boundary_warnings


def test_warns_clipped_quiet_short_and_nonfinite_without_modifying_audio():
    clipped = np.full(24000, 1.0)
    before = clipped.copy()
    assert any("clipping" in s for s in audio_warnings(clipped, 24000))
    assert np.array_equal(clipped, before)
    assert any("silent" in s for s in audio_warnings(np.zeros(24000), 24000))
    assert any("short" in s for s in audio_warnings(np.ones(100) * 0.2, 24000))
    assert audio_warnings(np.array([np.nan]), 24000) == ["non-finite samples"]
    x = np.sin(np.linspace(0, 100, 24000)) * 0.1
    assert not audio_warnings(x, 24000)


def test_hard_join_checks_each_stereo_channel_without_false_mono_cancellation():
    assert boundary_warnings(np.array([[0.5, -0.5]]), np.array([[-0.5, 0.5]]))
    assert not boundary_warnings(np.array([0.1]), np.array([0.11]))
    assert not boundary_warnings(np.array([[0, 0]]), np.array([0]))
