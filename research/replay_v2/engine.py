"""Motore storico per singola posizione long intraday, senza leva né invio ordini.

Tutti i prezzi e gli importi sono interi in milionesimi di dollaro. I timestamp
sono UTC e identificano l'apertura della barra. Un intervallo mancante mentre
l'ordine è attivo rende l'esito indeterminato, mai un profitto di zero.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal, Protocol

USD = 1_000_000
CENT = USD // 100
MINUTE = timedelta(minutes=1)


def money(dollars):
    return round(Decimal(str(dollars)) * USD)


def upward(x, bps):
    return (x * (10_000 + bps) + 9999) // 10_000


def downward(x, bps):
    return x * (10_000 - bps) // 10_000


def _utc(t):
    return (
        t.tzinfo is not None
        and t.utcoffset() == timedelta(0)
        and not (t.second or t.microsecond)
    )


@dataclass(frozen=True, slots=True)
class Bar:
    at: datetime
    open: int
    high: int
    low: int
    close: int

    def __post_init__(self):
        if not (
            _utc(self.at)
            and 0
            < self.low
            <= min(self.open, self.close)
            <= max(self.open, self.close)
            <= self.high
        ):
            raise ValueError("Barra non valida o orario non UTC")


@dataclass(frozen=True, slots=True)
class Session:
    start: datetime
    end: datetime

    def __post_init__(self):
        if not (
            _utc(self.start)
            and _utc(self.end)
            and self.start < self.end
            and self.start.date() == self.end.date()
        ):
            raise ValueError("Attesa una sola seduta USA in UTC")


@dataclass(frozen=True, slots=True)
class Plan:
    known: datetime
    activate: datetime
    expire: datetime
    flatten: datetime
    mode: Literal["immediate", "limit", "stop_limit"]
    limit: int
    stop: int
    tp1: int
    tp2: int | None = None
    trigger: int | None = None

    def __post_init__(self):
        if not all(map(_utc, (self.known, self.activate, self.expire, self.flatten))):
            raise ValueError("I tempi del piano devono essere UTC")
        if not self.known < self.activate < self.expire <= self.flatten:
            raise ValueError("Conferma, attivazione, scadenza e uscita non coerenti")
        if self.mode not in ("immediate", "limit", "stop_limit"):
            raise ValueError("Tipo di ingresso sconosciuto")
        if not 0 < self.stop < self.limit < self.tp1 or (
            self.tp2 is not None and self.tp2 <= self.tp1
        ):
            raise ValueError("Livelli long incoerenti")
        if self.mode == "stop_limit":
            if self.trigger is None or not self.stop < self.trigger <= self.limit:
                raise ValueError("Soglia di rottura non valida")
        elif self.trigger is not None:
            raise ValueError("Trigger inatteso")


@dataclass(frozen=True, slots=True)
class Costs:
    fee: int = 350_000
    adverse_bps: int = 1

    def __post_init__(self):
        if not isinstance(self.fee, int) or not isinstance(self.adverse_bps, int):
            raise TypeError("Usare importi interi e punti base interi")
        if self.fee < 0 or not 0 <= self.adverse_bps < 10000:
            raise ValueError("Costi fuori intervallo")


@dataclass(frozen=True, slots=True)
class Budget:
    cash: int = 3000 * USD
    notional: int = 1000 * USD
    risk: int = 15 * USD

    def size(self, plan, costs):
        # Prenotare le commissioni per tutte le gambe, anche nel caso peggiore.
        fee = costs.fee * (3 if plan.tp2 is not None else 2)
        per_share = plan.limit - downward(plan.stop, costs.adverse_bps)
        return max(
            0,
            min(
                (self.cash - fee) // plan.limit,
                self.notional // plan.limit,
                (self.risk - fee) // per_share,
            ),
        )


@dataclass(frozen=True, slots=True)
class Fill:
    at: datetime
    event: str
    quantity: int
    price: int
    commission: int


@dataclass(frozen=True, slots=True)
class Result:
    status: str
    cash: int
    shares: int
    pnl: int | None
    fills: tuple[Fill, ...]
    warnings: tuple[str, ...]
    marks: tuple[int, ...]

    @property
    def fees(self):
        return sum(f.commission for f in self.fills)


def replay(
    plan: Plan,
    session: Session,
    bars: dict[datetime, Bar],
    budget=Budget(),
    costs=Costs(),
    *,
    minutes=1,
    quantity=None,
    observe_to_close=False,
):
    """I dati appartengono a un solo titolo. Ogni eseguito è un'ipotesi sui prezzi OHLC.

    L'orologio è indipendente dai dati presenti. Scadenza esclusiva e liquidazione
    all'apertura della barra flatten. Vietato usare estremi precedenti all'entrata.
    """
    dt = timedelta(minutes=minutes)
    if (
        minutes not in (1, 5, 15)
        or not session.start <= plan.known < plan.flatten <= session.end
    ):
        raise ValueError("Piano fuori seduta")
    if plan.flatten == session.end and not observe_to_close:
        raise ValueError("Piano fuori seduta")
    if any(
        (t - session.start) % dt
        for t in (plan.known, plan.activate, plan.expire, plan.flatten)
    ):
        raise ValueError("Piano non allineato alla griglia della seduta")
    if quantity is not None and (not isinstance(quantity, int) or quantity < 1):
        raise ValueError("Quantità non valida")
    cash = budget.cash
    qty = budget.size(plan, costs)
    if quantity is not None:
        qty = min(qty, quantity)
    triggered = plan.mode != "stop_limit"
    held = 0
    targets = []
    fills, flags, marks = [], set(), []

    def result(status):
        unresolved = status == "missing"
        if held and not unresolved:
            raise RuntimeError("Rimane una posizione aperta alla fine del replay")
        return Result(
            status,
            cash,
            held,
            None if unresolved else cash - budget.cash,
            tuple(fills),
            tuple(sorted(flags)),
            tuple(marks),
        )

    def sell(tag, number, price):
        nonlocal held, cash
        if not 0 < number <= held:
            raise RuntimeError("Quantità di vendita impossibile")
        cash += number * price - costs.fee
        held -= number
        fills.append(Fill(at, tag, number, price, costs.fee))
        marks.append(cash + held * price)

    def pay_targets(bid):
        # Un semplice tocco sul limite non dimostra priorità in coda.
        while targets and bid > targets[0][0]:
            price, number, tag = targets.pop(0)
            sell(tag, number, price)

    if not qty:
        return result("budget")
    at = plan.activate
    while at <= plan.flatten:
        if not held and at >= plan.expire:
            return result("expired")
        if at == session.end:
            # Sola modalità diagnostica: nessun prezzo post-chiusura utilizzabile.
            return result("missing")
        bar = bars.get(at)
        if bar is None:
            return result("missing")
        if bar.at != at:
            raise ValueError("Barra e indice temporale discordanti")
        bid_open = downward(bar.open, costs.adverse_bps)
        if at == plan.flatten:
            sell("timeout", held, bid_open)
            return result("timeout")

        intrabar = False
        if not held:
            # Un acquisto immediato nasce a questo istante. Un limite già
            # depositato, invece, può essere colpito da un gap prima del ritiro.
            if plan.mode == "immediate" and bid_open <= plan.stop:
                return result("invalidated")
            if not triggered and bar.open <= plan.stop:
                return result("invalidated")
            ask_open = upward(bar.open, costs.adverse_bps)
            price = None
            if not triggered:
                if bar.high < plan.trigger:
                    if bar.low <= plan.stop:
                        return result("invalidated")
                    at += dt
                    continue
                triggered = True
                if bar.open < plan.trigger:
                    intrabar = True
                    ask = upward(plan.trigger, costs.adverse_bps)
                    if ask <= plan.limit:
                        price = ask
                        flags.add("assumed_trigger_fill")
                    else:
                        # Nessun ritorno al limite dimostrabile dopo il trigger.
                        flags.add("trigger_sequence_unknown")
                        at += dt
                        continue
            if price is None:
                if ask_open <= plan.limit:
                    price = ask_open
                elif plan.mode == "immediate":
                    return result("over_cap")
                elif upward(bar.low, costs.adverse_bps) < plan.limit:
                    price = plan.limit
                    intrabar = True
                else:
                    at += dt
                    continue
            if cash < price * qty + costs.fee:
                raise RuntimeError("Fondi insufficienti")
            held = qty
            cash -= price * qty + costs.fee
            fills.append(Fill(at, "buy", qty, price, costs.fee))
            first = qty if plan.tp2 is None or qty == 1 else qty // 2
            targets = [(plan.tp1, first, "tp1")]
            if first < qty:
                targets.append((plan.tp2, qty - first, "tp2"))
            marks.append(cash + held * price)
        if not intrabar:
            # L'apertura precede sicuramente entrambi gli estremi.
            if bar.open <= plan.stop:
                sell("gap_stop", held, bid_open)
                return result("gap_stop")
            pay_targets(bid_open)
            if not held:
                return result(fills[-1].event)
        bid_high = downward(bar.high, costs.adverse_bps)
        touches_target = bid_high > targets[0][0]
        if bar.low <= plan.stop:
            if touches_target:
                flags.add("stop_and_target")
            if intrabar and plan.mode == "stop_limit":
                flags.add("uncertain_stop_order")
            sell("stop", held, downward(plan.stop, costs.adverse_bps))
            return result("stop")
        if intrabar and touches_target:
            # Il massimo può precedere il nostro ingresso, la chiusura no.
            # Il bid di chiusura è una stima e deve superare il limite.
            pay_targets(downward(bar.close, costs.adverse_bps))
            if not held:
                return result(fills[-1].event)
            if bid_high > targets[0][0]:
                flags.add("deferred_target")
        elif touches_target:
            pay_targets(bid_high)
            if not held:
                return result(fills[-1].event)
        marks.append(cash + held * downward(bar.close, costs.adverse_bps))
        at += dt
    raise RuntimeError("Uscita non raggiunta")


class TradePlanFields(Protocol):
    """Campi letti da backend/app/schemas/trade_plan.TradePlanV1."""

    trade_direction: str
    entry_strategy: str
    entry_price: Decimal | None
    stop_loss: Decimal | None
    take_profit_1: Decimal | None
    take_profit_2: Decimal | None


def from_trade_plan(
    source: TradePlanFields,
    *,
    known: datetime,
    activate: datetime,
    expire: datetime,
    flatten: datetime,
    cap: Decimal | None = None,
) -> Plan:
    """Convertire un piano congelato al momento della conferma, mai retrodatato.

    known è l'ora effettiva di disponibilità del segnale confermato, NON il
    timestamp della barra su cui, a posteriori, è stato disegnato il pivot.
    Per una rottura il livello di attivazione viene dal piano. Il tetto pagabile
    va specificato separatamente per gli ingressi close e breakout.
    """
    if source.trade_direction != "long":
        raise ValueError("Sono supportati solo piani long")
    if None in (source.entry_price, source.stop_loss, source.take_profit_1):
        raise ValueError("Piano senza prezzo di entrata, stop o obiettivo")
    types = {"breakout": "stop_limit", "retest": "limit", "close": "immediate"}
    if source.entry_strategy not in types:
        raise ValueError("Strategia di ingresso non supportata")
    mode = types[source.entry_strategy]
    if mode == "limit":
        if cap is not None and cap != source.entry_price:
            raise ValueError("Nel retest il limite coincide con il prezzo del piano")
        cap = source.entry_price
    if cap is None:
        raise ValueError("Specificare il tetto di acquisto")
    return Plan(
        known,
        activate,
        expire,
        flatten,
        mode,
        money(cap),
        money(source.stop_loss),
        money(source.take_profit_1),
        money(source.take_profit_2) if source.take_profit_2 is not None else None,
        money(source.entry_price) if mode == "stop_limit" else None,
    )
