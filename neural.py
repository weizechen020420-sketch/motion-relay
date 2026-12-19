"""Optional one-thread NumPy experiment with float32 and weight-only INT8."""
import argparse
import json
import os
from pathlib import Path
from zipfile import BadZipFile

import cadence
import train

REPORT = Path(__file__).with_name("neural.json")
WIDTHS = (67, 16, 7)
SEED = 20261220
UPDATES = 100
RATE = 0.01
BETA1, BETA2, EPS = 0.9, 0.999, 1e-8


def design():
    return dict(widths=list(WIDTHS), seed=SEED, full_batch_steps=UPDATES,
                learning_rate=RATE, optimizer="Adam", beta1=BETA1, beta2=BETA2,
                epsilon=EPS, hidden="ReLU", weights="symmetric INT8 per output channel")


def budget():
    n_in, hidden, out = WIDTHS
    weights = n_in * hidden + hidden * out
    biases = hidden + out
    scales = hidden + out
    scaler = 2 * n_in
    return dict(weights=weights, biases=biases, quantization_scales=scales,
                standardization_values=scaler, fp32_bytes=4 * (weights + biases + scaler),
                int8_bytes=weights + 4 * (biases + scaler + scales))


def get_numpy():
    # Configure common BLAS runtimes before importing NumPy in the optional CLI.
    for name in ("VECLIB_MAXIMUM_THREADS", "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS",
                 "MKL_NUM_THREADS", "BLIS_NUM_THREADS"):
        os.environ[name] = "1"
    import numpy
    return numpy


def fit_network(np, x, y):
    """Manual forward pass, softmax cross-entropy gradient, backprop and Adam."""
    rng = np.random.default_rng(SEED)
    params = []
    for fan_in, fan_out in zip(WIDTHS, WIDTHS[1:]):
        w = rng.normal(0, (2 / fan_in) ** 0.5, (fan_in, fan_out))
        params.extend((w.astype(np.float32), np.zeros(fan_out, dtype=np.float32)))
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    index = np.arange(len(y))
    for step in range(1, UPDATES + 1):
        w1, b1, w2, b2 = params
        h = np.maximum(x @ w1 + b1, 0)
        scores = h @ w2 + b2
        grad = np.exp(scores - scores.max(axis=1, keepdims=True))
        grad /= grad.sum(axis=1, keepdims=True)
        grad[index, y] -= 1
        grad /= len(y)
        dh = (grad @ w2.T) * (h > 0)
        gradients = (x.T @ dh, dh.sum(axis=0), h.T @ grad, grad.sum(axis=0))
        for j, (p, g) in enumerate(zip(params, gradients)):
            m[j] = BETA1 * m[j] + (1 - BETA1) * g
            v[j] = BETA2 * v[j] + (1 - BETA2) * (g * g)
            m_hat = m[j] / (1 - BETA1 ** step)
            v_hat = v[j] / (1 - BETA2 ** step)
            p -= RATE * m_hat / (np.sqrt(v_hat) + EPS)
    return params


def quantize(np, weights):
    scales = np.max(np.abs(weights), axis=0) / 127
    scales[scales == 0] = 1
    packed = np.clip(np.rint(weights / scales), -127, 127).astype(np.int8)
    return packed, scales


def infer(np, params, x):
    w1, b1, w2, b2 = params
    scores = np.maximum(x @ w1 + b1, 0) @ w2 + b2
    if not np.isfinite(scores).all():
        raise ValueError("Non-finite neural network output")
    return scores.argmax(axis=1).tolist()


def paired_predictions(np, training, held):
    x = np.asarray([v for _, _, v in training], dtype=np.float32)
    y = np.asarray([k for k, _, _ in training])
    test = np.asarray([v for _, _, v in held], dtype=np.float32)
    means = x.mean(axis=0)
    std = x.std(axis=0)
    std[std == 0] = 1
    params = fit_network(np, (x - means) / std, y)
    test = (test - means) / std
    full = infer(np, params, test)
    restored = params.copy()
    metadata = means.nbytes + std.nbytes
    size = metadata + params[1].nbytes + params[3].nbytes
    for j in (0, 2):
        packed, scales = quantize(np, params[j])
        size += packed.nbytes + scales.nbytes
        restored[j] = packed.astype(np.float32) * scales
    if size != budget()["int8_bytes"] or metadata + sum(p.nbytes for p in params) != budget()["fp32_bytes"]:
        raise ValueError("Measured array sizes disagree with the parameter budget")
    return full, infer(np, restored, test)


def flip_counts(pairs):
    counts = cadence.changes(pairs)
    changed = {k: counts[k] for k in ("corrected", "regressed", "different_error")}
    return dict(count=sum(changed.values()), **changed)


def run(path):
    np = get_numpy()
    trials, source = train.raw_trials(path)
    data = [(y, person, train.extract(rows) + cadence.rhythm(rows)) for y, person, rows in trials]
    fp32, int8, pairs = [], [], []
    for training, held in train.folds(data):
        original, quantized = paired_predictions(np, training, held)
        for (y, person, _), a, b in zip(held, original, quantized):
            fp32.append((y, person, a, 0))
            int8.append((y, person, b, 0))
            pairs.append((y, person, a, b))
    reference = json.loads(cadence.REPORT.read_text())
    if (reference["source"] != source or reference["classes"] != train.CLASSES or
            reference["lags_samples"] != list(cadence.LAGS) or reference["recordings"] != len(data)):
        raise ValueError("Cadence experiment uses a different cohort or feature specification")
    return dict(classes=train.CLASSES, recordings=len(data), participants=len({r[1] for r in data}),
                source=source, design=design(), budget=budget(), cadence=reference["augmented"],
                fp32=cadence.describe(fp32), int8=cadence.describe(int8), flips=flip_counts(pairs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True, help="Original UCI #283 ZIP")
    parser.add_argument("--check", action="store_true", help="Compare with neural.json")
    args = parser.parse_args()
    try:
        output = json.dumps(run(args.zip), indent=2, allow_nan=False) + "\n"
        if args.check and REPORT.read_bytes() != output.encode():
            raise ValueError("neural.json differs from the rebuilt report")
        print(output, end="")
    except ImportError:
        parser.error("Optional training needs NumPy. See NEURAL.md.")
    except (BadZipFile, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
