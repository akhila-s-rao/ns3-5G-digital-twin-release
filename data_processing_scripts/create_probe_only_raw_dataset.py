#!/usr/bin/env python3
"""Create a reduced benchmark trace dataset containing only probe-UE rows.

The source simulation still contains background traffic and therefore preserves its
effect on probe timing.  This script only removes background records after the run.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from time import perf_counter


APP_TRACE_FILENAMES = ("delay_trace.txt", "vrFragment_trace.txt")
METADATA_FILENAMES = {
    "run_cmd.txt",
    "sim_info.txt",
    "stderr.log",
    "stdout.log",
}
README_FILENAME = "README_PROBE_ONLY.txt"
MANIFEST_FILENAME = "probe_only_manifest.json"
DEFAULT_JOBS = min(8, os.cpu_count() or 1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Create a derived raw-trace dataset retaining metadata and rows for "
            "the benchmark delay-probe UE while excluding background-only rows."
        )
    )
    parser.add_argument(
        "--input-dir",
        required=True,
        type=Path,
        help="Directory containing per-run raw benchmark directories.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="New directory for the reduced per-run trace directories.",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=DEFAULT_JOBS,
        help=f"Maximum parallel run workers (default: {DEFAULT_JOBS}).",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Reuse completed run directories in an existing output directory.",
    )
    return parser.parse_args()


def parse_rnti(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(float(value))
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def discover_probe_rntis(run_dir: Path) -> set[int]:
    """Identify probe RNTIs from UL delay receptions or burst fragments."""
    probe_rntis: set[int] = set()
    for filename in APP_TRACE_FILENAMES:
        path = run_dir / filename
        if not path.is_file():
            continue
        with path.open(newline="", encoding="utf-8") as source:
            reader = csv.DictReader(source, delimiter="\t")
            if reader.fieldnames is None or "rnti" not in reader.fieldnames:
                raise ValueError(f"{path} has no rnti column")
            for row in reader:
                if filename == "delay_trace.txt" and row.get("direction", "").upper() != "UL":
                    continue
                rnti = parse_rnti(row.get("rnti"))
                if rnti is not None:
                    probe_rntis.add(rnti)
    if not probe_rntis:
        raise ValueError(
            f"{run_dir} has no positive probe RNTI in "
            + " or ".join(APP_TRACE_FILENAMES)
        )
    return probe_rntis


def tabular_header(path: Path) -> list[str]:
    with path.open("rb") as source:
        header = source.readline().rstrip(b"\r\n")
    if not header:
        return []
    return [column.decode("utf-8") for column in header.split(b"\t")]


def filter_trace_by_rnti(
    source: Path,
    destination: Path,
    rnti_column_index: int,
    probe_rntis: set[int],
) -> tuple[int, int]:
    """Copy the header and rows whose RNTI is in probe_rntis using streaming awk."""
    keep = ",".join(str(rnti) for rnti in sorted(probe_rntis))
    awk_program = (
        "BEGIN { n=split(keep,a,\",\"); for(i=1;i<=n;i++) wanted[a[i]]=1; kept=0 } "
        "NR==1 { print; next } "
        "($idx in wanted) { print; kept++ } "
        "END { printf \"%d\\t%d\\n\", (NR ? NR-1 : 0), kept > \"/dev/stderr\" }"
    )
    with destination.open("wb") as output:
        completed = subprocess.run(
            [
                "/usr/bin/awk",
                "-F",
                "\t",
                "-v",
                f"idx={rnti_column_index + 1}",
                "-v",
                f"keep={keep}",
                awk_program,
                str(source),
            ],
            stdout=output,
            stderr=subprocess.PIPE,
            check=True,
            env={**os.environ, "LC_ALL": "C"},
        )
    counts = completed.stderr.decode("utf-8").strip().split("\t")
    if len(counts) != 2:
        raise RuntimeError(f"could not parse row counts for {source}: {counts}")
    return int(counts[0]), int(counts[1])


def summarize_existing_run(run_dir: Path, destination: Path) -> dict[str, object]:
    manifest_path = destination / MANIFEST_FILENAME
    if not manifest_path.is_file():
        raise FileExistsError(
            f"existing output has no {MANIFEST_FILENAME}: {destination}"
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest["files"]
    return {
        "run": run_dir.name,
        "status": "existing",
        "probe_rntis": manifest["probe_rntis"],
        "source_bytes": sum(int(item["source_bytes"]) for item in files.values()),
        "output_bytes": sum(int(item.get("output_bytes", 0)) for item in files.values()),
        "elapsed_seconds": 0.0,
    }


def reduce_run(run_dir: Path, output_root: Path, resume: bool) -> dict[str, object]:
    started = perf_counter()
    destination = output_root / run_dir.name
    if destination.exists():
        if resume:
            return summarize_existing_run(run_dir, destination)
        raise FileExistsError(f"refusing to replace existing output: {destination}")

    try:
        probe_rntis = discover_probe_rntis(run_dir)
    except ValueError as exc:
        return {
            "run": run_dir.name,
            "status": "skipped_no_probe_rows",
            "probe_rntis": [],
            "source_bytes": sum(
                path.stat().st_size for path in run_dir.iterdir() if path.is_file()
            ),
            "output_bytes": 0,
            "elapsed_seconds": perf_counter() - started,
            "reason": str(exc),
        }
    temporary = output_root / f".{run_dir.name}.tmp-{os.getpid()}"
    temporary.mkdir(parents=True, exist_ok=False)

    files: dict[str, dict[str, object]] = {}
    try:
        for source in sorted(path for path in run_dir.iterdir() if path.is_file()):
            destination_file = temporary / source.name
            source_bytes = source.stat().st_size
            if source.name in METADATA_FILENAMES:
                shutil.copy2(source, destination_file)
                files[source.name] = {
                    "action": "copied_metadata",
                    "source_bytes": source_bytes,
                    "output_bytes": destination_file.stat().st_size,
                }
                continue

            if source.suffix != ".txt":
                files[source.name] = {
                    "action": "omitted_non_trace",
                    "source_bytes": source_bytes,
                }
                continue

            header = tabular_header(source)
            if "rnti" not in header:
                files[source.name] = {
                    "action": "omitted_no_rnti",
                    "source_bytes": source_bytes,
                }
                continue

            source_rows, output_rows = filter_trace_by_rnti(
                source,
                destination_file,
                header.index("rnti"),
                probe_rntis,
            )
            files[source.name] = {
                "action": "filtered_probe_rnti",
                "source_bytes": source_bytes,
                "output_bytes": destination_file.stat().st_size,
                "source_rows": source_rows,
                "output_rows": output_rows,
            }

        manifest: dict[str, object] = {
            "run": run_dir.name,
            "source_directory": str(run_dir.resolve()),
            "probe_rntis": sorted(probe_rntis),
            "description": (
                "Derived after simulation: timings still reflect configured background "
                "traffic, but background-only trace rows are omitted."
            ),
            "files": files,
        }
        manifest_path = temporary / MANIFEST_FILENAME
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        temporary.rename(destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise

    source_total = sum(int(item["source_bytes"]) for item in files.values())
    output_total = sum(int(item.get("output_bytes", 0)) for item in files.values())
    return {
        "run": run_dir.name,
        "status": "created",
        "probe_rntis": sorted(probe_rntis),
        "source_bytes": source_total,
        "output_bytes": output_total,
        "elapsed_seconds": perf_counter() - started,
    }


def write_readme(output_dir: Path, input_dir: Path) -> None:
    text = f"""Probe-only derived raw benchmark traces

