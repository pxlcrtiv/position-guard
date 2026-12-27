"""Protocol adapters — the seam Monitor depends on for everything
protocol-specific. Offline (fixture-backed), so fully deterministic."""

from __future__ import annotations

import pytest

from position_guard import DEMO_ADDRESS, PROTOCOL_AAVE_V3, PROTOCOL_COMPOUND_V3, SUPPORTED_PROTOCOLS
from position_guard.protocols import AaveV3Adapter, CompoundV3Adapter, adapter_for


def test_adapter_for_returns_registered_adapters():
    assert isinstance(adapter_for(PROTOCOL_AAVE_V3), AaveV3Adapter)
    assert isinstance(adapter_for(PROTOCOL_COMPOUND_V3), CompoundV3Adapter)


def test_adapter_for_rejects_unknown_protocol():
    with pytest.raises(ValueError, match="unsupported protocol"):
        adapter_for("morpho-v2")


def test_every_supported_protocol_has_an_adapter():
    for protocol in SUPPORTED_PROTOCOLS:
        assert adapter_for(protocol).protocol == protocol


def test_aave_adapter_offline_fetch_and_health_factor():
    adapter = adapter_for(PROTOCOL_AAVE_V3)
    position = adapter.fetch_position(DEMO_ADDRESS, live=False)
    assert position.protocol == "aave-v3"
    assert position.source == "fixture"
    assert adapter.health_factor(position) == pytest.approx(1.122, rel=1e-9)


def test_compound_adapter_offline_fetch_and_health_factor():
    adapter = adapter_for(PROTOCOL_COMPOUND_V3)
    position = adapter.fetch_position(DEMO_ADDRESS, live=False)
    assert position.protocol == "compound-v3"
    assert position.source == "fixture"
    assert adapter.health_factor(position) == pytest.approx(1.36, rel=1e-9)
