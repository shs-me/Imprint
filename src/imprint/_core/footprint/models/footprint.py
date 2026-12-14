from __future__ import annotations

from dataclasses import dataclass, field
from typing import final

from imprint._core.footprint.models.bar import Bar, PriceLike
from imprint._core.footprint.models.base import (
    BarsArray,
    Chart,
    DPArray,
    ProfileArray,
    VPArray,
)


@final
@dataclass(slots=True)
class Footprint(Chart):
    """Complete order flow footprint chart containing bars and profiles."""

    vp: VolumeProfile[Footprint] = field(init=False)
    dp: DeltaProfile[Footprint] = field(init=False)

    _bars: list[Bar] = field(default_factory=list[Bar], init=False)

    def __post_init__(self) -> None:
        self.vp = VolumeProfile(self)
        self.dp = DeltaProfile(self)

    def __getitem__(self, abs_bar_id: int) -> Bar:
        if abs_bar_id < 0:
            abs_bar_id = int(self.abs_bar_id[0]) + abs_bar_id

        ring_id: int = abs_bar_id % int(self.con.bar_count[0])
        bar: Bar = self._bars[ring_id]
        bar.bar_id = abs_bar_id
        return bar

    def post_init(self) -> None:
        _ = self.con
        bc, bh = int(_.bar_count[0]), int(_.bar_height[0])
        # - - -
        if (bc != self.base.shape[0]) or (bh != self.base.shape[1]):
            self.base = BarsArray(
                bc, bh, int(_.with_state[0]), int(_.with_ctrade[0])
            )

        if int(_.profile_height[0]) > self.profile.shape[1]:
            self.profile = ProfileArray(int(_.profile_height[0]))

        self.profile_center[0] = self.profile.shape[1] // 2
        self.profile_base_nprice[0] = 0

        if bc != len(self._bars):
            self._bars = [Bar(self, cur_bar, cur_bar) for cur_bar in range(bc)]

    @property
    def vwap(self) -> PriceLike:
        return self[int(self.abs_bar_id[0])].ind.fp_vwap

    @property
    def vwap_up_band(self) -> PriceLike:
        return self[int(self.abs_bar_id[0])].ind.fp_vwap_up_band

    @property
    def vwap_low_band(self) -> PriceLike:
        return self[int(self.abs_bar_id[0])].ind.fp_vwap_low_band


@dataclass(slots=True)
class VolumeProfile[T]:
    """Manage volume profile analytics across price levels for a chart."""

    _fp: Footprint

    @property
    def base(self) -> VPArray:
        return self._fp.profile[0, :]

    @property
    def poc(self) -> PriceLike:
        return self._fp[int(self._fp.abs_bar_id[0])].ind.fp_poc

    @property
    def vah(self) -> PriceLike:
        return self._fp[int(self._fp.abs_bar_id[0])].ind.fp_vah

    @property
    def val(self) -> PriceLike:
        return self._fp[int(self._fp.abs_bar_id[0])].ind.fp_val


@dataclass(slots=True)
class DeltaProfile[T]:
    """Manage delta profile analytics across price levels for a chart."""

    _fp: Footprint

    @property
    def base(self) -> DPArray:
        return self._fp.profile[1, :]
