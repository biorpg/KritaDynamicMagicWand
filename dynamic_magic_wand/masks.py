from krita import Selection
from PyQt5.QtCore import QByteArray
from .region import NONZERO, component, restrict, antialias, stop_at_darkest


def selection(mask, w, h):
    result = Selection()
    result.setPixelData(QByteArray(mask), 0, 0, w, h)
    return result


INVERSE = bytes(range(255, -1, -1))


def with_outline(doc, mask, w, h):
    # LibKis raw tile writes leave the outline cache untouched. Inverting a
    # bounded mask invalidates that cache in Krita's selection filter, letting
    # the canvas trace the final pixels natively in one pass.
    result = Selection()
    if mask.count(255) == len(mask):
        result.select(0, 0, w, h, 255)
    elif mask.count(0) != len(mask):
        bounds = doc.createSelectionMask("Wand working mask")
        bounds.setSelection(result)
        result.setPixelData(QByteArray(mask.translate(INVERSE)), 0, 0, w, h)
        result.invert()
    return result


def clearance_interior(mask, w, h, radius):
    # Each row is an integer with one byte per pixel. AND shifted copies to
    # measure clearance, treating off-canvas neighbors as unconstrained.
    full = (1 << (8 * w)) - 1
    rows = []
    for y in range(h):
        row = int.from_bytes(mask[y * w : (y + 1) * w], "little")
        inner = row
        for offset in range(1, min(radius, w - 1) + 1):
            bits = offset * 8
            pad = (1 << bits) - 1
            inner &= (row << bits) | pad
            inner &= (row >> bits) | (pad << (8 * w - bits))
        rows.append(inner & full)
    result = bytearray()
    for y in range(h):
        inner = rows[y]
        for near in range(max(0, y - radius), min(h, y + radius + 1)):
            inner &= rows[near]
        result.extend(inner.to_bytes(w, "little"))
    return bytes(result)


def close_passages(mask, w, h, seed, gap):
    # Traverse the interior at the specified clearance, then put back the
    # boundary fringe, clipped to the original eligible pixels.
    if not mask[seed]:
        return bytes(w * h)
    radius = (gap + 1) // 2
    core = clearance_interior(mask.translate(NONZERO), w, h, radius)
    if not core[seed]:
        # Find a reachable interior pixel near a seed placed on the fringe.
        sx, sy = seed % w, seed // w
        fringe = component(mask, w, seed)
        candidates = (
            y * w + x
            for y in range(max(0, sy - radius), min(h, sy + radius + 1))
            for x in range(max(0, sx - radius), min(w, sx + radius + 1))
            if core[y * w + x] and fringe[y * w + x]
        )
        seed2 = min(
            candidates,
            key=lambda i: (i % w - sx) ** 2 + (i // w - sy) ** 2,
            default=None,
        )
        if seed2 is None:
            return fringe
    else:
        seed2 = seed
    inner = selection(component(core, w, seed2), w, h)
    inner.grow(radius, radius)
    return component(restrict(mask, bytes(inner.pixelData(0, 0, w, h))), w, seed)


def adjusted(mask, w, h, pixels, grow, darkest, feather, aa):
    if grow:
        work = selection(mask, w, h)
        if grow > 0:
            work.grow(grow, grow)
        else:
            work.shrink(-grow, -grow, False)
        grown = bytes(work.pixelData(0, 0, w, h))
        mask = (
            stop_at_darkest(mask, grown, pixels, w) if darkest and grow > 0 else grown
        )
    if feather:
        work = selection(mask, w, h)
        work.feather(feather)
        return bytes(work.pixelData(0, 0, w, h))
    return antialias(mask, w) if aa else mask
