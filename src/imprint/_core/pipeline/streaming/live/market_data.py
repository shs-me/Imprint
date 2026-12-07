import asyncio
from dataclasses import dataclass, field
from queue import SimpleQueue
from typing import final, override

from loguru import logger
from websockets import ClientConnection

from imprint._core.pipeline.streaming.live.base import Base
from imprint._core.shared_objects import shared_objs


@final
@dataclass(slots=True)
class MarketDataStream(Base):
    """Streaming market data processor managing order book updates and gap recovery.

    Attributes
    ----------
    have_gap : memoryview
        Single-element shared memory boolean flag indicating whether a sequence
        gap has been detected.
    first_gap_id : memoryview
        Single-element shared memory 64-bit integer specifying the starting trade
        ID of the missing sequence.
    last_gap_id : memoryview
        Single-element shared memory 64-bit integer specifying the ending trade
        ID of the missing sequence.
    gap_task : asyncio.Task[None] | None
        Background asynchronous task responsible for monitoring and recovering
        sequence gaps.
    sem : asyncio.Semaphore
        Concurrency limiter restricting simultaneous REST gap recovery requests
        to a maximum of 5.
    """

    trades_q: SimpleQueue[bytes] = field(init=False)
    have_gap: memoryview = field(init=False)
    first_gap_id: memoryview = field(init=False)
    last_gap_id: memoryview = field(init=False)

    sem: asyncio.Semaphore | None = field(default=None, init=False)
    gap_task: asyncio.Task[None] | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        """Initialize shared memory views and base configuration."""
        self.trades_q = shared_objs.trades_q
        self.have_gap = shared_objs.have_gap
        self.first_gap_id = shared_objs.gap_first_id
        self.last_gap_id = shared_objs.gap_last_id

    @override
    async def on_pre_connect(self) -> None:
        """Spawn the gap monitoring background task prior to establishing connection."""
        if self.gap_task is None:
            self.gap_task = asyncio.create_task(self.monitor_gap())

    @override
    async def on_connection(self, ws: ClientConnection) -> None: ...

    @override
    async def in_connection(self, ws: ClientConnection) -> None:
        """Receive incoming WebSocket frames and write them to the ring buf

        Parameters
        ----------
        ws : ClientConnection
            Active WebSocket connection instance.
        """
        raw_data: bytes = await ws.recv(decode=False)
        self.trades_q.put(raw_data)

    async def monitor_gap(self) -> None:
        """Monitor shared memory for sequence gaps and fetch missing trades via REST."""
        try:
            if self.sem is None:
                self.sem = asyncio.Semaphore(5)

            while True:
                try:
                    while not self.have_gap[0]:
                        await asyncio.sleep(0.01)

                    first_id: int = self.first_gap_id[0]
                    last_id: int = self.last_gap_id[0]

                    if (last_id - first_id) <= 1000:
                        await self.gap_request(first_id, last_id, self.sem)
                    else:
                        async with asyncio.TaskGroup() as tg:
                            curr_first = first_id
                            while curr_first < last_id:
                                curr_last = min(curr_first + 1000, last_id)
                                tg.create_task(
                                    self.gap_request(
                                        curr_first, curr_last, self.sem
                                    )
                                )
                                curr_first = curr_last

                    self.have_gap[0] = 0

                finally:
                    ...

        except Exception as e:
            self.manager.dump_exc(True)
            logger.error(f"{self.stream} Gap request failed: {e}")
        finally:
            self.gap_task = None

    async def gap_request(
        self, first_id: int, last_id: int, sem: asyncio.Semaphore
    ) -> None:
        """Fetch missing aggregate trades within a trade ID range and populate the ring buffer.

        Parameters
        ----------
        first_id : int
            Starting trade identifier of the gap range (inclusive).
        last_id : int
            Ending trade identifier of the gap range (inclusive).
        sem : asyncio.Semaphore
            Concurrency semaphore to rate-limit REST requests.
        """
        async with sem:
            raw_data: bytes = await self.rest.get_agg_trades(first_id, last_id)

        self.trades_q.put(raw_data)
