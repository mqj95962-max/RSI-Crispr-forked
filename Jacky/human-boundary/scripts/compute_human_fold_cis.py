#!/usr/bin/env python3
"""Fold/seed 95% CIs for human CV claims that already have stored fold files.

Does not refit models and does not mutate original point-estimate files.
Writes companion sidecars under Jacky/human-boundary/results/.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import t as student_t

REPO = Path(__file__).resolve().parents[3]
RUNJIA = REPO / "Runjia" / "results"
OUT = REPO / "Jacky" / "human-boundary" / "results"
ALPHA = 0.05


def fold_ci(values, alpha=ALPHA):
    x = np.asarray(values, float)
    x = x[np.isfinite(x)]
    n = int(len(x))
    if n < 2:
        return dict(n=n, mean=float(x.mean()) if n else float("nan"),
                    sd=float("nan"), se=float("nan"),
                    ci_lo=float("nan"), ci_hi=float("nan"))
    mean = float(x.mean())
    sd = float(x.std(ddof=1))
    se = sd / np.sqrt(n)
    crit = float(student_t.ppf(1 - alpha / 2, n - 1))
    return dict(n=n, mean=mean, sd=sd, se=se,
                ci_lo=mean - crit * se, ci_hi=mean + crit * se,
                t_crit=crit, df=n - 1)


def load_folds(name):
    path = RUNJIA / name
    df = pd.read_csv(path)
    return df, path


def arm_row(claim, point, fold_file, published_source, note=""):
    df, path = load_folds(fold_file)
    stats = fold_ci(df["spearman"])
    match = abs(stats["mean"] - point) < 1e-12 or abs(stats["mean"] - point) < 5e-7
    return dict(
        claim=claim,
        published_point=point,
        fold_mean=stats["mean"],
        point_matches_fold_mean=bool(match),
        n_folds=stats["n"],
        fold_sd=stats["sd"],
        fold_se=stats["se"],
        ci95_lo=stats["ci_lo"],
        ci95_hi=stats["ci_hi"],
        ci_method="student_t_across_stored_cv_folds",
        fold_source=str(path.relative_to(REPO)),
        published_source=published_source,
        note=note or "95% t interval on the stored fold Spearman values from the original CV run; not a bootstrap and not Fisher-z.",
    )


def paired_delta(claim, point, fold_a, fold_b, published_source, note=""):
    a, pa = load_folds(fold_a)
    b, pb = load_folds(fold_b)
    # align on seed+fold when present
    keys = [c for c in ("seed", "fold") if c in a.columns and c in b.columns]
    if keys:
        m = a.merge(b, on=keys, suffixes=("_a", "_b"))
        delta = m["spearman_b"] - m["spearman_a"]
    else:
        delta = b["spearman"].to_numpy(float) - a["spearman"].to_numpy(float)
    stats = fold_ci(delta)
    return dict(
        claim=claim,
        published_point=point,
        fold_mean=stats["mean"],
        point_matches_fold_mean=bool(abs(stats["mean"] - point) < 5e-6),
        n_folds=stats["n"],
        fold_sd=stats["sd"],
        fold_se=stats["se"],
        ci95_lo=stats["ci_lo"],
        ci95_hi=stats["ci_hi"],
        ci_method="student_t_across_paired_stored_cv_folds",
        fold_source=f"{pa.relative_to(REPO)} ; {pb.relative_to(REPO)}",
        published_source=published_source,
        note=note or "Paired fold delta = arm minus baseline on the same seed/fold keys.",
    )


def twin_rows():
    path = RUNJIA / "human_shape_ablation_twin.csv"
    df = pd.read_csv(path)
    rows = []
    parsed = {}
    for _, r in df.iterrows():
        vals = [float(x) for x in str(r["fold_rho"]).split(";") if x]
        parsed[r["arm"]] = np.asarray(vals, float)
        stats = fold_ci(vals)
        rows.append(dict(
            claim=f"twin {r['arm']} spearman",
            published_point=float(r["spearman"]),
            fold_mean=stats["mean"],
            point_matches_fold_mean=bool(abs(stats["mean"] - float(r["spearman"])) < 5e-4),
            n_folds=stats["n"],
            fold_sd=stats["sd"],
            fold_se=stats["se"],
            ci95_lo=stats["ci_lo"],
            ci95_hi=stats["ci_hi"],
            ci_method="student_t_across_stored_twin_fold_rho",
            fold_source=str(path.relative_to(REPO)),
            published_source="Runjia/results/human_shape_ablation_twin.csv",
            note="Table 7 identical-guide-grouped row. spearman_sd in the source file is the seed-level SD, not this 15-fit SD.",
        ))
    if "h_base" in parsed and "h_base+A" in parsed:
        delta = parsed["h_base+A"] - parsed["h_base"]
        stats = fold_ci(delta)
        point = float(df.loc[df.arm == "h_base+A", "spearman"].iloc[0] - df.loc[df.arm == "h_base", "spearman"].iloc[0])
        rows.append(dict(
            claim="twin delta Family A",
            published_point=point,
            fold_mean=stats["mean"],
            point_matches_fold_mean=bool(abs(stats["mean"] - point) < 5e-4),
            n_folds=stats["n"],
            fold_sd=stats["sd"],
            fold_se=stats["se"],
            ci95_lo=stats["ci_lo"],
            ci95_hi=stats["ci_hi"],
            ci_method="student_t_across_paired_stored_twin_fold_rho",
            fold_source=str(path.relative_to(REPO)),
            published_source="Runjia/results/human_shape_ablation_twin.csv",
            note="Paired 15-fit delta for the identical-guide-grouped Table 7 row.",
        ))
    return rows


def main():
    rows = []
    ladder = {
        "regenerated_base": ("folds_human_regenerated_base.csv", 0.38187893500200587),
        "base_plus_a_flank": ("folds_human_base_plus_a_flank.csv", 0.43433286338162846),
        "a_flank_only": ("folds_human_a_flank_only.csv", 0.3410916695510318),
        "shared_published_cols": ("folds_human_shared.csv", 0.4024499117868404),
    }
    for arm, (ff, pt) in ladder.items():
        rows.append(arm_row(
            f"ladder {arm}", pt, ff, "Jacky/human-boundary/results/human_ladder.csv",
            note="Seed 41, 5 random-row folds. Existing sidecar human_ladder_with_uncertainty.csv stores SD/SE; this adds the t interval.",
        ))
    rows.append(paired_delta(
        "ladder delta base to base+A", 0.05245392837962259,
        "folds_human_regenerated_base.csv", "folds_human_base_plus_a_flank.csv",
        "Jacky/human-boundary/results/human_ladder.csv",
    ))

    gc = {
        "base": ("folds_humangc_base.csv", 0.38187893500200587),
        "base_plus_gc_gc2": ("folds_humangc_base_plus_gc_gc2.csv", 0.38120656404395736),
        "gc_gc2_only": ("folds_humangc_only.csv", 0.058103011361169764),
    }
    for arm, (ff, pt) in gc.items():
        rows.append(arm_row(f"gc ablation {arm}", pt, ff,
                            "Jacky/human-boundary/results/human_gc_feature_ablation.csv"))
    rows.append(paired_delta(
        "gc ablation delta base to base+GC+GC2",
        0.38120656404395736 - 0.38187893500200587,
        "folds_humangc_base.csv", "folds_humangc_base_plus_gc_gc2.csv",
        "Jacky/human-boundary/results/human_gc_feature_ablation.csv",
    ))

    strand_map = {
        "base": ("folds_hstrand_base.csv", 0.38187893500200587),
        "base+a_flank": ("folds_hstrand_base_a.csv", 0.43433286338162846),
        "base+strand": ("folds_hstrand_base_strand.csv", 0.3814686879533396),
        "base+strand+a_flank": ("folds_hstrand_base_strand_a.csv", 0.4297753472694156),
        "base+up1000_purine": ("folds_hstrand_base_purine.csv", 0.3833073941482379),
    }
    for arm, (ff, pt) in strand_map.items():
        rows.append(arm_row(f"strand CV {arm}", pt, ff,
                            "Jacky/human-boundary/results/human_strand_family_a.csv"))
    rows.append(paired_delta(
        "strand Family A delta given strand", 0.04830665931607597,
        "folds_hstrand_base_strand.csv", "folds_hstrand_base_strand_a.csv",
        "Jacky/human-boundary/results/human_strand_audit.json",
    ))
    rows.append(paired_delta(
        "strand Family A delta over base", 0.052453928379622594,
        "folds_hstrand_base.csv", "folds_hstrand_base_a.csv",
        "Jacky/human-boundary/results/human_strand_audit.json",
    ))

    chrom = {
        "K562_DNase": ("folds_base_plus_K562_DNase.csv", 0.385263059833968, 0.0033840598339680006),
        "K562_ATAC": ("folds_base_plus_K562_ATAC.csv", 0.3830713776170125, 0.0011923776170124634),
        "K562_DNase+ATAC": ("folds_base_plus_dnase_atac.csv", 0.3871684410135007, 0.005289441013500651),
    }
    for arm, (ff, rho, delta) in chrom.items():
        rows.append(arm_row(
            f"chromatin CV {arm}", rho, ff,
            "Jacky/human-boundary/results/human_chromatin.csv",
            note="CV rho of base+track. Published delta subtracts the full-cohort ladder base 0.381879; DNase arms drop guides with missing signal, so the delta CI is the plus-track fold interval shifted by that constant, not a paired same-row delta.",
        ))
        df, path = load_folds(ff)
        stats = fold_ci(df["spearman"] - 0.381879)
        rows.append(dict(
            claim=f"chromatin delta {arm}",
            published_point=delta,
            fold_mean=stats["mean"],
            point_matches_fold_mean=bool(abs(stats["mean"] - delta) < 5e-6),
            n_folds=stats["n"],
            fold_sd=stats["sd"],
            fold_se=stats["se"],
            ci95_lo=stats["ci_lo"],
            ci95_hi=stats["ci_hi"],
            ci_method="student_t_on_plus_track_folds_minus_published_base_constant",
            fold_source=str(path.relative_to(REPO)),
            published_source="Jacky/human-boundary/results/human_chromatin.csv",
            note="Matches the published delta definition (plus-track CV mean minus ladder base 0.381879).",
        ))

    # H6: delta_vs_base / delta_vs_baseA from stored folds
    h6 = pd.read_csv(OUT / "human_h6_chromatin.csv")
    for _, r in h6.iterrows():
        if r["arm"] in ("base", "baseA"):
            ff = "folds_h6_base.csv" if r["arm"] == "base" else "folds_h6_baseA.csv"
            rows.append(arm_row(
                f"H6 {r['arm']}", float(r["spearman"]), ff,
                "Jacky/human-boundary/results/human_h6_chromatin.csv",
            ))
            continue
        track = r["track"]
        if r["arm"] == "base+track":
            ff = f"folds_h6_base_{track}.csv"
            base_ff = "folds_h6_base.csv"
            delta_pt = float(r["delta_vs_base"])
            delta_claim = f"H6 delta_vs_base {track}"
        else:
            ff = f"folds_h6_baseA_{track}.csv"
            base_ff = "folds_h6_baseA.csv"
            delta_pt = float(r["delta_vs_baseA"])
            delta_claim = f"H6 delta_vs_baseA {track}"
        if not (RUNJIA / ff).exists():
            rows.append(dict(
                claim=f"H6 {r['arm']} {track}",
                published_point=float(r["spearman"]),
                fold_mean=float("nan"),
                point_matches_fold_mean=False,
                n_folds=0,
                fold_sd=float("nan"), fold_se=float("nan"),
                ci95_lo=float("nan"), ci95_hi=float("nan"),
                ci_method="missing_fold_file",
                fold_source=ff,
                published_source="Jacky/human-boundary/results/human_h6_chromatin.csv",
                note="Fold file absent; needs a rerun.",
            ))
            continue
        rows.append(arm_row(
            f"H6 {r['arm']} {track}", float(r["spearman"]), ff,
            "Jacky/human-boundary/results/human_h6_chromatin.csv",
        ))
        rows.append(paired_delta(
            delta_claim, delta_pt, base_ff, ff,
            "Jacky/human-boundary/results/human_h6_chromatin.csv",
        ))

    extras = {
        "baseA_shape": ("folds_hdisc_baseA_shape.csv", 0.4218932550978443),
        "baseA_mechanics": ("folds_hdisc_baseA_mechanics.csv", 0.43427372944744613),
        "baseA_folding": ("folds_hdisc_baseA_folding.csv", 0.43168444709890885),
        "baseA_shape_mech_fold": ("folds_hdisc_baseA_all.csv", 0.43099296679959964),
        "baseA_champion": ("folds_hdisc_baseA_champion.csv", 0.43433286338162846),
    }
    for arm, (ff, pt) in extras.items():
        rows.append(arm_row(f"discovery extras {arm}", pt, ff,
                            "Jacky/human-boundary/results/human_discovery_ladder.csv"))

    grouped = {
        "base_gene": ("folds_hdisc_grp_base_gene.csv", 0.29720203169274806),
        "baseA_gene": ("folds_hdisc_grp_baseA_gene.csv", 0.3413237766508147),
        "base_random": ("folds_hdisc_grp_base_random.csv", 0.38187893500200587),
        "baseA_random": ("folds_hdisc_grp_baseA_random.csv", 0.43433286338162846),
    }
    for arm, (ff, pt) in grouped.items():
        rows.append(arm_row(f"gene-grouped {arm}", pt, ff,
                            "Jacky/human-boundary/results/human_discovery_grouped.csv",
                            note="Stored human_discovery_grouped.csv has empty spearman_sd; fold files supply the interval. Gene folds are seed 41 only."))
    rows.append(paired_delta(
        "gene-grouped delta base to base+A",
        0.3413237766508147 - 0.29720203169274806,
        "folds_hdisc_grp_base_gene.csv", "folds_hdisc_grp_baseA_gene.csv",
        "Jacky/human-boundary/results/human_discovery_grouped.csv",
    ))

    cap = {
        "base_champion": ("folds_hdisc_confirm_base_champion.csv", 0.38349622282001566),
        "base_human_hps": ("folds_hdisc_confirm_base_human_hps.csv", 0.47415633214721825),
        "baseA_champion": ("folds_hdisc_confirm_baseA_champion.csv", 0.4309916182077684),
        "baseA_human_hps": ("folds_hdisc_confirm_baseA_human_hps.csv", 0.5011070813982946),
    }
    for arm, (ff, pt) in cap.items():
        rows.append(arm_row(
            f"capacity 3seed {arm}", pt, ff,
            "Jacky/human-boundary/results/human_discovery_capacity_3seed.csv",
            note="15 fits = seeds 41-43 x 5 folds. Source spearman_sd is the SD of 3 seed means, not this 15-fit SD. Interval here is the t interval across the 15 stored fold scores.",
        ))

    rows.extend(twin_rows())

    df = pd.DataFrame(rows)
    out = OUT / "human_cv_fold_cis.csv"
    df.to_csv(out, index=False)
    summary = dict(
        n_claims=int(len(df)),
        n_point_mismatch=int((~df["point_matches_fold_mean"]).sum()),
        mismatches=df.loc[~df["point_matches_fold_mean"], ["claim", "published_point", "fold_mean"]].to_dict(orient="records"),
        method="Two-sided 95% Student-t interval on stored CV fold (or twin fold_rho) Spearman values. Original point files were not rewritten.",
    )
    (OUT / "human_cv_fold_cis_summary.json").write_text(json.dumps(summary, indent=2))
    print(df[["claim", "published_point", "fold_mean", "ci95_lo", "ci95_hi", "point_matches_fold_mean"]].to_string(index=False))
    print("mismatches", summary["n_point_mismatch"])
    print("wrote", out)


if __name__ == "__main__":
    main()
