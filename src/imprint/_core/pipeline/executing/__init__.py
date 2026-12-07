from imprint._core.manager import NodeManager
from imprint._core.pipeline.executing.router import ExecutingRouter
from imprint._core.pipeline.executing.strategy import ExecutionEngine

__all__ = [
    "ExecutionEngine",
    "run_executing",
]


def run_executing(manager: NodeManager) -> None:
    with manager:
        router: ExecutingRouter = ExecutingRouter(manager=manager)
        router.run()
