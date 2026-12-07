import asyncio
from dataclasses import dataclass, field
from queue import SimpleQueue
from typing import Any, final, override

from loguru import logger
from websockets import ClientConnection

import imprint._core.constant as c
from imprint._core.pipeline.streaming.live.base import Base
from imprint._core.shared_objects import PutOrder, shared_objs
from imprint._core.utils import OrderEncoder


@final
@dataclass(slots=True)
class OrderStream(Base):
    """Manages outbound order placement and cancellation requests via WebSocket connection.

    Attributes
    ----------
    price_mult : int
        Multiplier applied to convert float prices into normalized fixed-point integers.
    price_prec : int
        Decimal precision places for rounding prices.
    qty_prec : int
        Decimal precision places for rounding quantities.
    qty_mult : int
        Multiplier applied to convert float quantities into normalized fixed-point integers.
    encoder : OrderEncoder[Any]
        Exchange-specific protocol encoder formatting order payloads.
    loop : asyncio.AbstractEventLoop
        Active asynchronous event loop.
    """

    order_q: SimpleQueue[PutOrder] = field(init=False)
    price_mult: int = field(init=False)
    price_prec: int = field(init=False)
    qty_prec: int = field(init=False)
    qty_mult: int = field(init=False)

    encoder: OrderEncoder[Any] = field(init=False)
    loop: asyncio.AbstractEventLoop = field(init=False)

    def __post_init__(self) -> None:
        """Initialize coin precision parameters, order encoder, and event loop references."""
        self.order_q = shared_objs.order_q

        self.price_mult = self.manager.cfgCoin.price_mult
        self.price_prec = self.manager.cfgCoin.price_prec
        self.qty_mult = self.manager.cfgCoin.qty_mult
        self.qty_prec = self.manager.cfgCoin.qty_prec

        encoder_type: type[OrderEncoder[Any]] = (
            self.manager.cfgSetup.order_encoder
        )
        logger.info(f"{encoder_type.__name__} used as {OrderEncoder.__name__}")
        self.encoder = encoder_type(
            symbol=self.manager.cfgCoin.symbol, rest=self.rest
        )

        self.loop = asyncio.get_event_loop()

    @override
    async def on_pre_connect(self) -> None:
        """Perform preliminary asynchronous actions prior to establishing WebSocket connection."""

    @override
    async def on_connection(self, ws: ClientConnection) -> None:
        """Execute post-connection protocol initialization on the active WebSocket link.

        Parameters
        ----------
        ws : ClientConnection
            Active WebSocket client connection instance.
        """
        await self.encoder.on_connection(ws)

    @override
    async def in_connection(self, ws: ClientConnection) -> None:
        """Poll the order ring buffer and transmit encoded orders over the WebSocket link.

        Parameters
        ----------
        ws : ClientConnection
            Active WebSocket client connection instance.
        """
        data = self.order_q.get()
        payload: bytes = self.to_payload(data)
        await ws.send(payload, text=True)

    def to_payload(self, order: PutOrder) -> bytes:
        """Retrieve order parameters from the ring buffer and encode into wire format.

        Returns
        -------
        bytes
            Encoded binary or text payload representing the order request.
        """
        timestamp: int = order.timestamp
        order_param: int = order.param
        client_order_id: int = order.client_id
        nPrice: int = order.nPrice
        nQty: int = order.nQty

        is_long: bool = bool(order_param & c.OF_LONG)
        is_buy: bool = bool(order_param & c.OF_BUY)

        price: float = round(nPrice / self.price_mult, self.price_prec)
        qty: float = round(nQty / self.qty_mult, self.qty_prec)

        if order_param & c.OF_CANCEL:
            return self.encoder.encode_cancel_order(
                client_order_id=client_order_id
            )
        else:
            if (order_param & c.OF_MARKET) or (order_param & c.OF_LIMIT):
                return self.encoder.encode_new_order(
                    timestamp=timestamp,
                    client_order_id=client_order_id,
                    is_long=is_long,
                    is_buy=is_buy,
                    is_market=bool(order_param & c.OF_MARKET),
                    price=price,
                    qty=qty,
                )
            else:
                return self.encoder.encode_market_trigger_order(
                    timestamp=timestamp,
                    client_order_id=client_order_id,
                    is_long=is_long,
                    is_buy=is_buy,
                    price=price,
                    qty=qty,
                )
