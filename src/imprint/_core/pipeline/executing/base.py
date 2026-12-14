from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import final

from loguru import logger

import imprint._core.constant as c
import imprint._core.shared_objects as sho
from imprint._core.account import Account
from imprint._core.pipeline.executing.strategy import ExecutionEngine
from imprint._core.settings import PositionFSM, ThreadsIDs
from imprint._core.types import ExecutionProtocol


@dataclass(slots=True)
class Base(ABC):
    """Executes pipeline steps, managing node signals, user data buffers, and order flows."""

    strategy: ExecutionProtocol = field(init=False)
    trade_read_time: memoryview = field(init=False)
    account: Account = field(init=False)

    readed_timestamp: int = field(default=0, init=False)
    count_open_positions: memoryview = field(
        default_factory=lambda: memoryview(bytearray(8)).cast("q"), init=False
    )

    def __post_init__(self) -> None:
        self.account = Account()
        strategy_type: type[ExecutionEngine] = sho.configs.setup.execution
        self.strategy = strategy_type(
            is_backtesting=sho.configs.setup.is_backtesting,
            count_open_positions=self.count_open_positions,
            account=self.account,
            send_order=self.send_order,
        )
        logger.info(
            f"{self.strategy.__class__.__name__} used as {ExecutionEngine.__name__}"
        )

    @final
    def run(self) -> None:
        host_q_put = sho.shared_objs.host_q.put
        q_get = sho.shared_objs.exec_q.get
        task_dq = sho.shared_objs.exec_task_dq
        signal_dq = sho.shared_objs.exec_signal_dq
        user_data_dq = sho.shared_objs.exec_user_data_dq
        while True:
            q_get()
            while task_dq:
                task = task_dq.popleft()
                if task is sho.EXIT:
                    host_q_put((ThreadsIDs.executing, sho.EXIT))
                    return

                if task is sho.COMPLETE:
                    self.__final_actions()
                    continue

                if task is sho.RESET:
                    self.reset()

                if task is sho.STOP:
                    host_q_put((ThreadsIDs.executing, sho.STOP))
                    sho.shared_objs.run_event.wait()
                    host_q_put((ThreadsIDs.executing, sho.RUN))

            while signal_dq:
                self.__handle_signal(signal_dq.popleft())

            while user_data_dq:
                self._handle_user_data()

    def reset(self) -> None:
        self.readed_timestamp, self.count_open_positions[0] = 0, 0
        self.account.reset()
        self.strategy.reset()

    @final
    def __complete(self) -> bool:
        return (self.__engine_complete[0] == 1) and self.exec_q.empty()

    @final
    def __final_actions(self) -> None:
        """Execute final cleanup actions upon completion."""
        self.post_final_action()

    @abstractmethod
    def post_final_action(self) -> None:
        """Execute subclass-specific actions upon pipeline completion."""

    @final
    def __handle_signal(self, signal: sho.Signal) -> None:
        self._handle_user_data()
        self.pre_execute_signal_action(signal.timestamp)
        self._handle_user_data()
        if self.account.lossNbalanceSafeLimit:
            if self.account.lockedNbalanceSafeLimit:
                if (
                    nominalNqty := self.account.nominalEntryNqtyWithLeverage
                ) is not None:
                    if (
                        (
                            signal.timestamp
                            + self.account.time_for_expired_signal
                        )
                        <= self.readed_timestamp
                    ) or self.account.is_averaging(signal.order_param):
                        return

                    nQty: int = self.account.entryNqtyWithLeverage(
                        signal.nPrice, nominalNqty
                    )
                    self.strategy.on_signal(
                        signal_id=signal.id,
                        time_get_signal=signal.timestamp,
                        order_param=signal.order_param,
                        nPrice=signal.nPrice,
                        nQty=nQty,
                        tp_dev=signal.tp_dev,
                        sl_dev=signal.sl_dev,
                    )
                else:
                    logger.warning(
                        "EXECUTING | Nominal quantity <= minimal order size"
                    )
                    sho.shared_objs.host_q.put(
                        (ThreadsIDs.executing, sho.CLOSE_CORE)
                    )
            else:
                pass
        else:
            self.post_final_action()
            logger.warning("EXECUTING | Balance >= max loss limit")
            sho.shared_objs.host_q.put((ThreadsIDs.executing, sho.CLOSE_CORE))

    @abstractmethod
    def pre_execute_signal_action(self, time_get_signal: int) -> None:
        """Execute subclass-specific logic prior to signal processing."""

    @final
    def _handle_user_data(self) -> None:
        dq = sho.shared_objs.exec_user_data_dq
        while dq:
            self.preppare_user_data(dq.popleft())

    @abstractmethod
    def preppare_user_data(
        self, user_data: sho.Balance | sho.GetOrder
    ) -> None: ...

    @final
    def on_order_update(
        self,
        timestamp: int,
        order_param: int,
        order_id: int,
        client_order_id: int,
        nPrice: int,
        nQty: int,
        nCommission: int,
    ) -> None:
        """Handle incoming order update events and update position FSM states."""
        is_long: bool = bool(order_param & c.OF_LONG)
        is_buy: bool = bool(order_param & c.OF_BUY)
        is_open: bool = (is_long and is_buy) or (not is_long and not is_buy)
        if bool(order_param & c.OF_FILLED):
            if is_open:
                if is_long:
                    self.account.long = PositionFSM.OPEN
                else:
                    self.account.short = PositionFSM.OPEN

                self.count_open_positions[0] += 1
            else:
                if is_long:
                    self.account.long = PositionFSM.CLOSE
                else:
                    self.account.short = PositionFSM.CLOSE

            self.strategy.on_filled_order(
                timestamp=timestamp,
                is_long=is_long,
                is_buy=is_buy,
                order_id=order_id,
                client_order_id=client_order_id,
                nPrice=nPrice,
                nQty=nQty,
                nCommission=nCommission,
            )

        elif bool(order_param & c.OF_CANCELED):
            if is_open:
                if is_long:
                    self.account.long = PositionFSM.EMPTY
                else:
                    self.account.short = PositionFSM.EMPTY

            self.strategy.on_canceled_order(
                timestamp=timestamp,
                is_long=is_long,
                is_buy=is_buy,
                order_id=order_id,
                client_order_id=client_order_id,
                nPrice=nPrice,
                nQty=nQty,
                nCommission=nCommission,
            )

    @final
    def on_balance_update(
        self, nBalance: int, lockedNbalance: int, availableNbalance: int
    ) -> None:
        """Update account balance and locked/available balance metrics."""
        self.account.nBalance[0] = nBalance
        self.account.lockedNbalance[0] = lockedNbalance
        self.account.availableNbalance[0] = availableNbalance

    def send_order(
        self,
        timestamp: int,
        order_param: int,
        client_order_id: int,
        nPrice: int,
        nQty: int,
    ) -> None:
        """Publish a new order instruction to the order stream."""
        sho.shared_objs.exec_order_dq.append(
            sho.PutOrder(
                timestamp=timestamp,
                param=order_param,
                client_id=client_order_id,
                nPrice=nPrice,
                nQty=nQty,
            )
        )

        if order_param & c.OF_NEW:
            is_long: int = order_param & c.OF_LONG
            is_buy: int = order_param & c.OF_BUY
            if (is_long and is_buy) or (not is_long and not is_buy):
                if is_long:
                    self.account.long = PositionFSM.PENDING
                else:
                    self.account.short = PositionFSM.PENDING
