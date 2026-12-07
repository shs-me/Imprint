from imprint._core.manager import NodeManager
from imprint._core.pipeline.streaming.router import StreamingRouter

__all__ = ["run_streaming"]


def run_streaming(manager: NodeManager) -> None:
    with manager:
        router: StreamingRouter = StreamingRouter(manager=manager)
        router.run()
