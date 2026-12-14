from __future__ import annotations

from dataclasses import dataclass, field
from typing import final

import numba as nb
import numpy as np
from numba import types
from numba.experimental import jitclass
from numpy import bool_, int64, intp
from numpy.typing import NDArray

import imprint._core.constant as c
from imprint._core.footprint.engine.base import FootprintBase, JitStorage
from imprint._core.types import StrategyProtocol


@final
@dataclass(slots=True)
class FootprintAnalyze:
    """Manage JIT-compiled cluster state analysis and bar-close indicators."""

    base: FootprintBase
    strategy: StrategyProtocol

    jit: JitFootprintAnalyze = field(init=False)

    def __post_init__(self) -> None:
        self.jit = JitFootprintAnalyze(
            storage=self.base.storage,
            atr_period=self.strategy.atr_period,
            park_period=self.strategy.park_period,
            ma_vol_period=self.strategy.ma_volume_period,
            ma_ats_period=self.strategy.ma_avg_trade_size_period,
            ma_count_trade_period=self.strategy.ma_count_trade_period,
            big_cluster_vol=self.strategy.big_cluster_vol,
        )

    def sync_params(self) -> None:
        self.jit.atr_period = self.strategy.atr_period
        self.jit.park_period = self.strategy.park_period
        self.jit.ma_vol_period = self.strategy.ma_volume_period
        self.jit.ma_ats_period = self.strategy.ma_avg_trade_size_period
        self.jit.ma_count_trade_period = self.strategy.ma_count_trade_period
        self.jit.big_cluster_vol = self.strategy.big_cluster_vol


spec = [
    ("storage", JitStorage.class_type.instance_type),  # ty: ignore[missing-attribute]
    ("atr_period", nb.int64),
    ("park_period", nb.int64),
    ("ma_vol_period", nb.int64),
    ("ma_ats_period", nb.int64),
    ("ma_count_trade_period", nb.int64),
    ("big_cluster_vol", types.MemoryView(nb.int64, 1, "C")),
]


