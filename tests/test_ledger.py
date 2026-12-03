"""Tests for the machine-readable ledger and run manifest.

These outputs are what a BI job or an auditor consumes, so the properties worth
pinning are the ones a consumer would silently get wrong: the totals in the
manifest must reconcile against the ledger rows, the provenance must survive, and
a pinned `SOURCE_DATE_EPOCH` must make the bytes reproducible.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from ghg import clock, ledger, paths
from ghg.activity import load_activity
from ghg.factors import GWP_STANDARD, load_factors
from ghg.inventory import build_inventory


@pytest.fixture
def inventory():
    records = load_activity(paths.default_activity())
    register = load_factors(paths.default_factors())
    return build_inventory(records, register)


def _read_ledger(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_ledger_has_the_documented_header_order(tmp_path, inventory):
    path = ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME)
    header = path.read_text(encoding="utf-8").splitlines()[0]
    assert header.split(",") == list(ledger.LEDGER_COLUMNS)


def test_ledger_has_one_row_per_emission_line(tmp_path, inventory):
    path = ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME)
    assert len(_read_ledger(path)) == len(inventory.lines)


def test_ledger_totals_reconcile_to_the_inventory(tmp_path, inventory):
    """The ledger is only useful if it adds up to the headline number."""
    path = ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME)
    total = sum(float(row["tco2e"]) for row in _read_ledger(path))
    assert total == pytest.approx(inventory.total_tco2e, rel=1e-12)


def test_ledger_reconciles_per_scope(tmp_path, inventory):
    path = ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME)
    by_scope: dict[str, float] = {}
    for row in _read_ledger(path):
        by_scope[row["scope"]] = by_scope.get(row["scope"], 0.0) + float(row["tco2e"])
    for scope, expected in inventory.by_scope().items():
        assert by_scope[str(scope)] == pytest.approx(expected, rel=1e-12)


def test_ledger_keeps_provenance_on_every_row(tmp_path, inventory):
    """A tCO2e number whose factor cannot be cited is not evidence."""
    path = ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME)
    for row in _read_ledger(path):
        assert row["citation"].strip()
        assert int(row["publication_year"]) > 1900
        assert float(row["gwp100"]) > 0
        assert row["factor_denominator"]
        assert row["factor_mass_unit"]


def test_ledger_mass_and_tco2e_are_consistent(tmp_path, inventory):
    """tCO2e must equal mass(kg)/1000 x GWP for every row, including CO2e."""
    path = ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME)
    for row in _read_ledger(path):
        expected = float(row["mass_emitted_kg"]) / 1000.0 * float(row["gwp100"])
        assert float(row["tco2e"]) == pytest.approx(expected, rel=1e-12)


def test_ledger_covers_every_gas_in_the_register(tmp_path, inventory):
    path = ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME)
    gases = {row["gas"] for row in _read_ledger(path)}
    assert gases == {line.gas for line in inventory.lines}


def _manifest(tmp_path, inventory) -> dict:
    ledger_path = ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME)
    manifest = ledger.build_manifest(
        inventory,
        inputs=ledger.RunInputs(
            activity=paths.default_activity(), factors=paths.default_factors()
        ),
        ledger_path=ledger_path,
        period="2025-01 to 2025-12",
        site="VSIP-II plant",
    )
    ledger.write_manifest(manifest, tmp_path / ledger.MANIFEST_NAME)
    return manifest


def test_manifest_records_hashes_of_every_input(tmp_path, inventory):
    manifest = _manifest(tmp_path, inventory)
    activity_hash = ledger.sha256_of(paths.default_activity())
    factors_hash = ledger.sha256_of(paths.default_factors())
    assert manifest["inputs"]["activity"]["sha256"] == activity_hash
    assert manifest["inputs"]["factors"]["sha256"] == factors_hash
    # No stack configured in this fixture, so it must be absent rather than null.
    assert "stack" not in manifest["inputs"]


def test_manifest_ledger_hash_matches_the_written_file(tmp_path, inventory):
    manifest = _manifest(tmp_path, inventory)
    on_disk = ledger.sha256_of(tmp_path / ledger.LEDGER_NAME)
    assert manifest["files"]["ledger"]["sha256"] == on_disk


def test_manifest_scope_totals_match_the_inventory(tmp_path, inventory):
    manifest = _manifest(tmp_path, inventory)
    totals = manifest["scope_totals_tco2e"]
    for scope, value in inventory.by_scope().items():
        assert totals[str(scope)] == pytest.approx(value, rel=1e-12)
    assert sum(totals.values()) == pytest.approx(inventory.total_tco2e, rel=1e-12)


def test_manifest_carries_versions_and_gwp_standard(tmp_path, inventory):
    manifest = _manifest(tmp_path, inventory)
    assert manifest["ledger_schema_version"] == ledger.LEDGER_SCHEMA_VERSION
    assert manifest["schema_version"] == ledger.MANIFEST_SCHEMA_VERSION
    assert manifest["gwp_standard"] == GWP_STANDARD
    assert manifest["line_count"] == len(inventory.lines)


def test_manifest_is_reproducible_under_a_pinned_epoch(tmp_path, inventory, monkeypatch):
    """Two runs with the same inputs must produce byte-identical output."""
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1764547200")
    first = ledger.build_manifest(
        inventory,
        inputs=ledger.RunInputs(
            activity=paths.default_activity(), factors=paths.default_factors()
        ),
        ledger_path=ledger.write_ledger(inventory, tmp_path / ledger.LEDGER_NAME),
        period="2025-01 to 2025-12",
        site="VSIP-II plant",
    )
    second = ledger.build_manifest(
        inventory,
        inputs=ledger.RunInputs(
            activity=paths.default_activity(), factors=paths.default_factors()
        ),
        ledger_path=tmp_path / ledger.LEDGER_NAME,
        period="2025-01 to 2025-12",
        site="VSIP-II plant",
    )
    assert first == second
    assert first["run_timestamp"] == "2025-12-01T00:00:00+00:00"
    assert clock.generation_time().isoformat(timespec="seconds") == first["run_timestamp"]


def test_manifest_is_valid_json_with_sorted_keys(tmp_path, inventory):
    _manifest(tmp_path, inventory)
    text = (tmp_path / ledger.MANIFEST_NAME).read_text(encoding="utf-8")
    parsed = json.loads(text)
    assert list(parsed) == sorted(parsed)
    assert text.endswith("\n")


def test_writers_create_the_output_directory(tmp_path, inventory):
    nested = tmp_path / "a" / "b"
    ledger.write_ledger(inventory, nested / ledger.LEDGER_NAME)
    assert (nested / ledger.LEDGER_NAME).exists()
