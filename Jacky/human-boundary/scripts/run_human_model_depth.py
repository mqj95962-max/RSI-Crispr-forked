#!/usr/bin/env python3
"""Human model depth experiment — Spearman-ρ diminishing returns vs n_estimators.

Baseline only: Noshay human feature matrix, within-human row-wise CV from
``sgrna.compare.human_baseline`` (no Family A, no transfer arms).

Frozen (everything except tree count):
  - matrix: data/raw/human_feature_matrix.csv (Noshay Supp. Table S3)
  - n_features: 400 (Jacky human baseline)
  - other XGB knobs: library defaults matching ``jacky_400_1000``
    (max_depth=6, learning_rate=0.3, subsample=1.0, colsample_bytree=1.0,
    reg_lambda=1.0, min_child_weight=1)
  - CV: row-wise KFold(5), seeds 41/42/43 (15 fits), metric Spearman ρ

Primary stop criterion: successive Δρ on mean Spearman. R² is not used.

Writes under Jacky/human-boundary/results/:
  human_model_depth.csv          mean ± sd per n_estimators
  human_model_depth_folds.csv    one row per seed/fold/n_estimators
  human_model_depth_summary.json stop decision + frozen setup

Run:
  RSI09_ROOT=<project> PYTHONPATH=<fork>/Runjia \\
    python Jacky/human-boundary/scripts/run_human_model_depth.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

_REPO = Path(__file__).resolve().parents[3]
_RUNJIA = _REPO / "Runjia"
sys.path.insert(0, str(_RUNJIA))
os.environ.setdefault("RSI09_ROOT", os.environ.get("RSI09_ROOT", ""))
os.environ.setdefault("EXT_OUT", str(_RUNJIA / "results"))

from sgrna.compare.human_baseline import SEEDS, _fold, _splits, load  # noqa: E402

OUT = _REPO / "Jacky" / "human-boundary" / "results"
OUT.mkdir(parents=True, exist_ok=True)

N_FEATURES = 400
# jacky_400_1000 non-tree knobs (XGBoost library defaults / documented human baseline)
FROZEN_HPS = dict(
    max_depth=6,
    learning_rate=0.3,
    subsample=1.0,
    colsample_bytree=1.0,
    reg_lambda=1.0,
    min_child_weight=1,
)
# Start here; --no-extend freezes this list. Otherwise the runner may append
# larger values until successive |Δρ| is unambiguously flat (ρ only).
DEFAULT_GRID = (200, 400, 600, 800, 1000, 1500, 2000, 3000)
# Stop when |Δρ| stays below this for this many successive steps (ρ only).
DELTA_RHO_FLAT = 0.002
FLAT_STREAK_NEEDED = 2


def _arms(grid: list[int]) -> dict:
    return {
        f"n_estimators_{n}": (N_FEATURES, {**FROZEN_HPS, "n_estimators": int(n)})
        for n in grid
    }


def run(
    grid: list[int],
    seeds=SEEDS,
    delta_flat: float = DELTA_RHO_FLAT,
    flat_streak: int = FLAT_STREAK_NEEDED,
    extend: bool = True,
    verbose: bool = True,
):
    """Sweep n_estimators; optionally extend the grid until ρ flattening is clear."""
    X, y = load(verbose=verbose)
    if verbose:
        print(
            f"human model depth experiment: n_features={N_FEATURES}, "
            f"frozen={FROZEN_HPS}, seeds={list(seeds)}, grid={grid}",
            flush=True,
        )

    fold_rows: list[dict] = []
    done: set[tuple] = set()
    folds_path = OUT / "human_model_depth_folds.csv"
    if folds_path.exists():
        prev = pd.read_csv(folds_path)
        fold_rows = prev.to_dict("records")
        done = {
            (int(r["seed"]), int(r["fold"]), int(r["n_estimators"])) for r in fold_rows
        }
        if verbose:
            print(f"  resumed {len(done)} fold rows from {folds_path.name}", flush=True)

    t0 = time.time()
    active = list(grid)

    while True:
        pending = [n for n in active if any(
            (seed, fold, n) not in done
            for seed in seeds
            for fold in range(5)
        )]
        if pending and verbose:
            print(f"  fitting n_estimators in {pending} ...", flush=True)

        for seed in seeds:
            for fold_i, (tr, va) in enumerate(_splits("row-wise", X, None, seed, 5)):
                need = [n for n in active if (seed, fold_i, n) not in done]
                if not need:
                    continue
                scores = _fold(X, y, tr, va, seed, _arms(need))
                for n in need:
                    arm = f"n_estimators_{n}"
                    fold_rows.append(
                        dict(
                            seed=int(seed),
                            fold=int(fold_i),
                            n_estimators=int(n),
                            spearman=float(scores[arm]),
                            n_features=N_FEATURES,
                        )
                    )
                    done.add((seed, fold_i, n))
                pd.DataFrame(fold_rows).to_csv(folds_path, index=False)
                if verbose:
                    bits = "  ".join(
                        f"n={n}:{scores[f'n_estimators_{n}']:.4f}" for n in need
                    )
                    print(
                        f"  seed {seed} fold {fold_i}: {bits}  ({time.time() - t0:.0f}s)",
                        flush=True,
                    )

        summary = _summarise(fold_rows, active)
        summary.to_csv(OUT / "human_model_depth.csv", index=False)
        decision = _stop_decision(summary, delta_flat, flat_streak)
        if verbose:
            print(summary.round(6).to_string(index=False), flush=True)
            print(
                f"  stop? {decision['diminishing_returns_clear']} — {decision['reason']}",
                flush=True,
            )

        if not extend or decision["diminishing_returns_clear"]:
            break

        # Extend past the last grid point if ρ is still climbing.
        last = int(active[-1])
        step = 1000 if last >= 2000 else 500
        nxt = last + step
        if nxt > 8000:
            decision = {
                **decision,
                "diminishing_returns_clear": True,
                "reason": (
                    f"hit safety cap before unambiguous flat (last n_estimators={last}); "
                    "stopping without further extension"
                ),
            }
            break
        if verbose:
            print(f"  extending grid with n_estimators={nxt}", flush=True)
        active.append(nxt)

    meta = dict(
        experiment="human model depth experiment",
        matrix="data/raw/human_feature_matrix.csv",
        n_features=N_FEATURES,
        frozen_hps=FROZEN_HPS,
        cv=dict(scheme="row-wise", n_splits=5, seeds=list(seeds), n_fits=5 * len(seeds)),
        primary_metric="spearman_rho",
        stop_criterion=dict(
            metric="spearman_rho",
            delta_rho_flat=delta_flat,
            flat_streak_needed=flat_streak,
            note="R² is not used for the stop decision",
        ),
        grid_final=active,
        decision=decision,
        elapsed_seconds=round(time.time() - t0, 1),
    )
    (OUT / "human_model_depth_summary.json").write_text(json.dumps(meta, indent=2))
    if verbose:
        print(json.dumps(meta["decision"], indent=2), flush=True)
    return summary, meta


def _summarise(fold_rows: list[dict], grid: list[int]) -> pd.DataFrame:
    d = pd.DataFrame(fold_rows)
    d = d[d.n_estimators.isin(grid)]
    rows = []
    for n in grid:
        sub = d[d.n_estimators == n].spearman.to_numpy(float)
        rows.append(
            dict(
                n_estimators=int(n),
                spearman=float(np.mean(sub)),
                spearman_sd=float(np.std(sub, ddof=1)) if len(sub) > 1 else float("nan"),
                n_fits=int(len(sub)),
                n_features=N_FEATURES,
            )
        )
    out = pd.DataFrame(rows).sort_values("n_estimators").reset_index(drop=True)
    out["delta_spearman"] = out["spearman"].diff()
    return out


def _stop_decision(summary: pd.DataFrame, delta_flat: float, flat_streak: int) -> dict:
    """Diminishing returns from successive Δρ only (Spearman)."""
    deltas = summary["delta_spearman"].to_numpy(float)
    ns = summary["n_estimators"].to_numpy(int)
    rhos = summary["spearman"].to_numpy(float)

    # Earliest index k>=1 such that the next `flat_streak` successive |Δρ| values
    # (ending at some j) are all < delta_flat, and every |Δρ| from that onset to
    # the end of the curve stays < delta_flat.
    begin_at = None
    flat = np.isfinite(deltas) & (np.abs(deltas) < delta_flat)
    flat[0] = False  # diff of first row is NaN
    for k in range(1, len(deltas)):
        if not flat[k]:
            continue
        # require a streak of `flat_streak` flat steps ending at or after k
        # and no later non-flat step
        if k + flat_streak - 1 >= len(deltas):
            continue
        window = flat[k : k + flat_streak]
        if not bool(np.all(window)):
            continue
        if bool(np.all(flat[k:])):
            begin_at = int(ns[k])
            break

    # Also accept: last `flat_streak` steps are flat even if an earlier bump exists,
    # but only mark "clear" when the *tail* is flat for flat_streak steps.
    if begin_at is None and len(deltas) > flat_streak:
        tail = flat[-flat_streak:]
        if bool(np.all(tail)):
            begin_at = int(ns[len(ns) - flat_streak])

    clear = begin_at is not None and len(summary) >= flat_streak + 1
    peak_i = int(np.nanargmax(rhos))
    return dict(
        diminishing_returns_clear=bool(clear),
        diminishing_returns_begin_n_estimators=begin_at,
        peak_n_estimators=int(ns[peak_i]),
        peak_spearman=float(rhos[peak_i]),
        reason=(
            f"from n_estimators={begin_at} onward, successive |Δρ| < {delta_flat} "
            f"(Spearman only; flat_streak>={flat_streak})"
            if clear
            else (
                f"need {flat_streak} successive |Δρ| < {delta_flat} on Spearman; "
                "not yet unambiguous"
            )
        ),
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--grid",
        type=int,
        nargs="+",
        default=list(DEFAULT_GRID),
        help="n_estimators values to evaluate (default starts 200..5000)",
    )
    ap.add_argument(
        "--no-extend",
        action="store_true",
        help="do not append larger n_estimators if the curve is still climbing",
    )
    ap.add_argument(
        "--delta-flat",
        type=float,
        default=DELTA_RHO_FLAT,
        help="|Δρ| threshold for flat successive steps (default 0.002)",
    )
    ap.add_argument(
        "--flat-streak",
        type=int,
        default=FLAT_STREAK_NEEDED,
        help="how many successive flat Δρ steps are required (default 2)",
    )
    args = ap.parse_args()
    if not os.environ.get("RSI09_ROOT"):
        raise SystemExit("set RSI09_ROOT to the folder that contains data/raw/")
    run(
        grid=list(args.grid),
        delta_flat=args.delta_flat,
        flat_streak=args.flat_streak,
        extend=not args.no_extend,
    )


if __name__ == "__main__":
    main()
