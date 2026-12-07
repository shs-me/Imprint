from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import final

from numba.experimental import jitclass
from numpy import int64
from numpy.typing import NDArray

import imprint._core.configs as cfg
import imprint._core.constant as c
from imprint._core.footprint.engine.analyze import (
    FootprintAnalyze,
    JitFootprintAnalyze,
)
from imprint._core.footprint.engine.base import (
    EV_BAR_CLOSE,
    EV_BAR_UPDATE,
    EV_EXPAND_HEADERS,
    EV_EXPAND_PROFILE,
    EV_NO_TRADES,
    EV_OUT_OF_BOUNDS,
    FootprintBase,
    JitStorage,
)
from imprint._core.footprint.engine.strategy import StrategyEngine
from imprint._core.footprint.engine.update import (
    FootprintUpdate,
    JitFootprintUpdate,
)
from imprint._core.footprint.models import Footprint


@final
@dataclass(slots=True)
class FootprintEngine:
    """Composes Base, Update, and Analyze to drive footprint execution."""

    coin: cfg.Coin
    cfg_fp: cfg.Footprint
    strategy: StrategyEngine
    on_bar_closed: Callable[[int, int], None] | None = None

    base: FootprintBase = field(init=False)
    updater: FootprintUpdate = field(init=False)
    analyzer: FootprintAnalyze = field(init=False)
    _jit: JitFootprintRunner = field(init=False)
    _last_exported_bar: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        self.base = FootprintBase(coin=self.coin, cfg_fp=self.cfg_fp)
        self.updater = FootprintUpdate(base=self.base)
        self.analyzer = FootprintAnalyze(base=self.base, strategy=self.strategy)
        self._jit = JitFootprintRunner(
            storage=self.base.storage,
            updater=self.updater.jit,
            analyzer=self.analyzer.jit,
        )
        self._bind_strategy()

    def _bind_strategy(self) -> None:
        if hasattr(self.strategy, "fp"):
            self.strategy.fp = self.base.fp
        if hasattr(self.strategy, "_sync"):
            sync = self.strategy._sync
            sync.trade_time = self.base.fp.last_trade_time
            sync.trade_idx = self.base.trade_read_idx

    @property
    def fp(self) -> Footprint:
        return self.base.fp

    @property
    def counter_ticks(self) -> int:
        return int(self.base.counter_ticks[0])

    @property
    def trade_read_idx(self) -> memoryview:
        return self.base.trade_read_idx

    @property
    def last_trade_time(self) -> memoryview:
        return self.base.fp.last_trade_time

    def reset(self, strategy: StrategyEngine | None = None) -> None:
        if strategy is not None:
            self.strategy = strategy
            self.analyzer.strategy = strategy

        self.base.reset()
        self.updater.reset()
        self._bind_strategy()
        self.strategy.reset()
        self.analyzer.sync_params()
        self._last_exported_bar = 0

    def process(
        self,
        trades: NDArray[int64],
        rid_buf: memoryview,
        wid_buf: memoryview,
        is_ring: bool = False,
    ) -> int:
        """Run the Numba loop, returning only on external events."""
        tbt: bool = self.strategy.tick_by_tick_analyze
        s = self.base
        # - - -
        while True:
            ev: int = self._jit.step(
                trades=trades,
                rid_buf=rid_buf,
                wid_buf=wid_buf,
                is_ring=is_ring,
                tick_by_tick=tbt,
                counter_buf=s.counter_ticks,
                read_idx_buf=s.trade_read_idx,
            )
            if ev == EV_NO_TRADES:
                return EV_NO_TRADES

            if ev & EV_EXPAND_HEADERS:
                s.expand_headers()
                continue

            if ev & EV_EXPAND_PROFILE:
                s.expand_profile()
                continue

            if ev & EV_OUT_OF_BOUNDS:
                return EV_OUT_OF_BOUNDS

            if (ev & EV_BAR_UPDATE) and (ev & EV_BAR_CLOSE):
                if int(s.update_bar_id[0]) == int(s.closed_bar_id[0]):
                    self.strategy.on_bar_update(
                        int(s.idYmin[0]),
                        int(s.idYmax[0]),
                        int(s.update_bar_id[0]),
                        int(s.last_side[0]),
                    )
                    s.reset_bbox()
                    self._handle_bar_close()
                else:
                    self._handle_bar_close()
                    self.strategy.on_bar_update(
                        int(s.idYmin[0]),
                        int(s.idYmax[0]),
                        int(s.update_bar_id[0]),
                        int(s.last_side[0]),
                    )
                    s.reset_bbox()

            elif ev & EV_BAR_CLOSE:
                self._handle_bar_close()

            elif ev & EV_BAR_UPDATE:
                self.strategy.on_bar_update(
                    s.idYmin[0], s.idYmax[0], s.update_bar_id[0], s.last_side[0]
                )
                s.reset_bbox()

    def _handle_bar_close(self) -> None:
        s = self.base
        closed_id: int = s.closed_bar_id[0]
        last_id: int = s.fp.abs_bar_id[0]
        self.strategy.on_bar_close(closed_id, last_id)
        if self.on_bar_closed is not None:
            end_id: int = closed_id + 1 if closed_id == last_id else last_id
            if end_id > self._last_exported_bar:
                self.on_bar_closed(self._last_exported_bar, end_id)
                self._last_exported_bar = end_id

    def final_analyze(self) -> None:
        """Finalize the active bar upon session completion."""
        s = self.base
        if int(s.bar_finalized[0]) != 0:
            return

        cur_id: int = int(s.fp.abs_bar_id[0])
        if cur_id >= s.fp.headers.shape[0]:
            return
        if s.fp.headers[cur_id, c.BH_CountTrade] == 0:
            return

        if not self.bbox_is_read():
            self.analyzer.jit.analyze_bar(cur_id)
            if self.strategy.tick_by_tick_analyze:
                self.strategy.on_bar_update(
                    int(s.idYmin[0]),
                    int(s.idYmax[0]),
                    cur_id,
                    int(s.last_side[0]),
                )
            s.reset_bbox()

        self.analyzer.jit.analyze_closed_bar(cur_id)
        s.closed_bar_id[0] = cur_id
        s.bar_finalized[0] = 1
        self.strategy.on_bar_close(cur_id, cur_id)
        if self.on_bar_closed is not None:
            end_id: int = cur_id + 1
            if end_id > self._last_exported_bar:
                self.on_bar_closed(self._last_exported_bar, end_id)
                self._last_exported_bar = end_id

    def bbox_is_read(self) -> bool:
        s = self.base
        return (int(s.idYmin[0]) == int(s.fp.con.bar_height[0])) and (
            int(s.idYmax[0]) == 0
        )


