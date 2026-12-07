from dataclasses import dataclass, field
from queue import SimpleQueue

from msgspec import Struct

from src.imprint._core.utils.base import TradesArray


class Signal(Struct):
    id: int
    nPrice: int
    timestamp: int
    order_param: int
    tp_dev: int
    sl_dev: int


class Balance(Struct):
    nBalance: int = 0
    lockedNbalance: int = 0
    availableNbalance: int = 0


class GetOrder(Struct):
    timestamp: int = 0
    order_param: int = 0
    order_id: int = 0
    client_order_id: int = 0
    nPrice: int = 0
    nQty: int = 0
    nCommission: int = 0


class PutOrder(Struct):
    timestamp: int
    param: int
    client_id: int
    nPrice: int
    nQty: int


@dataclass(slots=True)
class SharedObjects:
    # Streaming > Engine
    trades_arr: TradesArray = field(init=False)
    trades_q: SimpleQueue[bytes] = field(
        default_factory=lambda: SimpleQueue(), init=False
    )
    # Streaming == Engine
    have_gap: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    gap_first_id: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    gap_last_id: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )
    # Streaming < Executing
    order_q: SimpleQueue[PutOrder] = field(
        default_factory=lambda: SimpleQueue(), init=False
    )
    # Streaming & Engine > Executing
    exec_q: SimpleQueue[Signal | Balance | GetOrder] = field(
        default_factory=lambda: SimpleQueue(), init=False
    )
    # Engine > Executing
    engine_complete: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )


shared_objs: SharedObjects = SharedObjects()
