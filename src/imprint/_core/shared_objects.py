from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from queue import Empty, SimpleQueue
from threading import Event
from types import GenericAlias
from typing import Any, final

from msgspec import Struct

import imprint._core.configs as cfg
from imprint._core.footprint.models.base import BarsHeadersArray
from imprint._core.utils.base import EquityHistoryArray, OrdersHistoryArray

WAKE = object()

RUN = object()
STOP = object()
RESET = object()
COMPLETE = object()
CLOSE_CORE = object()
EXIT = object()
ERROR = object()
DATA_PREPARED = object()


def _drain_q(q: SimpleQueue[Any]) -> None:
    try:
        while True:
            q.get_nowait()
    except Empty:
        pass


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


@final
@dataclass(slots=True)
class Configs:
    setup: cfg.Setup = field(init=False)
    account: cfg.Account = field(init=False)
    connector: cfg.Connector = field(init=False)
    risk_management: cfg.RiskManagement = field(init=False)
    coin: cfg.Coin = field(init=False)
    footprint: cfg.Footprint = field(init=False)

    _configs: list[list[cfg.Configuration]] = field(init=False)
    _count_configs: int = field(default=0, init=False)
    _configs_idx: int = field(default=0, init=False)

    @final
    def change_configs(self) -> None:
        """Replace attributes annotated with Configuration subclasses with the next config set."""
        if not hasattr(self, "_count_configs"):
            self._count_configs = len(self._configs)

        self.__bind_objs_with_attributes(self.__get_configs())

    @final
    def __get_configs(self) -> list[cfg.Configuration]:
        """Return the next configuration sequence in order."""
        configs: list[cfg.Configuration] = self._configs[self._configs_idx]
        self._configs_idx += 1
        return configs

    @final
    def __bind_objs_with_attributes(self, objs: Sequence[object]) -> None:
        """Bind list objects to attributes whose type matches their instance class.

        Generic attributes are skipped.
        """
        for obj in objs:
            for attr_name, attr_type in Configs.__annotations__.items():
                if issubclass(attr_type.__class__, GenericAlias):
                    continue

                if isinstance(obj, attr_type):
                    setattr(self, attr_name, obj)
                    break


configs: Configs = Configs()


@final
@dataclass(slots=True)
class SharedObjects:
    # Host
    host_q: SimpleQueue[tuple[int, object]] = field(default_factory=SimpleQueue)

    # Streaming
    stream_task_dq: deque[object] = field(default_factory=deque)
    stream_q: SimpleQueue[object] = field(default_factory=SimpleQueue)

    # Engine
    engine_task_dq: deque[object] = field(default_factory=deque)
    engine_gap_dq: deque[bytes] = field(default_factory=deque)
    engine_q: SimpleQueue[bytes | object] = field(default_factory=SimpleQueue)

    # Executing
    exec_task_dq: deque[object] = field(default_factory=deque)
    exec_signal_dq: deque[Signal] = field(default_factory=deque)
    exec_user_data_dq: deque[GetOrder | Balance] = field(default_factory=deque)
    exec_order_dq: deque[PutOrder] = field(default_factory=deque)
    exec_q: SimpleQueue[object] = field(default_factory=SimpleQueue)

    # Telemetry
    tel_bars_dq: deque[BarsHeadersArray] = field(default_factory=deque)
    tel_orders_dq: deque[OrdersHistoryArray] = field(default_factory=deque)
    tel_equity_dq: deque[EquityHistoryArray] = field(default_factory=deque)
    tel_meta_dq: deque[Any] = field(default_factory=deque)
    tel_dump_dq: deque[str] = field(default_factory=deque)
    tel_ctrl_dq: deque[object] = field(default_factory=deque)
    tel_q: SimpleQueue[object] = field(default_factory=SimpleQueue)

    # General Event (STOP/RUN)
    run_event: Event = field(default_factory=Event)

    def reset(self) -> None:
        self.run_event.clear()
        for q in (
            self.host_q,
            self.stream_q,
            self.engine_q,
            self.exec_q,
            self.tel_q,
        ):
            _drain_q(q)
        for dq in (
            self.stream_task_dq,
            self.engine_task_dq,
            self.engine_gap_dq,
            self.exec_task_dq,
            self.exec_user_data_dq,
            self.exec_order_dq,
            self.exec_signal_dq,
            self.tel_bars_dq,
            self.tel_orders_dq,
            self.tel_equity_dq,
            self.tel_meta_dq,
            self.tel_dump_dq,
            self.tel_ctrl_dq,
        ):
            dq.clear()


shared_objs: SharedObjects = SharedObjects()
