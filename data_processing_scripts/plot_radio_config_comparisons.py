#!/usr/bin/env python3
"""Compare delay components across 5G-LENA radio configurations."""

import argparse
import ast
import os
import re
from dataclasses import dataclass
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import ScalarFormatter
import numpy as np
import pandas as pd


REPO_ROOT = Path(__file__).resolve().parents[1]
DATASETS_ROOT = REPO_ROOT.parent / "datasets"
DEFAULT_DATA_DIR = (
    DATASETS_ROOT
    / "sim_vary_config_traffic/seed3_1000s/delay_decomposition_data"
)
DEFAULT_BASELINE_DIR = (
    DATASETS_ROOT / "sim_benchmarking_traffic/delay_decomposition_data"
)
DEFAULT_OUTPUT_DIR = REPO_ROOT / "results/compare_configs_sim"
DEFAULT_SEED_DATA_ROOT = DATASETS_ROOT / "sim_vary_config_traffic"
DEFAULT_CAMPAIGN_SCRIPT = (
    REPO_ROOT
    / "ns3-code/contrib/nr/examples/5G-LENA-digital-twin-script/"
    "run-parallel-benchmarking-sims.py"
)

CSV_SUFFIX = "_5Glena_delay_decomposition.csv"
METRICS = (
    ("ran_delay_ms", "RAN delay"),
    ("frame_alignment_delay_ms", "Frame-alignment delay"),
    ("scheduling_delay_ms", "Scheduling delay"),
    ("queueing_delay_ms", "Queuing delay"),
    ("tx_retx_delay_ms", "Tx + retransmission delay"),
    ("segmentation_delay_ms", "Segmentation delay"),
)
METRIC_COLUMNS = tuple(column for column, _ in METRICS)
CONDITION_COLUMNS = (
    "harq_retransmissions_per_pkt",
    "rlc_segments_per_pkt",
)
INPUT_COLUMNS = ("pkt_id", *METRIC_COLUMNS, *CONDITION_COLUMNS)
QUEUE_STATE_INPUT_COLUMNS = (
    "pkt_id",
    "ran_delay_ms",
    "backlog",
    "pre_hol_wait_ms",
    "queueing_delay_ms",
    "tx_retx_delay_ms",
    "segmentation_delay_ms",
    "reordering_delay_ms",
)
QUEUE_STATE_COMPONENTS = (
    ("pre_hol_wait_ms", "Pre-HOL backlog wait", "#C44E52"),
    ("remaining_queueing_delay_ms", "Remaining queueing", "#E6AB02"),
    ("tx_retx_delay_ms", "Tx + retransmission", "#4C78A8"),
    ("segmentation_delay_ms", "Segmentation", "#7A5195"),
    ("reordering_delay_ms", "Reordering", "#9E9E9E"),
)
MIN_CATEGORY_SAMPLES = 1_000
MIN_SR_GROUP_SAMPLES = 100
SEED_DIRECTORY_PATTERN = re.compile(r"^seed(\d+)_300s$")

# Two-sided 95% Student-t critical values.  The seed figures currently use
# five repetitions (four degrees of freedom), but keeping the small table
# makes the calculation valid if more equal-duration seeds are added later.
T_CRITICAL_95 = {
    1: 12.706,
    2: 4.303,
    3: 3.182,
    4: 2.776,
    5: 2.571,
    6: 2.447,
    7: 2.365,
    8: 2.306,
    9: 2.262,
    10: 2.228,
    11: 2.201,
    12: 2.179,
    13: 2.160,
    14: 2.145,
    15: 2.131,
    16: 2.120,
    17: 2.110,
    18: 2.101,
    19: 2.093,
    20: 2.086,
    21: 2.080,
    22: 2.074,
    23: 2.069,
    24: 2.064,
    25: 2.060,
    26: 2.056,
    27: 2.052,
    28: 2.048,
    29: 2.045,
    30: 2.042,
}

SHORT_COMPARISON_TITLES = {
    "k2": "K2",
    "numerology": "Numerology",
    "bootstrap_grant": "Bootstrap grant",
    "tdd": "TDD",
    "sr_periodicity": "SR periodicity",
}

PROFILE_LABELS = {
    "baseline": "Baseline",
    "high_ul_tdd": "High-UL TDD",
    "moderate_ul_tdd": "Moderate-UL TDD",
    "low_ul_tdd": "Low-UL TDD",
    "increase_bootstrap_grant_size_10Prbs": "Bootstrap grant: 10 PRBs",
    "increase_bootstrap_grant_size_20Prbs": "Bootstrap grant: 20 PRBs",
    "increase_numerology": "Numerology 2",
    "reduce_k2_delay": "K2 = 2 slots",
    "long_sr": "SR periodicity: 20 slots",
}
PROFILE_ORDER = tuple(PROFILE_LABELS)

# Keep the complete plotting catalogue independent of which subset is currently
# enabled in RADIO_CONFIGS by the simulation runner.
RADIO_PROFILE_OVERRIDES = {
    "high_ul_tdd": {
        "tddPattern": "DL|DL|DL|DL|DL|DL|F|UL|UL|UL",
        "srPeriodicitySlots": 10,
        "srOffsetSlots": 6,
    },
    "moderate_ul_tdd": {
        "tddPattern": "DL|DL|DL|DL|DL|DL|DL|F|UL|UL",
        "srPeriodicitySlots": 10,
        "srOffsetSlots": 7,
    },
    "low_ul_tdd": {
        "tddPattern": "DL|DL|DL|DL|DL|DL|DL|DL|F|UL",
        "srPeriodicitySlots": 10,
        "srOffsetSlots": 8,
    },
    "increase_bootstrap_grant_size_10Prbs": {"bootstrapGrantPrbs": 10},
    "increase_bootstrap_grant_size_20Prbs": {"bootstrapGrantPrbs": 20},
    "increase_numerology": {
        "numerology": 2,
        "srPeriodicitySlots": 20,
        "srOffsetSlots": 3,
    },
    "reduce_k2_delay": {"n2DelaySlots": 2},
    "long_sr": {"srPeriodicitySlots": 20, "srOffsetSlots": 3},
}
MARKERS = ("o", "s", "^", "D", "v", "P", "X", "<", ">", "h")
COLORS = ("#222222", "#2878B5", "#E07A2D", "#3A923A")

# Paper figures are scaled substantially when included in the IEEE two-column
# layout.  Keep the source typography large enough to remain readable there.
BASE_FONT_SIZE = 18
TICK_FONT_SIZE = 16
LABEL_FONT_SIZE = 20
TITLE_FONT_SIZE = 22
FIGURE_TITLE_FONT_SIZE = 25
LEGEND_FONT_SIZE = 18

plt.rcParams.update(
    {
        "font.size": BASE_FONT_SIZE,
        "axes.titlesize": TITLE_FONT_SIZE,
        "axes.labelsize": LABEL_FONT_SIZE,
        "xtick.labelsize": TICK_FONT_SIZE,
        "ytick.labelsize": TICK_FONT_SIZE,
        "legend.fontsize": LEGEND_FONT_SIZE,
        "figure.titlesize": FIGURE_TITLE_FONT_SIZE,
    }
)


@dataclass(frozen=True)
class RunPoint:
    name: str
    value: float
    tick_label: str


@dataclass(frozen=True)
class Sweep:
    title: str
    x_label: str
    runs: tuple[RunPoint, ...]


@dataclass(frozen=True)
class RunStatistics:
    sample_count: int
    mean: dict[str, float]
    median: dict[str, float]
    p95: dict[str, float]
    median_segments: float
    initial_sr_fraction_pct: float
    matched_sr_count: int
    unmatched_sr_count: int
    mean_ran_delay_matched_sr: float
    mean_ran_delay_unmatched_sr: float


@dataclass(frozen=True)
class CategoryStatistics:
    sample_count: int
    median: float
    p95: float


@dataclass(frozen=True)
class QueueStateStatistics:
    sample_count: int
    mean_ran_delay_ms: float
    component_means: dict[str, float]


@dataclass(frozen=True)
class SeedSummary:
    sample_count: int
    mean: float
    standard_deviation: float
    ci95_low: float
    ci95_high: float

    @property
    def ci95_half_width(self) -> float:
        return self.ci95_high - self.mean


@dataclass(frozen=True)
class ComparisonProfile:
    name: str
    label: str


@dataclass(frozen=True)
class ComparisonGroup:
    slug: str
    title: str
    profiles: tuple[ComparisonProfile, ...]


def format_number(value: float) -> str:
    return f"{value:g}"


def read_campaign_assignments(campaign_script: Path) -> dict[str, object]:
    """Read literal traffic and radio definitions without executing the runner."""
    tree = ast.parse(campaign_script.read_text(), filename=str(campaign_script))
    requested = {
        "PACKET_SIZE_RUNS",
        "INTER_PACKET_TIME_RUNS",
        "RADIO_DEFAULTS",
    }
    assignments: dict[str, object] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name) and target.id in requested:
            assignments[target.id] = ast.literal_eval(node.value)

    missing = sorted(requested.difference(assignments))
    if missing:
        raise ValueError(
            f"could not read {', '.join(missing)} from campaign script "
            f"{campaign_script}"
        )
    return assignments


def parse_interval_ms(value: object) -> float:
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*ms\s*", str(value))
    if match is None:
        raise ValueError(f"unsupported delayInterval value: {value!r}")
    return float(match.group(1))


def build_sweeps(assignments: dict[str, object]) -> tuple[Sweep, Sweep]:
    packet_runs = assignments["PACKET_SIZE_RUNS"]
    interval_runs = assignments["INTER_PACKET_TIME_RUNS"]

    packet_points = []
    for run in packet_runs:
        value = float(run["args"]["delayPktSize"])
        packet_points.append(
            RunPoint(run["name"], value, format_number(value))
        )
    packet_points.sort(key=lambda point: point.value)

    interval_points = []
    for run in interval_runs:
        value = parse_interval_ms(run["args"]["delayInterval"])
        interval_points.append(
            RunPoint(run["name"], value, format_number(value))
        )
    # Preserve the convention used in the earlier sweep figures: offered load
    # increases from left to right as the inter-packet interval decreases.
    interval_points.sort(key=lambda point: point.value, reverse=True)

    return (
        Sweep(
            title="Packet-size sweep",
            x_label="Packet size (bytes)",
            runs=tuple(packet_points),
        ),
        Sweep(
            title="Inter-packet-time sweep",
            x_label="Inter-packet interval (ms; offered load increases →)",
            runs=tuple(interval_points),
        ),
    )


