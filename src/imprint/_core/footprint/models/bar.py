from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar, Literal, Self, cast, final, overload

import numpy as np
from numpy import bool_, float64, int64

import imprint._core.constant as c
from imprint._core.footprint.models.base import (
    BarArray,
    Chart,
    DPArray,
    VPArray,
)
from imprint._core.footprint.models.converter import Converter

PARK_FACTOR: float64 = 1.0 / (4.0 * np.log(2.0))


@final
@dataclass(slots=True)
class Bar:
    """Represent a single bar and its indicators, volume & delta profiles."""

    _fp: Chart
    cur_bar: int
    bar_id: int = field(default=0)

    ind: Indicators[Bar] = field(init=False)
    vp: VolumeProfile[Bar] = field(init=False)
    dp: DeltaProfile[Bar] = field(init=False)

    def __post_init__(self) -> None:
        self.ind = Indicators(self)
        self.vp = VolumeProfile(self)
        self.dp = DeltaProfile(self)

    @property
    def has_clusters(self) -> bool:
        return (int(self._fp.abs_bar_id[0]) - self.bar_id) < int(
            self._fp.con.bar_count[0]
        )

    def _get_header(self, header: int) -> int64:
        return self._fp.headers[self.bar_id, header]

    @property
    def is_empty(self) -> bool_:
        return self._get_header(c.BH_CountTrade) == 0

    @property
    def base(self) -> BarArray:
        idYmin, idYmax = self.ind.high.y, self.ind.low.y
        return self._fp.base[self.cur_bar, idYmin : idYmax + 1, :]


@dataclass(slots=True)
class BarLike:
    _bar: Bar
    _plike_cache: dict[int, PriceLike] = field(default_factory=dict, init=False)


@final
@dataclass(slots=True)
class PriceLike:
    """Wrap price level identifiers for chained access to quantity metrics."""

    _bar: Bar

    _con: Converter = field(init=False)
    _qlike: QtyLike = field(init=False)

    n: int64 = field(default=int64(0), init=False)

    def __post_init__(self) -> None:
        self._con = self._bar._fp.con
        self._qlike = QtyLike(self._bar)

    def __getitem__(self, nPrice: int64) -> Self:
        self.n = nPrice
        return self

    @property
    def y(self) -> int64:
        return cast(int64, self._con.to_idy(self.n, self._bar.ind.baseNprice.n))

    @property
    def qty(self) -> QtyLike:
        self._qlike._nPrice = self.n
        return self._qlike[self.y]


@final
@dataclass(slots=True)
class QtyLike:
    """Provide volume, delta, bid, and ask quantities at price levels."""

    _bar: Bar

    _idy: int64 = field(default=int64(0), init=False)
    _nPrice: int64 = field(default=int64(0), init=False)

    def __getitem__(self, idy: int64) -> Self:
        self._idy = idy
        return self

    def _global_idy(self) -> int64 | None:
        fp = self._bar._fp
        # - - -
        base: int = fp.profile_base_nprice[0]
        if base == 0:
            return None

        p_idy: int64 = (base - self._nPrice) // fp.con.scale[
            0
        ] + fp.profile_center[0]
        if 0 <= p_idy < fp.profile.shape[1]:
            return p_idy
        return None

    def volume(self, side: Literal[0, 1]) -> int64:
        _ = self._bar
        return _._fp.base[_.cur_bar, self._idy, side]

    def delta(self, local: bool = True) -> int64:
        if local:
            return self.ask(local) - self.bid(local)

        p_idy = self._global_idy()
        if p_idy is None:
            return int64(0)
        return self._bar._fp.profile[1, p_idy]

    def sum(self, local: bool = True) -> int64:
        if local:
            return self.bid(local) + self.ask(local)

        p_idy = self._global_idy()
        if p_idy is None:
            return int64(0)
        return self._bar._fp.profile[0, p_idy]

    def bid(self, local: bool = True) -> int64:
        _ = self._bar
        if local:
            return _._fp.base[_.cur_bar, self._idy, 0]
        return (self.sum(local) - self.delta(local)) // 2

    def ask(self, local: bool = True) -> int64:
        _ = self._bar
        if local:
            return _._fp.base[_.cur_bar, self._idy, 1]
        return (self.sum(local) + self.delta(local)) // 2


