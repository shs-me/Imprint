from dataclasses import dataclass
from typing import final

import imprint._core.shared_objects as sho


@final
@dataclass(slots=True)
class StreamingRouter:
    def run(self) -> None:
        if sho.configs.setup.is_backtesting:
            from imprint._core.pipeline.streaming.backtest import BacktestAgent

            agent = BacktestAgent()
            agent.run()
        else:
            import asyncio

            from imprint._core.pipeline.streaming.live import LiveAgent

            agent = LiveAgent()
            asyncio.run(agent.run_streams())