def compact_tdd_pattern(pattern: str) -> str:
    """Return the shortest repeating D/F/U/S representation of a TDD pattern."""
    slots = pattern.split("|")
    for period in range(1, len(slots) + 1):
        if len(slots) % period == 0 and slots == slots[:period] * (len(slots) // period):
            slots = slots[:period]
            break
    abbreviations = {"DL": "D", "F": "F", "UL": "U", "S": "S"}
    try:
        return "".join(abbreviations[slot] for slot in slots)
    except KeyError as exc:
        raise ValueError(f"unsupported TDD slot type in {pattern!r}") from exc


def build_comparison_groups(
    assignments: dict[str, object],
) -> tuple[ComparisonGroup, ...]:
    defaults = assignments["RADIO_DEFAULTS"]

    def setting(profile: str, name: str) -> object:
        if profile == "baseline":
            return defaults[name]
        return RADIO_PROFILE_OVERRIDES[profile].get(name, defaults[name])

    baseline_tdd = compact_tdd_pattern(str(setting("baseline", "tddPattern")))
    return (
        ComparisonGroup(
            slug="k2",
            title="K2 timing",
            profiles=(
                ComparisonProfile(
                    "baseline",
                    f"K2 = {setting('baseline', 'n2DelaySlots')} slots (baseline)",
                ),
                ComparisonProfile(
                    "reduce_k2_delay",
                    f"K2 = {setting('reduce_k2_delay', 'n2DelaySlots')} slots",
                ),
            ),
        ),
        ComparisonGroup(
            slug="numerology",
            title="Numerology",
            profiles=(
                ComparisonProfile(
                    "baseline",
                    f"Numerology {setting('baseline', 'numerology')} (baseline)",
                ),
                ComparisonProfile(
                    "increase_numerology",
                    f"Numerology {setting('increase_numerology', 'numerology')}",
                ),
            ),
        ),
        ComparisonGroup(
            slug="bootstrap_grant",
            title="Bootstrap grant size",
            profiles=(
                ComparisonProfile(
                    "baseline",
                    "Bootstrap grant: "
                    f"{setting('baseline', 'bootstrapGrantPrbs')} PRBs (baseline)",
                ),
                ComparisonProfile(
                    "increase_bootstrap_grant_size_10Prbs",
                    "Bootstrap grant: "
                    f"{setting('increase_bootstrap_grant_size_10Prbs', 'bootstrapGrantPrbs')} PRBs",
                ),
                ComparisonProfile(
                    "increase_bootstrap_grant_size_20Prbs",
                    "Bootstrap grant: "
                    f"{setting('increase_bootstrap_grant_size_20Prbs', 'bootstrapGrantPrbs')} PRBs",
                ),
            ),
        ),
        ComparisonGroup(
            slug="tdd",
            title="TDD frame structure (F corresponds to OAI S)",
            profiles=(
                ComparisonProfile(
                    "baseline",
                    f"{baseline_tdd} (baseline)",
                ),
                *(
                    ComparisonProfile(
                        profile,
                        compact_tdd_pattern(str(setting(profile, "tddPattern"))),
                    )
                    for profile in (
                        "high_ul_tdd",
                        "moderate_ul_tdd",
                        "low_ul_tdd",
                    )
                ),
            ),
        ),
        ComparisonGroup(
            slug="sr_periodicity",
            title="Scheduling-request periodicity",
            profiles=(
                ComparisonProfile(
                    "baseline",
                    "SR periodicity: "
                    f"{setting('baseline', 'srPeriodicitySlots')} slots (baseline)",
                ),
                ComparisonProfile(
                    "long_sr",
                    "SR periodicity: "
                    f"{setting('long_sr', 'srPeriodicitySlots')} slots",
                ),
            ),
        ),
    )


def find_run_csvs(profile_dir: Path) -> dict[str, Path]:
    pattern = re.compile(rf"^([ae]\d+){re.escape(CSV_SUFFIX)}$")
    runs = {}
    for path in sorted(profile_dir.glob(f"*{CSV_SUFFIX}")):
        match = pattern.fullmatch(path.name)
        if match:
            runs[match.group(1)] = path
    return runs


def profile_sort_key(name: str) -> tuple[int, str]:
    try:
        return PROFILE_ORDER.index(name), name
    except ValueError:
        return len(PROFILE_ORDER), name


def profile_label(name: str) -> str:
    return PROFILE_LABELS.get(name, name.replace("_", " ").title())


def aggregate_profile_label(profile: str, label: str) -> str:
    """Return the compact label used by the aggregate comparison figures."""
    if profile in {"high_ul_tdd", "moderate_ul_tdd", "low_ul_tdd"}:
        return PROFILE_LABELS[profile]
    if profile.startswith("increase_bootstrap_grant_size"):
        return label.replace("Bootstrap grant: ", "Grant: ")
    return label


def discover_seed_directories(seed_data_root: Path) -> dict[str, Path]:
    """Find equal-duration seed datasets containing decomposition CSVs."""
    discovered: list[tuple[int, str, Path]] = []
    for path in seed_data_root.iterdir():
        match = SEED_DIRECTORY_PATTERN.fullmatch(path.name)
        data_dir = path / "delay_decomposition_data"
        if match is not None and data_dir.is_dir():
            discovered.append((int(match.group(1)), path.name, data_dir))
    if len(discovered) < 2:
        raise ValueError(
            "at least two seed*_300s/delay_decomposition_data directories are "
            f"required under {seed_data_root}"
        )
    return {
        name: data_dir
        for _, name, data_dir in sorted(discovered, key=lambda item: item[0])
    }


def summarise_seed_values(values: list[float], description: str) -> SeedSummary:
    """Calculate the mean and two-sided 95% Student-t CI across seeds."""
    array = np.asarray(values, dtype=float)
    if len(array) < 2 or not np.isfinite(array).all():
        raise ValueError(
            f"{description} requires at least two finite seed estimates; got {values}"
        )
    degrees_of_freedom = len(array) - 1
    if degrees_of_freedom not in T_CRITICAL_95:
        raise ValueError(
            "95% Student-t confidence intervals support at most 31 seeds; "
            f"got {len(array)} for {description}"
        )
    mean = float(array.mean())
    standard_deviation = float(array.std(ddof=1))
    half_width = (
        T_CRITICAL_95[degrees_of_freedom]
        * standard_deviation
        / np.sqrt(len(array))
    )
    return SeedSummary(
        sample_count=len(array),
        mean=mean,
        standard_deviation=standard_deviation,
        ci95_low=mean - half_width,
        ci95_high=mean + half_width,
    )


def add_seed_summary_record(
    records: list[dict[str, object]],
    seed_names: tuple[str, ...],
    values: list[float],
    *,
    figure: str,
    profile: str,
    grouping: str,
    statistic: str,
) -> SeedSummary:
    summary = summarise_seed_values(
        values,
        f"{figure}/{profile}/{grouping}/{statistic}",
    )
    record: dict[str, object] = {
        "figure": figure,
        "profile": profile,
        "grouping": grouping,
        "statistic": statistic,
        "seed_count": summary.sample_count,
        "across_seed_mean": summary.mean,
        "across_seed_standard_deviation": summary.standard_deviation,
        "ci95_low": summary.ci95_low,
        "ci95_high": summary.ci95_high,
    }
    record.update(dict(zip(seed_names, values, strict=True)))
    records.append(record)
    return summary


def discover_profiles(
    data_dir: Path,
    baseline_dir: Path | None,
) -> dict[str, Path]:
    profiles = {
        path.name: path
        for path in data_dir.iterdir()
        if path.is_dir() and find_run_csvs(path)
    }
    if baseline_dir is not None:
        if "baseline" in profiles and profiles["baseline"] != baseline_dir:
            raise ValueError(
                "a baseline profile exists under --data-dir and --baseline-dir "
                "specifies a different directory"
            )
        profiles["baseline"] = baseline_dir
    if not profiles:
        raise ValueError(f"no radio-configuration CSV directories found in {data_dir}")
    return dict(sorted(profiles.items(), key=lambda item: profile_sort_key(item[0])))


def accumulate_conditioned_samples(
    frame: pd.DataFrame,
    samples: dict[str, dict[int, list[np.ndarray]]],
) -> None:
    samples["overall"].setdefault(0, []).append(
        frame["ran_delay_ms"].dropna().to_numpy(copy=True)
    )
    conditions = {
        "harq": "harq_retransmissions_per_pkt",
        "segments": "rlc_segments_per_pkt",
    }
    for condition, category_column in conditions.items():
        selected = frame.loc[:, [category_column, "ran_delay_ms"]].dropna()
        selected = selected.loc[
            selected[category_column].ge(0)
            & np.isclose(selected[category_column] % 1, 0)
        ].copy()
        selected[category_column] = selected[category_column].astype(int)
        for category, values in selected.groupby(category_column, sort=False):
            samples[condition].setdefault(int(category), []).append(
                values["ran_delay_ms"].to_numpy(copy=True)
            )


def load_run_statistics(
    csv_path: Path,
    conditioned_samples: dict[str, dict[int, list[np.ndarray]]],
) -> RunStatistics:
    try:
        frame = pd.read_csv(
            csv_path,
            usecols=INPUT_COLUMNS,
            memory_map=True,
        )
    except ValueError as exc:
        raise ValueError(
            f"{csv_path} does not contain all required columns: "
            + ", ".join(INPUT_COLUMNS)
        ) from exc

    frame[list(INPUT_COLUMNS)] = frame[list(INPUT_COLUMNS)].apply(
        pd.to_numeric, errors="coerce"
    )
    frame = frame.replace([np.inf, -np.inf], np.nan)
    frame = frame.loc[
        frame["pkt_id"].gt(0)
        & frame["pkt_id"].ne(1)
        & frame["ran_delay_ms"].ge(0)
    ]
    accumulate_conditioned_samples(frame, conditioned_samples)
    initial_sr_matches = frame[
        ["frame_alignment_delay_ms", "scheduling_delay_ms"]
    ].notna().all(axis=1)
    matched_sr_ran_delay = frame.loc[initial_sr_matches, "ran_delay_ms"]
    unmatched_sr_ran_delay = frame.loc[~initial_sr_matches, "ran_delay_ms"]

    complete_frame = frame.dropna(subset=METRIC_COLUMNS)
    if complete_frame.empty:
        raise ValueError(f"{csv_path} has no usable delay packets after filtering")

    segment_counts = frame["rlc_segments_per_pkt"].dropna()
    segment_counts = segment_counts.loc[
        segment_counts.ge(1) & np.isclose(segment_counts % 1, 0)
    ]
    if segment_counts.empty:
        raise ValueError(f"{csv_path} has no usable RLC segment counts after filtering")

    values = complete_frame.loc[:, METRIC_COLUMNS]
    means = values.mean()
    quantiles = values.quantile([0.5, 0.95])
    return RunStatistics(
        sample_count=len(complete_frame),
        mean={column: float(means[column]) for column in METRIC_COLUMNS},
        median={column: float(quantiles.at[0.5, column]) for column in METRIC_COLUMNS},
        p95={column: float(quantiles.at[0.95, column]) for column in METRIC_COLUMNS},
        median_segments=float(segment_counts.median()),
        initial_sr_fraction_pct=float(100 * initial_sr_matches.mean()),
        matched_sr_count=len(matched_sr_ran_delay),
        unmatched_sr_count=len(unmatched_sr_ran_delay),
        mean_ran_delay_matched_sr=float(matched_sr_ran_delay.mean()),
        mean_ran_delay_unmatched_sr=float(unmatched_sr_ran_delay.mean()),
    )


def summarise_conditioned_samples(
    samples: dict[str, dict[int, list[np.ndarray]]],
) -> dict[str, dict[int, CategoryStatistics]]:
    result = {}
    for condition, category_samples in samples.items():
        result[condition] = {}
        for category, arrays in sorted(category_samples.items()):
            values = np.concatenate(arrays)
            quantiles = np.quantile(values, [0.5, 0.95])
            result[condition][category] = CategoryStatistics(
                sample_count=len(values),
                median=float(quantiles[0]),
                p95=float(quantiles[1]),
            )
    return result


def load_profile_statistics(
    profiles: dict[str, Path],
    sweeps: tuple[Sweep, Sweep],
) -> tuple[
    dict[str, dict[str, RunStatistics]],
    dict[str, dict[str, dict[int, CategoryStatistics]]],
]:
    required_runs = {point.name for sweep in sweeps for point in sweep.runs}
    all_statistics = {}
    all_conditioned_statistics = {}
    for profile, directory in profiles.items():
        runs = find_run_csvs(directory)
        missing_runs = sorted(required_runs.difference(runs))
        if missing_runs:
            raise ValueError(
                f"profile {profile!r} is missing delay-decomposition CSVs for: "
                + ", ".join(missing_runs)
            )

        print(f"Loading {profile_label(profile)} from {directory}")
        profile_statistics = {}
        conditioned_samples: dict[str, dict[int, list[np.ndarray]]] = {
            "overall": {},
            "harq": {},
            "segments": {},
        }
        total_samples = 0
        for run in sorted(required_runs):
            statistics = load_run_statistics(runs[run], conditioned_samples)
            profile_statistics[run] = statistics
            total_samples += statistics.sample_count
        all_statistics[profile] = profile_statistics
        conditioned_statistics = summarise_conditioned_samples(conditioned_samples)
        all_conditioned_statistics[profile] = conditioned_statistics
        harq_counts = {
            category: statistics.sample_count
            for category, statistics in conditioned_statistics["harq"].items()
        }
        segment_counts = {
            category: statistics.sample_count
            for category, statistics in conditioned_statistics["segments"].items()
        }
        print(
            f"Loaded {len(profile_statistics)} runs and {total_samples:,} "
            f"complete delay-component observations for {profile_label(profile)}; "
            f"HARQ counts {harq_counts}; segment counts {segment_counts}"
        )
    return all_statistics, all_conditioned_statistics


def load_seed_datasets(
    seed_directories: dict[str, Path],
    sweeps: tuple[Sweep, Sweep],
    required_profiles: set[str],
) -> tuple[
    dict[str, dict[str, Path]],
    dict[str, dict[str, dict[str, RunStatistics]]],
    dict[str, dict[str, dict[str, dict[int, CategoryStatistics]]]],
]:
    """Load the complete rectangular seed/configuration/run dataset."""
    seed_profiles: dict[str, dict[str, Path]] = {}
    seed_run_statistics = {}
    seed_conditioned_statistics = {}
    for seed, data_dir in seed_directories.items():
        profiles = discover_profiles(data_dir, baseline_dir=None)
        missing_profiles = sorted(required_profiles.difference(profiles))
        if missing_profiles:
            raise ValueError(
                f"seed dataset {seed!r} is missing configuration directories: "
                + ", ".join(missing_profiles)
            )
        profiles = {
            name: path for name, path in profiles.items() if name in required_profiles
        }
        print(f"Loading seed dataset {seed} from {data_dir}")
        run_statistics, conditioned_statistics = load_profile_statistics(
            profiles,
            sweeps,
        )
        seed_profiles[seed] = profiles
        seed_run_statistics[seed] = run_statistics
        seed_conditioned_statistics[seed] = conditioned_statistics
    return seed_profiles, seed_run_statistics, seed_conditioned_statistics


def statistic_output_path(
    output_dir: Path,
    comparison: ComparisonGroup,
    statistic: str,
) -> Path:
    return output_dir / f"radio_config_{comparison.slug}_comparison_{statistic}.png"


def plot_comparison(
    profile_statistics: dict[str, dict[str, RunStatistics]],
    sweeps: tuple[Sweep, Sweep],
    comparison: ComparisonGroup,
    output_path: Path,
    percentile_range: bool,
) -> None:
    profiles = [profile.name for profile in comparison.profiles]
    styles = {
        profile: (COLORS[index % len(COLORS)], MARKERS[index % len(MARKERS)])
        for index, profile in enumerate(profiles)
    }
    statistic_name = "Median" if percentile_range else "Mean"

    fig, axes = plt.subplots(
        len(METRICS),
        len(sweeps),
        figsize=(22, 29),
        squeeze=False,
    )
    profile_span = 0.28
    profile_offsets = np.linspace(
        -profile_span / 2,
        profile_span / 2,
        len(profiles),
    )

    for row, (metric, metric_label) in enumerate(METRICS):
        for column, sweep in enumerate(sweeps):
            axis = axes[row, column]
            base_x = np.arange(len(sweep.runs), dtype=float)
            for profile_index, profile in enumerate(profiles):
                color, marker = styles[profile]
                x = base_x + profile_offsets[profile_index]
                run_statistics = profile_statistics[profile]
                if percentile_range:
                    center = np.array(
                        [run_statistics[point.name].median[metric] for point in sweep.runs]
                    )
                    p95 = np.array(
                        [run_statistics[point.name].p95[metric] for point in sweep.runs]
                    )
                    axis.errorbar(
                        x,
                        center,
                        yerr=np.vstack((np.zeros_like(center), np.maximum(p95 - center, 0))),
                        color=color,
                        marker=marker,
                        markersize=5.5,
                        linewidth=1.8,
                        elinewidth=1.0,
                        capsize=2.5,
                    )
                else:
                    center = np.array(
                        [run_statistics[point.name].mean[metric] for point in sweep.runs]
                    )
                    axis.plot(
                        x,
                        center,
                        color=color,
                        marker=marker,
                        markersize=5.5,
                        linewidth=1.8,
                    )

            if row == 0:
                axis.set_title(sweep.title, pad=12)
            axis.set_ylabel(f"{statistic_name} {metric_label} (ms)")
            axis.set_xticks(
                base_x,
                [point.tick_label for point in sweep.runs],
                rotation=0,
            )
            if row == len(METRICS) - 1:
                axis.set_xlabel(sweep.x_label, labelpad=8)
            axis.set_xlim(-0.5, len(sweep.runs) - 0.5)
            axis.set_ylim(bottom=0)
            axis.margins(y=0.08)
            axis.grid(axis="y", color="#D9D9D9", linewidth=0.7)
            axis.set_axisbelow(True)

    legend_handles = [
        Line2D(
            [0],
            [0],
            color=styles[profile][0],
            marker=styles[profile][1],
            linewidth=2,
            markersize=7,
            label=comparison.profiles[index].label,
        )
        for index, profile in enumerate(profiles)
    ]
    fig.legend(
        handles=legend_handles,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.972),
        ncol=min(4, len(legend_handles)),
        frameon=False,
    )
    title_suffix = " with P95 upper error bars" if percentile_range else ""
    figure_title = fig.suptitle(
        f"{statistic_name} delay components: {comparison.title}{title_suffix}",
        y=0.997,
    )
    figure_title.set_in_layout(False)
    fig.tight_layout(rect=(0, 0, 1, 0.935), h_pad=2.2, w_pad=2.5)
    figure_title.set_in_layout(True)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)


