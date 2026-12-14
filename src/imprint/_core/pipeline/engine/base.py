from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import final

from loguru import logger

import imprint._core.shared_objects as sho
from imprint._core.footprint.engine import StrategyEngine
from imprint._core.footprint.engine.analyze import FootprintEngine
from imprint._core.settings import ThreadsIDs
from imprint._core.utils.base import TradesArray


@dataclass(slots=True)
class Base(ABC):
    """Abstract base engine for processing market data ticks and executing strategies."""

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
        setup = sho.configs.setup
        strategy_type: type[StrategyEngine] = setup.algorithm_module
        self.strategy = strategy_type(is_backtest=setup.is_backtesting)
        logger.info(
            f"{self.strategy.__class__.__name__} used as {StrategyEngine.__name__}"
        )
        self.engine = FootprintEngine(strategy=self.strategy)
        self.strategy.fp = self.engine.fp

    @final
    def run(self) -> None:
        q_get = sho.shared_objs.engine_q.get
        dq_task = sho.shared_objs.engine_task_dq
        host_q_put = sho.shared_objs.host_q.put
        while True:
            q_get()
            while dq_task:
                task = dq_task.popleft()
                if task is sho.EXIT:
                    host_q_put((ThreadsIDs.engine, sho.EXIT))
                    return

                if task is sho.COMPLETE:
                    self.__final_actions()
                    continue

                if task is sho.RESET:
                    self.reset()

                if task is sho.STOP:
                    host_q_put((ThreadsIDs.engine, sho.STOP))
                    sho.shared_objs.run_event.wait()
                    host_q_put((ThreadsIDs.engine, sho.RUN))

            self.set_trade_data()

    def reset(self) -> None:
        self.at_rid, self.at_wid = 0, 0
        self.engine.strategy = self.strategy
        self.strategy.fp = self.engine.fp
        self.engine.reset()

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
    def set_trade_data(self) -> None:
        """Live: Decode and write raw trade data into the internal trade buffers. Backtest: Pass"""
