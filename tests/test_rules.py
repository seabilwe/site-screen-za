"""Unit tests for the pure-Python rules (no QGIS needed)."""

import importlib.util
import pathlib
import sys
import types

import pytest

# Import site_screen_za.core.rules without running the QGIS plugin package.
ROOT = pathlib.Path(__file__).resolve().parents[1] / "site_screen_za"
pkg = types.ModuleType("ssz")
pkg.__path__ = [str(ROOT)]
sys.modules["ssz"] = pkg
core = types.ModuleType("ssz.core")
core.__path__ = [str(ROOT / "core")]
sys.modules["ssz.core"] = core


def _load(name):
    spec = importlib.util.spec_from_file_location(f"ssz.core.{name}", ROOT / "core" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


S = _load("settings")
R = _load("rules")
P = dict(S.DEFAULTS)


def metrics(**kw):
    m = dict(indicative_mwdc=150.0, gcca_limit_mw=400.0, gcca_binding="substation X", grid_km=5.0,
             pvout_mean=2050.0, protected_ha=0.0, reea_on_site=0, redz_share=1.0)
    m.update(kw)
    return m


def test_expand_codes():
    assert R.expand_codes([1, "5-7", 9]) == {1, 5, 6, 7, 9}
    codes = R.expand_codes(S.EXCLUDED_LANDCOVER)
    assert 3 not in codes and 4 not in codes  # shrubland/grassland stay eligible
    assert {14, 24, 32, 41, 47, 73} <= codes
    with pytest.raises(ValueError):
        R.expand_codes(["9-3"])


@pytest.mark.parametrize("kv,expected", [(765, 40.0), (400, 27.5), (275, 23.5),
                                         (220, 23.5), (132, 15.5), (66, 11.0),
                                         (None, 11.0)])
def test_powerline_setback_by_voltage(kv, expected):
    assert R.powerline_setback(kv) == expected


def test_powerline_override_wins():
    assert R.powerline_setback(400, 100) == 100.0


def test_road_setback():
    assert R.road_setback("trunk", 60, 30) == 60.0
    assert R.road_setback("primary", 60, 30) == 30.0
    assert R.road_setback(None, 60, 30) == 30.0


def test_indicative_mw():
    assert R.indicative_mw(1000, 0.87, 0.8) == pytest.approx(696.0)
    assert R.indicative_mw(0, 0.87, 0.8) == 0.0
    assert R.indicative_mw(-5, 0.87, 0.8) == 0.0


def test_clean_site_proceeds():
    status, reasons, flags = R.verdict(metrics(), P)
    assert status == "Proceed" and flags == [] and reasons


def test_small_site_stops_before_other_checks():
    status, reasons, flags = R.verdict(metrics(indicative_mwdc=10, gcca_limit_mw=0), P)
    assert status == "Stop" and flags == []


@pytest.mark.parametrize("kw,needle", [
    (dict(indicative_mwdc=60), "less than the 100 MW target"),
    (dict(gcca_limit_mw=50), "below the project size"),
    (dict(gcca_limit_mw=0, gcca_binding="supply area Northern Cape"), "set by supply area Northern Cape"),
    (dict(gcca_limit_mw=None), "ask NTCSA"),
    (dict(grid_km=35), "35.0 km"),
    (dict(grid_km=None), "No substation"),
    (dict(pvout_mean=1850), "PVOUT 1850"),
    (dict(protected_ha=12.4), "12 ha of the site is a protected area"),
    (dict(reea_on_site=2), "2 other EIA application"),
    (dict(redz_share=0.2), "outside a REDZ"),
])
def test_each_flag_means_review(kw, needle):
    status, _, flags = R.verdict(metrics(**kw), P)
    assert status == "Review"
    assert any(needle in f for f in flags), flags


def test_grid_limit_compared_with_smaller_of_target_and_fit():
    # 60 MW fits, limit 80: the limit is enough for what fits.
    _, _, flags = R.verdict(metrics(indicative_mwdc=60, gcca_limit_mw=80), P)
    assert not any("substation limit" in f for f in flags)


def test_rank_orders_status_then_flags_then_mw():
    a = dict(status="Review", flags=["x"], indicative_mwdc=500)
    b = dict(status="Proceed", flags=[], indicative_mwdc=120)
    c = dict(status="Proceed", flags=[], indicative_mwdc=300)
    d = dict(status="Stop", flags=[], indicative_mwdc=5)
    e = dict(status="Review", flags=["x", "y"], indicative_mwdc=900)
    assert R.rank([a, b, c, d, e]) == [c, b, a, e, d]


def test_attribute_areas_rejects_net_above_gross():
    with pytest.raises(ValueError):
        R.attribute_areas({"road": 10.0}, {"road": 11.0})


def test_summary_row_has_every_column_and_joins_flags():
    m = metrics(rank=1, site_id="A", name="Demo", status="Review",
                flags=["one", "two"])
    row = R.summary_row(m)
    assert list(row) == [c[0] for c in R.SUMMARY_COLUMNS]
    assert row["flags"] == "one; two"


def test_reasons_cover_every_constraint_once():
    assert len(S.REASON_KEYS) == len(set(S.REASON_KEYS))
    assert S.REASON_KEYS[0] == "protected"  # legal prohibition attributed first
    assert S.REASON_KEYS[-1] == "fragment"


def test_land_for_target():
    assert R.land_for_target(100, 0.87, 0.8) == pytest.approx(143.68, rel=1e-3)


def test_key_figures_mentions_binding_limit():
    m = metrics(status="Review", site_ha=1000.0, buildable_ha=800.0,
                land_for_target_ha=144.0, grid_sub="Aries", grid_kv=400.0,
                gcca_limit_mw=0.0, gcca_binding="supply area Northern Cape")
    text = "\n".join(R.key_figures(m))
    assert "set by supply area Northern Cape" in text and "about 144 ha" in text