def eligible_categories(
    statistics: dict[str, dict[str, dict[int, CategoryStatistics]]],
    comparison: ComparisonGroup,
    condition: str,
    first_category: int,
    minimum_samples: int,
) -> tuple[int, ...]:
    """Return consecutive categories sufficiently populated in every profile."""
    profile_names = [profile.name for profile in comparison.profiles]
    result = []
    category = first_category
    while all(
        category in statistics[profile][condition]
        and statistics[profile][condition][category].sample_count >= minimum_samples
        for profile in profile_names
    ):
        result.append(category)
        category += 1
    if not result:
        raise ValueError(
            f"no {condition} categories in {comparison.slug!r} have at least "
            f"{minimum_samples:,} samples for every profile"
        )
    return tuple(result)


def plot_conditioned_delay_panel(
    axis: plt.Axes,
    statistics: dict[str, dict[str, dict[int, CategoryStatistics]]],
    comparison: ComparisonGroup,
    condition: str,
    categories: tuple[int, ...],
    title: str,
    colors: dict[str, str],
    offsets: dict[str, float],
    bar_width: float,
) -> None:
    base_x = np.arange(len(categories), dtype=float)
    for profile in comparison.profiles:
        category_statistics = statistics[profile.name][condition]
        center = np.array(
            [category_statistics[value].median for value in categories]
        )
        p95 = np.array([category_statistics[value].p95 for value in categories])
        color = colors[profile.name]
        axis.bar(
            base_x + offsets[profile.name],
            center,
            width=bar_width,
            yerr=np.vstack((np.zeros_like(center), np.maximum(p95 - center, 0))),
            color=color,
            edgecolor="#222222",
            linewidth=0.8,
            error_kw={
                "elinewidth": 1.5,
                "capsize": 4,
                "capthick": 1.5,
            },
            zorder=3,
        )

    axis.set_title(title, fontsize=20, fontweight="bold", pad=12)
    axis.set_ylabel("RAN delay (ms)", fontsize=18)
    axis.set_xticks(base_x, [str(value) for value in categories])
    axis.tick_params(axis="both", labelsize=16)
    axis.set_xlim(-0.5, len(categories) - 0.5)
    axis.set_ylim(bottom=0)
    axis.margins(y=0.08)
    axis.grid(axis="y", color="#D9D9D9", linewidth=0.7)
    axis.set_axisbelow(True)


def plot_bootstrap_segment_medians(
    axis: plt.Axes,
    profile_statistics: dict[str, dict[str, RunStatistics]],
    comparison: ComparisonGroup,
    packet_sweep: Sweep,
    colors: dict[str, str],
    offsets: dict[str, float],
    bar_width: float,
) -> None:
    """Show the median segment count by packet size and bootstrap grant."""
    base_x = np.arange(len(packet_sweep.runs), dtype=float)
    maximum_median = 0.0
    for profile in comparison.profiles:
        run_statistics = profile_statistics[profile.name]
        medians = np.array(
            [
                run_statistics[point.name].median_segments
                for point in packet_sweep.runs
            ]
        )
        maximum_median = max(maximum_median, float(medians.max()))
        axis.bar(
            base_x + offsets[profile.name],
            medians,
            width=bar_width,
            color=colors[profile.name],
            edgecolor="#222222",
            linewidth=0.8,
            zorder=3,
        )

    axis.set_title(
        "Bootstrap grant — median segments by packet size",
        fontsize=20,
        fontweight="bold",
        pad=12,
    )
    axis.set_ylabel("Median initial RLC segments per packet", fontsize=18)
    axis.set_xlabel("Packet size (bytes)", fontsize=18, labelpad=7)
    axis.set_xticks(
        base_x,
        [point.tick_label for point in packet_sweep.runs],
    )
    axis.tick_params(axis="both", labelsize=16)
    axis.set_xlim(-0.5, len(packet_sweep.runs) - 0.5)
    upper_limit = max(3.0, np.ceil(maximum_median) + 1.0)
    axis.set_ylim(0, upper_limit)
    axis.set_yticks(np.arange(0, upper_limit, 1.0))
    axis.grid(axis="y", color="#D9D9D9", linewidth=0.7)
    axis.set_axisbelow(True)


