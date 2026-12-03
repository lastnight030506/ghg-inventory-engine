"""Machine-readable outputs: the emission ledger and the run manifest.

The Markdown and PDF are the deliverable a person reads. They are also the worst
possible integration point: a BI tool, an ERP reconciliation or an auditor's data
room cannot parse a PDF table, and re-deriving the numbers from prose is exactly
the manual step an inventory exists to remove.

So every run also writes two machine-readable files beside the reports:

    out/emissions_ledger.csv    one row per (period, source, gas) with the
                                factor, its citation, the GWP and the tCO2e
    out/run_manifest.json       run identity, input hashes, scope totals and
                                the schema version

CSV rather than Parquet on purpose: emitting Parquet needs `pyarrow`, which this
project does not depend on (and adding a large binary wheel to a CLI whose
runtime deps are numpy/matplotlib/fpdf2 would be a poor trade for a file that
DuckDB, pandas, Excel and Power Query all read as-is). The column set is stable
and documented, so a consumer that needs Parquet can convert in one line:

    duckdb -c "COPY (SELECT * FROM read_csv('out/emissions_ledger.csv')) \\
               TO 'out/emissions_ledger.parquet' (FORMAT parquet)"

Provenance is the point of the ledger, so no field is derived twice: every row
carries the factor value, the denominator and mass unit it was applied to, the
citation and publication year, and the GWP used. A tCO2e number whose factor
cannot be cited is not evidence, and a ledger that drops the citation turns
every downstream total into an unfalsifiable claim.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from . import clock
from .inventory import Inventory

LEDGER_SCHEMA_VERSION = "emission-ledger.v1"
MANIFEST_SCHEMA_VERSION = "ghg-run-manifest.v1"
LEDGER_NAME = "emissions_ledger.csv"
MANIFEST_NAME = "run_manifest.json"

# Fixed column order: a consumer can index by position or by name, and adding a
# column must go at the end so an existing positional reader keeps working.
LEDGER_COLUMNS: tuple[str, ...] = (
    "period",
    "site",
    "activity_source",
    "scope",
    "gas",
    "quantity",
    "activity_unit",
    "emission_factor",
    "factor_denominator",
    "factor_mass_unit",
    "mass_emitted_kg",
    "gwp100",
    "tco2e",
    "citation",
    "publication_year",
)


def sha256_of(path: Path | str) -> str:
    """Content hash of an input file, so a total can be tied to its bytes."""
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ledger_rows(inventory: Inventory) -> list[dict[str, object]]:
    """One dict per emission line, in the declared column order."""
    return [
        {
            "period": line.period,
            "site": line.site,
            "activity_source": line.activity_source,
            "scope": line.scope,
            "gas": line.gas,
            "quantity": line.quantity,
            "activity_unit": line.activity_unit,
            "emission_factor": line.emission_factor,
            "factor_denominator": line.factor_denominator,
            "factor_mass_unit": line.factor_mass_unit,
            "mass_emitted_kg": line.mass_emitted_kg,
            "gwp100": line.gwp100,
            "tco2e": line.tco2e,
            "citation": line.citation,
            "publication_year": line.publication_year,
        }
        for line in inventory.lines
    ]


def write_ledger(inventory: Inventory, path: Path) -> Path:
    """Write the line-level ledger. Returns the path written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = ledger_rows(inventory)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=LEDGER_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


@dataclass(frozen=True, slots=True)
class RunInputs:
    """The files a run consumed, so the manifest can pin them by hash.

    Stored as `Path` because `paths.default_*()` returns `str` and a caller
    passing those straight through is the common case; coercing in one place
    keeps `sha256_of` from depending on which form it was handed.
    """

    activity: Path
    factors: Path
    stack: Path | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "activity", Path(self.activity))
        object.__setattr__(self, "factors", Path(self.factors))
        if self.stack is not None:
            object.__setattr__(self, "stack", Path(self.stack))


def build_manifest(
    inventory: Inventory,
    *,
    inputs: RunInputs,
    ledger_path: Path,
    period: str,
    site: str,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    """Assemble the run manifest.

    `run_timestamp` comes from `clock.generation_time()`, which honours
    `SOURCE_DATE_EPOCH`. That is what makes this file reproducible: with a pinned
    epoch two runs over the same inputs produce byte-identical output, so a
    committed manifest can be regenerated and compared in CI.
    """
    files = {"ledger": {"name": ledger_path.name, "sha256": sha256_of(ledger_path)}}
    inputs_payload: dict[str, object] = {
        "activity": {"name": inputs.activity.name, "sha256": sha256_of(inputs.activity)},
        "factors": {"name": inputs.factors.name, "sha256": sha256_of(inputs.factors)},
    }
    if inputs.stack is not None:
        inputs_payload["stack"] = {
            "name": inputs.stack.name,
            "sha256": sha256_of(inputs.stack),
        }

    manifest: dict[str, object] = {
        "manifest_version": 1,
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "ledger_schema_version": LEDGER_SCHEMA_VERSION,
        "run_timestamp": clock.generation_time().isoformat(timespec="seconds"),
        "gwp_standard": inventory.gwp_standard,
        "period": period,
        "site": site,
        "line_count": len(inventory.lines),
        "total_tco2e": inventory.total_tco2e,
        "scope_totals_tco2e": {
            str(scope): value for scope, value in inventory.by_scope().items()
        },
        "inputs": inputs_payload,
        "files": files,
    }
    if extra:
        manifest.update(extra)
    return manifest


def write_manifest(manifest: dict[str, object], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    # sort_keys and a fixed indent keep the file diffable, which is what makes
    # the CI staleness check meaningful.
    path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path
