from dataclasses import dataclass
from typing import final

from imprint._core.manager import NodeManager
from imprint._core.pipeline.executing.backtest import Backtest as BacktestAgent
from imprint._core.pipeline.executing.live import Live as LiveAgent


@final
@dataclass(slots=True)
class ExecutingRouter:
    """Abstract router managing backtest and live execution agents.

    Routes execution events and states between a pipeline's node manager and the
    appropriate underlying backtest or live execution agent."""

    manager: NodeManager

    def run(self) -> None:
        is_backtesting = self.manager.cfgSetup.is_backtesting

        if is_backtesting:
            agent = BacktestAgent(manager=self.manager)
        else:
            agent = LiveAgent(manager=self.manager)

        agent.run()