Source: {input_dir.resolve()}

These files were filtered after simulation. Background traffic was active during each
original simulation and its effect remains in the retained probe timings. Rows belonging
to background-only UEs were removed. Tabular traces with an RNTI retain only the RNTI(s)
identified from UL delay_trace.txt receptions or vrFragment_trace.txt. Cell-wide traces
without an RNTI are omitted. sim_info.txt, run_cmd.txt, stdout.log, and stderr.log are
copied as metadata.

Each run contains {MANIFEST_FILENAME}, which records its probe RNTI, file actions, row
counts, and byte counts. This is a derived analysis dataset, not a complete substitute
for the original raw traces when studying background throughput, scheduler fairness, or
cell-wide resource use.
"""
    (output_dir / README_FILENAME).write_text(text, encoding="utf-8")


def main() -> int:
    args = parse_args()
    if args.jobs < 1:
        raise ValueError("--jobs must be at least 1")
    input_dir = args.input_dir.resolve()
    output_dir = args.output_dir.resolve()
    if input_dir == output_dir:
        raise ValueError("input and output directories must differ")
    if output_dir.exists() and not args.resume:
        raise FileExistsError(f"refusing to replace existing output: {output_dir}")

    run_dirs = sorted(path for path in input_dir.iterdir() if path.is_dir())
    if not run_dirs:
        raise ValueError(f"no run directories found under {input_dir}")
    output_dir.mkdir(parents=True, exist_ok=args.resume)
    write_readme(output_dir, input_dir)

    started = perf_counter()
    results: list[dict[str, object]] = []
    with ProcessPoolExecutor(max_workers=args.jobs) as executor:
        futures = {
            executor.submit(reduce_run, run_dir, output_dir, args.resume): run_dir.name
            for run_dir in run_dirs
        }
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            if result["status"] == "skipped_no_probe_rows":
                print(f"{result['run']}: SKIPPED - {result['reason']}", flush=True)
            else:
                print(
                    f"{result['run']}: {result['status']}; probe RNTI "
                    f"{result['probe_rntis']}; "
                    f"{result['source_bytes'] / 1024**2:.1f} MiB -> "
                    f"{result['output_bytes'] / 1024**2:.1f} MiB; "
                    f"{result['elapsed_seconds']:.1f} s",
                    flush=True,
                )

    results.sort(key=lambda item: str(item["run"]))
    summary = {
        "source_directory": str(input_dir),
        "output_directory": str(output_dir),
        "source_run_count": len(results),
        "reduced_run_count": sum(
            result["status"] != "skipped_no_probe_rows" for result in results
        ),
        "skipped_run_count": sum(
            result["status"] == "skipped_no_probe_rows" for result in results
        ),
        "source_bytes": sum(int(result["source_bytes"]) for result in results),
        "output_bytes": sum(int(result["output_bytes"]) for result in results),
        "runs": results,
    }
    (output_dir / "probe_only_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"Completed {len(results)} runs in {perf_counter() - started:.1f} s: "
        f"{summary['source_bytes'] / 1024**3:.2f} GiB -> "
        f"{summary['output_bytes'] / 1024**3:.2f} GiB",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