def plot_all_conditioned_comparisons(
    profile_statistics: dict[str, dict[str, RunStatistics]],
    statistics: dict[str, dict[str, dict[int, CategoryStatistics]]],
    packet_sweep: Sweep,
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
    minimum_samples: int,
) -> None:
    fig, axes = plt.subplots(
        len(comparisons),
        2,
        figsize=(12, 4.1 * len(comparisons)),
        squeeze=False,
    )
    for row, comparison in enumerate(comparisons):
        profiles = [profile.name for profile in comparison.profiles]
        colors = {
            profile: COLORS[index % len(COLORS)]
            for index, profile in enumerate(profiles)
        }
        group_width = 0.82
        bar_width = group_width / len(profiles)
        offset_values = (
            np.arange(len(profiles), dtype=float) - (len(profiles) - 1) / 2
        ) * bar_width
        offsets = dict(zip(profiles, offset_values, strict=True))
        if comparison.slug == "bootstrap_grant":
            grid_spec = axes[row, 0].get_subplotspec().get_gridspec()
            axes[row, 0].remove()
            axes[row, 1].remove()
            bootstrap_axis = fig.add_subplot(grid_spec[row, :])
            plot_bootstrap_segment_medians(
                bootstrap_axis,
                profile_statistics,
                comparison,
                packet_sweep,
                colors,
                offsets,
                bar_width,
            )
        else:
            harq_categories = eligible_categories(
                statistics,
                comparison,
                "harq",
                first_category=0,
                minimum_samples=minimum_samples,
            )
            segment_categories = eligible_categories(
                statistics,
                comparison,
                "segments",
                first_category=1,
                minimum_samples=minimum_samples,
            )
            comparison_title = SHORT_COMPARISON_TITLES[comparison.slug]
            plot_conditioned_delay_panel(
                axes[row, 0],
                statistics,
                comparison,
                "harq",
                harq_categories,
                f"{comparison_title} — HARQ count",
                colors,
                offsets,
                bar_width,
            )
            plot_conditioned_delay_panel(
                axes[row, 1],
                statistics,
                comparison,
                "segments",
                segment_categories,
                f"{comparison_title} — segment count",
                colors,
                offsets,
                bar_width,
            )
            axes[row, 0].set_xlabel(
                "HARQ retransmissions per packet",
                fontsize=18,
                labelpad=7,
            )
            axes[row, 1].set_xlabel(
                "Initial RLC segments per packet",
                fontsize=18,
                labelpad=7,
            )

        def conditioned_legend_label(label: str) -> str:
            if comparison.slug == "k2":
                return label.replace(" slots", "")
            if comparison.slug == "numerology":
                return label.replace("Numerology ", "μ = ")
            if comparison.slug == "bootstrap_grant":
                return label.replace("Bootstrap grant: ", "")
            return label

        legend_handles = [
            Patch(
                facecolor=colors[profile.name],
                edgecolor="#222222",
                linewidth=0.8,
                label=conditioned_legend_label(profile.label),
            )
            for profile in comparison.profiles
        ]
        if comparison.slug == "bootstrap_grant":
            bootstrap_axis.legend(
                handles=legend_handles,
                loc="upper center",
                ncol=len(legend_handles),
                frameon=True,
                framealpha=0.92,
                fontsize=14,
            )
        else:
            axes[row, 1].legend(
                handles=legend_handles,
                loc="lower right",
                ncol=2 if len(legend_handles) > 2 else 1,
                frameon=True,
                framealpha=0.92,
                fontsize=14,
            )

    figure_title = fig.suptitle(
        "Radio-configuration effects on RAN delay\nand RLC segmentation",
        y=0.997,
        fontsize=25,
        fontweight="bold",
    )
    figure_title.set_in_layout(False)
    fig.text(
        0.5,
        0.012,
        "RAN-delay panels pool all 24 packet-size and inter-packet-time "
        "experiments; every displayed category has at least "
        f"{minimum_samples:,} packets per configuration.\n"
        "RAN-delay bars show medians with P95 upper whiskers. The bootstrap "
        "panel shows median segment counts from the packet-size sweep. "
        "F in the TDD patterns corresponds to OAI S.",
        ha="center",
        va="bottom",
        fontsize=13,
    )
    fig.tight_layout(rect=(0.025, 0.065, 0.98, 0.945), h_pad=3.4, w_pad=2.2)
    figure_title.set_in_layout(True)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def ordered_profile_labels(
    comparisons: tuple[ComparisonGroup, ...],
) -> list[tuple[str, str]]:
    """Return each compared profile once, with a paper-friendly label."""
    ordered_profiles: list[tuple[str, str]] = [("baseline", "Baseline")]
    seen = {"baseline"}
    for comparison in comparisons:
        for profile in comparison.profiles:
            if profile.name in seen:
                continue
            seen.add(profile.name)
            if comparison.slug == "tdd":
                label = f"{PROFILE_LABELS[profile.name]}: {profile.label}"
            else:
                label = profile.label.replace(" (baseline)", "")
            ordered_profiles.append((profile.name, label))
    return ordered_profiles


def plot_overall_ran_delay_comparison(
    statistics: dict[str, dict[str, dict[int, CategoryStatistics]]],
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
) -> None:
    """Plot one pooled RAN-delay summary for every radio configuration."""
    ordered_profiles = ordered_profile_labels(comparisons)

    medians = np.array(
        [statistics[name]["overall"][0].median for name, _ in ordered_profiles]
    )
    p95 = np.array(
        [statistics[name]["overall"][0].p95 for name, _ in ordered_profiles]
    )
    positions = np.arange(len(ordered_profiles), dtype=float)
    colors = ["#222222", *plt.get_cmap("tab10").colors[: len(ordered_profiles) - 1]]

    fig, axis = plt.subplots(figsize=(10.5, 6.8))
    axis.barh(
        positions,
        medians,
        xerr=np.vstack((np.zeros_like(medians), np.maximum(p95 - medians, 0))),
        color=colors,
        edgecolor="#222222",
        linewidth=0.9,
        error_kw={
            "elinewidth": 1.7,
            "capsize": 5,
            "capthick": 1.7,
        },
        zorder=3,
    )
    baseline_median = medians[0]
    axis.axvline(
        baseline_median,
        color="#222222",
        linestyle="--",
        linewidth=1.8,
        zorder=4,
        label=f"Baseline median ({baseline_median:.1f} ms)",
    )
    axis.set_yticks(positions, [label for _, label in ordered_profiles])
    axis.invert_yaxis()
    axis.set_xlim(left=0)
    axis.set_xlabel("RAN delay (ms)", fontsize=21, labelpad=9)
    axis.set_title(
        "Overall RAN delay across radio configurations",
        fontsize=24,
        fontweight="bold",
        pad=18,
    )
    axis.tick_params(axis="x", labelsize=18)
    axis.tick_params(axis="y", labelsize=17)
    axis.grid(axis="x", color="#D9D9D9", linewidth=0.8)
    axis.set_axisbelow(True)
    axis.legend(loc="lower right", frameon=True, framealpha=0.92, fontsize=16)
    fig.text(
        0.5,
        0.012,
        "All 24 packet-size and inter-packet-time experiments are pooled. "
        "Bars show medians; right whiskers show P95.",
        ha="center",
        va="bottom",
        fontsize=15,
    )
    fig.tight_layout(rect=(0.02, 0.055, 0.99, 0.98))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_initial_sr_fraction(
    profile_statistics: dict[str, dict[str, RunStatistics]],
    interval_sweep: Sweep,
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
) -> None:
    """Plot the packet fraction with a strict explicit initial-SR match."""
    ordered_profiles = ordered_profile_labels(comparisons)
    intervals = np.array([point.value for point in interval_sweep.runs])
    palette = plt.get_cmap("tab10").colors

    fig, axis = plt.subplots(figsize=(12, 9))
    for index, (profile, label) in enumerate(ordered_profiles):
        fractions = np.array(
            [
                profile_statistics[profile][point.name].initial_sr_fraction_pct
                for point in interval_sweep.runs
            ]
        )
        median_ran_delay = float(
            np.median(
                [
                    profile_statistics[profile][point.name].median["ran_delay_ms"]
                    for point in interval_sweep.runs
                ]
            )
        )
        is_baseline = profile == "baseline"
        color = "#222222" if is_baseline else palette[(index - 1) % len(palette)]
        display_label = label
        if profile in {"high_ul_tdd", "moderate_ul_tdd", "low_ul_tdd"}:
            display_label = PROFILE_LABELS[profile]
        elif profile.startswith("increase_bootstrap_grant_size"):
            display_label = label.replace("Bootstrap grant: ", "Grant: ")
        axis.plot(
            intervals,
            fractions,
            color=color,
            marker=MARKERS[index % len(MARKERS)],
            markersize=8 if is_baseline else 6.5,
            linewidth=3.2 if is_baseline else 2.0,
            label=f"{display_label} — {median_ran_delay:.1f} ms",
            zorder=4 if is_baseline else 3,
        )
        axis.axvline(
            median_ran_delay,
            color=color,
            linestyle=(0, (5, 4)),
            linewidth=2.0 if is_baseline else 1.5,
            alpha=0.65,
            zorder=2,
        )

    axis.set_ylabel("Packets with matched initial SR (%)", fontsize=22)
    axis.set_xlabel(
        "Inter-packet interval (ms, log scale; offered load increases →)",
        fontsize=21,
        labelpad=10,
    )
    axis.set_xscale("log")
    labeled_intervals = np.array([100, 50, 25, 20, 15, 10, 7, 5, 3, 2, 1])
    axis.set_xticks(labeled_intervals)
    axis.xaxis.set_major_formatter(ScalarFormatter())
    axis.minorticks_off()
    axis.tick_params(axis="both", labelsize=18)
    plt.setp(axis.get_xticklabels(), rotation=45, ha="right", rotation_mode="anchor")
    axis.set_xlim(intervals.max() * 1.08, intervals.min() / 1.08)
    axis.set_ylim(0, 105)
    axis.grid(color="#D9D9D9", linewidth=0.8)
    axis.set_axisbelow(True)
    handles, labels = axis.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        bbox_to_anchor=(0.5, 0.025),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        fontsize=16,
        title="Configuration — median RAN delay",
        title_fontsize=16,
    )
    fig.tight_layout(rect=(0.02, 0.30, 0.99, 0.99))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_sr_match_mean_ran_delay(
    profile_statistics: dict[str, dict[str, RunStatistics]],
    interval_sweep: Sweep,
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
    minimum_samples: int = MIN_SR_GROUP_SAMPLES,
) -> None:
    """Compare mean RAN delay with and without a strict initial-SR match."""
    ordered_profiles = ordered_profile_labels(comparisons)
    intervals = np.array([point.value for point in interval_sweep.runs])
    labeled_intervals = np.array([100, 50, 25, 20, 15, 10, 7, 5, 3, 2, 1])
    column_count = 3 if len(ordered_profiles) >= 9 else 2
    row_count = (len(ordered_profiles) + column_count - 1) // column_count
    fig, axes = plt.subplots(
        row_count,
        column_count,
        figsize=(15, 4.25 * row_count),
        squeeze=False,
    )

    for index, (profile, label) in enumerate(ordered_profiles):
        row, column = divmod(index, column_count)
        axis = axes[row, column]
        run_statistics = profile_statistics[profile]
        matched = np.array(
            [
                run_statistics[point.name].mean_ran_delay_matched_sr
                if run_statistics[point.name].matched_sr_count >= minimum_samples
                else np.nan
                for point in interval_sweep.runs
            ]
        )
        unmatched = np.array(
            [
                run_statistics[point.name].mean_ran_delay_unmatched_sr
                if run_statistics[point.name].unmatched_sr_count >= minimum_samples
                else np.nan
                for point in interval_sweep.runs
            ]
        )
        axis.plot(
            intervals,
            matched,
            color="#2878B5",
            marker="o",
            markersize=6,
            linewidth=2.2,
            label="Matched initial SR",
        )
        axis.plot(
            intervals,
            unmatched,
            color="#E07A2D",
            marker="s",
            markersize=6,
            linewidth=2.2,
            linestyle="--",
            label="No matched initial SR",
        )

        display_label = label
        if profile in {"high_ul_tdd", "moderate_ul_tdd", "low_ul_tdd"}:
            display_label = PROFILE_LABELS[profile]
        elif profile.startswith("increase_bootstrap_grant_size"):
            display_label = label.replace("Bootstrap grant: ", "Grant: ")
        axis.set_title(display_label, fontsize=18, fontweight="bold", pad=10)
        axis.set_xscale("log")
        axis.set_xticks(labeled_intervals)
        axis.xaxis.set_major_formatter(ScalarFormatter())
        axis.minorticks_off()
        axis.set_xlim(intervals.max() * 1.08, intervals.min() / 1.08)
        axis.set_ylim(bottom=0)
        axis.tick_params(axis="both", labelsize=13)
        plt.setp(
            axis.get_xticklabels(),
            rotation=35,
            ha="right",
            rotation_mode="anchor",
        )
        axis.grid(color="#D9D9D9", linewidth=0.8)
        axis.set_axisbelow(True)
        if column == 0:
            axis.set_ylabel("Mean RAN delay (ms)", fontsize=15)

    for axis in axes.flat[len(ordered_profiles):]:
        axis.remove()

    fig.supxlabel(
        "Inter-packet interval (ms, log scale; load increases →)",
        fontsize=15,
        y=0.075,
    )

    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        bbox_to_anchor=(0.5, 0.012),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        fontsize=14,
        title=f"Mean RAN delay; groups with at least {minimum_samples} packets",
        title_fontsize=14,
    )
    fig.tight_layout(rect=(0.02, 0.11, 0.99, 0.99), h_pad=2.1, w_pad=2.0)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_sr_match_aggregate_mean_ran_delay(
    profile_statistics: dict[str, dict[str, RunStatistics]],
    interval_sweep: Sweep,
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
) -> None:
    """Compare pooled mean RAN delay with and without an initial-SR match."""
    ordered_profiles = ordered_profile_labels(comparisons)
    matched_means: list[float] = []
    unmatched_means: list[float] = []
    display_labels: list[str] = []

    for profile, label in ordered_profiles:
        run_statistics = profile_statistics[profile]
        matched_total = 0.0
        matched_count = 0
        unmatched_total = 0.0
        unmatched_count = 0

        for point in interval_sweep.runs:
            statistics = run_statistics[point.name]
            if (
                statistics.matched_sr_count > 0
                and np.isfinite(statistics.mean_ran_delay_matched_sr)
            ):
                matched_total += (
                    statistics.mean_ran_delay_matched_sr
                    * statistics.matched_sr_count
                )
                matched_count += statistics.matched_sr_count
            if (
                statistics.unmatched_sr_count > 0
                and np.isfinite(statistics.mean_ran_delay_unmatched_sr)
            ):
                unmatched_total += (
                    statistics.mean_ran_delay_unmatched_sr
                    * statistics.unmatched_sr_count
                )
                unmatched_count += statistics.unmatched_sr_count

        matched_means.append(
            matched_total / matched_count if matched_count else np.nan
        )
        unmatched_means.append(
            unmatched_total / unmatched_count if unmatched_count else np.nan
        )

        if profile in {"high_ul_tdd", "moderate_ul_tdd", "low_ul_tdd"}:
            display_labels.append(PROFILE_LABELS[profile])
        elif profile.startswith("increase_bootstrap_grant_size"):
            display_labels.append(label.replace("Bootstrap grant: ", "Grant: "))
        else:
            display_labels.append(label)

    y_positions = np.arange(len(ordered_profiles))
    bar_height = 0.36
    fig, axis = plt.subplots(figsize=(10, 6.5))
    matched_bars = axis.barh(
        y_positions - bar_height / 2,
        matched_means,
        height=bar_height,
        color="#2878B5",
        label="Matched initial SR",
    )
    unmatched_bars = axis.barh(
        y_positions + bar_height / 2,
        unmatched_means,
        height=bar_height,
        color="#E07A2D",
        label="No matched initial SR",
    )

    axis.set_yticks(y_positions, labels=display_labels)
    axis.invert_yaxis()
    axis.set_xlabel("Pooled mean RAN delay (ms)", fontsize=20, labelpad=8)
    axis.tick_params(axis="x", labelsize=18)
    axis.tick_params(axis="y", labelsize=18)
    largest_mean = np.nanmax([*matched_means, *unmatched_means])
    axis.set_xlim(0, largest_mean * 1.12)
    axis.grid(axis="x", color="#D9D9D9", linewidth=0.8)
    axis.set_axisbelow(True)
    axis.bar_label(matched_bars, fmt="%.2f", padding=4, fontsize=15)
    axis.bar_label(unmatched_bars, fmt="%.2f", padding=4, fontsize=15)
    axis.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.015),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        fontsize=17,
        title="Pooled over all 17 inter-packet-time runs",
        title_fontsize=17,
    )
    fig.tight_layout(rect=(0.01, 0.01, 0.99, 0.94))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def load_queue_state_statistics(
    csv_path: Path,
) -> dict[int, QueueStateStatistics]:
    """Summarise one run by whether a packet waited behind older RLC data."""
    try:
        frame = pd.read_csv(
            csv_path,
            usecols=QUEUE_STATE_INPUT_COLUMNS,
            memory_map=True,
        )
    except ValueError as exc:
        raise ValueError(
            f"{csv_path} does not contain all queue-state columns: "
            + ", ".join(QUEUE_STATE_INPUT_COLUMNS)
        ) from exc

    frame[list(QUEUE_STATE_INPUT_COLUMNS)] = frame[
        list(QUEUE_STATE_INPUT_COLUMNS)
    ].apply(pd.to_numeric, errors="coerce")
    frame = frame.replace([np.inf, -np.inf], np.nan)
    frame = frame.loc[
        frame["pkt_id"].gt(0)
        & frame["pkt_id"].ne(1)
        & frame["ran_delay_ms"].ge(0)
        & frame["backlog"].isin((0, 1))
    ].dropna(subset=QUEUE_STATE_INPUT_COLUMNS)
    if frame.empty:
        raise ValueError(f"{csv_path} has no complete queue-state observations")

    remaining_queueing = frame["queueing_delay_ms"] - frame["pre_hol_wait_ms"]
    if remaining_queueing.lt(-1e-6).any():
        raise ValueError(
            f"{csv_path} contains queueing delay smaller than pre-HOL wait"
        )
    frame = frame.copy()
    frame["remaining_queueing_delay_ms"] = remaining_queueing.clip(lower=0)

    result = {}
    component_columns = [column for column, _, _ in QUEUE_STATE_COMPONENTS]
    for backlog_state, state_frame in frame.groupby("backlog"):
        state = int(backlog_state)
        means = state_frame[component_columns].mean()
        result[state] = QueueStateStatistics(
            sample_count=len(state_frame),
            mean_ran_delay_ms=float(state_frame["ran_delay_ms"].mean()),
            component_means={
                column: float(means[column]) for column in component_columns
            },
        )
    return result


