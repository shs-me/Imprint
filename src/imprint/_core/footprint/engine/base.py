from __future__ import annotations

from dataclasses import dataclass, field
from typing import final

import numba as nb
from numba import types
from numba.experimental import jitclass

import imprint._core.configs as cfg
from imprint._core.footprint.models import Footprint
from imprint._core.footprint.models.base import (
    BarsArray,
    BarsHeadersArray,
    ProfileArray,
)
from imprint._core.manager import NodeManager

EV_NO_TRADES: int = 0
EV_BAR_UPDATE: int = 1 << 0
EV_BAR_CLOSE: int = 1 << 1
EV_EXPAND_HEADERS: int = 1 << 2
EV_EXPAND_PROFILE: int = 1 << 3
EV_OUT_OF_BOUNDS: int = 1 << 4


@final
@dataclass(slots=True)
class FootprintBase:
    """Shared storage, coordinate buffers, and lifecycle for Footprint."""

    manager: NodeManager

    last_side: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    closed_bar_id: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    update_bar_id: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    profile_min_idy: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    profile_max_idy: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    pending_headers_row: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    pending_expand_price: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    bar_finalized: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    counter_ticks: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    trade_read_idx: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )

    fp: Footprint = field(init=False)
    storage: JitStorage = field(init=False)

    def __post_init__(self) -> None:
        self.fp = Footprint()
        self.storage = JitStorage(
            fp=self.fp.base,
            profile=self.fp.profile,
            headers=self.fp.headers,
            abs_bar_id=self.fp.abs_bar_id,
            last_bar=self.fp.last_bar,
            closed_bar_id=self.closed_bar_id,
            update_bar_id=self.update_bar_id,
            last_trade_time=self.fp.last_trade_time,
            idYmin=self.idYmin,
            idYmax=self.idYmax,
            last_side=self.last_side,
            profile_base_nprice=self.fp.profile_base_nprice,
            profile_center=self.fp.profile_center,
            profile_min_idy=self.profile_min_idy,
            profile_max_idy=self.profile_max_idy,
            pending_headers_row=self.pending_headers_row,
            pending_expand_price=self.pending_expand_price,
            bar_finalized=self.bar_finalized,
            bar_type=self.fp.con.bar_type,
            bar_close_trigger=self.fp.con.bar_close_trigger,
            bar_count=self.fp.con.bar_count,
            bar_height=self.fp.con.bar_height,
            scale=self.fp.con.scale,
            step_tick=self.fp.con.step_tick,
            center=self.fp.con.center,
            price_mult=self.fp.con.price_mult,
            price_prec=self.fp.con.price_prec,
            qty_mult=self.fp.con.qty_mult,
            qty_prec=self.fp.con.qty_prec,
            with_state=self.fp.con.with_state,
            with_ctrade=self.fp.con.with_ctrade,
        )
        self.init()

    def init(self) -> None:
        self.fp.con.post_init(cfgCoin=self.coin, cfgFP=self.cfg_fp)
        self.fp.post_init()

        self.fp.base.fill(0)
        self.fp.profile.fill(0)
        self.fp.headers.fill(0)

        self.fp.abs_bar_id[0] = 0
        self.fp.last_bar[0] = 0
        self.fp.last_trade_time[0] = 0
        self.closed_bar_id[0] = -1
        self.update_bar_id[0] = 0
        self.last_side[0] = 0
        self.bar_finalized[0] = 0
        self.pending_headers_row[0] = 0
        self.pending_expand_price[0] = 0
        self.counter_ticks[0] = 0
        self.trade_read_idx[0] = 0
        self.profile_min_idy[0] = self.fp.profile.shape[1]
        self.profile_max_idy[0] = 0

        self.storage.fp = self.fp.base
        self.storage.profile = self.fp.profile
        self.storage.headers = self.fp.headers
        self.reset_bbox()

    def reset(self) -> None:
        self.init()

    def reset_bbox(self) -> None:
        self.idYmin[0] = self.fp.con.bar_height[0]
        self.idYmax[0] = 0

    def expand_headers(self, min_chunk: int = 10_000) -> None:
        cur_rows: int = self.fp.headers.shape[0]
        need: int = int(self.pending_headers_row[0]) - cur_rows + 1
        add: int = max(min_chunk, need + min_chunk)
        self.fp.headers = self.storage.headers = self.fp.headers.padding(add)

    def expand_profile(self, min_chunk: int = 5_000) -> None:
        nPrice: int = int(self.pending_expand_price[0])
        base: int = int(self.fp.profile_base_nprice[0])
        scale: int = int(self.fp.con.scale[0])
        center: int = int(self.fp.profile_center[0])
        cur_len: int = self.fp.profile.shape[1]

        p_idy: int = (base - nPrice) // scale + center
        before: int = 0
        after: int = 0
        if p_idy < 0:
            before = max(min_chunk, (-p_idy) + 1_000)
        elif p_idy >= cur_len:
            after = max(min_chunk, (p_idy - cur_len) + 1_000)

        if before > 0 or after > 0:
            self.fp.profile = self.storage.profile = self.fp.profile.padding(
                before, after
            )
            if before > 0:
                self.fp.profile_center[0] = center + before
                if self.profile_max_idy[0] > self.profile_min_idy[0]:
                    self.profile_min_idy[0] += before
                    self.profile_max_idy[0] += before