@jitclass(spec)  # pyright: ignore[reportCallIssue, reportUntypedClassDecorator]
class JitFootprintAnalyze:
    """Numba JIT-compiled analyzer for clusters, states, and indicators."""

    def __init__(
        self,
        storage: JitStorage,
        atr_period: int,
        park_period: int,
        ma_vol_period: int,
        ma_ats_period: int,
        ma_count_trade_period: int,
        big_cluster_vol: memoryview,
    ) -> None:
        self.storage: JitStorage = storage
        self.atr_period: int = atr_period
        self.park_period: int = park_period
        self.ma_vol_period: int = ma_vol_period
        self.ma_ats_period: int = ma_ats_period
        self.ma_count_trade_period: int = ma_count_trade_period
        self.big_cluster_vol: memoryview = big_cluster_vol

    def analyze_bar(self, abs_id: int) -> None:
        """Update microstructural states, OHLC flags, imbalance, and bar VA."""
        _ = self.storage
        # - - -
        if _.headers[abs_id, c.BH_Volume] == 0:
            return

        bar: int = abs_id % _.bar_count[0]

        openNprice: int64 = _.headers[abs_id, c.BH_Open]
        highNprice: int64 = _.headers[abs_id, c.BH_High]
        lowNprice: int64 = _.headers[abs_id, c.BH_Low]
        closeNprice: int64 = _.headers[abs_id, c.BH_Close]

        step_tick, scale, center = _.step_tick[0], _.scale[0], _.center[0]
        bNprice: int64 = _.headers[abs_id, c.BH_BaseNprice]

        open_idy: int64 = (bNprice - openNprice) // scale + center
        high_idy: int64 = (bNprice - highNprice) // scale + center
        low_idy: int64 = (bNprice - lowNprice) // scale + center
        close_idy: int64 = (bNprice - closeNprice) // scale + center

        vp_bar: NDArray[int64] = (
            _.fp[bar, high_idy : low_idy + 1, 0]
            + _.fp[bar, high_idy : low_idy + 1, 1]
        )
        poc: intp = np.argmax(vp_bar)
        vah, val = self.calc_value_area(vp_slice=vp_bar, center_idx=poc)
        _.headers[abs_id, c.BH_POC] = (
            center - (high_idy + poc)
        ) * scale + bNprice
        _.headers[abs_id, c.BH_VAH] = (
            center - (high_idy + vah)
        ) * scale + bNprice
        _.headers[abs_id, c.BH_VAL] = (
            center - (high_idy + val)
        ) * scale + bNprice

        if not _.with_state[0]:
            return

        bid: int = 2
        clear_state: int = (
            c.SF_OPEN
            | c.SF_HIGH
            | c.SF_LOW
            | c.SF_CLOSE
            | c.SF_POC_BAR
            | c.SF_VAL_BAR
            | c.SF_VAH_BAR
            | c.SF_FINISHED_AUCTION
            | c.SF_UNFINISHED_AUCTION
        )
        _.fp[bar, high_idy : low_idy + 1, bid : bid + 2] &= ~clear_state

        _.fp[bar, open_idy, bid] |= c.SF_OPEN
        _.fp[bar, high_idy, bid] |= c.SF_HIGH
        _.fp[bar, low_idy, bid] |= c.SF_LOW
        _.fp[bar, close_idy, bid] |= c.SF_CLOSE

        _.fp[bar, (high_idy + poc), bid] |= c.SF_POC_BAR
        _.fp[bar, (high_idy + vah), bid] |= c.SF_VAH_BAR
        _.fp[bar, (high_idy + val), bid] |= c.SF_VAL_BAR

        high_finished: bool_ = _.fp[bar, high_idy, 0] == 0
        low_finished: bool_ = _.fp[bar, low_idy, 1] == 0
        _.fp[bar, high_idy, bid] |= (
            c.SF_FINISHED_AUCTION if high_finished else c.SF_UNFINISHED_AUCTION
        )
        _.fp[bar, low_idy, bid + 1] |= (
            c.SF_FINISHED_AUCTION if low_finished else c.SF_UNFINISHED_AUCTION
        )

        idYmin, idYmax = _.idYmin[0], _.idYmax[0]
        clear_lvl: int = (
            c.SF_ZERO_PRINT | c.SF_DELTA_DOMINATION | c.SF_IMBALANCE
        )
        _.fp[bar, idYmin:idYmax, bid : bid + 2] &= ~clear_lvl

        bcv: int = self.big_cluster_vol[0]
        for idy in range(idYmin, idYmax):
            for s_idx in range(2):
                if (
                    (bcv > 0)
                    and (not (_.fp[bar, idy, bid + s_idx] & c.SF_BIG_CLUSTER))
                    and (_.fp[bar, idy, s_idx] >= bcv)
                ):
                    _.fp[bar, idy, bid + s_idx] |= c.SF_BIG_CLUSTER

            bid_val, ask_val = _.fp[bar, idy, 0], _.fp[bar, idy, 1]

            if (ask_val > 0) and (bid_val == 0):
                _.fp[bar, idy, bid] |= c.SF_ZERO_PRINT
            elif (bid_val > 0) and (ask_val == 0):
                _.fp[bar, idy, bid + 1] |= c.SF_ZERO_PRINT

            if bid_val > ask_val:
                _.fp[bar, idy, bid] |= c.SF_DELTA_DOMINATION
            elif ask_val > bid_val:
                _.fp[bar, idy, bid + 1] |= c.SF_DELTA_DOMINATION

            if step_tick > 1:
                if bid_val > (ask_val * 3):
                    _.fp[bar, idy, bid] |= c.SF_IMBALANCE
                elif ask_val > (bid_val * 3):
                    _.fp[bar, idy, bid + 1] |= c.SF_IMBALANCE
            else:
                ymin, ymax = max(high_idy, idy - 1), min(low_idy, idy + 1)
                if (idy > ymin) and (bid_val > (_.fp[bar, ymin, 1] * 3)):
                    _.fp[bar, idy, bid] |= c.SF_IMBALANCE
                    _.fp[bar, ymin, bid + 1] &= ~(c.SF_IMBALANCE)

                if (idy < ymax) and (ask_val > (_.fp[bar, ymax, 0] * 3)):
                    _.fp[bar, idy, bid + 1] |= c.SF_IMBALANCE
                    _.fp[bar, ymax, bid] &= ~(c.SF_IMBALANCE)

    def analyze_closed_bar(self, abs_id: int) -> None:
        """Calculate ATR, Parkinson, MAs, and global profile POC/VA on close."""
        _ = self.storage
        # - - -
        if _.headers[abs_id, c.BH_Volume] == 0:
            return

        highNprice: int64 = _.headers[abs_id, c.BH_High]
        lowNprice: int64 = _.headers[abs_id, c.BH_Low]
        old_id: int = abs_id - 1

        if abs_id > 0:
            pre_c: int64 = _.headers[old_id, c.BH_Close]
            pre_atr: int64 = _.headers[old_id, c.BH_ATR]
            tr: int64 = max(
                highNprice - lowNprice,
                abs(highNprice - pre_c),
                abs(lowNprice - pre_c),
            )
            _.headers[abs_id, c.BH_ATR] = (
                (pre_atr * (self.atr_period - 1)) + tr
            ) // self.atr_period
        else:
            _.headers[abs_id, c.BH_ATR] = highNprice - lowNprice

        if lowNprice > 0:
            log_ratio = np.log(highNprice / lowNprice)
            cur_var: int = round((log_ratio * log_ratio) * c.VAR_SCALE)
            if abs_id > 0:
                pre_var: int64 = _.headers[old_id, c.BH_PARK]
                _.headers[abs_id, c.BH_PARK] = (
                    (pre_var * (self.park_period - 1)) + cur_var
                ) // self.park_period
            else:
                _.headers[abs_id, c.BH_PARK] = cur_var

        bar_max: int = abs_id

        period: int = self.ma_vol_period
        bar_min: int = max(0, abs_id - period)
        if (bar_max - bar_min) >= period:
            _.headers[abs_id, c.BH_MA_VOL] = int64(
                _.headers[bar_min:bar_max, c.BH_Volume].mean()
            )

        period = self.ma_count_trade_period
        bar_min = max(0, abs_id - period)
        if (bar_max - bar_min) >= period:
            _.headers[abs_id, c.BH_MA_COUNT_TRADE] = int64(
                _.headers[bar_min:bar_max, c.BH_CountTrade].mean()
            )

        period = self.ma_ats_period
        bar_min = max(0, abs_id - period)
        if (bar_max - bar_min) >= period:
            vols = _.headers[bar_min:bar_max, c.BH_Volume]
            trades = _.headers[bar_min:bar_max, c.BH_CountTrade]
            valid = trades > 0
            if np.any(valid):
                _.headers[abs_id, c.BH_MA_ATS] = int64(
                    (vols[valid] // trades[valid]).mean()
                )

        pmin: int = _.profile_min_idy[0]
        pmax: int = _.profile_max_idy[0]
        if pmax > pmin:
            vp_slice: NDArray[int64] = _.profile[0, pmin:pmax]
            poc_rel: intp = np.argmax(vp_slice)
            vah_rel, val_rel = self.calc_value_area(
                vp_slice=vp_slice, center_idx=poc_rel
            )
            p_base: int = _.profile_base_nprice[0]
            p_center: int = _.profile_center[0]
            scale: int = _.scale[0]
            _.headers[abs_id, c.BH_POC_FP] = (
                p_center - (pmin + poc_rel)
            ) * scale + p_base
            _.headers[abs_id, c.BH_VAH_FP] = (
                p_center - (pmin + vah_rel)
            ) * scale + p_base
            _.headers[abs_id, c.BH_VAL_FP] = (
                p_center - (pmin + val_rel)
            ) * scale + p_base

    def calc_value_area(
        self, vp_slice: NDArray[int64], center_idx: intp
    ) -> tuple[intp, intp]:
        """Compute Value Area High and Low bounds covering 70% of volume."""
        target_vol: float = np.sum(vp_slice) * 0.70
        current_vol: int64 = vp_slice[center_idx]
        max_len: int = len(vp_slice)
        up_idx: intp = center_idx - 1
        down_idx: intp = center_idx + 1
        while current_vol < target_vol:
            if 0 <= up_idx or down_idx < max_len:
                vol_up = vp_slice[up_idx] if 0 <= up_idx else 0
                vol_down = vp_slice[down_idx] if down_idx < max_len else 0
                if vol_up > vol_down:
                    up_idx -= 1
                    current_vol += vol_up

                elif vol_down > vol_up:
                    down_idx += 1
                    current_vol += vol_down

                elif vol_up == vol_down:
                    if up_idx >= 0:
                        up_idx -= 1
                        current_vol += vol_up

                    if down_idx < max_len:
                        down_idx += 1
                        current_vol += vol_down
            else:
                break

        return up_idx + 1, down_idx - 1
