from dataclasses import dataclass
from typing import final

import imprint._core.shared_objects as sho
from imprint._core.pipeline.executing.backtest import Backtest as BacktestAgent
from imprint._core.pipeline.executing.live import Live as LiveAgent


@final
@dataclass(slots=True)
class ExecutingRouter:
    """Abstract router managing backtest and live execution agents.

    Routes execution events and states between a pipeline's node manager and the
    appropriate underlying backtest or live execution agent."""

    def run(self) -> None:
        is_backtesting = sho.configs.setup.is_backtesting

        if is_backtesting:
            agent = BacktestAgent()
        else:
            agent = LiveAgent()

        agent.run()
