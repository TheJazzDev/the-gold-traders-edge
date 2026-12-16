"""Is a level better than its fakes? Whole days are resampled, because
trades on the same day are not independent."""
import numpy as np
import pandas as pd

RESAMPLES = 10000
CHUNK = 500


def _per_day(time: pd.Series, values, days: pd.Index):
    grouped = pd.Series(np.asarray(values, float)).groupby(days.get_indexer(pd.DatetimeIndex(time).normalize()))
    total, count = grouped.sum(), grouped.size()
    return (total.reindex(range(len(days)), fill_value=0).to_numpy(float),
            count.reindex(range(len(days)), fill_value=0).to_numpy(float))


def _resampled_means(samples, n_days: int, seed: int, resamples: int) -> np.ndarray:
    """One row per resample, one column per (totals, counts) pair, all
    columns using the same drawn days."""
    rng = np.random.default_rng(seed)
    out = []
    for start in range(0, resamples, CHUNK):
        picks = rng.integers(0, n_days, (min(CHUNK, resamples - start), n_days))
        out.append(np.column_stack([total[picks].sum(1) / np.maximum(count[picks].sum(1), 1)
                                    for total, count in samples]))
    return np.concatenate(out)


def _days(*times) -> pd.Index:
    return pd.DatetimeIndex(np.unique(np.concatenate([pd.DatetimeIndex(t).normalize().to_numpy() for t in times])))


def compare(real: pd.DataFrame, fake: pd.DataFrame, seed: int = 0, resamples: int = RESAMPLES) -> dict:
    """Average result before costs, real minus fake, in units."""
    days = _days(real['time'], fake['time'])
    samples = [_per_day(d['time'], d['gross'] / d['unit'], days) for d in (real, fake)]
    means = _resampled_means(samples, len(days), seed, resamples)
    spread = means[:, 0] - means[:, 1]
    actual = (real['gross'] / real['unit']).mean() - (fake['gross'] / fake['unit']).mean()
    return {'difference': actual, 'low': np.percentile(spread, 2.5), 'high': np.percentile(spread, 97.5),
            'p': (1 + (spread <= 0).sum()) / (resamples + 1)}


def mean_interval(time: pd.Series, values: pd.Series, seed: int = 0, resamples: int = RESAMPLES):
    days = _days(time)
    means = _resampled_means([_per_day(time, values, days)], len(days), seed, resamples)[:, 0]
    return np.percentile(means, 2.5), np.percentile(means, 97.5)


def fdr(pvalues, q: float = 0.10) -> np.ndarray:
    """Benjamini-Hochberg: which results survive having tried this many."""
    p = np.asarray(pvalues, float)
    order = np.argsort(p)
    passing = np.flatnonzero(p[order] <= q * np.arange(1, len(p) + 1) / len(p))
    keep = np.zeros(len(p), bool)
    if len(passing):
        keep[order[:passing[-1] + 1]] = True
    return keep
