from dataclasses import dataclass
from typing import final

from imprint._core.manager import NodeManager


@final
@dataclass(slots=True)
class StreamingRouter:
    manager: NodeManager

    def run(self) -> None:
        if self.manager.cfgSetup.is_backtesting:
            from imprint._core.pipeline.streaming.backtest import BacktestAgent

            agent = BacktestAgent(manager=self.manager)
            agent.run()
        else:
            import asyncio

            from imprint._core.pipeline.streaming.live import LiveAgent

            agent = LiveAgent(manager=self.manager)
            asyncio.run(agent.run_streams())
