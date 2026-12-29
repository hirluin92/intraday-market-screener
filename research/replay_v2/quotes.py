"""Single long order over a stream of top-of-book updates. No network or broker.

All times are UTC nanoseconds. Feed order must be the order in which the quotes
became available. A limit can fill only against an executable ask (entry) or
bid (exit). This model does not infer a fill at a resting order from trades.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

SECOND = 1_000_000_000
ZERO = Decimal(0)
Leg = Literal["entry", "tp1", "tp2", "stop", "time"]


def _price(value: Decimal | None) -> bool:
    return isinstance(value, Decimal) and value.is_finite() and value > 0


@dataclass(frozen=True)
class Quote:
    symbol: str
    time_ns: int
    bid: Decimal | None
    ask: Decimal | None
    bid_qty: int
    ask_qty: int
    source_ns: int | None = None
    tradable: bool = True

    def usable(self, max_age_ns: int) -> bool:
        return bool(
            self.tradable
            and _price(self.bid)
            and _price(self.ask)
            and self.bid < self.ask
            and type(self.bid_qty) is int
            and self.bid_qty > 0
            and type(self.ask_qty) is int
            and self.ask_qty > 0
            and (
                self.source_ns is None
                or (
                    type(self.source_ns) is int
                    and 0 <= self.time_ns - self.source_ns <= max_age_ns
                )
            )
        )


@dataclass(frozen=True)
class Plan:
    symbol: str
    signal_ns: int
    entry_expiry_ns: int
    flatten_ns: int
    end_ns: int
    quantity: int
    limit: Decimal
    stop: Decimal
    target1: Decimal
    target2: Decimal | None = None
    kind: Literal["limit", "stop_limit", "ioc"] = "limit"
    trigger: Decimal | None = None
    latency_ns: int = SECOND
    max_age_ns: int = SECOND
    fee_per_order: Decimal = Decimal("0.35")

    def __post_init__(self):
        times = (
            self.signal_ns,
            self.entry_expiry_ns,
            self.flatten_ns,
            self.end_ns,
            self.latency_ns,
            self.max_age_ns,
        )
        if any(type(t) is not int or t < 0 for t in times) or not (
            self.active_ns < self.entry_expiry_ns <= self.flatten_ns < self.end_ns
        ):
            raise ValueError("Invalid activation, expiry or liquidation interval")
        if not self.symbol or type(self.quantity) is not int or self.quantity < 1:
            raise ValueError("Expected symbol and positive integer quantity")
        if not all(map(_price, [self.stop, self.limit, self.target1])) or not (
            self.stop < self.limit < self.target1
        ):
            raise ValueError("Invalid stop, limit or target")
        if self.target2 is not None and (
            not _price(self.target2) or self.target2 <= self.target1
        ):
            raise ValueError("Second target must exceed the first one")
        if self.kind == "stop_limit":
            if not _price(self.trigger) or not self.stop < self.trigger <= self.limit:
                raise ValueError("Invalid buy trigger")
        elif self.kind not in ("ioc", "limit") or self.trigger is not None:
            raise ValueError("Invalid order type or unexpected trigger")
        if not (
            isinstance(self.fee_per_order, Decimal)
            and self.fee_per_order.is_finite()
            and self.fee_per_order >= 0
        ):
            raise ValueError("Invalid fee")

    @property
    def active_ns(self) -> int:
        return self.signal_ns + self.latency_ns


@dataclass(frozen=True)
class Fill:
    time_ns: int
    leg: Leg
    quantity: int
    price: Decimal
    fee: Decimal


@dataclass(frozen=True)
class Replay:
    status: Literal["no_quote", "missed", "invalidated", "open", "closed"]
    fills: tuple[Fill, ...]
    remaining: int
    rejected_quotes: int
    max_silence_ns: int

    @property
    def fees(self) -> Decimal:
        return sum((f.fee for f in self.fills), ZERO)

    @property
    def gross(self) -> Decimal | None:
        if self.remaining:
            return None
        return sum(
            (
                f.quantity * f.price * (-1 if f.leg == "entry" else 1)
                for f in self.fills
            ),
            ZERO,
        )

    @property
    def net(self) -> Decimal | None:
        value = self.gross
        return None if value is None else value - self.fees


@dataclass
class _Liquidity:
    """Charge consumed size against all subsequent snapshots at this price."""

    price: Decimal | None = None
    used: int = 0

    def update(self, price: Decimal, displayed: int) -> int:
        if self.price != price:
            self.price, self.used = price, 0
        return max(0, displayed - self.used)


def replay(plan: Plan, quotes: Iterable[Quote]) -> Replay:
    """Replay one order. No resubmission, no market impact, no concurrent orders."""
    fills: list[Fill] = []
    charged: set[Leg] = set()
    bid, ask = _Liquidity(), _Liquidity()
    bought = held = tp1_sold = rejected = max_silence = 0
    pending = True
    activated = plan.kind != "stop_limit"
    previous_ask = None
    previous_time = last_usable = None
    liquidate: Leg | None = None
    status = "no_quote"

    def record(leg: Leg, qty: int, price: Decimal):
        fee = ZERO if leg in charged else plan.fee_per_order
        charged.add(leg)
        fills.append(Fill(q.time_ns, leg, qty, price, fee))

    for q in quotes:
        if q.symbol != plan.symbol:
            raise ValueError("Quotes refer to another instrument")
        if type(q.time_ns) is not int or (
            previous_time is not None and previous_time >= q.time_ns
        ):
            raise ValueError("Quotes require unique increasing observation times")
        previous_time = q.time_ns
        if q.time_ns < plan.active_ns:
            continue
        if q.time_ns >= plan.end_ns:
            break
        if q.time_ns >= plan.entry_expiry_ns:
            pending = False
            if not held:
                break
        if not q.usable(plan.max_age_ns):
            rejected += 1
            previous_ask = None
            if plan.kind == "ioc" and not held:
                break
            continue

        since = last_usable if last_usable is not None else plan.active_ns
        max_silence = max(max_silence, q.time_ns - since)
        last_usable = q.time_ns
        bid_left = bid.update(q.bid, q.bid_qty)
        ask_left = ask.update(q.ask, q.ask_qty)
        if not held and q.bid <= plan.stop:
            status = "invalidated"
            break

        if held:
            # First forced exit stays active until every share is sold.
            if liquidate is None:
                if q.time_ns >= plan.flatten_ns:
                    liquidate = "time"
                elif q.bid <= plan.stop:
                    liquidate = "stop"
            if liquidate is not None or q.bid >= plan.target1:
                pending = False  # cancel an unfilled remainder on any exit signal
                if liquidate:
                    legs = [(liquidate, held)]
                else:
                    first = bought if plan.target2 is None else max(1, bought // 2)
                    legs = [("tp1", first - tp1_sold)]
                    if plan.target2 is not None and q.bid >= plan.target2:
                        legs.append(("tp2", bought - first))
                for leg, goal in legs:
                    qty = min(held, goal, bid_left)
                    if qty > 0:
                        record(leg, qty, q.bid)
                        held -= qty
                        bid_left -= qty
                        bid.used += qty
                        if leg == "tp1":
                            tp1_sold += qty
                if not held:
                    status = "closed"
                    break

        if not pending:
            continue
        if not held:
            status = "missed"
        if not activated and previous_ask is not None:
            activated = previous_ask < plan.trigger <= q.ask
        previous_ask = q.ask
        if activated and q.ask <= plan.limit and ask_left:
            qty = min(plan.quantity - bought, ask_left)
            record("entry", qty, q.ask)
            held += qty
            bought += qty
            ask.used += qty
            status = "open"
            pending = bought < plan.quantity
        if plan.kind == "ioc":
            pending = False
            if not held:
                break

    if status in ("open", "missed", "no_quote"):
        until = plan.end_ns if held else plan.entry_expiry_ns
        if plan.kind != "ioc" or held:
            since = last_usable if last_usable is not None else plan.active_ns
            max_silence = max(max_silence, until - since)
    return Replay(status, tuple(fills), held, rejected, max_silence)


def sip_quotes(
    path,
    symbol: str,
    *,
    shares_per_unit: int,
    accepted_conditions: set[tuple[str, ...]],
) -> Iterable[Quote]:
    """Load a single instrument from sip.py. Caller chooses size units and flags.

    Quotes with an ambiguous order at a shared instant are marked invalid.
    This CSV has no independent event time. The SIP timestamp is availability.
    """
    import csv
    import json
    from dataclasses import replace
    from pathlib import Path

    from .sip import timestamp

    if (
        type(shares_per_unit) is not int
        or shares_per_unit < 1
        or not accepted_conditions
    ):
        raise ValueError("Provide shares per size unit and accepted quote conditions")

    def shares(value: str) -> int:
        n = Decimal(value) * shares_per_unit
        if not n.is_finite() or n != n.to_integral_value():
            raise ValueError("Quote size is not a whole number of shares")
        return int(n)

    previous = None
    with Path(path).open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["symbol"] != symbol:
                continue
            t = timestamp(row["timestamp"]).value
            flags = json.loads(row["conditions"])
            if not isinstance(flags, list) or not all(
                isinstance(s, str) for s in flags
            ):
                raise ValueError("Invalid quote conditions")
            tick = Quote(
                symbol,
                t,
                Decimal(row["bid_price"]),
                Decimal(row["ask_price"]),
                shares(row["bid_size"]),
                shares(row["ask_size"]),
                tradable=row["valid"] == "1" and tuple(flags) in accepted_conditions,
            )
            if previous is not None:
                if t < previous.time_ns:
                    raise ValueError("Unsorted SIP timestamps")
                if t == previous.time_ns:
                    previous = replace(previous, tradable=False)
                    continue
                yield previous
            previous = tick
    if previous is not None:
        yield previous