spec = [
    ("storage", JitStorage.class_type.instance_type),  # ty: ignore[missing-attribute]
    ("updater", JitFootprintUpdate.class_type.instance_type),  # ty: ignore[missing-attribute]
    ("analyzer", JitFootprintAnalyze.class_type.instance_type),  # ty: ignore[missing-attribute]
]


@jitclass(spec)
class JitFootprintRunner:
    """Inner Numba loop processing trades until an external event occurs."""

    def __init__(
        self,
        storage: JitStorage,
        updater: JitFootprintUpdate,
        analyzer: JitFootprintAnalyze,
    ) -> None:
        self.storage: JitStorage = storage
        self.updater: JitFootprintUpdate = updater
        self.analyzer: JitFootprintAnalyze = analyzer

    def _reset_bbox(self) -> None:
        _ = self.storage
        _.idYmin[0] = _.bar_height[0]
        _.idYmax[0] = 0

    def step(
        self,
        trades: NDArray[int64],
        rid_buf: memoryview,
        wid_buf: memoryview,
        is_ring: bool,
        tick_by_tick: bool,
        counter_buf: memoryview,
        read_idx_buf: memoryview,
    ) -> int:
        _ = self.storage
        rid: int = rid_buf[0]
        wid: int = wid_buf[0]
        max_rows: int = trades.shape[0]
        bt: int = _.bar_type[0]
        btt: int = _.bar_close_trigger[0]

        while rid != wid:
            nPrice: int64 = trades[rid, 0]
            nQty: int64 = trades[rid, 1]
            timestamp: int64 = trades[rid, 2]
            is_sell: int64 = trades[rid, 3]

            abs_id: int = _.abs_bar_id[0]
            if abs_id >= _.headers.shape[0]:
                _.pending_headers_row[0] = abs_id
                return EV_EXPAND_HEADERS

            if (bt & c.BT_Tick) and (_.bar_finalized[0] != 0):
                target_row: int = abs_id + 1
                if target_row >= _.headers.shape[0]:
                    _.pending_headers_row[0] = target_row
                    return EV_EXPAND_HEADERS

                prof_base: int = _.profile_base_nprice[0]
                if prof_base != 0:
                    p_idy: int64 = (prof_base - nPrice) // _.scale[
                        0
                    ] + _.profile_center[0]
                    if (p_idy < 0) or (p_idy >= _.profile.shape[1]):
                        _.pending_expand_price[0] = int(nPrice)
                        return EV_EXPAND_PROFILE

                self.updater.advance_bars(abs_id, 1)
                _.bar_finalized[0] = 0
                abs_id = _.abs_bar_id[0]

            open_time: int64 = _.headers[abs_id, c.BH_OpenTime]
            if (
                (bt & c.BT_Time)
                and (open_time != 0)
                and ((timestamp - open_time) >= btt)
            ):
                if not _.bar_finalized[0]:
                    if not (
                        _.idYmin[0] == _.bar_height[0] and _.idYmax[0] == 0
                    ):
                        self.analyzer.analyze_bar(abs_id)
                        self._reset_bbox()

                    self.analyzer.analyze_closed_bar(abs_id)
                    _.closed_bar_id[0] = abs_id
                    _.bar_finalized[0] = 1

                bars_elapsed: int = int((timestamp - open_time) // btt)
                target_row = abs_id + bars_elapsed
                if target_row >= _.headers.shape[0]:
                    _.pending_headers_row[0] = target_row
                    return EV_EXPAND_HEADERS

                prof_base = _.profile_base_nprice[0]
                if prof_base != 0:
                    p_idy = (prof_base - nPrice) // _.scale[
                        0
                    ] + _.profile_center[0]
                    if (p_idy < 0) or (p_idy >= _.profile.shape[1]):
                        _.pending_expand_price[0] = int(nPrice)
                        return EV_EXPAND_PROFILE

                self.updater.advance_bars(abs_id, bars_elapsed)
                _.bar_finalized[0] = 0

                res: int = self.updater.write_tick(
                    nPrice, nQty, timestamp, is_sell
                )
                if res != 0:
                    return res

                rid += 1
                if is_ring and (rid >= max_rows):
                    rid = 0

                rid_buf[0] = rid
                counter_buf[0] += 1
                read_idx_buf[0] += 1

                new_abs_id: int = _.abs_bar_id[0]
                ev: int = EV_BAR_CLOSE
                if tick_by_tick:
                    self.analyzer.analyze_bar(new_abs_id)
                    _.update_bar_id[0] = new_abs_id
                    ev |= EV_BAR_UPDATE

                return ev

            res = self.updater.write_tick(nPrice, nQty, timestamp, is_sell)
            if res != 0:
                return res

            rid += 1
            if is_ring and (rid >= max_rows):
                rid = 0

            rid_buf[0] = rid
            counter_buf[0] += 1
            read_idx_buf[0] += 1

            if (bt & c.BT_Tick) and (_.headers[abs_id, c.BH_CountTrade] >= btt):
                self.analyzer.analyze_bar(abs_id)
                self.analyzer.analyze_closed_bar(abs_id)
                _.closed_bar_id[0] = abs_id
                _.bar_finalized[0] = 1
                if tick_by_tick:
                    _.update_bar_id[0] = abs_id
                    return EV_BAR_UPDATE | EV_BAR_CLOSE

                self._reset_bbox()
                return EV_BAR_CLOSE

            if tick_by_tick:
                self.analyzer.analyze_bar(abs_id)
                _.update_bar_id[0] = abs_id
                return EV_BAR_UPDATE

        return EV_NO_TRADES
