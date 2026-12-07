from imprint._core.manager import NodeManager
from imprint._core.pipeline.engine.router import EngineRouter

__all__ = ["run_engine"]


def run_engine(manager: NodeManager) -> None:
    with manager:
        router: EngineRouter = EngineRouter(manager=manager)
        router.run()
