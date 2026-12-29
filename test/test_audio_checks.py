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


def test_opt_in_declick_preserves_length_and_only_changes_near_direct_join():
    from engine.tts.audio_checks import declick_join

    left = np.ones((1000, 2), dtype=np.float32) * 0.5
    right = -left.copy()
    a, b, changed = declick_join(left, right, 1000, fade_ms=5)
    assert changed and len(a) == len(left) and len(b) == len(right)
    assert np.array_equal(a[:-5], left[:-5]) and np.array_equal(b[5:], right[5:])
    assert np.array_equal(left, np.ones((1000, 2), dtype=np.float32) * 0.5)
    assert not boundary_warnings(a[-1:], b[:1])
    _, _, changed = declick_join(left, left, 1000)
    assert not changed
