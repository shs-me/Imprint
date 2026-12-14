from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import final, override

from numpy import int64

import imprint._core.constant as c
from imprint._core.footprint.models import Footprint
from imprint._core.types import StrategyProtocol


@dataclass(slots=True)
class SyncWithExecution(ABC):
    """Coordinates signal emission and synchronization with execution."""

    base_tp_dev: int
    base_sl_dev: int
    safe_lag: int

    trade_time: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    trade_idx: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    _signal_id: int = field(default=0, init=False)
    _count_send_signal: int = field(default=0, init=False)

    def reset(self) -> None:
        self._signal_id, self._count_send_signal = 0, 0

    @final
    @property
    def signal_id(self) -> int:
        self._signal_id += 1
        return self._signal_id

    @final
    def send_signal(
        self,
        nPrice: int | int64,
        timestamp: int,
        is_long: bool,
        is_buy: bool,
        is_market: bool,
        pass_lag: bool,
        tp_dev: int = 0,
        sl_dev: int = 0,
    ) -> int | None:
        if not pass_lag and (not self.lag_is_safe()):
            return None

        order_param: int = 0
        order_param |= c.OF_LONG if is_long else c.OF_SHORT
        order_param |= c.OF_BUY if is_buy else c.OF_SELL
        order_param |= c.OF_MARKET if is_market else c.OF_LIMIT
        order_param |= c.OF_NEW

        sig_id: int = self.signal_id
        self.emit_signal(
            signal_id=sig_id,
            nPrice=int(nPrice),
            timestamp=timestamp,
            order_param=order_param,
            tp_dev=tp_dev if tp_dev else self.base_tp_dev,
            sl_dev=sl_dev if sl_dev else self.base_sl_dev,
            trade_idx=int(self.trade_idx[0]),
        )
        self._count_send_signal += 1
        return sig_id

    @abstractmethod
    def emit_signal(
        self,
        signal_id: int,
        nPrice: int,
        timestamp: int,
        order_param: int,
        tp_dev: int,
        sl_dev: int,
        trade_idx: int,
    ) -> None:
        """Publish signal to execution inbox / callback."""

    @final
    def lag_is_safe(self) -> bool:
        lag: int = round(time.time() * 1000) - int(self.trade_time[0])
        return lag < self.safe_lag


@final
@dataclass(slots=True)
class CallbackSync(SyncWithExecution):
    """Lightweight sync adapter forwarding signals via callback."""

    on_signal: Callable[[int, int, int, int, int, int, int], None]

    @override
    def emit_signal(
        self,
        signal_id: int,
        nPrice: int,
        timestamp: int,
        order_param: int,
        tp_dev: int,
        sl_dev: int,
        trade_idx: int,
    ) -> None:
        self.on_signal(
            signal_id,
            nPrice,
            timestamp,
            order_param,
            tp_dev,
            sl_dev,
            trade_idx,
        )


@dataclass(slots=True)
class StrategyEngine(StrategyProtocol, ABC):
    """Abstract base algorithm router driving footprint strategy hooks."""

    _sync: SyncWithExecution
    is_backtest: bool

    tick_by_tick_analyze: bool = field(default=True, init=False)
    atr_period: int = field(default=14, init=False)
    park_period: int = field(default=12, init=False)
    ma_volume_period: int = field(default=21, init=False)
    ma_count_trade_period: int = field(default=21, init=False)
    ma_avg_trade_size_period: int = field(default=21, init=False)
    big_cluster_vol: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )

    fp: Footprint = field(init=False)

    @final
    def __post_init__(self) -> None:
        if self.on_bar_update.__module__ != __name__:
            self.tick_by_tick_analyze = True
        else:
            self.tick_by_tick_analyze = False

        self.post_init()

    def post_init(self) -> None:
        """Perform secondary algorithmic state initialization."""

    @override
    def on_bar_update(
        self, idYmin: int, idYmax: int, bar_id: int, last_side: int
    ) -> None:
        """Handle real-time updates within the active bar."""

    @override
    def on_bar_close(self, closed_bar_id: int, last_bar_id: int) -> None:
        """Handle completion and closure of the bar."""

    @final
    def send_signal(
        self,
        is_market: bool,
        is_long: bool,
        is_buy: bool,
        nPrice: int | int64,
        /,
        tp_dev: int = 0,
        sl_dev: int = 0,
        pass_lag: bool = True,
    ) -> int | None:
        timestamp: int = (
            self.fp.last_trade_time[0]
            if self.is_backtest
            else round(time.time() * 1000)
        )
        return self._sync.send_signal(
            nPrice=nPrice,
            timestamp=timestamp,
            is_long=is_long,
            is_buy=is_buy,
            is_market=is_market,
            tp_dev=tp_dev,
            sl_dev=sl_dev,
            pass_lag=pass_lag,
        )

    @override
    def reset(self) -> None:
        self._sync.reset()
