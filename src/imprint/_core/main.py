import os
from collections import deque
from dataclasses import dataclass, field
from queue import SimpleQueue
from threading import Thread
from types import FunctionType
from typing import final

from loguru import logger

import imprint._core.shared_objects as sho
from imprint._core.configs import Configuration
from imprint._core.constant import DIRS_LIST
from imprint._core.pipeline import run_engine, run_executing, run_streaming
from imprint._core.settings import ThreadsIDs

__all__ = ["run"]


@final
@dataclass(slots=True)
class HOST:
    threads: dict[int, Thread] = field(default_factory=dict, init=False)
    close_core: bool = field(default=False, init=False)

    def run(self) -> None:
        logger.debug("Init started.")
        try:
            self.check_dirs()
            logger.debug("Init completed")
            host_q_get = sho.shared_objs.host_q.get
            while True:
                if bool(len(self.threads)):
                    thread_id, sc = host_q_get()
                    self.check_threads_sc(thread_id, sc)
                    for k in self.threads:
                        self.thread_is_alive(k)

                    if self.close_core:
                        return
                else:
                    return

        except KeyboardInterrupt:
            pass
        finally:
            logger.info("Close the core.\n")

    def check_dirs(self) -> None:
        """Ensure required working directories (data, logs, dump) exist on local disk."""

        for dir in DIRS_LIST:
            os.makedirs(dir, exist_ok=True)

    def run_workers(self) -> None:
        tdata: list[tuple[FunctionType, int, str]] = self.get_threads_funcs()
        tids: list[int] = [i for f, i, n in tdata]
        self.general_event(False, tids)
        for tfunc, tid, tname in tdata:
            self.spawn_thread(tfunc, tid, tname)

    def get_threads_funcs(self) -> list[tuple[FunctionType, int, str]]:
        """Retrieve the mapping of worker target functions and their corresponding thread IDs and names."""
        funcs: list[tuple[FunctionType, int, str]] = []
        funcs.append(
            (run_streaming, ThreadsIDs.streaming, ThreadsIDs.streaming.name)
        )
        funcs.append((run_engine, ThreadsIDs.engine, ThreadsIDs.engine.name))
        if sho.configs.setup.with_execution:
            funcs.append(
                (run_executing, ThreadsIDs.executing, ThreadsIDs.executing.name)
            )

        return funcs

    def spawn_thread(self, func: FunctionType, id: int, name: str) -> None:
        """Spawn a daemon thread for the given worker function and arguments."""
        thread: Thread = Thread(target=func, name=name, daemon=True)
        thread.start()
        self.threads[id] = thread
        logger.success(f"Thread <{thread.name}>, started.")

    def check_threads_sc(self, thread_id: int, sc: object) -> None:
        if thread_id == ThreadsIDs.streaming:
            self.check_streaming(sc)

        if thread_id == ThreadsIDs.engine:
            self.check_engine(sc)

        if (
            sho.configs.setup.with_execution
            and thread_id == ThreadsIDs.executing
        ):
            self.check_executing(ThreadsIDs.executing)

    def check_streaming(self, sc: object) -> None:
        tid, tname = ThreadsIDs.streaming, ThreadsIDs.streaming.name
        base_q = sho.shared_objs.stream_q
        task_dq = sho.shared_objs.stream_task_dq

        self.base_action(sc, tid, tname, base_q, task_dq)

        if sc is sho.DATA_PREPARED:
            task_dq.append(sho.COMPLETE)
            base_q.put(sho.WAKE)
            logger.success(f"{tname} | Trades data, prepared.")

    def check_engine(self, sc: object) -> None:
        tid, tname = ThreadsIDs.engine, ThreadsIDs.engine.name
        base_q = sho.shared_objs.engine_q
        task_dq = sho.shared_objs.engine_task_dq

        self.base_action(sc, tid, tname, base_q, task_dq)

    def check_executing(self, sc: object) -> None:
        tid, tname = ThreadsIDs.executing, ThreadsIDs.executing.name
        base_q = sho.shared_objs.engine_q
        task_dq = sho.shared_objs.engine_task_dq

        self.base_action(sc, tid, tname, base_q, task_dq)

    def base_action(
        self,
        sc: object,
        tid: int,
        tname: str,
        base_q: SimpleQueue,
        task_dq: deque[object],
    ) -> None:
        """Execute basic state resolutions and system signaling for shared status codes."""

        if sc is sho.STOP:
            task_dq.append(sho.RUN)
            base_q.put(sho.WAKE)

            if self.threades_have_task_sc(sho.RUN):
                self.general_event(True)

            logger.debug(f"{tname} | STOP")

        if sc is sho.RUN:
            logger.debug(f"{tname} | RUN")

        if sc is sho.CLOSE_CORE:
            logger.debug(f"{tname} | CLOSE CORE")
            self.close_core = True

        if sc is sho.ERROR:
            logger.error(f"{tname} | ERROR more info in 'exc_dump'")
            self.close_core = True

        if sc is sho.EXIT:
            self.threads.pop(tid)
            logger.success(f"{tname} | EXIT")

        if sc is sho.COMPLETE:
            if sho.configs._configs_idx == sho.configs._count_configs:
                task_dq.append(sho.EXIT)
                base_q.put(sho.WAKE)
            else:
                self.general_event(False)
                task_dq.append(sho.RESET)
                base_q.put(sho.WAKE)

            logger.debug(f"{tname} | COMPLETE")

        if sc is sho.RESET:
            task_dq.append(sho.RUN)
            base_q.put(sho.WAKE)

            logger.debug(f"{tname} | RESET & STOP")
            if self.threades_have_task_sc(sho.RUN):
                sho.configs.change_configs()
                self.general_event(True)
                logger.debug("HOST | RESET\n")

    def thread_is_alive(self, tid: int) -> None:
        """Verify process vitality and switch the shutdown flag if dead."""
        if self.threads.get(tid) and not self.threads[tid].is_alive():
            self.close_core = True

    def general_event(self, run: bool, tids: list[int] | None = None) -> None:
        """Set or clear general synchronization event across worker tasks.

        If run is false and threads ids is provided, sets STOP status code.
        """
        event = sho.shared_objs.run_event
        if run:
            if not event.is_set():
                event.set()
        else:
            if event.is_set():
                event.clear()

            if tids:
                for tid in tids:
                    if tid == ThreadsIDs.streaming:
                        sho.shared_objs.stream_task_dq.append(sho.STOP)
                        sho.shared_objs.stream_q.put(sho.WAKE)
                    if tid == ThreadsIDs.engine:
                        sho.shared_objs.engine_task_dq.append(sho.STOP)
                        sho.shared_objs.engine_q.put(sho.WAKE)
                    if (
                        sho.configs.setup.with_execution
                        and tid == ThreadsIDs.executing
                    ):
                        sho.shared_objs.exec_task_dq.append(sho.STOP)
                        sho.shared_objs.exec_q.put(sho.WAKE)


def run(configs: list[list[Configuration]]) -> None:
    sho.configs._configs = configs
    sho.configs.change_configs()
    HOST().run()
