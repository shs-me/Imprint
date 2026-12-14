import asyncio
from dataclasses import dataclass, field
from typing import Any, final, override

from loguru import logger
from websockets import ClientConnection

import imprint._core.shared_objects as sho
from imprint._core.pipeline.streaming.live.base import Base
from imprint._core.utils import UserStreamDecoder


@final
@dataclass(slots=True)
class UserDataStream(Base):
    """Consumes authenticated user data and execution streams via WebSocket.

    Attributes
    ----------
    decoder : UserStreamDecoder[Any, Any]
        Exchange-specific user stream decoder instance.
    base_uri : str
        Base WebSocket Uniform Resource Identifier for the user data stream.
    keep_task : asyncio.Task[None] | None
        Background task maintaining session keepalive or heartbeat pulses.
    """

    decoder: UserStreamDecoder[Any, Any] = field(init=False)
    base_uri: str = field(init=False)
    keep_task: asyncio.Task[None] | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        """Initialize the user stream decoder module with coin and account scaling parameters."""
        decoder_type: type[UserStreamDecoder[Any, Any]] = (
            sho.configs.setup.user_stream_decoder
        )
        self.decoder = decoder_type(
            rest=self.rest,
            base_url=self.url,
            price_mult=sho.configs.coin.price_mult,
            qty_mult=sho.configs.coin.qty_mult,
            scale_mult=sho.configs.account.scale_mult,
        )
        logger.info(
            f"{decoder_type.__name__} used as {UserStreamDecoder.__name__}"
        )
        self.base_uri = self.url

    @override
    async def on_pre_connect(self) -> None:
        """Fetch connection tokens and negotiate endpoint URL before connecting."""
        self.url: str = await self.decoder.on_pre_connect()

    @override
    async def on_connection(self, ws: ClientConnection) -> None:
        """Execute post-connection actions for the authenticated user stream.

        Parameters
        ----------
        ws : ClientConnection
            Active WebSocket client connection instance.
        """
        await self.decoder.on_connection(ws)

    @override
    async def in_connection(self, ws: ClientConnection) -> None:
        """Receive binary messages from the user stream, decode, and store into the ring buffer.

        Parameters
        ----------
        ws : ClientConnection
            Active WebSocket client connection instance.
        """
        exec_q_put = sho.shared_objs.exec_q.put
        exec_user_data_dq_append = sho.shared_objs.exec_user_data_dq.append
        # - - -
        raw_data: bytes = await ws.recv(decode=False)
        for data in self.decoder.decode(raw_data):
            exec_user_data_dq_append(data)
            exec_q_put(sho.WAKE)
