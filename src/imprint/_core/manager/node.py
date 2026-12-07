"""Worker process IPC manager and signaling node.

Provides status reporting, ring-buffered logging, task-status bitmask
manipulation, exception dumps, and error decorator routines tailored for worker processes.
"""

import gc
import time
from dataclasses import dataclass, field
from typing import final, override

from imprint._core.manager.base import Base
from imprint._core.settings import StatusCodes as scs


@final
@dataclass(slots=True)
class NodeManager(Base):
    """Worker process manager.

    Responsible for communication with the main process, handling host tasks and
    sending process tasks to the host. Writes custom logs to the ring buffer
    for subsequent host logging. Inherits configuration and memory layout storage
    from the base manager.
    """

    _thread_id: int
    _thread_task_id: int

    __wait_main_task: bool = field(default=False, init=False)
    __ignore_ps: int = field(
        default=~(scs.RUN),
        init=False,
    )
    """Process status codes ignored by the manager."""

    __alowed_ts: int = field(
        default=(scs.RUN | scs.STOP | scs.RESET), init=False
    )
    """Host tasks handled by the manager."""

    def set_proc_sc(self, code: scs, wait_main_task: bool) -> None:
        self._set_sc(self._thread_id, code)
        self._sc_sem.release()
        if not self.__wait_main_task:
            self.__wait_main_task = wait_main_task

    def get_task_sc(self) -> int | None:
        """Check for unignored host or process task flags.

        If host tasks are absent but process tasks are present and main task
        waiting is enabled, waits in an infinite loop with 1ms timeouts until the
        host assigns a task.
        If host tasks are present, processes base tasks and returns the task flag
        (including processed tasks). Otherwise returns None.
        """
        sc = self._get_sc(self._thread_id)
        task_sc = self._get_sc(self._thread_task_id)
        if (task_sc != 0) or ((sc != 0) and (sc & self.__ignore_ps) != 0):
            return self.__check_base_task()

    def __check_base_task(self) -> int:
        """Return host task flags and handle base tasks:

        - RUN: Cleared directly.
        - STOP: Notifies successful stop via STOP, waits on Event, notifies RUN.
        - RESET: Updates configs, runs garbage collection, notifies RESET, waits on Event, notifies RUN.
        - GC_COLLECT: Runs garbage collection.

        Processed tasks are cleared from the returned task flag.
        If main task waiting is enabled, waits in an infinite loop with 1ms timeouts until the host assigns a task.
        """
        if self.__wait_main_task:
            while self._get_sc(self._thread_task_id) == 0:
                time.sleep(0.001)

            self.__wait_main_task = False

        task_sc: int = self._get_sc(self._thread_task_id)

        if task_sc & self.__alowed_ts:
            clear_task: int = 0

            if task_sc & scs.RUN:
                clear_task |= scs.RUN

            if task_sc & scs.STOP:
                self.set_proc_sc(scs.STOP, wait_main_task=False)
                self._general_event.wait()
                self.set_proc_sc(scs.RUN, wait_main_task=False)
                clear_task |= scs.STOP

            if task_sc & scs.RESET:
                self._change_configs()
                gc.collect()
                self.set_proc_sc(scs.RESET, wait_main_task=False)
                self._general_event.wait()
                self.set_proc_sc(scs.RUN, wait_main_task=False)
                clear_task |= scs.RESET

            if clear_task:
                self._clear_sc(self._thread_task_id, clear_task)

        return task_sc

    def close_core(self) -> None:
        self.set_proc_sc(scs.CLOSE_CORE, wait_main_task=True)

    def complete(self) -> None:
        """Notify the host of successful work completion (COMPLETE)."""
        self._clear_sc(self._thread_task_id, scs.COMPLETE)
        self.set_proc_sc(scs.COMPLETE, wait_main_task=True)

    def dump_exc(self, set_status_code_error: bool = False, /) -> None:
        """Serialize current system exception traceback and locals to disk."""
        self._dumper.dump_exception()
        if set_status_code_error:
            self.set_proc_sc(scs.ERROR, wait_main_task=set_status_code_error)

    @override
    def _child_exit_action(self) -> None:
        if self._dumper.exc_tb:
            self.set_proc_sc(scs.ERROR, wait_main_task=True)
