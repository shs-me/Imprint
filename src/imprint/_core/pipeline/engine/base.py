from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import final

from loguru import logger

from imprint._core.footprint.engine import StrategyEngine
from imprint._core.footprint.engine.analyze import FootprintEngine
from imprint._core.footprint.engine.strategy import SyncWithExecution
from imprint._core.manager import NodeManager
from imprint._core.settings import StatusCodes as scs
from imprint._core.utils.base import TradesArray


@dataclass(slots=True)
class Base(ABC):
    """Abstract base engine for processing market data ticks and executing strategies."""

    manager: NodeManager
    sync: SyncWithExecution

    engine: FootprintEngine = field(init=False)
    strategy: StrategyEngine = field(init=False)
    engine_complete: memoryview = field(init=False)

    trades: TradesArray = field(
        default_factory=lambda: TradesArray(60_000, pow=True), init=False
    )
    at_max_row: int = field(init=False)
    at_rid: int = field(default=0, init=False)
    at_wid: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        self.at_max_row = self.trades.shape[0]
        self.init()
        self.engine = FootprintEngine(
            manager=self.manager, strategy=self.strategy
        )
        self.strategy.fp = self.engine.fp
        self.sync.trade_time = self.engine.trade_time

    def init(self) -> None:
        setup = self.manager.cfgSetup
        if not hasattr(self, "strategy") or (
            self.strategy.__class__.__name__ != setup.algorithm_module.__name__
        ):
            strategy_type: type[StrategyEngine] = setup.algorithm_module
            self.strategy = strategy_type(
                _sync=self.sync, is_backtest=setup.is_backtesting
            )
            logger.info(
                f"{self.strategy.__class__.__name__} used as {StrategyEngine.__name__}"
            )

    @final
    def run(self) -> None:
        while True:
            task: int | None = self.manager.get_task_sc()
            if task:
                if task & scs.EXIT:
                    return self.manager.set_proc_sc(
                        scs.EXIT, wait_main_task=False
                    )

                if task & scs.COMPLETE and self.__complete(
                    _.wid_buf, _.rid_buf
                ):
                    self.__final_actions()
                    self.manager.complete()
                    continue

                if task & scs.RESET:
                    self.reset()

            self.set_trade_data()

            while self.at_rid != self.at_wid:
                nPrice, nQty, timestamp, is_sell = self.trades[self.at_rid, :]
                new_rid = self.at_rid + 1
                self.at_rid = new_rid if new_rid < self.at_max_row else 0

                self.engine.update_footprint(nPrice, nQty, timestamp, is_sell)

                if self.is_bbox_mode(_.wid_buf, _.rid_buf):
                    continue

                self.engine.analyze_footprint()

                self.post_update()

    def reset(self) -> None:
        self.init()
        self.at_rid, self.at_wid = 0, 0
        self.engine.strategy = self.strategy
        self.strategy.fp = self.engine.fp
        self.engine.reset()

    @final
    def __complete(self, wid: memoryview, rid: memoryview) -> bool:
        """Verify whether all buffered market data and trades have been fully processed."""
        return (wid[0] == rid[0]) and (self.at_wid == self.at_rid)

    @final
    def __final_actions(self) -> None:
        """Execute final cleanup, metric updates, and logging upon completion."""
        self.engine.final_analyze()
        self.engine.save_footprint_headers()
        self.post_final_action()
        self.engine_complete[0] = 1
        logger.info(
            f"Count prepped ticks: {self.engine.counter_ticks} "
            + f"Count signals: {self.strategy._sync._count_send_signal}"
        )

    @abstractmethod
    def post_final_action(self) -> None:
        """Execute subclass-specific actions upon engine completion."""

    @abstractmethod
    def alarm_clock(self) -> None:
        """Handle idling or waiting behavior when input buffers are empty."""

    @abstractmethod
    def set_trade_data(self) -> None:
        """Live: Decode and write raw trade data into the internal trade buffers. Backtest: Pass"""

    @final
    def is_bbox_mode(self, wid: memoryview, rid: memoryview) -> bool:
        """Determine whether the engine is operating in bounding box (non-tick-by-tick) mode."""
        return (wid[0] != rid[0]) and self.engine.is_bbox_mode()

    @abstractmethod
    def post_update(self) -> None:
        """Perform subclass-specific operations after each trade tick update cycle."""