def plot_queue_state_aggregate_mean_ran_delay(
    profiles: dict[str, Path],
    interval_sweep: Sweep,
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
) -> None:
    """Compare pooled mean RAN delay with and without pre-HOL backlog."""
    ordered_profiles = ordered_profile_labels(comparisons)
    no_backlog_means: list[float] = []
    backlog_means: list[float] = []
    display_labels: list[str] = []

    for profile, label in ordered_profiles:
        run_csvs = find_run_csvs(profiles[profile])
        state_totals = {0: 0.0, 1: 0.0}
        state_counts = {0: 0, 1: 0}

        for point in interval_sweep.runs:
            if point.name not in run_csvs:
                raise ValueError(
                    f"profile {profile!r} is missing queue-state run {point.name}"
                )
            run_statistics = load_queue_state_statistics(run_csvs[point.name])
            for state, statistics in run_statistics.items():
                state_totals[state] += (
                    statistics.mean_ran_delay_ms * statistics.sample_count
                )
                state_counts[state] += statistics.sample_count

        missing_states = [state for state, count in state_counts.items() if count == 0]
        if missing_states:
            raise ValueError(
                f"profile {profile!r} has no pooled queue-state observations for: "
                + ", ".join(map(str, missing_states))
            )
        no_backlog_means.append(state_totals[0] / state_counts[0])
        backlog_means.append(state_totals[1] / state_counts[1])

        if profile in {"high_ul_tdd", "moderate_ul_tdd", "low_ul_tdd"}:
            display_labels.append(PROFILE_LABELS[profile])
        elif profile.startswith("increase_bootstrap_grant_size"):
            display_labels.append(label.replace("Bootstrap grant: ", "Grant: "))
        else:
            display_labels.append(label)

    y_positions = np.arange(len(ordered_profiles))
    bar_height = 0.36
    fig, axis = plt.subplots(figsize=(12.5, 8.5))
    no_backlog_bars = axis.barh(
        y_positions - bar_height / 2,
        no_backlog_means,
        height=bar_height,
        color="#2878B5",
        label="No pre-HOL backlog",
    )
    backlog_bars = axis.barh(
        y_positions + bar_height / 2,
        backlog_means,
        height=bar_height,
        color="#E07A2D",
        label="Waited behind backlog",
    )

    axis.set_yticks(y_positions, labels=display_labels)
    axis.invert_yaxis()
    axis.set_xlabel("Pooled mean RAN delay (ms)", fontsize=17, labelpad=8)
    axis.tick_params(axis="x", labelsize=14)
    axis.tick_params(axis="y", labelsize=14)
    largest_mean = np.nanmax([*no_backlog_means, *backlog_means])
    axis.set_xlim(0, largest_mean * 1.12)
    axis.grid(axis="x", color="#D9D9D9", linewidth=0.8)
    axis.set_axisbelow(True)
    axis.bar_label(no_backlog_bars, fmt="%.2f", padding=4, fontsize=12)
    axis.bar_label(backlog_bars, fmt="%.2f", padding=4, fontsize=12)
    axis.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.015),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        fontsize=14,
        title="Pooled over all 17 inter-packet-time runs",
        title_fontsize=14,
    )
    fig.tight_layout(rect=(0.01, 0.01, 0.99, 0.94))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def pooled_sr_match_means(
    profile_statistics: dict[str, RunStatistics],
    interval_sweep: Sweep,
) -> dict[str, float]:
    """Pool the two SR-match groups across the inter-packet-time sweep."""
    totals = {"matched": 0.0, "unmatched": 0.0}
    counts = {"matched": 0, "unmatched": 0}
    for point in interval_sweep.runs:
        statistics = profile_statistics[point.name]
        if statistics.matched_sr_count > 0:
            totals["matched"] += (
                statistics.mean_ran_delay_matched_sr
                * statistics.matched_sr_count
            )
            counts["matched"] += statistics.matched_sr_count
        if statistics.unmatched_sr_count > 0:
            totals["unmatched"] += (
                statistics.mean_ran_delay_unmatched_sr
                * statistics.unmatched_sr_count
            )
            counts["unmatched"] += statistics.unmatched_sr_count
    missing = [group for group, count in counts.items() if count == 0]
    if missing:
        raise ValueError("no SR-match observations for: " + ", ".join(missing))
    return {group: totals[group] / counts[group] for group in totals}


def pooled_queue_state_means(
    profiles: dict[str, Path],
    interval_sweep: Sweep,
) -> dict[str, dict[int, float]]:
    """Pool queue-state means over all inter-packet-time runs within one seed."""
    result = {}
    for profile, profile_dir in profiles.items():
        run_csvs = find_run_csvs(profile_dir)
        totals = {0: 0.0, 1: 0.0}
        counts = {0: 0, 1: 0}
        for point in interval_sweep.runs:
            if point.name not in run_csvs:
                raise ValueError(
                    f"profile {profile!r} is missing queue-state run {point.name}"
                )
            for state, statistics in load_queue_state_statistics(
                run_csvs[point.name]
            ).items():
                totals[state] += statistics.mean_ran_delay_ms * statistics.sample_count
                counts[state] += statistics.sample_count
        missing = [state for state, count in counts.items() if count == 0]
        if missing:
            raise ValueError(
                f"profile {profile!r} has no queue-state observations for: "
                + ", ".join(map(str, missing))
            )
        result[profile] = {
            state: totals[state] / counts[state] for state in totals
        }
    return result


def seed_bar_error_style() -> dict[str, object]:
    return {
        "elinewidth": 1.6,
        "capsize": 4,
        "capthick": 1.6,
        "ecolor": "#222222",
    }


