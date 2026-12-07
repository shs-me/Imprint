from collections.abc import Iterator
from dataclasses import dataclass, field
from queue import SimpleQueue
from threading import Event
from typing import final, override

import numpy as np
from loguru import logger
from numpy.typing import NDArray

from imprint._core.footprint import SyncWithExecution
from imprint._core.pipeline.engine.base import Base
from imprint._core.settings import StatusCodes as scs
from imprint._core.utils import TradesDecoder


@final
@dataclass(slots=True)
class SyncViaEvent(SyncWithExecution):  # pyright: ignore[reportUninitializedInstanceVariable]
    """Synchronization mechanism via threading Event for live execution."""

    execution_event: Event

    @override
    def sync_with_execution(self) -> None:
        """Set the execution event if not already set."""
        if not self.execution_event.is_set():
            self.execution_event.set()


@final
@dataclass(slots=True)
class Live(Base):
    """Live execution engine processing real-time market data streams and handling gaps."""

    engine_event: Event

    decoder: TradesDecoder[None] = field(init=False)
    trades_q: SimpleQueue[bytes] = field(init=False)
    have_gap: memoryview = field(init=False)
    gap_first_id: memoryview = field(init=False)
    gap_last_id: memoryview = field(init=False)

    head_id: int = field(default=0, init=False)
    mid_id: int = field(default=0, init=False)
    tail_id: int = field(default=0, init=False)

    filled: NDArray[np.bool_] = field(init=False)
    mask: int = field(init=False)

    pass_lag: int = field(default=0, init=False)
    pass_lag_limit: int = field(default=2, init=False)

    @override
    def __post_init__(self) -> None:
        super().__post_init__()

        decoder_type: type[TradesDecoder[None]] = (
            self.manager.cfgSetup.agg_trades_decoder
        )
        logger.info(f"{decoder_type.__name__} used as {TradesDecoder.__name__}")
        self.decoder = decoder_type()

        sho = self.manager.shared_objs
        self.trades_q = sho.trades_q
        self.have_gap = sho.have_gap
        self.gap_first_id = sho.gap_first_id
        self.gap_last_id = sho.gap_last_id

        self.mask = self.at_max_row - 1
        self.filled = np.zeros(self.at_max_row, dtype=np.bool_)
        self.engine.save_trade_time = True

    @override
    def set_trade_data(self) -> None:
        try:
            raw_trades = self.trades_q.get_nowait()
        except Exception:
            return

        trades = self.decoder.decode(raw_trades)
        self.processing_trades(trades)
        self.gap_request()

    def gap_request(self) -> None:
        """Initiate a data gap request if unindexed trade gaps are identified."""
        if self.mid_id and not self.have_gap[0]:
            self.gap_first_id[0] = self.head_id
            self.gap_last_id[0] = self.mid_id
            self.have_gap[0] = 1

    def processing_trades(
        self, trades: Iterator[tuple[float, float, int, int, int]] | None
    ) -> None:
        """Process decoded trade records and populate ring buffer structures.

        Parameters
        ----------
        trades : Iterator[tuple[float, float, int, int, int]] | None
            Iterator yielding tuples of `(price, quantity, timestamp, maker_flag, aggregate_id)`,
            or None if decoding failed.
        """
        if trades is None:
            self.manager.dump_exc()
            return self.manager.set_proc_sc(
                scs.DECODE_ERROR, wait_main_task=True
            )

        mask = self.mask
        con = self.engine.fp.con

        for p, q, t, m, a in trades:
            if self.head_id == 0:
                self.head_id, self.tail_id = a, a
                self.at_rid, self.at_wid = a & mask, a & mask

            if a < self.head_id:
                continue

            if (a - self.head_id) >= self.at_max_row:
                logger.warning("ENGINE | Big Gap, gap > buffer capacity")
                return self.manager.set_proc_sc(
                    scs.BIG_GAP, wait_main_task=True
                )

            self.tail_id = max(self.tail_id, a)

            if (a > self.head_id) and (self.mid_id == 0):
                self.mid_id = a

            row = a & mask
            self.trades[row, 0] = round(p * con.price_mult[0])
            self.trades[row, 1] = round(q * con.qty_mult[0])
            self.trades[row, 2] = t
            self.trades[row, 3] = m
            self.filled[row] = True

            while (
                self.head_id <= self.tail_id
                and self.filled[self.head_id & mask]
            ):
                self.filled[self.head_id & mask] = False
                self.head_id += 1
                if self.mid_id and (self.head_id >= self.mid_id):
                    self.mid_id = 0

            if (self.mid_id == 0) and (self.head_id < self.tail_id):
                self.mid_id = self.tail_id

            self.at_wid = self.head_id & mask

    @override
    def post_update(self) -> None:
        """Monitor analysis lag tolerances and clear engine execution events."""
        if not self.strategy._sync.lag_is_safe():
            self.pass_lag += 1
            if self.pass_lag >= self.pass_lag_limit:
                self.manager.set_proc_sc(
                    scs.ANALYSIS_LAG_MORE_SAFE_LAG, wait_main_task=False
                )

        if self.engine_event.is_set():
            self.engine_event.clear()

    @override
    def post_final_action(self) -> None:
        """Synchronize execution state upon final engine completion."""
        self.strategy._sync.sync_with_execution()
