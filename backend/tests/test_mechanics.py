"""String mechanics (K-57): parse buckling/stress WellPlan, bending moment, profil + ekspor."""

import io
import math

import openpyxl
import pytest
from app.parsers.workbook import parse_workbook
from app.services.mechanics import bending_moment_ftlbf, match_component, section_modulus_in3
from make_sample_data import (
    _compute_plan,
    build_well,
    section_spec,
    well_specs,
    write_wellplan_file,
)


def test_bending_moment_ring_section():
    # 5" x 4.276" DP: I/c = pi (5^4 - 4.276^4) / (32 * 5)
    z = section_modulus_in3(5.0, 4.276)
    assert z == pytest.approx(math.pi * (625 - 4.276**4) / 160)
    assert bending_moment_ftlbf(12000.0, 5.0, 4.276) == pytest.approx(12000 * z / 12)
    assert bending_moment_ftlbf(12000.0, 5.0, None) is None
    assert bending_moment_ftlbf(None, 5.0, 4.0) is None
    assert section_modulus_in3(5.0, 5.0) is None  # ID >= OD tidak valid


def test_match_component_prefix_and_truncation():
    bha = [{"name": "Motor A675 (1.15deg)"}, {"name": "Motor"}, {"name": '5" DP To Surface'}]
    assert match_component("Motor A675 (1.15deg)-Stabilizer", bha)["name"] == "Motor A675 (1.15deg)"
    assert match_component("motor  a675", bha)["name"] == "Motor A675 (1.15deg)"  # terpotong
    assert match_component('5" DP To Surface', bha)["name"] == '5" DP To Surface'
    assert match_component("Jar", bha) is None


@pytest.fixture(scope="module")
def wellplan_file(tmp_path_factory):
    spec = section_spec(well_specs(3, 7)[0], 8.5)
    data = build_well(spec)
    _compute_plan(data, [0.2, 0.3, 0.4, 0.5])
    f = tmp_path_factory.mktemp("mech") / f"P_MECH{spec.name}_BHA_8.5in_TnD.xlsm"
    write_wellplan_file(data, f, include_actual=True)
    return f


def test_parse_buckling_and_stress(wellplan_file):
    pw = parse_workbook(wellplan_file, wellplan_file.name, None)
    assert not pw.has_errors, pw.issues
    raw = openpyxl.load_workbook(wellplan_file, read_only=True, data_only=True)
    rot = [r for r in raw["Rotary Drill Buckling Outputs"].iter_rows(min_row=10, values_only=True)]
    first = next(b for b in pw.buckling if b.mode == "rotary")
    assert (first.md, first.sin_margin, first.hel_margin) == (rot[0][1], rot[0][3], rot[0][4])
    assert {b.mode for b in pw.buckling} == {"rotary", "slide"}
    assert any(b.buckled for b in pw.buckling if b.mode == "slide")
    assert pw.buckling_units["sin"] == "klbf" and pw.buckling_units["torque"] == "kft-lbf"
    st = list(raw["Backreaming Stress Outputs"].iter_rows(min_row=9, values_only=True))
    s0 = pw.stress[0]
    assert (s0.component, s0.md, s0.bending, s0.von_mises) == (
        st[0][1],
        st[0][2],
        st[0][5],
        st[0][8],
    )
    assert pw.stress_units["bending"] == "psi"
    assert pw.meta["stress_bit_depth"] > 0 and pw.meta["stress_bit_depth_unit"] == "ft"
    assert all(c["id_in"] is not None for c in pw.meta["bha"])
    # setiap baris stress (termasuk "Motor-Stabilizer") punya komponen BHA
    assert all(match_component(s.component, pw.meta["bha"]) for s in pw.stress)


def test_profile_and_exports_include_mechanics(auth_client, wellplan_file):
    with wellplan_file.open("rb") as fh:
        up = auth_client.post(
            "/api/files",
            files={"file": (wellplan_file.name, fh)},
            data={"purpose": "monitoring", "section_in": "8.5", "well_type": "J"},
        )
    body = up.json()
    assert body["status"] in ("ok", "warning"), body
    wid = body["well_id"]
    for us, mu in (("imperial", "ft-lbf"), ("si", "kN·m")):
        m = auth_client.get(f"/api/wells/{wid}/profile?units={us}").json()["mechanics"]
        assert m["available"] and m["units"]["moment"] == mu
        assert len(m["survey"]["depth"]) == len(m["survey"]["dls"]) > 10
        assert set(m["buckling"]) == {"rotary", "slide"}
        assert m["buckling"]["slide"]["first_buckled"] is not None
        s = m["stress"]
        assert s["moment_missing"] == 0 and len(s["bending_moment"]) == len(s["depth"]) > 5
        assert s["bit_depth"] > 0
    imp = auth_client.get(f"/api/wells/{wid}/profile?units=imperial").json()["mechanics"]
    si = auth_client.get(f"/api/wells/{wid}/profile?units=si").json()["mechanics"]
    i = max(
        range(len(imp["stress"]["bending_moment"])),
        key=lambda k: imp["stress"]["bending_moment"][k],
    )
    assert si["stress"]["bending_moment"][i] == pytest.approx(
        imp["stress"]["bending_moment"][i] * 1.3558179483314e-3, rel=1e-3
    )
    wb = openpyxl.load_workbook(
        io.BytesIO(auth_client.get(f"/api/wells/{wid}/export.xlsx").content)
    )
    assert "String Mechanics" in wb.sheetnames
    pdf = auth_client.get(f"/api/wells/{wid}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
