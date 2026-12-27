"""Conservative, non-destructive audio and hard-join warnings.

Heuristics are not proof of audible defects. They never modify samples or
trigger a regeneration, and do not claim true-peak/LUFS measurement.
"""

import numpy as np


def audio_warnings(data, sample_rate):
    arr = np.asarray(data, dtype=np.float64)
    if not arr.size:
        return ["empty audio"]
    if not np.isfinite(arr).all():
        return ["non-finite samples"]
    duration = arr.shape[0] / float(sample_rate)
    peak = float(np.max(np.abs(arr)))
    rms = float(np.sqrt(np.mean(arr * arr)))
    clipped = float(np.mean(np.abs(arr) >= 0.999))
    warnings = []
    if duration < 0.12:
        warnings.append(f"short duration {duration:.2f}s")
    if peak < 1e-4 or rms < 2e-5:
        warnings.append(f"almost silent (peak={peak:.5f}, rms={rms:.5f})")
    if clipped >= 0.001:
        warnings.append(f"possible clipping ({clipped * 100:.2f}% samples near full scale)")
    return warnings


def boundary_warnings(previous, current):
    previous = np.asarray(previous, dtype=np.float64)
    current = np.asarray(current, dtype=np.float64)
    if not previous.size or not current.size:
        return []
    # Compare the endpoints per channel, not the mean: stereo cancellation can
    # hide a sharp discontinuity. A warning is only heuristic.
    a = np.atleast_1d(previous[-1])
    b = np.atleast_1d(current[0])
    if a.shape != b.shape or not np.isfinite(a).all() or not np.isfinite(b).all():
        return []
    jump = float(np.max(np.abs(a - b)))
    return [f"possible click at hard join (sample jump={jump:.3f})"] if jump > 0.1 else []


def declick_join(previous, current, sample_rate, fade_ms=5):
    """Fade only the two sides of a detected discontinuity; preserve duration."""
    previous = np.asarray(previous)
    current = np.asarray(current)
    if not boundary_warnings(previous, current):
        return previous, current, False
    count = min(int(sample_rate * fade_ms / 1000), len(previous), len(current))
    if count < 2:
        return previous, current, False
    left, right = previous.copy(), current.copy()
    shape = (count,) + (1,) * (left.ndim - 1)
    left[-count:] *= np.linspace(1, 0, count).reshape(shape)
    shape = (count,) + (1,) * (right.ndim - 1)
    right[:count] *= np.linspace(0, 1, count).reshape(shape)
    return left, right, True