def plot_seed_sr_match_aggregate_mean_ran_delay(
    seed_statistics: dict[str, dict[str, dict[str, RunStatistics]]],
    interval_sweep: Sweep,
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
    records: list[dict[str, object]],
) -> None:
    """Add across-seed uncertainty to the pooled SR-match mean-delay bars."""
    seed_names = tuple(seed_statistics)
    ordered_profiles = ordered_profile_labels(comparisons)
    grouped_values = {"matched": [], "unmatched": []}
    grouped_summaries = {"matched": [], "unmatched": []}
    display_labels = []

    for profile, label in ordered_profiles:
        values_by_seed = {
            seed: pooled_sr_match_means(
                seed_statistics[seed][profile],
                interval_sweep,
            )
            for seed in seed_names
        }
        for group in grouped_values:
            values = [values_by_seed[seed][group] for seed in seed_names]
            summary = add_seed_summary_record(
                records,
                seed_names,
                values,
                figure="sr_match_aggregate_mean_ran_delay_seeds",
                profile=profile,
                grouping=group,
                statistic="pooled_mean_ran_delay_ms",
            )
            grouped_values[group].append(values)
            grouped_summaries[group].append(summary)
        display_labels.append(aggregate_profile_label(profile, label))

    y_positions = np.arange(len(ordered_profiles), dtype=float)
    bar_height = 0.36
    fig, axis = plt.subplots(figsize=(13.5, 9.0))
    styles = (
        ("matched", -bar_height / 2, "#2878B5", "Matched initial SR"),
        ("unmatched", bar_height / 2, "#E07A2D", "No matched initial SR"),
    )
    maximum = 0.0
    for group, offset, color, label in styles:
        summaries = grouped_summaries[group]
        centers = np.array([summary.mean for summary in summaries])
        errors = np.array([summary.ci95_half_width for summary in summaries])
        maximum = max(maximum, max(summary.ci95_high for summary in summaries))
        bars = axis.barh(
            y_positions + offset,
            centers,
            height=bar_height,
            xerr=errors,
            color=color,
            edgecolor="#222222",
            linewidth=0.7,
            error_kw=seed_bar_error_style(),
            label=label,
            zorder=3,
        )
        for position, values in zip(y_positions + offset, grouped_values[group]):
            axis.scatter(
                values,
                np.full(len(values), position),
                marker="|",
                s=90,
                linewidths=1.3,
                color="#111111",
                zorder=5,
            )
        axis.bar_label(bars, fmt="%.2f", padding=7, fontsize=11)

    axis.set_yticks(y_positions, labels=display_labels)
    axis.invert_yaxis()
    axis.set_xlim(0, maximum * 1.13)
    axis.set_xlabel("Mean RAN delay (ms)", fontsize=17, labelpad=8)
    axis.tick_params(axis="x", labelsize=14)
    axis.tick_params(axis="y", labelsize=14)
    axis.grid(axis="x", color="#D9D9D9", linewidth=0.8)
    axis.set_axisbelow(True)
    seed_handle = Line2D(
        [0], [0], color="#111111", marker="|", linestyle="None",
        markersize=11, markeredgewidth=1.5, label="Individual seed estimate",
    )
    handles, labels = axis.get_legend_handles_labels()
    axis.legend(
        [*handles, seed_handle],
        [*labels, seed_handle.get_label()],
        loc="lower center",
        bbox_to_anchor=(0.5, 1.015),
        ncol=3,
        frameon=True,
        framealpha=0.95,
        fontsize=13,
        title=(
            f"Pooled over e1–e17 within each seed; bars are means across "
            f"{len(seed_names)} seeds with 95% CI"
        ),
        title_fontsize=13,
    )
    fig.tight_layout(rect=(0.01, 0.01, 0.99, 0.93))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_seed_queue_state_aggregate_mean_ran_delay(
    seed_profiles: dict[str, dict[str, Path]],
    interval_sweep: Sweep,
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
    records: list[dict[str, object]],
) -> None:
    """Add across-seed uncertainty to the pooled queue-state mean-delay bars."""
    seed_names = tuple(seed_profiles)
    ordered_profiles = ordered_profile_labels(comparisons)
    pooled_by_seed = {
        seed: pooled_queue_state_means(seed_profiles[seed], interval_sweep)
        for seed in seed_names
    }
    grouped_values = {0: [], 1: []}
    grouped_summaries = {0: [], 1: []}
    display_labels = []
    for profile, label in ordered_profiles:
        for state in grouped_values:
            values = [pooled_by_seed[seed][profile][state] for seed in seed_names]
            summary = add_seed_summary_record(
                records,
                seed_names,
                values,
                figure="queue_state_aggregate_mean_ran_delay_seeds",
                profile=profile,
                grouping="no_pre_hol_backlog" if state == 0 else "waited_behind_backlog",
                statistic="pooled_mean_ran_delay_ms",
            )
            grouped_values[state].append(values)
            grouped_summaries[state].append(summary)
        display_labels.append(aggregate_profile_label(profile, label))

    y_positions = np.arange(len(ordered_profiles), dtype=float)
    bar_height = 0.36
    fig, axis = plt.subplots(figsize=(13.5, 9.0))
    styles = (
        (0, -bar_height / 2, "#2878B5", "No pre-HOL backlog"),
        (1, bar_height / 2, "#E07A2D", "Waited behind backlog"),
    )
    maximum = 0.0
    for state, offset, color, label in styles:
        summaries = grouped_summaries[state]
        centers = np.array([summary.mean for summary in summaries])
        errors = np.array([summary.ci95_half_width for summary in summaries])
        maximum = max(maximum, max(summary.ci95_high for summary in summaries))
        bars = axis.barh(
            y_positions + offset,
            centers,
            height=bar_height,
            xerr=errors,
            color=color,
            edgecolor="#222222",
            linewidth=0.7,
            error_kw=seed_bar_error_style(),
            label=label,
            zorder=3,
        )
        for position, values in zip(y_positions + offset, grouped_values[state]):
            axis.scatter(
                values,
                np.full(len(values), position),
                marker="|",
                s=90,
                linewidths=1.3,
                color="#111111",
                zorder=5,
            )
        axis.bar_label(bars, fmt="%.2f", padding=7, fontsize=11)

    axis.set_yticks(y_positions, labels=display_labels)
    axis.invert_yaxis()
    axis.set_xlim(0, maximum * 1.13)
    axis.set_xlabel("Mean RAN delay (ms)", fontsize=17, labelpad=8)
    axis.tick_params(axis="x", labelsize=14)
    axis.tick_params(axis="y", labelsize=14)
    axis.grid(axis="x", color="#D9D9D9", linewidth=0.8)
    axis.set_axisbelow(True)
    seed_handle = Line2D(
        [0], [0], color="#111111", marker="|", linestyle="None",
        markersize=11, markeredgewidth=1.5, label="Individual seed estimate",
    )
    handles, labels = axis.get_legend_handles_labels()
    axis.legend(
        [*handles, seed_handle],
        [*labels, seed_handle.get_label()],
        loc="lower center",
        bbox_to_anchor=(0.5, 1.015),
        ncol=3,
        frameon=True,
        framealpha=0.95,
        fontsize=13,
        title=(
            f"Pooled over e1–e17 within each seed; bars are means across "
            f"{len(seed_names)} seeds with 95% CI"
        ),
        title_fontsize=13,
    )
    fig.tight_layout(rect=(0.01, 0.01, 0.99, 0.93))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_seed_overall_ran_delay_comparison(
    seed_statistics: dict[
        str, dict[str, dict[str, dict[int, CategoryStatistics]]]
    ],
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
    records: list[dict[str, object]],
) -> None:
    """Show seed uncertainty for pooled median and P95 RAN delay."""
    seed_names = tuple(seed_statistics)
    ordered_profiles = ordered_profile_labels(comparisons)
    values_by_statistic: dict[str, list[list[float]]] = {"median": [], "p95": []}
    summaries_by_statistic: dict[str, list[SeedSummary]] = {"median": [], "p95": []}
    display_labels = []
    for profile, label in ordered_profiles:
        for statistic in values_by_statistic:
            values = [
                getattr(seed_statistics[seed][profile]["overall"][0], statistic)
                for seed in seed_names
            ]
            summary = add_seed_summary_record(
                records,
                seed_names,
                values,
                figure="overall_ran_delay_seeds",
                profile=profile,
                grouping="all_24_runs_pooled",
                statistic=f"pooled_{statistic}_ran_delay_ms",
            )
            values_by_statistic[statistic].append(values)
            summaries_by_statistic[statistic].append(summary)
        display_labels.append(aggregate_profile_label(profile, label))

    y_positions = np.arange(len(ordered_profiles), dtype=float)
    bar_height = 0.34
    fig, axis = plt.subplots(figsize=(13.5, 9.0))
    styles = (
        ("median", -bar_height / 2, "#2878B5", "Median"),
        ("p95", bar_height / 2, "#E07A2D", "P95"),
    )
    maximum = 0.0
    for statistic, offset, color, label in styles:
        summaries = summaries_by_statistic[statistic]
        centers = np.array([summary.mean for summary in summaries])
        errors = np.array([summary.ci95_half_width for summary in summaries])
        maximum = max(maximum, max(summary.ci95_high for summary in summaries))
        bars = axis.barh(
            y_positions + offset,
            centers,
            height=bar_height,
            xerr=errors,
            color=color,
            edgecolor="#222222",
            linewidth=0.7,
            error_kw=seed_bar_error_style(),
            label=label,
            zorder=3,
        )
        for position, values in zip(
            y_positions + offset,
            values_by_statistic[statistic],
        ):
            axis.scatter(
                values,
                np.full(len(values), position),
                marker="|",
                s=90,
                linewidths=1.3,
                color="#111111",
                zorder=5,
            )
        axis.bar_label(bars, fmt="%.2f", padding=7, fontsize=11)

    baseline_median = summaries_by_statistic["median"][0].mean
    axis.axvline(
        baseline_median,
        color="#222222",
        linestyle="--",
        linewidth=1.7,
        zorder=4,
        label=f"Baseline median ({baseline_median:.1f} ms)",
    )
    axis.set_yticks(y_positions, display_labels)
    axis.invert_yaxis()
    axis.set_xlim(0, maximum * 1.12)
    axis.set_xlabel("RAN delay (ms)", fontsize=17, labelpad=8)
    axis.set_title(
        "Overall RAN delay across radio configurations and seeds",
        fontsize=22,
        fontweight="bold",
        pad=18,
    )
    axis.tick_params(axis="x", labelsize=14)
    axis.tick_params(axis="y", labelsize=14)
    axis.grid(axis="x", color="#D9D9D9", linewidth=0.8)
    axis.set_axisbelow(True)
    seed_handle = Line2D(
        [0], [0], color="#111111", marker="|", linestyle="None",
        markersize=11, markeredgewidth=1.5, label="Individual seed estimate",
    )
    handles, labels = axis.get_legend_handles_labels()
    fig.legend(
        [*handles, seed_handle],
        [*labels, seed_handle.get_label()],
        loc="lower center",
        bbox_to_anchor=(0.5, 0.01),
        ncol=4,
        frameon=True,
        framealpha=0.95,
        fontsize=12,
        title=(
            f"All 24 runs pooled within each seed; bar error bars are "
            f"95% CI across {len(seed_names)} seeds"
        ),
        title_fontsize=12,
    )
    fig.tight_layout(rect=(0.01, 0.12, 0.99, 0.99))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def eligible_seed_categories(
    seed_statistics: dict[
        str, dict[str, dict[str, dict[int, CategoryStatistics]]]
    ],
    comparison: ComparisonGroup,
    condition: str,
    first_category: int,
    minimum_samples: int,
) -> tuple[int, ...]:
    """Return consecutive categories populated in every seed and profile."""
    categories = []
    category = first_category
    while all(
        category in seed_statistics[seed][profile.name][condition]
        and seed_statistics[seed][profile.name][condition][category].sample_count
        >= minimum_samples
        for seed in seed_statistics
        for profile in comparison.profiles
    ):
        categories.append(category)
        category += 1
    if not categories:
        raise ValueError(
            f"no {condition} categories in {comparison.slug!r} have at least "
            f"{minimum_samples:,} samples in every seed and profile"
        )
    return tuple(categories)