spec = [
    ("fp", types.Array(nb.int64, 3, "C")),
    ("profile", types.Array(nb.int64, 2, "C")),
    ("headers", types.Array(nb.int64, 2, "C")),
    ("abs_bar_id", types.MemoryView(nb.int64, 1, "C")),
    ("last_bar", types.MemoryView(nb.int64, 1, "C")),
    ("closed_bar_id", types.MemoryView(nb.int64, 1, "C")),
    ("update_bar_id", types.MemoryView(nb.int64, 1, "C")),
    ("last_trade_time", types.MemoryView(nb.int64, 1, "C")),
    ("idYmin", types.MemoryView(nb.int64, 1, "C")),
    ("idYmax", types.MemoryView(nb.int64, 1, "C")),
    ("last_side", types.MemoryView(nb.int64, 1, "C")),
    ("profile_base_nprice", types.MemoryView(nb.int64, 1, "C")),
    ("profile_center", types.MemoryView(nb.int64, 1, "C")),
    ("profile_min_idy", types.MemoryView(nb.int64, 1, "C")),
    ("profile_max_idy", types.MemoryView(nb.int64, 1, "C")),
    ("pending_headers_row", types.MemoryView(nb.int64, 1, "C")),
    ("pending_expand_price", types.MemoryView(nb.int64, 1, "C")),
    ("bar_finalized", types.MemoryView(nb.int64, 1, "C")),
    ("bar_type", types.MemoryView(nb.int64, 1, "C")),
    ("bar_close_trigger", types.MemoryView(nb.int64, 1, "C")),
    ("bar_count", types.MemoryView(nb.int64, 1, "C")),
    ("bar_height", types.MemoryView(nb.int64, 1, "C")),
    ("scale", types.MemoryView(nb.int64, 1, "C")),
    ("step_tick", types.MemoryView(nb.int64, 1, "C")),
    ("center", types.MemoryView(nb.int64, 1, "C")),
    ("price_mult", types.MemoryView(nb.int64, 1, "C")),
    ("price_prec", types.MemoryView(nb.int64, 1, "C")),
    ("qty_mult", types.MemoryView(nb.int64, 1, "C")),
    ("qty_prec", types.MemoryView(nb.int64, 1, "C")),
    ("with_state", types.MemoryView(nb.int64, 1, "C")),
    ("with_ctrade", types.MemoryView(nb.int64, 1, "C")),
]


@jitclass(spec)
class JitStorage:
    """JIT-compiled container holding shared memory views and arrays."""

    def __init__(
        self,
        fp: BarsArray,
        profile: ProfileArray,
        headers: BarsHeadersArray,
        abs_bar_id: memoryview,
        last_bar: memoryview,
        closed_bar_id: memoryview,
        update_bar_id: memoryview,
        last_trade_time: memoryview,
        idYmin: memoryview,
        idYmax: memoryview,
        last_side: memoryview,
        profile_base_nprice: memoryview,
        profile_center: memoryview,
        profile_min_idy: memoryview,
        profile_max_idy: memoryview,
        pending_headers_row: memoryview,
        pending_expand_price: memoryview,
        bar_finalized: memoryview,
        bar_type: memoryview,
        bar_close_trigger: memoryview,
        bar_count: memoryview,
        bar_height: memoryview,
        scale: memoryview,
        step_tick: memoryview,
        center: memoryview,
        price_mult: memoryview,
        price_prec: memoryview,
        qty_mult: memoryview,
        qty_prec: memoryview,
        with_state: memoryview,
        with_ctrade: memoryview,
    ) -> None:
        self.fp: BarsArray = fp
        self.profile: ProfileArray = profile
        self.headers: BarsHeadersArray = headers
        self.abs_bar_id: memoryview = abs_bar_id
        self.last_bar: memoryview = last_bar
        self.closed_bar_id: memoryview = closed_bar_id
        self.update_bar_id: memoryview = update_bar_id
        self.last_trade_time: memoryview = last_trade_time
        self.idYmin: memoryview = idYmin
        self.idYmax: memoryview = idYmax
        self.last_side: memoryview = last_side
        self.profile_base_nprice: memoryview = profile_base_nprice
        self.profile_center: memoryview = profile_center
        self.profile_min_idy: memoryview = profile_min_idy
        self.profile_max_idy: memoryview = profile_max_idy
        self.pending_headers_row: memoryview = pending_headers_row
        self.pending_expand_price: memoryview = pending_expand_price
        self.bar_finalized: memoryview = bar_finalized
        self.bar_type: memoryview = bar_type
        self.bar_close_trigger: memoryview = bar_close_trigger
        self.bar_count: memoryview = bar_count
        self.bar_height: memoryview = bar_height
        self.scale: memoryview = scale
        self.step_tick: memoryview = step_tick
        self.center: memoryview = center
        self.price_mult: memoryview = price_mult
        self.price_prec: memoryview = price_prec
        self.qty_mult: memoryview = qty_mult
        self.qty_prec: memoryview = qty_prec
        self.with_state: memoryview = with_state
        self.with_ctrade: memoryview = with_ctrade
