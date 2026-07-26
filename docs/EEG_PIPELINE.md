# EEG Processing Pipeline

This document describes shipped calculations. They are engineering heuristics,
not medical or clinically validated measures.

## 1. Input normalization

The service converts one supported EEG source into a matrix shaped:

```text
channels x samples
```

Named channels preserve insertion order. Unnamed arrays use the configured
channel-name order. Timestamped rows must contain the same channel set.
Buffered windows are flattened before the common pipeline.

Manual Muse capture uses BrainFlow only for acquisition and channel metadata.
BrainFlow supplies EXG values in microvolts where supported; the captured
channel arrays then enter this same matrix pipeline unchanged.

## 2. Validation

The pipeline checks:

- minimum channel count;
- unique, non-empty channel names;
- equal channel lengths;
- configured minimum and maximum sample count;
- finite numeric values or `null`;
- strictly increasing timestamps;
- timestamp-derived sample rate consistency.

The timestamp-derived rate is:

```text
1 / median(successive timestamp differences)
```

The relative difference from the declared rate must not exceed
`EEG_SAMPLE_RATE_TOLERANCE`.

## 3. Missing samples

`null` becomes `NaN` internally. A channel is rejected when its missing
fraction exceeds `EEG_MAXIMUM_MISSING_FRACTION`.

Accepted gaps are linearly interpolated with NumPy. Boundary gaps use the
nearest available value, which is NumPy interpolation behavior.

## 4. Filtering

The service applies a fourth-order Butterworth band-pass filter:

```text
low cutoff  = 1 Hz
high cutoff = min(45 Hz, 95% of Nyquist frequency)
```

Filtering uses second-order sections and forward/backward `sosfiltfilt`, so it
does not introduce a one-direction phase delay.

## 5. Windowing

Default window size is two seconds with 50% overlap.

```text
window samples = round(sample_rate_hz * EEG_WINDOW_SECONDS)
step samples   = max(1, round(window samples * (1 - EEG_WINDOW_OVERLAP)))
```

Incomplete trailing windows are ignored.

## 6. Artifact rejection

Artifact checks run on each unfiltered window and channel.

A window is rejected when any channel has:

- standard deviation below `1e-10` (flatline);
- more than 5% of amplitudes above robust z-score 8; or
- more than 5% of successive differences above robust z-score 8.

Robust z-score uses median absolute deviation scaled by `1.4826`.

These thresholds identify obvious invalid windows. They are not a substitute
for device contact-quality metadata or clinically validated artifact removal.

## 7. Frequency features

Each accepted filtered window uses Welch power spectral density estimation.

Band ranges are:

| Band | Range |
|---|---|
| Delta | 1 to below 4 Hz |
| Theta | 4 to below 8 Hz |
| Alpha | 8 to below 13 Hz |
| Beta | 13 to below 30 Hz |
| Gamma | 30 to below 45 Hz |

Gamma is omitted when the sample rate does not provide a Nyquist frequency
above its upper boundary.

Band power is trapezoidal integration of the Welch density inside the band.
Normalized power is:

```text
band power / sum(all available band powers)
```

Ratios are:

```text
beta_alpha = normalized beta / normalized alpha
theta_beta = normalized theta / normalized beta
```

A machine epsilon denominator prevents division by zero.

Per-window values are averaged into per-channel and global turn features.

## 8. Baseline statistics

Calibration windows produce:

- mean;
- population standard deviation;
- median;
- 5th, 25th, 75th, and 95th percentiles.

The profile stores global statistics for power, normalized power, and ratios,
plus per-channel power and normalized-power statistics.

## 9. Baseline comparison

For each shared global feature:

```text
absolute_delta     = turn value - baseline mean
relative_deviation = absolute_delta / max(abs(baseline mean), 1e-12)
scale              = max(baseline std, abs(baseline mean) * 1e-6, 1e-12)
z_score            = clip(absolute_delta / scale, -8, 8)
```

The estimated percentile applies the standard normal cumulative distribution
function to the clipped z-score. It is an estimate, not an empirical
calibration percentile.

## 10. Signal quality and confidence

```text
missing_fraction  = missing samples / all samples
artifact_fraction = rejected windows / all complete windows
quality           = clip(
    1 - 0.45 * missing_fraction - 0.55 * artifact_fraction,
    0,
    1
)
confidence = quality * min(1, accepted windows / 3)
```

Warnings report interpolation, rejected artifact windows, gamma omission,
slight baseline sample-rate differences, and channel-set differences.

## 11. Heuristic proxies

Let `z(band)` be the baseline z-score for normalized band power, and
`sigmoid(x) = 1 / (1 + exp(-x))`.

```text
calmness        = sigmoid((z(alpha) - z(beta)) / 2)
attention       = sigmoid((z(beta) - z(theta)) / 2)
cognitive_load  = sigmoid((z(beta) - z(alpha)) / 2)
artifact        = 1 - signal quality
```

Labels are:

- `low` below `0.4`;
- `typical` from `0.4` through `0.6`;
- `high` above `0.6`.

These values communicate relative patterns only. They must not be renamed or
presented as diagnoses, validated mental states, or final communication scores.

## 12. Session aggregation

Turns are sorted by timestamp. Global features, z-scores, and proxy scores
present in every selected turn are averaged with:

```text
weight = max(turn confidence, 1e-6)
```

Average signal quality and confidence are unweighted arithmetic means.
Warnings are deduplicated. The result remains EEG-only.
