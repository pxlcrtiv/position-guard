"""Protocol adapters — one per supported protocol.

Each adapter owns everything protocol-specific the monitor needs: which
subgraph client it builds (and how offline mode forces its fixture), which
prices the fetch requires, and which health-factor math applies. Monitor
stays protocol-agnostic — it asks the adapter for a position and that
position's health factor, then runs one linear snapshot flow.
"""

from __future__ import annotations

from . import PROTOCOL_AAVE_V3, PROTOCOL_COMPOUND_V3
from .client import OFFLINE_TRANSPORT, AaveV3Client, CompoundV3Client, PriceClient
from .health import aave_v3_health_factor, compound_v3_health_factor
from .models import Position

# Unreachable endpoint used to force the fixture path deterministically
# (connection refused on localhost:1, instant, offline). The public endpoints
# are the defaults for live mode.
_CLOSED = "http://127.0.0.1:1"


class ProtocolAdapter:
    """Fetches positions and computes health factors for one protocol."""

    protocol: str

    def fetch_position(self, address: str, *, live: bool) -> Position:
        """One position for `address`. `live=False` forces the bundled fixture."""
        raise NotImplementedError

    def health_factor(self, position: Position) -> float | None:
        """The protocol's health factor for an already-fetched position."""
        raise NotImplementedError


class AaveV3Adapter(ProtocolAdapter):
    protocol = PROTOCOL_AAVE_V3

    def fetch_position(self, address: str, *, live: bool) -> Position:
        # Aave prices arrive ETH-denominated (priceInEth): fetch ETH/USD first
        # (bundled prices when offline) and pass it through the parse seam.
        if live:
            client = AaveV3Client()
            prices = PriceClient()
        else:
            client = AaveV3Client(endpoint=_CLOSED, silent_fallback=True)  # instant refusal -> fixture
            prices = PriceClient(transport=OFFLINE_TRANSPORT)  # force bundled prices too
        eth_usd = prices.usd_prices(["ETH"]).get("ETH") or 3400.0
        return client.query_position(address, eth_usd)

    def health_factor(self, position: Position) -> float | None:
        return aave_v3_health_factor(position)


class CompoundV3Adapter(ProtocolAdapter):
    protocol = PROTOCOL_COMPOUND_V3

    def fetch_position(self, address: str, *, live: bool) -> Position:
        # Compound subgraph prices are USD-denominated: no price client needed.
        if live:
            return CompoundV3Client().query_position(address)
        return CompoundV3Client(endpoint=_CLOSED, silent_fallback=True).query_position(address)

    def health_factor(self, position: Position) -> float | None:
        return compound_v3_health_factor(position)


_ADAPTERS: dict[str, type[ProtocolAdapter]] = {
    PROTOCOL_AAVE_V3: AaveV3Adapter,
    PROTOCOL_COMPOUND_V3: CompoundV3Adapter,
}


def adapter_for(protocol: str) -> ProtocolAdapter:
    """The adapter for a supported protocol id; ValueError otherwise."""
    try:
        adapter_cls = _ADAPTERS[protocol]
    except KeyError:
        raise ValueError(f"unsupported protocol: {protocol}") from None
    return adapter_cls()
