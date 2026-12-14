from dataclasses import dataclass, field
from typing import final

import imprint._core.shared_objects as sho
from imprint._core.footprint import SyncWithExecution


@final
@dataclass(slots=True)
class EngineRouter:
    def run(self) -> None:
        if sho.configs.setup.is_backtesting:
            from imprint._core.pipeline.engine.backtest import (
                Backtest as BacktestAgent,
            )

            agent = BacktestAgent()
        else:
            from imprint._core.pipeline.engine.live import Live as LiveAgent

            agent = LiveAgent()

        agent.run()
