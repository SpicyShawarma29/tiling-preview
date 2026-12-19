# SPDX-License-Identifier: GPL-3.0-or-later
"""Seam check: find where opposite edges of an image don't line up.

Two neighbouring pixels in a detailed texture always differ a little, so the jump
across the seam is compared with the jumps between pixels just inside the edges.
"""
import time

import numpy as np

INNER_STEPS = 4  # pixel steps inside each edge used as "normal" contrast

_cache = {}  # image uid -> (key, result, time of the next allowed re-check)


def _smooth(values, width):
    width = min(width, len(values))
    if width < 2:
        return values
    before = width // 2
    padded = np.pad(values, (before, width - 1 - before), mode='wrap')
    return np.convolve(padded, np.ones(width) / width, mode='valid')


def _runs(flags, gap):
    """Start/end of each marked stretch as 0-1 positions; small gaps are joined."""
    indices = np.flatnonzero(flags)
    if not len(indices):
        return []
    splits = np.flatnonzero(np.diff(indices) > gap + 1)
    starts = indices[np.concatenate(([0], splits + 1))]
    ends = indices[np.concatenate((splits, [len(indices) - 1]))] + 1
    return [(float(a) / len(flags), float(b) / len(flags)) for a, b in zip(starts, ends)]


def _compare(first, last, tolerance):
    """first / last: pixels going inward from each edge, shape (steps, length, channels)."""
    jump = np.abs(first[0] - last[0]).max(axis=1)
    inner = np.concatenate((np.abs(np.diff(first, axis=0)), np.abs(np.diff(last, axis=0))))
    normal = inner.max(axis=2).mean(axis=0)
    flags = _smooth(jump, 3) > tolerance + 2.0 * _smooth(normal, 15)
    return float(flags.mean()), _runs(flags, max(2, len(jump) // 200))


def _read_edges(image):
    width, height = image.size
    channels = image.channels
    steps = INNER_STEPS + 1
    if width < steps or height < steps or not 1 <= channels <= 4:
        return None
    pixels = np.empty(width * height * channels, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, channels)

    def prepare(strip):
        strip = np.nan_to_num(strip)
        if image.is_float:
            strip = np.sqrt(np.clip(strip, 0.0, None))  # closer to what the eye sees
        elif channels == 4 and image.alpha_mode == 'STRAIGHT':
            strip[..., :3] *= strip[..., 3:]  # ignore colour hidden by transparency
        return strip

    return (
        prepare(pixels[:, :steps].swapaxes(0, 1)),
        prepare(pixels[:, :-steps - 1:-1].swapaxes(0, 1)),
        prepare(pixels[:steps]),
        prepare(pixels[:-steps - 1:-1]),
    )


def _key(image, tolerance):
    return tuple(image.size), image.filepath, image.alpha_mode, round(tolerance, 4)


def cached(image, tolerance):
    entry = _cache.get(image.session_uid)
    if entry and entry[0] == _key(image, tolerance):
        return entry[1]
    return None


def wait_time(image, tolerance):
    """Seconds until this image should be read again, 0 when it's due."""
    if cached(image, tolerance) is None:
        return 0.0
    return max(0.0, _cache[image.session_uid][2] - time.monotonic())


def check(image, tolerance):
    """Result: {'U': (bad share, runs), 'V': (bad share, runs)}, or {} if unreadable.

    'U' is the left/right seam (runs along V), 'V' is the top/bottom seam.
    """
    start = time.monotonic()
    edges = _read_edges(image)
    result = {}
    if edges:
        left, right, bottom, top = edges
        result = {
            'U': _compare(left, right, tolerance),
            'V': _compare(bottom, top, tolerance),
        }
    end = time.monotonic()
    # Large images are read less often, so the check never takes over 5% of the time.
    next_check = end + max(0.25, 20.0 * (end - start))
    _cache[image.session_uid] = (_key(image, tolerance), result, next_check)
    return result


def forget(image=None):
    if image is None:
        _cache.clear()
    else:
        _cache.pop(image.session_uid, None)
