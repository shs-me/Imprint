"""Main process manager tracking worker process health and orchestrating tasks.

This module provides the central Host orchestrator manager that runs a supervision loop,
interprets incoming status codes, manages logs across worker streams, and coordinates graceful shutdowns.
"""

from dataclasses import dataclass, field
from typing import final

from loguru import logger

from imprint._core.manager.base import Base
from imprint._core.settings import StatusCodes as scs
from imprint._core.settings import ThreadsIDs
from imprint._core.types import ThreadData


@final
@dataclass(slots=True)
class HostManager(Base):
    """Supervise worker process health and handle process status codes."""

    threads: dict[int, ThreadData]

    close_core: bool = field(default=False, init=False)

    def monitoring(self) -> None:
        """Run supervisor loop waiting on process semaphores and handling status code events."""
        while True:
            if bool(len(self.threads)):
                self._sc_sem.acquire(timeout=30)
                self.check_threads()
                if self.close_core:
                    return
            else:
                return

    def check_threads(self) -> None:
        """Examine status buffers for each monitored worker and handle outstanding code changes."""
        if self._get_sc(ThreadsIDs.streaming):
            self.check_streaming(ThreadsIDs.streaming)

        if self._get_sc(ThreadsIDs.engine):
            self.check_engine(ThreadsIDs.engine)

        if self.cfgSetup.with_execution and self._get_sc(ThreadsIDs.executing):
            self.check_executing(ThreadsIDs.executing)

        for thread_id in self.threads:
            self.thread_is_alive(thread_id)

    def check_streaming(self, key: int) -> None:
        if (thread_data := self.base_action(key)) is None:
            return

        thread_id, thread_name, thread_task_id, sc = thread_data

        if sc & scs.DATA_PREPARED:
            self.set_task_sc(scs.COMPLETE)
            self._clear_sc(thread_id, scs.DATA_PREPARED)
            logger.success("STREAMING | Data trades, prepared")

        self.thread_is_alive(thread_id)

    def check_engine(self, key: int) -> None:
        if (thread_data := self.base_action(key)) is None:
            return

        thread_id, thread_name, thread_task_id, sc = thread_data

        self.thread_is_alive(thread_id)

    def check_executing(self, key: int) -> None:
        if (thread_data := self.base_action(key)) is None:
            return

        thread_id, thread_name, thread_task_id, sc = thread_data

        self.thread_is_alive(thread_id)

    def base_action(self, key: int) -> tuple[int, str, int, int] | None:
        if not (thread_data := self.threads.get(key)):
            return

        thread_id: int = thread_data["id"]
        thread_name: str = thread_data["name"]
        thread_task_id: int = thread_data["task_id"]
        sc: int = self._get_sc(thread_id)

        self.action_for_base_sc(sc, thread_id, thread_name, thread_task_id)
        return thread_id, thread_name, thread_task_id, sc

    def action_for_base_sc(
        self, sc: int, thread_id: int, thread_name: str, thread_task_id: int
    ) -> None:
        """Execute basic state resolutions and system signaling for shared status codes."""

        if sc & scs.STOP:
            self.set_task_sc(scs.RUN, thread_task_id)
            if self.threades_have_task_sc(scs.RUN):
                self.general_event(True)

            self._clear_sc(thread_id, scs.STOP)
            logger.debug(f"{thread_name} | STOP")

        if sc & scs.RUN:
            self._clear_sc(thread_id, scs.RUN)
            logger.debug(f"{thread_name} | RUN")

        if sc & scs.CLOSE_CORE:
            self._clear_sc(thread_id, scs.CLOSE_CORE)
            logger.debug(f"{thread_name} | CLOSE CORE")
            self.close_core = True

        if sc & scs.ERROR:
            self._clear_sc(thread_id, scs.ERROR)
            logger.error(f"{thread_name} | ERROR more info in 'exc_dump'")
            self.close_core = True

        if sc & scs.EXIT:
            self._clear_sc(thread_id, scs.EXIT)
            self.threads.pop(thread_id)
            logger.success(f"{thread_name} | EXIT")

        if sc & scs.COMPLETE:
            if self._config_idx == self._count_configs:
                self.set_task_sc(scs.EXIT, thread_task_id)
            else:
                self.general_event(False)
                self.set_task_sc(scs.RESET, thread_task_id)

            self._clear_sc(thread_id, scs.COMPLETE)
            logger.debug(f"{thread_name} | COMPLETE")

        if sc & scs.RESET:
            self.set_task_sc(scs.RUN, thread_task_id)
            self._clear_sc(thread_id, scs.RESET)
            logger.debug(f"{thread_name} | RESET & STOP")
            if self.threades_have_task_sc(scs.RUN):
                self._change_configs()
                self.general_event(True)
                logger.debug("HOST | RESET\n")

    def threades_have_task_sc(self, sc: int) -> bool:
        return all(
            (self._get_sc(v["task_id"]) & sc) for v in self.threads.values()
        )

    def set_task_sc(self, code: scs, thread_task_id: int | None = None) -> None:
        """Dispatch task status code to specified task slot or all active threades.

        If thread_task_id is None, targets all active threades.
        """
        for v in self.threads.values():
            if (v["task_id"] == thread_task_id) or (thread_task_id is None):
                self._set_sc(v["task_id"], code)

    def thread_is_alive(self, thread_id: int) -> None:
        """Verify process vitality and switch the shutdown flag if dead."""
        if (
            self.threads.get(thread_id)
            and not self.threads[thread_id]["thread"].is_alive()
        ):
            self.close_core = True

    def general_event(
        self, run: bool, thread_task_ids: list[int] | None = None
    ) -> None:
        """Set or clear general synchronization event across worker tasks.

        If run is false and thread_task_ids is provided, sets STOP status code.
        """
        if run:
            if not self._general_event.is_set():
                self._general_event.set()
        else:
            if self._general_event.is_set():
                self._general_event.clear()

            if thread_task_ids:
                [
                    self._set_sc(thread_task_id, scs.STOP)
                    for thread_task_id in thread_task_ids
                ]