class Headers[Tval]:
    def __init__(self, idx: int, valtype: type[Tval]) -> None:
        self.idx: int = idx
        self.is_price: bool = valtype is PriceLike

    @overload
    def __get__(self, instance: None, owner: type[BarLike]) -> Self: ...
    @overload
    def __get__(self, instance: BarLike, owner: type[BarLike]) -> Tval: ...
    def __get__(self, instance: BarLike | None, owner: type[BarLike]):
        if instance is None:
            return self

        value = instance._bar._get_header(self.idx)
        if self.is_price:
            plike = instance._plike_cache.get(self.idx)
            if plike is None:
                instance._plike_cache[self.idx] = plike = PriceLike(
                    instance._bar
                )

            return plike[value]
        return value


@final
@dataclass(slots=True)
class Indicators[T](BarLike):
    """Exposes technical indicators and statistical metrics for the bar."""

    baseNprice: ClassVar[Headers[PriceLike]] = Headers(
        c.BH_BaseNprice, PriceLike
    )
    open: ClassVar[Headers[PriceLike]] = Headers(c.BH_Open, PriceLike)
    high: ClassVar[Headers[PriceLike]] = Headers(c.BH_High, PriceLike)
    low: ClassVar[Headers[PriceLike]] = Headers(c.BH_Low, PriceLike)
    close: ClassVar[Headers[PriceLike]] = Headers(c.BH_Close, PriceLike)
    fp_poc: ClassVar[Headers[PriceLike]] = Headers(c.BH_POC_FP, PriceLike)
    fp_vah: ClassVar[Headers[PriceLike]] = Headers(c.BH_VAH_FP, PriceLike)
    fp_val: ClassVar[Headers[PriceLike]] = Headers(c.BH_VAL_FP, PriceLike)
    fp_vwap: ClassVar[Headers[PriceLike]] = Headers(c.BH_VWAP, PriceLike)
    fp_vwap_up_band: ClassVar[Headers[PriceLike]] = Headers(
        c.BH_VWAP_UPPER_BAND, PriceLike
    )
    fp_vwap_low_band: ClassVar[Headers[PriceLike]] = Headers(
        c.BH_VWAP_LOWER_BAND, PriceLike
    )
    open_time: ClassVar[Headers[int64]] = Headers(c.BH_OpenTime, int64)
    close_time: ClassVar[Headers[int64]] = Headers(c.BH_CloseTime, int64)
    volume: ClassVar[Headers[int64]] = Headers(c.BH_Volume, int64)
    ma_volume: ClassVar[Headers[int64]] = Headers(c.BH_MA_VOL, int64)
    trade_count: ClassVar[Headers[int64]] = Headers(c.BH_CountTrade, int64)
    ma_trade_count: ClassVar[Headers[int64]] = Headers(
        c.BH_MA_COUNT_TRADE, int64
    )
    ma_avg_trade_size: ClassVar[Headers[int64]] = Headers(c.BH_MA_ATS, int64)
    delta: ClassVar[Headers[int64]] = Headers(c.BH_Delta, int64)
    cvd: ClassVar[Headers[int64]] = Headers(c.BH_CVD, int64)
    atr: ClassVar[Headers[int64]] = Headers(c.BH_ATR, int64)

    @property
    def avg_trade_size(self) -> int64:
        return self.volume // self.trade_count

    @property
    def delta_ratio(self) -> float:
        return self.delta / self.volume

    @property
    def range(self) -> int64:
        return self.high.n - self.low.n

    @property
    def range_percent(self) -> float64:
        return self.high.n / self.low.n - 1

    @property
    def change(self) -> int64:
        return self.close.n - self.open.n

    @property
    def change_percent(self) -> float64:
        return self.close.n / self.open.n - 1

    @property
    def atr_percent(self) -> float64:
        close = self.close.n
        return ((self.atr + close) / close) - 1

    @property
    def parkinson_percent(self) -> float64:
        return np.sqrt(
            (self._bar._get_header(c.BH_PARK) / c.VAR_SCALE) * PARK_FACTOR
        )


@final
@dataclass(slots=True)
class VolumeProfile[T](BarLike):
    """Compute volume profile aggregates for the active bar."""

    _bar: Bar

    poc: ClassVar[Headers[PriceLike]] = Headers(c.BH_POC, PriceLike)
    vah: ClassVar[Headers[PriceLike]] = Headers(c.BH_VAH, PriceLike)
    val: ClassVar[Headers[PriceLike]] = Headers(c.BH_VAL, PriceLike)

    @property
    def base(self) -> VPArray:
        bar = self._bar.base
        return bar[:, 0] + bar[:, 1]  # ty: ignore[invalid-explicit-return]


@final
@dataclass(slots=True)
class DeltaProfile[T](BarLike):
    """Compute delta profile aggregates for the active bar."""

    _bar: Bar

    @property
    def base(self) -> DPArray:
        bar = self._bar.base
        return bar[:, 1] - bar[:, 0]  # ty: ignore[invalid-explicit-return]
