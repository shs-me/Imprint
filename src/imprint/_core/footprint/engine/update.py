from __future__ import annotations

from dataclasses import dataclass, field
from typing import final

import numba as nb
import numpy as np
from numba import types
from numba.experimental import jitclass
from numpy import float64, int64
from numpy.typing import NDArray

import imprint._core.constant as c
from imprint._core.footprint.engine.base import (
    EV_EXPAND_PROFILE,
    EV_OUT_OF_BOUNDS,
    FootprintBase,
    JitStorage,
)
from imprint._core.footprint.models.converter import to_idy
from imprint._core.utils import IndexGenerator

next_id = IndexGenerator()
BHM_VWAP_W: int = next_id()
BHM_VWAP_PW: int = next_id()
BHM_VWAP_P2W: int = next_id()
BHM_ConstantCount: int = next_id()


@final
@dataclass(slots=True)
class FootprintUpdate:
    """Manage tick updates into footprint matrices, profiles, and headers."""

    base: FootprintBase

    __meta_data: NDArray[float64] = field(init=False)
    jit: JitFootprintUpdate = field(init=False)

    def __post_init__(self) -> None:
        self.__meta_data = np.zeros(shape=(2, BHM_ConstantCount), dtype=float64)
        self.jit = JitFootprintUpdate(
            meta_data=self.__meta_data,
            storage=self.base.storage,
        )

    def reset(self) -> None:
        self.__meta_data.fill(0.0)


spec = [
    ("meta_data", types.Array(nb.float64, 2, "C")),
    ("storage", JitStorage.class_type.instance_type),  # ty: ignore[missing-attribute]
]


