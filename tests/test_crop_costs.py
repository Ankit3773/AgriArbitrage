"""crop_costs.py: sourced per-crop spoilage replaces the flat shrinkage in every net-profit call."""
import pytest

import crop_costs
from profit_calculator import calculate_net_profit as pc_net


def test_perishables_lose_more_than_wheat():
    pct = {c: crop_costs.spoilage_pct(c, 450) for c in crop_costs.CROP_COSTS}
    assert pct["Tomato"] > pct["Onion"] > pct["Potato"] > pct["Wheat"]
    assert pct == {"Tomato": 0.0301, "Onion": 0.0128, "Potato": 0.0106, "Wheat": 0.0018}


def test_no_trip_no_spoilage():
    assert crop_costs.spoilage_pct("Tomato", 0) == 0.0
    assert crop_costs.spoilage_cost("Tomato", 2000, 0) == 0.0
    assert crop_costs.spoilage_pct("Rice", 100) is None


def test_net_profit_hand_calculation():
    # Tomato Amritsar -> Delhi 450 km, buy 1500, sell 2000, 2 days:
    # freight 99, fee 40, loading 15, spoilage 2000*3.01% = 60.2, holding 2*7 = 14 -> net 500-228.2 = 271.8
    r = crop_costs.calculate_net_profit("Tomato", "Amritsar", "Delhi", 1500, 2000, distance_km=450, days_held=2)
    assert r["shrinkage_loss"] == 60.2
    assert r["total_cost"] == pytest.approx(228.2)
    assert r["net_profit_per_qtl"] == pytest.approx(271.8)
    assert r["spoilage_pct"] == 3.01
    base = pc_net("Tomato", "Amritsar", "Delhi", 1500, 2000, distance_km=450, days_held=2)
    assert set(base) <= set(r)


def test_unknown_crop_keeps_profit_calculator_value():
    r = crop_costs.calculate_net_profit("Rice", "Amritsar", "Delhi", 1500, 2000, distance_km=450, days_held=0)
    assert r == pc_net("Rice", "Amritsar", "Delhi", 1500, 2000, distance_km=450, days_held=0)


def test_install_patches_pipeline_modules():
    import profit_calculator
    import mandi_recommendation
    orig = profit_calculator.calculate_net_profit
    try:
        crop_costs.install()
        assert profit_calculator.calculate_net_profit is crop_costs.calculate_net_profit
        assert mandi_recommendation.calculate_net_profit is crop_costs.calculate_net_profit
        crop_costs.install()  # idempotent: still wraps the original
        r = profit_calculator.calculate_net_profit("Wheat", "Amritsar", "Delhi", 2300, 2500, distance_km=450)
        assert r["shrinkage_loss"] == 4.5
    finally:
        profit_calculator.calculate_net_profit = getattr(profit_calculator, "_original_calculate_net_profit", orig)
        mandi_recommendation.calculate_net_profit = profit_calculator.calculate_net_profit
