"""String mechanics (K-57): survey (inklinasi, dogleg), buckling, dan tegangan / bending moment.

Hanya tampilan hasil WellPlan apa adanya, bukan fitur ML dan tidak dikalibrasi (tidak ada
data aktual pembanding). Sumber (format B, laporan WellPlan):
  Survey Outputs                       -> tabel `survey` (sudah dipakai juga sebagai fitur ML)
  Rotary/Slide Drill Buckling Outputs  -> tabel `buckling` (per kedalaman bit)
  Backreaming Stress Outputs           -> tabel `string_stress` (sepanjang string, satu
                                          kedalaman bit "...SingleDepth@####ft")

Bending moment tidak ada di file WellPlan; dihitung dari bending stress dan dimensi pipa
komponen (OD/ID dari tabel BHA di sheet Summary), balok berpenampang cincin:
    M = sigma_b * I / c,  I = pi (OD^4 - ID^4) / 64,  c = OD / 2
Memakai OD/ID badan pipa (tool joint / stabilizer blade diabaikan).
"""

import math
import re

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import Buckling, StringStress, Survey, UploadedFile, Well
from app.parsers.common import ParsedWorkbook
from app.services import units

MODES = ("rotary", "slide")


def section_modulus_in3(od_in: float | None, id_in: float | None) -> float | None:
    """I / c pipa (in^3)."""
    if not od_in or od_in <= 0 or id_in is None or id_in < 0 or id_in >= od_in:
        return None
    return math.pi * (od_in**4 - id_in**4) / (32 * od_in)


def bending_moment_ftlbf(bending_psi: float | None, od_in, id_in) -> float | None:
    z = section_modulus_in3(od_in, id_in)
    if bending_psi is None or z is None:
        return None
    return bending_psi * z / 12.0  # in-lbf -> ft-lbf


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


def match_component(name: str, bha: list[dict]) -> dict | None:
    """Komponen BHA untuk satu baris stress. Nama di sheet stress bisa terpotong atau diberi
    akhiran sub-elemen ("Motor ...-Stabilizer"), jadi dicocokkan sebagai prefix (terpanjang)."""
    n = _key(name)
    if not n:
        return None
    best, best_len = None, -1
    for c in bha:
        k = _key(c.get("name"))
        if k and (n == k or n.startswith(k) or k.startswith(n)) and len(k) > best_len:
            best, best_len = c, len(k)
    return best


def _si(v: float | None, unit: str | None) -> float | None:
    if v is None or not units.is_known(unit):
        return None
    return units.to_si(v, unit)


def save_mechanics(db: Session, well: Well, uf: UploadedFile, pw: ParsedWorkbook) -> None:
    """Simpan buckling + string stress dari satu file (menggantikan data file lain sumur ini)."""
    db.execute(delete(Buckling).where(Buckling.well_id == well.id))
    db.execute(delete(StringStress).where(StringStress.well_id == well.id))
    bu = pw.buckling_units
    seen: dict[tuple, object] = {}
    for b in pw.buckling:
        seen[(b.mode, b.md)] = b  # kedalaman ganda: nilai terakhir
    db.add_all(
        Buckling(
            well_id=well.id,
            file_id=uf.id,
            mode=b.mode,
            md_m=_si(b.md, bu.get("md", "ft")),
            buckled=b.buckled,
            sin_margin_kn=_si(b.sin_margin, bu.get("sin")),
            hel_margin_kn=_si(b.hel_margin, bu.get("hel")),
            point_from_bit_m=_si(b.point_from_bit, bu.get("point")),
            hookload_kn=_si(b.hookload, bu.get("hookload")),
            torque_knm=_si(b.torque, bu.get("torque")),
        )
        for b in seen.values()
        if _si(b.md, bu.get("md", "ft")) is not None
    )
    su = pw.stress_units
    bha = pw.meta.get("bha") or []
    rows = []
    for s in pw.stress:
        md = _si(s.md, su.get("md", "ft"))
        if md is None:
            continue
        comp = match_component(s.component, bha) or {}
        od, i_d = comp.get("od_in"), comp.get("id_in")
        bend_mpa = _si(s.bending, su.get("bending"))
        bend_psi = None if bend_mpa is None else units.from_si(bend_mpa, "psi")
        m_ftlbf = bending_moment_ftlbf(bend_psi, od, i_d)
        rows.append(
            StringStress(
                well_id=well.id,
                file_id=uf.id,
                component=(s.component or "")[:128],
                md_m=md,
                dist_from_bit_m=_si(s.dist_from_bit, su.get("dist")),
                axial_mpa=_si(s.axial, su.get("axial")),
                bending_mpa=bend_mpa,
                torsional_mpa=_si(s.torsional, su.get("torsional")),
                von_mises_mpa=_si(s.von_mises, su.get("vm")),
                pct_torsional_yield=s.pct_torsional_yield,
                pct_tensile_yield=s.pct_tensile_yield,
                od_in=od,
                id_in=i_d,
                bending_moment_knm=None if m_ftlbf is None else units.to_si(m_ftlbf, "ft-lbf"),
            )
        )
    db.add_all(rows)
    meta = dict(well.meta or {})
    meta["mechanics_units"] = {"buckling": dict(bu), "stress": dict(su)}
    for k in ("stress_case", "stress_bit_depth", "stress_bit_depth_unit"):
        if k in pw.meta:
            meta[k] = pw.meta[k]
        else:
            meta.pop(k, None)
    well.meta = meta


