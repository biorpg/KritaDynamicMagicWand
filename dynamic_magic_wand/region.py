"""Selection coverage, four-connected regions and edge adjustments."""

import re
from PyQt5.QtGui import QImage, QPainter
from collections import deque

NONZERO = bytes([0] + [255] * 255)
RUN = re.compile(b"[^\0]+")


def difference_map(pixels, ref, width, height):
    """Cache the largest BGRA channel difference for each pixel on press."""
    out = QImage(width, height, QImage.Format_Grayscale8)
    out.fill(0)
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode_Lighten)
    for i, center in enumerate(ref):
        plane = pixels[i::4].translate(bytes(abs(v - center) for v in range(256)))
        painter.drawImage(
            0, 0, QImage(plane, width, height, width, QImage.Format_Grayscale8)
        )
    painter.end()
    stride = out.bytesPerLine()
    raw = out.constBits().asstring(out.byteCount())
    diff = (
        raw
        if stride == width
        else b"".join(raw[y * stride : y * stride + width] for y in range(height))
    )
    if ref[3] == 0:
        diff = restrict(diff, pixels[3::4])
    return diff


def coverage(diff, threshold, spread, boundary):
    limit = round(threshold * 255 / 100)
    if spread == 100 or limit == 0:
        table = [255 if d <= limit else 0 for d in range(256)]
    else:
        table = [
            min(255, max(0, (limit - d) * 25500 // (limit * (100 - spread))))
            for d in range(256)
        ]
    return diff.translate(bytes(255 - v if boundary else v for v in table))


def component(mask, width, seed):
    if not mask[seed]:
        return bytes(len(mask))
    # Sparse single-pixel runs are expensive to visit individually. Propagate
    # whole rows with integer carries, one byte per pixel, in both directions.
    if len(mask) >= 16384:
        return row_component(mask, width, seed)
    remaining = bytearray(mask)
    result = bytearray(len(mask))
    pending = [seed]
    while pending:
        index = pending.pop()
        if not remaining[index]:
            continue
        row = index - index % width
        left = max(row, remaining.rfind(b"\0", row, index) + 1)
        right = remaining.find(b"\0", index, row + width)
        if right < 0:
            right = row + width
        remaining[left:right] = bytes(right - left)
        result[left:right] = mask[left:right]
        for offset in (-width, width):
            if 0 <= left + offset < len(mask):
                pending.extend(
                    m.start()
                    for m in RUN.finditer(remaining, left + offset, right + offset)
                )
    return bytes(result)


def row_component(mask, width, seed):
    h = len(mask) // width
    rows = [None] * h
    reached = [0] * h
    waiting = [0] * h
    y, x = divmod(seed, width)
    waiting[y] = 255 << (8 * x)
    pending = deque([y])
    while pending:
        y = pending.popleft()
        if rows[y] is None:
            row = mask[y * width : (y + 1) * width].translate(NONZERO)
            rows[y] = int.from_bytes(row, "little"), int.from_bytes(row, "big")
        allowed, reverse = rows[y]
        seeds = waiting[y] & allowed & ~reached[y]
        waiting[y] = 0
        if not seeds:
            continue
        # Adding to a selected byte carries across consecutive 0xff bytes.
        forward = (allowed & ~(allowed + seeds)) | seeds
        back_seeds = int.from_bytes(seeds.to_bytes(width, "little"), "big")
        back = (reverse & ~(reverse + back_seeds)) | back_seeds
        fresh = (
            forward | int.from_bytes(back.to_bytes(width, "big"), "little")
        ) & ~reached[y]
        reached[y] |= fresh
        for neighbor in (y - 1, y + 1):
            if 0 <= neighbor < h:
                frontier = fresh & ~reached[neighbor]
                if frontier:
                    if not waiting[neighbor]:
                        pending.append(neighbor)
                    waiting[neighbor] |= frontier
    reachable = b"".join(row.to_bytes(width, "little") for row in reached)
    return restrict(mask, reachable)


def restrict(mask, allowed):
    return (
        int.from_bytes(mask, "little")
        & int.from_bytes(allowed.translate(NONZERO), "little")
    ).to_bytes(len(mask), "little")


def stop_at_darkest(initial, grown, pixels, w):
    # Propagate through the grown band along paths of increasing opacity
    # and decreasing brightness. The native grow supplies the radius limit.
    seen = bytearray(initial.translate(NONZERO))
    alpha = pixels[3::4]
    light = bytes(
        (b * 11 + g * 59 + r * 30) // 100
        for b, g, r in zip(pixels[0::4], pixels[1::4], pixels[2::4])
    )
    band = bytes(a if not b else 0 for a, b in zip(grown, initial))
    queue = deque()

    def neighbors(i):
        if i % w:
            yield i - 1
        if i % w != w - 1:
            yield i + 1
        if i >= w:
            yield i - w
        if i + w < len(initial):
            yield i + w

    def permits(i, j):
        return alpha[i] >= alpha[j] and (not alpha[j] or light[i] <= light[j])

    for run in RUN.finditer(band):
        for i in range(*run.span()):
            if any(initial[j] and permits(i, j) for j in neighbors(i)):
                seen[i] = 255
                queue.append(i)
    while queue:
        j = queue.popleft()
        for i in neighbors(j):
            if band[i] and not seen[i] and permits(i, j):
                seen[i] = 255
                queue.append(i)
    return restrict(grown, seen)


def antialias(mask, w):
    # Average four edge-directed subpixel samples (Scale2x neighborhood).
    out = bytearray(mask)
    for i, e in enumerate(mask):
        b = mask[i - w] if i >= w else e
        h = mask[i + w] if i + w < len(mask) else e
        if b == h:
            continue
        d = mask[i - 1] if i % w else e
        f = mask[i + 1] if i % w != w - 1 else e
        if d != f:
            out[i] = (
                (d if d == b else e)
                + (f if b == f else e)
                + (d if d == h else e)
                + (f if h == f else e)
                + 2
            ) // 4
    return bytes(out)
