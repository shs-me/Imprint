import asyncio
from asyncio import Task
from dataclasses import dataclass, field
from typing import final

from loguru import logger

import imprint._core.shared_objects as sho
from imprint._core.pipeline.streaming.live.market_data import MarketDataStream
from imprint._core.pipeline.streaming.live.order import OrderStream
from imprint._core.pipeline.streaming.live.user_data import UserDataStream
from imprint._core.settings import ThreadsIDs
from imprint._core.utils.base_adapters import ExchangeREST


@final
@dataclass(slots=True)
class Controller:
    """Supervises and manages live streaming pipeline components and their lifecycle.

    Coordinates the market data stream, user data stream, order execution stream,
    and REST client interactions based on process signals and configuration setups.

    Attributes
    ----------
    market_data_stream : MarketData
        Stream handler consuming public market data feeds.
    user_data_stream : UserData
        Stream handler consuming authenticated user account and execution events.
    order_stream : Order
        Stream handler transmitting order payloads to the exchange.
    rest : ExchangeREST
        REST client instance initialized for exchange-specific HTTP requests.
    """

    rest: ExchangeREST = field(init=False)
    market_data_stream: MarketDataStream = field(init=False)
    user_data_stream: UserDataStream = field(init=False)
    order_stream: OrderStream = field(init=False)

    def __post_init__(self) -> None:
        """Initialize streaming modules, REST client, and configuration bindings."""
        rest_type: type[ExchangeREST] = sho.configs.setup.exchange_rest
        logger.info(f"{rest_type.__name__} used as {ExchangeREST.__name__}")

        cfgConnector = sho.configs.connector
        self.rest = rest_type(symbol=sho.configs.coin.symbol)
        self.rest.base_url = cfgConnector.base_rest_url

        uri = cfgConnector.market_data_stream_url
        self.market_data_stream = MarketDataStream(self.rest, uri)
        uri = cfgConnector.user_data_stream_url
        self.user_data_stream = UserDataStream(self.rest, uri)
        uri = cfgConnector.order_stream_url
        self.order_stream = OrderStream(self.rest, uri)

    async def run_supervisor(self, streams: list[Task[None]]) -> None:
        """Monitor active stream tasks and process control exit or completion signals.

        Parameters
        ----------
        streams : list[Task[None]]
            Active asynchronous tasks corresponding to running data streams.
        """
        host_q_put = sho.shared_objs.host_q.put
        q_get = sho.shared_objs.stream_q.get
        task_dq = sho.shared_objs.stream_task_dq
        #  - - -
        while True:
            q_get()
            while task_dq:
                task = task_dq.popleft()
                if task is sho.EXIT:
                    host_q_put((ThreadsIDs.streaming, sho.EXIT))
                    return

                if task is sho.COMPLETE:
                    host_q_put((ThreadsIDs.streaming, sho.COMPLETE))
                    return

                if task is sho.RESET:
                    ...

                if task is sho.STOP:
                    host_q_put((ThreadsIDs.executing, sho.STOP))
                    sho.shared_objs.run_event.wait()
                    host_q_put((ThreadsIDs.executing, sho.RUN))

            for stream in streams:
                if stream.done():
                    return

            await asyncio.sleep(0.1)

    async def run_streams(self) -> None:
        """Execute concurrent data streams and supervise their lifecycle within a TaskGroup."""
        async with asyncio.TaskGroup() as tg:
            streams: list[Task[None]] = [
                tg.create_task(self.market_data_stream.run())
            ]
            if sho.configs.setup.with_execution:
                streams.append(tg.create_task(self.user_data_stream.run()))
                streams.append(tg.create_task(self.order_stream.run()))

            supervisor: Task[None] = tg.create_task(
                self.run_supervisor(streams)
            )
            await supervisor