# ---------------------------------------------------------------- data dashboard / ekspor


def _r(v, nd=3):
    return None if v is None or not math.isfinite(v) else round(float(v), nd)


def mechanics_profile(db: Session, well: Well, unit_system: str = "imperial") -> dict:
    """Data panel String mechanics dalam satuan tampilan. Daftar kosong bila tidak ada."""
    disp = units.DISPLAY_UNITS[unit_system]
    lu, fu, tu, su, du = (disp[k] for k in ("length", "force", "torque", "stress", "dogleg"))

    def c(v, u, nd=3):
        return None if v is None else _r(units.from_si(v, u), nd)

    sv = db.scalars(select(Survey).where(Survey.well_id == well.id).order_by(Survey.md_m)).all()
    survey = {
        "depth": [c(s.md_m, lu, 1) for s in sv],
        "inc": [_r(s.inc_deg, 2) for s in sv],
        "dls": [c(s.dls_deg_30m, du, 2) for s in sv],
    }

    bk = db.scalars(
        select(Buckling).where(Buckling.well_id == well.id).order_by(Buckling.md_m)
    ).all()
    buckling = {}
    for mode in MODES:
        rows = [b for b in bk if b.mode == mode]
        if not rows:
            continue
        buckling[mode] = {
            "depth": [c(b.md_m, lu, 1) for b in rows],
            "sin_margin": [c(b.sin_margin_kn, fu, 2) for b in rows],
            "hel_margin": [c(b.hel_margin_kn, fu, 2) for b in rows],
            "buckled": [b.buckled for b in rows],
            "point_from_bit": [c(b.point_from_bit_m, lu, 1) for b in rows],
            "first_buckled": next((c(b.md_m, lu, 1) for b in rows if b.buckled), None),
        }

    st = db.scalars(
        select(StringStress).where(StringStress.well_id == well.id).order_by(StringStress.md_m)
    ).all()
    meta = well.meta or {}
    bit = meta.get("stress_bit_depth")
    bit_u = meta.get("stress_bit_depth_unit") or "ft"
    stress = None
    if st:
        stress = {
            "case": meta.get("stress_case"),
            "bit_depth": None if bit is None else _r(units.from_si(units.to_si(bit, bit_u), lu), 1),
            "depth": [c(s.md_m, lu, 1) for s in st],
            "component": [s.component for s in st],
            "bending_moment": [c(s.bending_moment_knm, tu, 3) for s in st],
            "bending_stress": [c(s.bending_mpa, su, 3) for s in st],
            "axial_stress": [c(s.axial_mpa, su, 3) for s in st],
            "torsional_stress": [c(s.torsional_mpa, su, 3) for s in st],
            "von_mises": [c(s.von_mises_mpa, su, 3) for s in st],
            "pct_tensile_yield": [_r(s.pct_tensile_yield, 2) for s in st],
            "moment_missing": sum(1 for s in st if s.bending_moment_knm is None),
        }
    return {
        "available": bool(sv or bk or st),
        "units": {
            "depth": units.UNIT_LABELS[lu],
            "force": units.UNIT_LABELS[fu],
            "moment": units.UNIT_LABELS[tu],
            "stress": units.UNIT_LABELS[su],
            "dls": units.UNIT_LABELS[du],
        },
        "survey": survey,
        "buckling": buckling,
        "stress": stress,
        "note": (
            "WellPlan output as modelled (no actual data to calibrate against). Bending moment "
            "= bending stress × I/c of the component body (OD/ID from the BHA table)."
        ),
    }
