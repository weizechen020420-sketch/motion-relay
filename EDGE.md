# Run a wrist classifier in C99

The [host program](edge.c) accepts one complete action on standard input. Each line contains three decimal sensor codes from 0 to 63, separated by spaces or tabs. Each code has one or two digits. Use 64 to 16,384 lines at 32 Hz, at most 96 bytes per line excluding LF or CRLF. The file may end immediately after the last number. Invalid input exits with status 2 and produces no result.

## Build and try a synthetic waveform

Run these commands in this repository using Python 3.9+, a C99 compiler and Node.js 20+. The generated files stay in a fresh temporary directory.

```sh
build=$(mktemp -d)
python3 -B export_c.py --out "$build/model.h"
cc -std=c99 -O2 -ffp-contract=off -Wall -Wextra -pedantic \
  -I"$build" edge.c -lm -o "$build/motion-edge"
node -e "for(const r of require('./edge.js').sample('swing')) console.log(r.join(' '))" \
  | "$build/motion-edge"
python3 -B -m unittest -v test_edge
```

The output contains `samples`, zero-based `winner`, the corresponding `candidate`, `margin`, a boolean `review` and the final `label`. A margin below 0.15 replaces the class with `review`. The browser adds separate quality warnings to this decision. The synthetic input has no annotated action.

## What the port costs

- The fixed input buffer holds 16,384 × 3 bytes (48 KiB). Shorter recordings use fewer positions but reserve the full buffer. Keeping the complete trial allows an exact split into quarters once its length is known.
- The current model uses 60 means, 60 scales and 7 × 60 center coordinates. On a host with eight-byte doubles that is 4,320 bytes of numeric parameters, plus metadata. The feature vector uses another 480 bytes. These are individual allocations. They exclude stack overhead, code size, I/O and libraries.
- The feature extractor reads each sample once in the whole-trial pass and once in a quarter pass. It calculates the mean, population spread and average absolute step for each axis and magnitude. The seven center distances use 420 squared differences.
- [export_c.py](export_c.py) checks the model format, dimensions, finite ranges and labels before writing constants. It has no runtime JSON dependency on the C side. A header written with `--out` must be a new file.
- The build disables fused multiply-add contraction to reduce floating-point variation. [Parity checks](PARITY.md) compare winners and review decisions exactly, then check an absolute tolerance for margins.

The tests exercise malformed lines, minimum and maximum lengths, quarter boundaries, ties and multiple prototypes. This host-side implementation requires explicit segmentation. A real target would need a measured RAM budget, an acquisition and segmentation policy, timing and power measurements, and device-specific validation.
