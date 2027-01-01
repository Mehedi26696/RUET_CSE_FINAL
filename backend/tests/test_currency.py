from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.agent.currency import cost_bdt, exchange_metadata
from app.config import Settings


def test_cost_conversion_preserves_small_amounts(monkeypatch):
    monkeypatch.setattr(
        "app.agent.currency.settings",
        lambda: SimpleNamespace(usd_to_bdt=125.25, usd_to_bdt_as_of="2027-01-01"),
    )
    assert cost_bdt(1) == 125.25
    assert cost_bdt("0.000001") == 0.00012525
    assert cost_bdt(None) == 0
    assert exchange_metadata() == {"usd_to_bdt": 125.25, "exchange_rate_as_of": "2027-01-01"}


@pytest.mark.parametrize("rate", [0, -1, float("inf"), float("nan")])
def test_exchange_rate_must_be_positive_and_finite(rate):
    with pytest.raises(ValidationError):
        Settings(usd_to_bdt=rate)
