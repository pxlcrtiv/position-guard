"""Monitor engine — wires the protocol adapter, health math, state machine,
alert writer, storage, and (optionally) Telegram into one snapshot() call
used by both `check` and `watch`. Protocol-specific wiring (clients, prices,
health math) lives behind the adapters in `protocols`."""

from __future__ import annotations

import time
from pathlib import Path

from . import DEMO_ADDRESS, PROTOCOL_AAVE_V3
from .alerts import AlertWriter
from .health import margin_left_usd
from .models import Position
from .protocols import adapter_for
from .state import Level, classify, is_downgrade
from .storage import Storage, alert_dedupe_key
from .telegram import TelegramSender


class Monitor:
    def __init__(
        self,
        db_path: str | Path = "~/.position-guard/position-guard.db",
        protocol: str = PROTOCOL_AAVE_V3,
        live: bool = True,
        alert_backend: str | None = None,
    ) -> None:
        self.db_path = Path(db_path).expanduser()
        self.protocol = protocol
        self.live = live
        self.storage = Storage(self.db_path)
        self.writer = AlertWriter(backend=alert_backend)
        self.telegram = TelegramSender()
        # The protocol adapter owns client construction, prices, and health
        # math — Monitor only ever asks it for a position and its HF.
        self._adapter = adapter_for(protocol)
        # Last level seen per address by handle_tick, for this Monitor's
        # lifetime. A new Monitor restarts the first-sighting policy.
        self._tick_levels: dict[str, Level] = {}

    # -- one snapshot --------------------------------------------------------

    def snapshot(self, address: str) -> dict:
        """Fetch, compute, alert, persist. Returns the full snapshot dict (also
        stored in sqlite) — the single source of truth for CLI + preview."""
        addr = address.lower()
        fetched_at = time.time()

        position: Position = self._adapter.fetch_position(addr, live=self.live)
        hf = self._adapter.health_factor(position)

        level = classify(hf)
        alert = self.writer.write(position, hf, level)
        margin = margin_left_usd(position)

        snapshot = {
            "address": addr,
            "protocol": position.protocol,
            "source": position.source,
            "ts": fetched_at,
            "hf": hf,
            "state": level.value,
            "collateral_usd": position.collateral_usd,
            "debt_usd": position.debt_usd,
            "margin_usd": margin,
            "collateral": [
                {"symbol": a.symbol, "amount": a.amount, "usd_value": a.usd_value, "weight": a.weight}
                for a in position.collateral
            ],
            "debt": [
                {"symbol": a.symbol, "amount": a.amount, "usd_value": a.usd_value, "weight": None}
                for a in position.debt
            ],
            "alert": alert.to_dict(),
        }

        self.storage.save_snapshot(
            addr, snapshot["protocol"], level.value, hf,
            snapshot["collateral_usd"], snapshot["debt_usd"], margin, position.to_dict(),
        )
        return snapshot

    # -- alert recording + watch plumbing ------------------------------------
    # Monitor owns the alert policy end to end: when an alert fires, its
    # dedupe key, recording it, and the Telegram send. Callers render the
    # snapshot and the returned alert message only.

    def _record_alert(self, snap: dict) -> bool:
        """Persist snap's alert under its dedupe key. False when an alert
        for this address/protocol/level already fired in the bucket."""
        return self.storage.save_alert(
            snap["address"], snap["protocol"], snap["state"], snap["alert"]["message"],
            alert_dedupe_key(snap["address"], snap["protocol"], snap["state"]),
        )

    def check_once(self, address: str) -> dict:
        """One-shot check: snapshot, then record its alert (deduped).
        Used by `check` and `demo`, which always record — even HEALTHY."""
        snap = self.snapshot(address)
        self._record_alert(snap)
        return snap

    def handle_tick(
        self,
        address: str,
        telegram: bool = False,
        notify_all: bool = False,
    ) -> tuple[dict, str | None]:
        """One watch tick. Returns (snapshot, alert_message | None).
        Alerting policy: first sighting in a risk state, any downgrade, and
        (with notify_all) every later change — duplicates are additionally
        blocked by the storage dedupe key. The previous level is tracked
        here per address, updated on every tick."""
        snap = self.snapshot(address)
        level = Level(snap["state"])
        previous = self._tick_levels.get(snap["address"])
        self._tick_levels[snap["address"]] = level
        msg: str = snap["alert"]["message"]

        alert_msg: str | None = None
        changed = is_downgrade(previous, level) or (
            notify_all and previous is not None and previous != level
        )
        if changed and self._record_alert(snap):
            alert_msg = msg
            if telegram:
                if self.telegram.enabled:
                    self.telegram.send(alert_msg)
                else:
                    alert_msg = alert_msg + "\n(Telegram skipped: TELEGRAM_BOT_TOKEN not set)"
        return snap, alert_msg


def demo_address() -> str:
    return DEMO_ADDRESS