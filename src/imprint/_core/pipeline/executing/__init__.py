from imprint._core.pipeline.executing.router import ExecutingRouter
from imprint._core.pipeline.executing.strategy import ExecutionEngine

__all__ = [
    "ExecutionEngine",
    "run_executing",
]


def run_executing() -> None:
    router: ExecutingRouter = ExecutingRouter()
    router.run()