def plot_seed_conditioned_delay_panel(
    axis: plt.Axes,
    seed_statistics: dict[
        str, dict[str, dict[str, dict[int, CategoryStatistics]]]
    ],
    comparison: ComparisonGroup,
    condition: str,
    categories: tuple[int, ...],
    title: str,
    colors: dict[str, str],
    offsets: dict[str, float],
    bar_width: float,
    records: list[dict[str, object]],
) -> None:
    seed_names = tuple(seed_statistics)
    base_x = np.arange(len(categories), dtype=float)
    for profile in comparison.profiles:
        median_summaries = []
        p95_summaries = []
        median_values_by_category = []
        p95_values_by_category = []
        for category in categories:
            medians = [
                seed_statistics[seed][profile.name][condition][category].median
                for seed in seed_names
            ]
            p95_values = [
                seed_statistics[seed][profile.name][condition][category].p95
                for seed in seed_names
            ]
            median_summaries.append(
                add_seed_summary_record(
                    records,
                    seed_names,
                    medians,
                    figure="conditioned_ran_delays_seeds",
                    profile=profile.name,
                    grouping=f"{condition}={category}",
                    statistic="pooled_median_ran_delay_ms",
                )
            )
            p95_summaries.append(
                add_seed_summary_record(
                    records,
                    seed_names,
                    p95_values,
                    figure="conditioned_ran_delays_seeds",
                    profile=profile.name,
                    grouping=f"{condition}={category}",
                    statistic="pooled_p95_ran_delay_ms",
                )
            )
            median_values_by_category.append(medians)
            p95_values_by_category.append(p95_values)

        x = base_x + offsets[profile.name]
        median_centers = np.array([summary.mean for summary in median_summaries])
        median_errors = np.array(
            [summary.ci95_half_width for summary in median_summaries]
        )
        axis.bar(
            x,
            median_centers,
            width=bar_width,
            yerr=median_errors,
            color=colors[profile.name],
            edgecolor="#222222",
            linewidth=0.8,
            error_kw=seed_bar_error_style(),
            zorder=3,
        )
        p95_centers = np.array([summary.mean for summary in p95_summaries])
        p95_errors = np.array([summary.ci95_half_width for summary in p95_summaries])
        axis.errorbar(
            x,
            p95_centers,
            yerr=p95_errors,
            color="#111111",
            marker="D",
            markerfacecolor="white",
            markeredgecolor="#111111",
            markersize=5,
            linestyle="None",
            elinewidth=1.3,
            capsize=3,
            zorder=6,
        )
        for position, median_values, p95_values in zip(
            x,
            median_values_by_category,
            p95_values_by_category,
        ):
            axis.scatter(
                np.full(len(median_values), position),
                median_values,
                color="#111111",
                marker=".",
                s=15,
                zorder=7,
            )
            axis.scatter(
                np.full(len(p95_values), position),
                p95_values,
                color="#666666",
                marker="x",
                s=16,
                linewidths=0.8,
                zorder=7,
            )

    axis.set_title(title, fontsize=20, fontweight="bold", pad=12)
    axis.set_ylabel("RAN delay (ms)", fontsize=18)
    axis.set_xticks(base_x, [str(value) for value in categories])
    axis.tick_params(axis="both", labelsize=16)
    axis.set_xlim(-0.5, len(categories) - 0.5)
    axis.set_ylim(bottom=0)
    axis.margins(y=0.1)
    axis.grid(axis="y", color="#D9D9D9", linewidth=0.7)
    axis.set_axisbelow(True)


def plot_seed_bootstrap_segment_medians(
    axis: plt.Axes,
    seed_statistics: dict[str, dict[str, dict[str, RunStatistics]]],
    comparison: ComparisonGroup,
    packet_sweep: Sweep,
    colors: dict[str, str],
    offsets: dict[str, float],
    bar_width: float,
    records: list[dict[str, object]],
) -> None:
    seed_names = tuple(seed_statistics)
    base_x = np.arange(len(packet_sweep.runs), dtype=float)
    maximum = 0.0
    for profile in comparison.profiles:
        summaries = []
        values_by_run = []
        for point in packet_sweep.runs:
            values = [
                seed_statistics[seed][profile.name][point.name].median_segments
                for seed in seed_names
            ]
            summaries.append(
                add_seed_summary_record(
                    records,
                    seed_names,
                    values,
                    figure="conditioned_ran_delays_seeds",
                    profile=profile.name,
                    grouping=f"packet_size_bytes={point.value:g}",
                    statistic="median_initial_rlc_segments_per_packet",
                )
            )
            values_by_run.append(values)
        centers = np.array([summary.mean for summary in summaries])
        errors = np.array([summary.ci95_half_width for summary in summaries])
        maximum = max(
            maximum,
            max(summary.ci95_high for summary in summaries),
        )
        x = base_x + offsets[profile.name]
        axis.bar(
            x,
            centers,
            width=bar_width,
            yerr=errors,
            color=colors[profile.name],
            edgecolor="#222222",
            linewidth=0.8,
            error_kw=seed_bar_error_style(),
            zorder=3,
        )
        for position, values in zip(x, values_by_run):
            axis.scatter(
                np.full(len(values), position),
                values,
                color="#111111",
                marker=".",
                s=15,
                zorder=6,
            )
    axis.set_title(
        "Bootstrap grant — median segments by packet size",
        fontsize=20,
        fontweight="bold",
        pad=12,
    )
    axis.set_ylabel("Median initial RLC segments per packet", fontsize=18)
    axis.set_xlabel("Packet size (bytes)", fontsize=18, labelpad=7)
    axis.set_xticks(base_x, [point.tick_label for point in packet_sweep.runs])
    axis.tick_params(axis="both", labelsize=16)
    axis.set_xlim(-0.5, len(packet_sweep.runs) - 0.5)
    upper_limit = max(3.0, np.ceil(maximum) + 1.0)
    axis.set_ylim(0, upper_limit)
    axis.set_yticks(np.arange(0, upper_limit, 1.0))
    axis.grid(axis="y", color="#D9D9D9", linewidth=0.7)
    axis.set_axisbelow(True)


