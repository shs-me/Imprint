from imprint._core.pipeline.streaming.router import StreamingRouter

__all__ = ["run_streaming"]


def run_streaming() -> None:
    router: StreamingRouter = StreamingRouter()
    router.run()
