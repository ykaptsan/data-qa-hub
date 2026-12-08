"""One flag per sheet cell: per-size findings on one row merge; singletons and multi-row keys stay."""
from datetime import date
from pathlib import Path
import subprocess
import sys

import pytest

from hub2.grouping import group_by_sheet_row, stem_of
from hub2.ingest import load_dir
from hub2.rules import naming_keys

ROOT = Path(__file__).resolve().parents[1]
C = "Cottage Health"
AS_OF = date(2026, 11, 23)


@pytest.fixture(scope="module")
def data():
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_fixtures2.py")], check=True, capture_output=True)
    return load_dir(ROOT / "data" / "fixtures2", as_of=AS_OF, synthetic=True).for_client(C)


def test_stem_replaces_the_one_differing_token():
    assert stem_of(["a_b_300x250_c", "a_b_728x90_c"]) == ("a_b_*_c", 2)
    assert stem_of(["a_b_300x250_c", "a_x_728x90_c"]) == (None, -1)      # two tokens differ: not sizes of one creative
    assert stem_of(["a_b_c", "a_b_c_d"]) == (None, -1)


def test_sizes_on_one_row_become_one_flag(data):
    fs, _ = naming_keys.run(data, C, AS_OF)
    before = [f for f in fs if f.check == "NK-NO-DELIVERY" and "Trio" in f.evidence["naming_convention_raw"]]
    assert len(before) == 3
    after = [f for f in group_by_sheet_row(fs, data) if f.check == "NK-NO-DELIVERY" and "Trio" in f.evidence["naming_convention_raw"]]
    assert len(after) == 1
    g = after[0]
    assert g.grain["group"] == "sizes" and g.grain["naming_key"] == "display_cot_ca_sb_na_demoheart_trio_*_na_na_eng"
    assert g.evidence["sizes"] == ["160x600", "300x250", "728x90"] and g.evidence["count"] == 3
    assert g.evidence["naming_convention_raw"] == "Display_COT_CA_SB_NA_DemoHeart_Trio_*_NA_NA_ENG"
    assert len(g.evidence["rows"]) == 1 and g.observed.startswith("3 sizes on one sheet row")
    assert g.issue_key == group_by_sheet_row(fs, data)[[f.issue_key for f in group_by_sheet_row(fs, data)].index(g.issue_key)].issue_key


def test_single_key_rows_are_untouched(data):
    fs, _ = naming_keys.run(data, C, AS_OF)
    singles = {f.issue_key for f in fs if f.check == "NK-NO-DELIVERY" and "Trio" not in f.evidence["naming_convention_raw"]}
    after = {f.issue_key for f in group_by_sheet_row(fs, data) if f.check == "NK-NO-DELIVERY"}
    assert singles <= after