def plot_seed_conditioned_comparisons(
    seed_profile_statistics: dict[str, dict[str, dict[str, RunStatistics]]],
    seed_conditioned_statistics: dict[
        str, dict[str, dict[str, dict[int, CategoryStatistics]]]
    ],
    packet_sweep: Sweep,
    comparisons: tuple[ComparisonGroup, ...],
    output_path: Path,
    minimum_samples: int,
    records: list[dict[str, object]],
) -> None:
    """Recreate the conditioned figure with seed confidence intervals."""
    fig, axes = plt.subplots(
        len(comparisons),
        2,
        figsize=(13, 4.35 * len(comparisons)),
        squeeze=False,
    )
    for row, comparison in enumerate(comparisons):
        profiles = [profile.name for profile in comparison.profiles]
        colors = {
            profile: COLORS[index % len(COLORS)]
            for index, profile in enumerate(profiles)
        }
        group_width = 0.82
        bar_width = group_width / len(profiles)
        offset_values = (
            np.arange(len(profiles), dtype=float) - (len(profiles) - 1) / 2
        ) * bar_width
        offsets = dict(zip(profiles, offset_values, strict=True))
        if comparison.slug == "bootstrap_grant":
            grid_spec = axes[row, 0].get_subplotspec().get_gridspec()
            axes[row, 0].remove()
            axes[row, 1].remove()
            legend_axis = fig.add_subplot(grid_spec[row, :])
            plot_seed_bootstrap_segment_medians(
                legend_axis,
                seed_profile_statistics,
                comparison,
                packet_sweep,
                colors,
                offsets,
                bar_width,
                records,
            )
        else:
            harq_categories = eligible_seed_categories(
                seed_conditioned_statistics,
                comparison,
                "harq",
                first_category=0,
                minimum_samples=minimum_samples,
            )
            segment_categories = eligible_seed_categories(
                seed_conditioned_statistics,
                comparison,
                "segments",
                first_category=1,
                minimum_samples=minimum_samples,
            )
            comparison_title = SHORT_COMPARISON_TITLES[comparison.slug]
            plot_seed_conditioned_delay_panel(
                axes[row, 0],
                seed_conditioned_statistics,
                comparison,
                "harq",
                harq_categories,
                f"{comparison_title} — HARQ count",
                colors,
                offsets,
                bar_width,
                records,
            )
            plot_seed_conditioned_delay_panel(
                axes[row, 1],
                seed_conditioned_statistics,
                comparison,
                "segments",
                segment_categories,
                f"{comparison_title} — segment count",
                colors,
                offsets,
                bar_width,
                records,
            )
            axes[row, 0].set_xlabel(
                "HARQ retransmissions per packet", fontsize=18, labelpad=7
            )
            axes[row, 1].set_xlabel(
                "Initial RLC segments per packet", fontsize=18, labelpad=7
            )
            legend_axis = axes[row, 1]

        legend_handles = [
            Patch(
                facecolor=colors[profile.name],
                edgecolor="#222222",
                linewidth=0.8,
                label=aggregate_profile_label(profile.name, profile.label),
            )
            for profile in comparison.profiles
        ]
        legend_axis.legend(
            handles=legend_handles,
            loc="lower right",
            ncol=2 if len(legend_handles) > 2 else 1,
            frameon=True,
            framealpha=0.92,
            fontsize=13,
        )

    seed_count = len(seed_profile_statistics)
    figure_title = fig.suptitle(
        "Radio-configuration effects with variation across simulation seeds",
        y=0.997,
        fontsize=24,
        fontweight="bold",
    )
    figure_title.set_in_layout(False)
    statistic_handles = [
        Patch(
            facecolor="#BBBBBB",
            edgecolor="#222222",
            label="Bar: mean of seed-level medians",
        ),
        Line2D(
            [0], [0], marker="D", markerfacecolor="white",
            markeredgecolor="#111111", color="#111111", linestyle="None",
            label="Diamond: mean of seed-level P95 values",
        ),
        Line2D(
            [0], [0], color="#111111", marker="|", linestyle="None",
            markersize=11, markeredgewidth=1.5,
            label=f"Error bars: 95% CI across {seed_count} seeds",
        ),
    ]
    fig.legend(
        statistic_handles,
        [handle.get_label() for handle in statistic_handles],
        loc="lower center",
        bbox_to_anchor=(0.5, 0.008),
        ncol=3,
        frameon=True,
        framealpha=0.95,
        fontsize=12,
    )
    fig.tight_layout(rect=(0.02, 0.045, 0.99, 0.96), h_pad=3.2, w_pad=2.2)
    figure_title.set_in_layout(True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_queue_state_delay_decomposition(
    profiles: dict[str, Path],
    interval_sweep: Sweep,
    output_path: Path,
) -> None:
    """Contrast how queue state changes delay in three radio profiles."""
    selected_profiles = (
        ("reduce_k2_delay", "K2 = 2 slots"),
        ("increase_bootstrap_grant_size_20Prbs", "Grant: 20 PRBs"),
        ("high_ul_tdd", "High-UL TDD"),
    )
    target_intervals = (10.0, 5.0, 3.0, 1.0)
    selected_points = []
    for target in target_intervals:
        matches = [
            point
            for point in interval_sweep.runs
            if np.isclose(point.value, target)
        ]
        if len(matches) != 1:
            raise ValueError(
                f"expected one inter-packet-time run at {target:g} ms, "
                f"found {len(matches)}"
            )
        selected_points.append(matches[0])

    statistics: dict[str, dict[str, dict[int, QueueStateStatistics]]] = {}
    for profile, _ in selected_profiles:
        if profile not in profiles:
            raise ValueError(f"missing profile required for queue-state plot: {profile}")
        run_csvs = find_run_csvs(profiles[profile])
        statistics[profile] = {}
        for point in selected_points:
            if point.name not in run_csvs:
                raise ValueError(
                    f"profile {profile!r} is missing queue-state run {point.name}"
                )
            run_statistics = load_queue_state_statistics(run_csvs[point.name])
            missing_states = {0, 1}.difference(run_statistics)
            if missing_states:
                raise ValueError(
                    f"{run_csvs[point.name]} is missing queue states: "
                    + ", ".join(map(str, sorted(missing_states)))
                )
            statistics[profile][point.name] = run_statistics

    fig, axes = plt.subplots(1, 3, figsize=(23, 8.5), sharey=True)
    x_positions = np.arange(len(selected_points), dtype=float)
    bar_width = 0.35
    maximum_total = 0.0

    for axis, (profile, title) in zip(axes, selected_profiles):
        profile_statistics = statistics[profile]
        backlog_percentages = []
        for point in selected_points:
            states = profile_statistics[point.name]
            total_count = states[0].sample_count + states[1].sample_count
            backlog_percentages.append(100 * states[1].sample_count / total_count)

        for state, offset, hatch in (
            (0, -bar_width / 2, None),
            (1, bar_width / 2, "///"),
        ):
            bottoms = np.zeros(len(selected_points))
            totals = np.array(
                [
                    profile_statistics[point.name][state].mean_ran_delay_ms
                    for point in selected_points
                ]
            )
            maximum_total = max(maximum_total, float(np.nanmax(totals)))
            for component, _, color in QUEUE_STATE_COMPONENTS:
                values = np.array(
                    [
                        profile_statistics[point.name][state].component_means[
                            component
                        ]
                        for point in selected_points
                    ]
                )
                axis.bar(
                    x_positions + offset,
                    values,
                    width=bar_width,
                    bottom=bottoms,
                    color=color,
                    edgecolor="#333333",
                    linewidth=0.45,
                    hatch=hatch,
                    zorder=3,
                )
                bottoms += values

            for x_position, total in zip(x_positions + offset, totals):
                axis.text(
                    x_position,
                    total + 0.25,
                    f"{total:.1f}",
                    ha="center",
                    va="bottom",
                    fontsize=12,
                    fontweight="bold",
                )

        tick_labels = []
        for point, percentage in zip(selected_points, backlog_percentages):
            percentage_text = (
                f"{percentage:.1f}%"
                if percentage < 10 or percentage > 99
                else f"{percentage:.0f}%"
            )
            tick_labels.append(
                f"{format_number(point.value)} ms\n{percentage_text} backlogged"
            )
        axis.set_xticks(x_positions, tick_labels)
        axis.set_title(title, fontsize=20, fontweight="bold", pad=12)
        axis.set_xlabel("Inter-packet interval", fontsize=16, labelpad=10)
        axis.tick_params(axis="x", labelsize=12)
        axis.tick_params(axis="y", labelsize=14)
        axis.grid(axis="y", color="#D9D9D9", linewidth=0.8)
        axis.set_axisbelow(True)

    axes[0].set_ylabel(
        "Mean RAN-delay contribution (ms)",
        fontsize=17,
        labelpad=10,
    )
    for axis in axes:
        axis.set_ylim(0, maximum_total * 1.18)

    component_handles = [
        Patch(facecolor=color, edgecolor="#333333", label=label)
        for _, label, color in QUEUE_STATE_COMPONENTS
    ]
    state_handles = [
        Patch(
            facecolor="white",
            edgecolor="#333333",
            label="No pre-HOL backlog",
        ),
        Patch(
            facecolor="white",
            edgecolor="#333333",
            hatch="///",
            label="Waited behind backlog",
        ),
    ]
    fig.suptitle(
        "How queue state changes mean RAN delay across radio configurations",
        fontsize=23,
        fontweight="bold",
        y=0.985,
    )
    fig.legend(
        component_handles,
        [handle.get_label() for handle in component_handles],
        loc="upper center",
        bbox_to_anchor=(0.5, 0.925),
        ncol=5,
        frameon=True,
        framealpha=0.95,
        fontsize=13,
    )
    fig.legend(
        state_handles,
        [handle.get_label() for handle in state_handles],
        loc="lower center",
        bbox_to_anchor=(0.5, 0.015),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        fontsize=14,
    )
    fig.tight_layout(rect=(0.02, 0.09, 0.99, 0.86), w_pad=2.5)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Compare packet-size and inter-packet-time delay sweeps across "
            "5G-LENA radio configurations. Produces mean, median/P95, and "
            "overall-RAN-delay summary figures."
        )
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=(
            "Parent directory containing one delay-decomposition CSV directory "
            f"per radio configuration (default: {DEFAULT_DATA_DIR})."
        ),
    )
    parser.add_argument(
        "--baseline-dir",
        type=Path,
        default=DEFAULT_BASELINE_DIR,
        help=(
            "Flat directory containing baseline a/e CSVs. Files are matched to "
            "the varied configurations by experiment name (default: "
            f"{DEFAULT_BASELINE_DIR})."
        ),
    )
    parser.add_argument(
        "--campaign-script",
        type=Path,
        default=DEFAULT_CAMPAIGN_SCRIPT,
        help=(
            "Runner containing PACKET_SIZE_RUNS and INTER_PACKET_TIME_RUNS "
            f"(default: {DEFAULT_CAMPAIGN_SCRIPT})."
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=(
            "Directory for one mean and one median/P95 figure per comparison, "
            "one conditioned, "
            "one overall RAN-delay, one initial-SR-fraction, and one "
            "SR-match sweep and aggregate delay figures, plus queue-state "
            "aggregate and delay-decomposition figures "
            f"(default: {DEFAULT_OUTPUT_DIR})."
        ),
    )
    parser.add_argument(
        "--seed-data-root",
        type=Path,
        default=DEFAULT_SEED_DATA_ROOT,
        help=(
            "Parent containing seed*_300s/delay_decomposition_data datasets "
            "used for the across-seed error-bar figures (default: "
            f"{DEFAULT_SEED_DATA_ROOT})."
        ),
    )
    parser.add_argument(
        "--min-samples",
        type=int,
        default=MIN_CATEGORY_SAMPLES,
        help=(
            "Minimum packets required in every displayed configuration for a "
            "HARQ or segment category to appear in the conditioned figure "
            f"(default: {MIN_CATEGORY_SAMPLES:,})."
        ),
    )
    parser.add_argument(
        "--skip-seed-figures",
        action="store_true",
        help="Generate only the non-seeded comparison figures.",
    )
    return parser.parse_args()


def require_directory(path: Path, description: str) -> Path:
    resolved = path.resolve()
    if not resolved.is_dir():
        raise ValueError(f"{description} does not exist: {resolved}")
    return resolved


def main() -> int:
    args = parse_args()
    if args.min_samples < 1:
        raise ValueError("--min-samples must be at least 1")

    data_dir = require_directory(args.data_dir, "radio-configuration data directory")
    baseline_dir = require_directory(args.baseline_dir, "baseline directory")
    campaign_script = args.campaign_script.resolve()
    if not campaign_script.is_file():
        raise ValueError(f"campaign script does not exist: {campaign_script}")

    assignments = read_campaign_assignments(campaign_script)
    sweeps = build_sweeps(assignments)
    comparisons = build_comparison_groups(assignments)
    profiles = discover_profiles(data_dir, baseline_dir)
    print(
        "Discovered radio configurations: "
        + ", ".join(profile_label(profile) for profile in profiles)
    )
    required_profiles = {
        profile.name
        for comparison in comparisons
        for profile in comparison.profiles
    }
    missing_profiles = sorted(required_profiles.difference(profiles))
    if missing_profiles:
        raise ValueError(
            "missing data directories for comparison profiles: "
            + ", ".join(missing_profiles)
        )
    profiles = {
        name: path for name, path in profiles.items() if name in required_profiles
    }

    profile_statistics, conditioned_statistics = load_profile_statistics(
        profiles,
        sweeps,
    )
    output_dir = args.output_dir.resolve()
    for comparison in comparisons:
        for statistic, percentile_range in (("mean", False), ("median_p95", True)):
            output_path = statistic_output_path(
                output_dir,
                comparison,
                statistic,
            )
            plot_comparison(
                profile_statistics,
                sweeps,
                comparison,
                output_path,
                percentile_range=percentile_range,
            )
            print(f"Wrote {output_path}")

    conditioned_output_path = output_dir / "radio_config_conditioned_ran_delays.png"
    plot_all_conditioned_comparisons(
        profile_statistics,
        conditioned_statistics,
        sweeps[0],
        comparisons,
        conditioned_output_path,
        minimum_samples=args.min_samples,
    )
    print(f"Wrote {conditioned_output_path}")

    overall_output_path = output_dir / "radio_config_overall_ran_delay.png"
    plot_overall_ran_delay_comparison(
        conditioned_statistics,
        comparisons,
        overall_output_path,
    )
    print(f"Wrote {overall_output_path}")

    initial_sr_output_path = output_dir / "radio_config_initial_sr_fraction.png"
    plot_initial_sr_fraction(
        profile_statistics,
        sweeps[1],
        comparisons,
        initial_sr_output_path,
    )
    print(f"Wrote {initial_sr_output_path}")

    sr_match_delay_output_path = (
        output_dir / "radio_config_sr_match_mean_ran_delay.png"
    )
    plot_sr_match_mean_ran_delay(
        profile_statistics,
        sweeps[1],
        comparisons,
        sr_match_delay_output_path,
    )
    print(f"Wrote {sr_match_delay_output_path}")

    sr_match_aggregate_output_path = (
        output_dir / "radio_config_sr_match_aggregate_mean_ran_delay.png"
    )
    plot_sr_match_aggregate_mean_ran_delay(
        profile_statistics,
        sweeps[1],
        comparisons,
        sr_match_aggregate_output_path,
    )
    print(f"Wrote {sr_match_aggregate_output_path}")

    queue_state_aggregate_output_path = (
        output_dir / "radio_config_queue_state_aggregate_mean_ran_delay.png"
    )
    plot_queue_state_aggregate_mean_ran_delay(
        profiles,
        sweeps[1],
        comparisons,
        queue_state_aggregate_output_path,
    )
    print(f"Wrote {queue_state_aggregate_output_path}")

    queue_state_output_path = (
        output_dir / "radio_config_queue_state_delay_decomposition.png"
    )
    plot_queue_state_delay_decomposition(
        profiles,
        sweeps[1],
        queue_state_output_path,
    )
    print(f"Wrote {queue_state_output_path}")

    if args.skip_seed_figures:
        return 0

    seed_data_root = require_directory(
        args.seed_data_root,
        "seed dataset root",
    )
    seed_directories = discover_seed_directories(seed_data_root)
    print("Discovered equal-duration seed datasets: " + ", ".join(seed_directories))
    (
        seed_profiles,
        seed_profile_statistics,
        seed_conditioned_statistics,
    ) = load_seed_datasets(
        seed_directories,
        sweeps,
        required_profiles,
    )
    seed_summary_records: list[dict[str, object]] = []

    seed_sr_match_output_path = (
        output_dir / "radio_config_sr_match_aggregate_mean_ran_delay_seeds.png"
    )
    plot_seed_sr_match_aggregate_mean_ran_delay(
        seed_profile_statistics,
        sweeps[1],
        comparisons,
        seed_sr_match_output_path,
        seed_summary_records,
    )
    print(f"Wrote {seed_sr_match_output_path}")

    seed_queue_state_output_path = (
        output_dir / "radio_config_queue_state_aggregate_mean_ran_delay_seeds.png"
    )
    plot_seed_queue_state_aggregate_mean_ran_delay(
        seed_profiles,
        sweeps[1],
        comparisons,
        seed_queue_state_output_path,
        seed_summary_records,
    )
    print(f"Wrote {seed_queue_state_output_path}")

    seed_overall_output_path = (
        output_dir / "radio_config_overall_ran_delay_seeds.png"
    )
    plot_seed_overall_ran_delay_comparison(
        seed_conditioned_statistics,
        comparisons,
        seed_overall_output_path,
        seed_summary_records,
    )
    print(f"Wrote {seed_overall_output_path}")

    seed_conditioned_output_path = (
        output_dir / "radio_config_conditioned_ran_delays_seeds.png"
    )
    plot_seed_conditioned_comparisons(
        seed_profile_statistics,
        seed_conditioned_statistics,
        sweeps[0],
        comparisons,
        seed_conditioned_output_path,
        minimum_samples=args.min_samples,
        records=seed_summary_records,
    )
    print(f"Wrote {seed_conditioned_output_path}")

    seed_summary_output_path = output_dir / "radio_config_seed_error_bar_summary.csv"
    seed_summary_frame = pd.DataFrame(seed_summary_records).drop_duplicates(
        subset=("figure", "profile", "grouping", "statistic"),
        keep="first",
    )
    seed_summary_frame.to_csv(seed_summary_output_path, index=False)
    print(f"Wrote {seed_summary_output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
