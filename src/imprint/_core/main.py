import os
from dataclasses import dataclass, field
from threading import Event, Lock, Semaphore, Thread
from types import FunctionType
from typing import Any, final

from loguru import logger

from imprint._core.configs import Configuration
from imprint._core.constant import DIRS_LIST
from imprint._core.manager import HostManager, NodeManager
from imprint._core.pipeline import run_engine, run_executing, run_streaming
from imprint._core.settings import ThreadsIDs
from imprint._core.types import ThreadData

__all__ = ["run_main"]


@final
@dataclass(slots=True)
class Main:
    configs: list[list[Configuration]]

    manager: HostManager = field(init=False)
    threads: dict[int, ThreadData] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self.manager = HostManager(
            _status_buf=memoryview(bytearray(8 * 20)).cast("q"),
            _sc_sem=Semaphore(),
            _status_lock=Lock(),
            _general_event=Event(),
            _configs=self.configs,
            threads=self.threads,
        )

    def run(self) -> None:
        logger.debug("Init started.")
        try:
            self.check_dirs()
            if self.run_workers():
                logger.debug("Init completed")
                self.manager.monitoring()

        except KeyboardInterrupt:
            pass
        finally:
            logger.info("Close the core.\n")

    def check_dirs(self) -> None:
        """Ensure required working directories (data, logs, dump) exist on local disk."""

        for dir in DIRS_LIST:
            os.makedirs(dir, exist_ok=True)

    def run_workers(self) -> bool:
        threads_data: list[tuple[FunctionType, int]] = self.get_threads_funcs()
        threads_funcs: list[FunctionType] = [f for f, _ in threads_data]
        threads_ids: list[int] = [i for _, i in threads_data]
        threads_task_ids: list[int] = [i + 10 for i in threads_ids]

        self.manager.general_event(False, threads_task_ids)

        for thread_func, thread_id, thread_task_id in zip(
            threads_funcs, threads_ids, threads_task_ids
        ):
            func_kwargs: dict[str, NodeManager] = {
                "manager": NodeManager(
                    _status_buf=memoryview(bytearray(8 * 20)).cast("q"),
                    _sc_sem=Semaphore(),
                    _status_lock=Lock(),
                    _general_event=Event(),
                    _configs=self.configs,
                    _thread_id=thread_id,
                    _thread_task_id=thread_task_id,
                )
            }
            thread_name: str = thread_func.__name__.split("_")[1].capitalize()
            self.spawn_thread(
                thread_func, func_kwargs, thread_id, thread_name, thread_task_id
            )

        return True

    def get_threads_funcs(self) -> list[tuple[FunctionType, int]]:
        """Retrieve the mapping of worker target functions and their corresponding thread IDs."""
        funcs: list[tuple[FunctionType, int]] = []
        funcs.append((run_streaming, ThreadsIDs.streaming))
        funcs.append((run_engine, ThreadsIDs.engine))
        if self.manager.cfgSetup.with_execution:
            funcs.append((run_executing, ThreadsIDs.executing))

        return funcs

    def spawn_thread(
        self,
        thread_func: FunctionType,
        func_kwargs: dict[str, Any],
        thread_id: int,
        thread_name: str,
        thread_task_id: int,
    ) -> None:
        """Spawn a daemon thread for the given worker function and arguments."""
        thread: Thread = Thread(
            target=thread_func,
            kwargs=func_kwargs,
            name=thread_name,
            daemon=True,
        )
        thread.start()
        self.threads[thread_id] = {
            "id": thread_id,
            "name": thread_name,
            "task_id": thread_task_id,
            "thread": thread,
        }
        logger.success(f"Thread <{thread_name}>, started.")


def run_main(configs: list[list[Configuration]]) -> None:
    state: Main = Main(configs=configs)
    state.run()
