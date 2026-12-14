"""Imprint algorithmic trading, footprint charting, and market microstructure framework.

Imprint provides a high-performance IPC-driven architecture for quantitative
strategy execution and footprint chart aggregation across historical backtesting
and live exchange connections.

Core Entry Points
-----------------
backtest : BacktestBuilder
    Fluent builder for configuring multi-symbol historical backtesting sessions,
    downloading market trade histories, and running Streamlit visualizer dashboards.
live : LiveBuilder
    Fluent builder for initializing live trading sessions, connecting WebSocket feeds,
    and routing live order executions.

Base Strategy & Execution Engines
---------------------------------
StrategyEngine
    Abstract router driving footprint order flow calculations, volume cluster analysis,
    and execution signal generation.
ExecutionEngine
    Abstract router managing order lifecycles, position state, and signal handling.

Protocol & Exchange Adapters
----------------------------
ExchangeREST
    Base REST API client for exchange account state and instrument specification queries.
TradesDecoder
    Decoder for trade WebSocket/REST feeds.
UserStreamDecoder
    Decoder for private user data streams (account balances and order fills).
OrderEncoder
    Encoder for formatting outgoing order transmission payloads.


Utilities & Type Aliases
------------------------
pct : Percent
    Scaled percentage datatype helper.
tf : Timeframe
    Supported bar aggregation timeframes (e.g. M1, H1).
c (constant)
    System-wide path, bitmask, and bit-flag constant definitions.
"""

import imprint._boot.logger  # pyright: ignore[reportUnusedImport] # noqa: F401
import imprint._core.constant as c
from imprint._boot.backtest import BacktestBuilder as _BBuilder
from imprint._boot.live import LiveBuilder as _LBuilder
from imprint._core.configs import Percent as pct
from imprint._core.footprint import StrategyEngine
from imprint._core.pipeline.executing import ExecutionEngine
from imprint._core.settings import BarBuilder as _BarBuilder
from imprint._core.shared_objects import Balance, GetOrder
from imprint._core.utils import (
    ExchangeREST,
    OrderEncoder,
    TradesArray,
    TradesDecoder,
    TradesLoader,
    UserStreamDecoder,
)

__all__ = [
    "Balance",
    "ExchangeREST",
    "ExecutionEngine",
    "GetOrder",
    "OrderEncoder",
    "StrategyEngine",
    "TradesArray",
    "TradesDecoder",
    "TradesLoader",
    "UserStreamDecoder",
    "backtest",
    "bar_type",
    "c",
    "live",
    "pct",
]

backtest = _BBuilder
live = _LBuilder
bar_type = _BarBuilder