@jitclass(spec)
class JitFootprintUpdate:
    """Execute JIT-compiled updates for footprint matrices and headers."""

    def __init__(
        self, meta_data: NDArray[float64], storage: JitStorage
    ) -> None:
        self.meta_data: NDArray[float64] = meta_data
        self.storage: JitStorage = storage

    def write_tick(
        self, nPrice: int64, nQty: int64, timestamp: int64, is_sell: int64
    ) -> int:
        """Write a single trade tick into the current active bar."""
        _ = self.storage
        # - - -
        abs_id: int = _.abs_bar_id[0]
        bar: int = _.last_bar[0]
        bt: int = _.bar_type[0]

        base_np: int64 = _.headers[abs_id, c.BH_BaseNprice]
        if base_np == 0:
            base_np = int64((nPrice // _.scale[0]) * _.scale[0])

        idy: int64 = to_idy(
            nPrice=nPrice,
            baseNprice=base_np,
            bar_height=_.bar_height,
            scale=_.scale,
            center=_.center,
        )
        if idy < 0:
            return EV_OUT_OF_BOUNDS

        prof_base: int = _.profile_base_nprice[0]
        if prof_base == 0:
            prof_base = int(base_np)

        p_idy: int64 = (prof_base - nPrice) // _.scale[0] + _.profile_center[0]
        if (p_idy < 0) or (p_idy >= _.profile.shape[1]):
            if _.profile_base_nprice[0] == 0:
                _.profile_base_nprice[0] = prof_base
            _.pending_expand_price[0] = int(nPrice)
            return EV_EXPAND_PROFILE

        if _.headers[abs_id, c.BH_BaseNprice] == 0:
            _.headers[abs_id, c.BH_BaseNprice] = base_np
        if _.profile_base_nprice[0] == 0:
            _.profile_base_nprice[0] = prof_base

        _.profile[0, p_idy] += nQty
        _.profile[1, p_idy] += -nQty if is_sell else nQty
        if p_idy < _.profile_min_idy[0]:
            _.profile_min_idy[0] = int(p_idy)
        if p_idy >= _.profile_max_idy[0]:
            _.profile_max_idy[0] = int(p_idy) + 1

        _.last_side[0] = side = 0 if is_sell else 1

        if _.headers[abs_id, c.BH_CountTrade] == 0:
            _.fp[bar] = 0
            _.headers[abs_id, c.BH_Open : c.BH_Close + 1] = nPrice
            if bt & c.BT_Time:
                _.headers[abs_id, c.BH_OpenTime] = int(
                    timestamp - (timestamp % _.bar_close_trigger[0])
                )
            else:
                _.headers[abs_id, c.BH_OpenTime] = timestamp

        _.fp[bar, idy, side] += nQty
        if _.with_ctrade[0]:
            _.fp[bar, idy, (4 if _.with_state[0] else 2) + side] += 1

        _.headers[abs_id, c.BH_High] = max(nPrice, _.headers[abs_id, c.BH_High])
        _.headers[abs_id, c.BH_Low] = min(nPrice, _.headers[abs_id, c.BH_Low])
        _.headers[abs_id, c.BH_Close] = nPrice
        _.headers[abs_id, c.BH_CloseTime] = timestamp

        _.headers[abs_id, c.BH_CountTrade] += 1
        _.headers[abs_id, c.BH_Volume] += nQty
        _.headers[abs_id, c.BH_Delta] += -nQty if is_sell else nQty

        self._update_cvd(abs_id)
        self._update_vwap_and_bands(nPrice, nQty, abs_id)

        _.idYmin[0] = min(_.idYmin[0], int(idy))
        if _.idYmax[0] <= idy:
            _.idYmax[0] = int(idy) + 1

        _.last_trade_time[0] = int(timestamp)
        return 0

    def advance_bars(self, old_abs_id: int, bars_elapsed: int) -> None:
        """Advance bar indices and populate any intermediate empty time bars."""
        _ = self.storage
        # - - -
        btt: int = _.bar_close_trigger[0]
        bar_count: int = _.bar_count[0]

        if bars_elapsed > 1:
            prev_base: int64 = _.headers[old_abs_id, c.BH_BaseNprice]
            prev_p: int64 = _.headers[old_abs_id, c.BH_Close]
            prev_open_time: int64 = _.headers[old_abs_id, c.BH_OpenTime]
            prev_cvd: int64 = _.headers[old_abs_id, c.BH_CVD]
            prev_vwap: int64 = _.headers[old_abs_id, c.BH_VWAP]
            prev_vwap_l: int64 = _.headers[old_abs_id, c.BH_VWAP_LOWER_BAND]
            prev_vwap_u: int64 = _.headers[old_abs_id, c.BH_VWAP_UPPER_BAND]
            prev_atr: int64 = _.headers[old_abs_id, c.BH_ATR]
            prev_park: int64 = _.headers[old_abs_id, c.BH_PARK]

            if bars_elapsed >= bar_count:
                _.fp.fill(0)

            for step in range(1, bars_elapsed):
                cur_id: int = old_abs_id + step
                if bars_elapsed < bar_count:
                    _.fp[cur_id % bar_count] = 0

                t: int64 = prev_open_time + (step * btt)
                _.headers[cur_id, c.BH_BaseNprice] = prev_base
                _.headers[cur_id, c.BH_OpenTime] = t
                _.headers[cur_id, c.BH_CloseTime] = t
                _.headers[cur_id, c.BH_Open : c.BH_Close + 1] = prev_p
                _.headers[cur_id, c.BH_CVD] = prev_cvd
                _.headers[cur_id, c.BH_VWAP] = prev_vwap
                _.headers[cur_id, c.BH_VWAP_LOWER_BAND] = prev_vwap_l
                _.headers[cur_id, c.BH_VWAP_UPPER_BAND] = prev_vwap_u
                _.headers[cur_id, c.BH_ATR] = prev_atr
                _.headers[cur_id, c.BH_PARK] = prev_park

        new_abs_id: int = old_abs_id + bars_elapsed
        _.abs_bar_id[0] = new_abs_id
        _.last_bar[0] = new_abs_id % bar_count

    def _update_cvd(self, abs_id: int) -> None:
        """Calculate Cumulative Volume Delta (CVD) for the current bar."""
        _ = self.storage
        # - - -
        if abs_id > 0:
            _.headers[abs_id, c.BH_CVD] = (
                _.headers[abs_id, c.BH_Delta] + _.headers[abs_id - 1, c.BH_CVD]
            )
        else:
            _.headers[abs_id, c.BH_CVD] = _.headers[abs_id, c.BH_Delta]

    def _update_vwap_and_bands(
        self, nPrice: int64, nQty: int64, abs_id: int
    ) -> None:
        """Update VWAP and 2-sigma standard deviation bands."""
        _ = self.storage
        # - - -
        price = round(nPrice / _.price_mult[0], _.price_prec[0])
        qty = round(nQty / _.qty_mult[0], _.qty_prec[0])
        self.meta_data[0, BHM_VWAP_W] += qty
        self.meta_data[0, BHM_VWAP_PW] += price * qty
        self.meta_data[0, BHM_VWAP_P2W] += (price**2) * qty
        w, pw, p2w = self.meta_data[0, :]
        vwap: float64 = pw / w
        variance = max(0.0, (p2w / w) - (vwap**2))
        vwsd = np.sqrt(variance)
        upper_band, lower_band = vwap + (2.0 * vwsd), vwap - (2.0 * vwsd)
        _.headers[abs_id, c.BH_VWAP] = round(vwap * _.price_mult[0])
        _.headers[abs_id, c.BH_VWAP_LOWER_BAND] = round(
            lower_band * _.price_mult[0]
        )
        _.headers[abs_id, c.BH_VWAP_UPPER_BAND] = round(
            upper_band * _.price_mult[0]
        )
