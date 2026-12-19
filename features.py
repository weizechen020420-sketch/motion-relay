"""A fixed, duration-independent representation of one segmented wrist action."""
from math import sqrt

NAMES = [f"{span}_{axis}_{stat}" for span in ("full", "q1", "q2", "q3", "q4")
         for axis in ("x", "y", "z", "norm")
         for stat in ("mean", "std", "mean_abs_step")]


def stats(values, start, end):
    total = squares = steps = 0.0
    for i in range(start, end):
        x = values[i]
        total += x
        squares += x * x
        if i > start:
            steps += abs(x - values[i - 1])
    n = end - start
    mean = total / n
    return [mean, sqrt(max(0.0, squares / n - mean * mean)), steps / (n - 1)]


def extract(rows):
    """Rows contain three unsigned 6-bit sensor codes at 32 Hz, in sample order."""
    n = len(rows)
    if not 64 <= n <= 16384:
        raise ValueError("Expected 64 to 16384 samples")
    axes = [[], [], [], []]
    for i, row in enumerate(rows, 1):
        if len(row) != 3 or any(type(v) is not int or not 0 <= v <= 63 for v in row):
            raise ValueError(f"Invalid acceleration code on row {i}")
        x, y, z = ((v - 31.5) / 21.0 for v in row)
        axes[0].append(x)
        axes[1].append(y)
        axes[2].append(z)
        axes[3].append(sqrt(x*x + y*y + z*z))
    spans = [(0, n)] + [(i*n // 4, (i+1)*n // 4) for i in range(4)]
    return [v for start, end in spans for axis in axes for v in stats(axis, start, end)]
