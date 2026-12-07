from abc import ABC
from collections.abc import Sequence
from dataclasses import dataclass, field
from threading import Event, Lock, Semaphore
from types import GenericAlias
from typing import final

import imprint._core.configs as cfg
from imprint._core.settings import StatusCodes
from imprint._core.utils.exc_dumper import DumpException


@dataclass(slots=True)
class Base(ABC):
    _status_buf: memoryview
    _sc_sem: Semaphore
    _status_lock: Lock
    _general_event: Event
    _configs: list[list[cfg.Configuration]]

    cfgSetup: cfg.Setup = field(init=False)
    cfgAccount: cfg.Account = field(init=False)
    cfgConnector: cfg.Connector = field(init=False)
    cfgRiskManagement: cfg.RiskManagement = field(init=False)
    cfgCoin: cfg.Coin = field(init=False)
    cfgFootprint: cfg.Footprint = field(init=False)

    _count_configs: int = field(default=0, init=False)
    _config_idx: int = field(default=0, init=False)
    _dumper: DumpException = field(
        default_factory=lambda: DumpException(), init=False
    )

    @final
    def __post_init__(self) -> None:
        self._count_configs = len(self._configs)
        self.__bind_objs_with_attributes(self.__get_configs())
        self._post_init()

    def _post_init(self) -> None: ...

    @final
    def __bind_objs_with_attributes(self, objs: Sequence[object]) -> None:
        """Bind list objects to attributes whose type matches their instance class.

        Generic attributes are skipped.
        """
        for obj in objs:
            for attr_name, attr_type in Base.__annotations__.items():
                if issubclass(attr_type.__class__, GenericAlias):
                    continue

                if isinstance(obj, attr_type):
                    setattr(self, attr_name, obj)
                    break

    @final
    def __get_configs(self) -> list[cfg.Configuration]:
        """Return the next configuration sequence in order."""
        configs = self._configs[self._config_idx]
        self._config_idx += 1
        return configs

    @final
    def __enter__(self) -> None: ...

    @final
    def __exit__(self, *args: object) -> None:
        self._dumper.dump_exception()
        self._child_exit_action()

    def _child_exit_action(self) -> None: ...

    @final
    def _change_configs(self) -> None:
        """Replace attributes annotated with Configuration subclasses with the next config set."""
        configs: list[cfg.Configuration] = self.__get_configs()
        self.__bind_objs_with_attributes(configs)

    @final
    def _get_sc(self, thread_id: int) -> int:
        return self._status_buf[thread_id]

    @final
    def _set_sc(self, thread_id: int, code: StatusCodes | int) -> None:
        with self._status_lock:
            self._status_buf[thread_id] |= code

    @final
    def _clear_sc(self, thread_id: int, code: StatusCodes | int) -> None:
        with self._status_lock:
            self._status_buf[thread_id] &= ~(code)
