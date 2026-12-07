"""Provide backtest engine orchestration, historical data downloading, and builder interfaces."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import final, override

import imprint._core.configs as cfg
from imprint._boot.base import Base, BoundFactory, EngineNotBuilded, InitFailed
from imprint._core.footprint import StrategyEngine
from imprint._core.pipeline.executing import ExecutionEngine
from imprint._core.utils import TradesLoader, TradesLoadError
from imprint.adapters.binance import BinanceAggTradesLoader


@final
@dataclass(slots=True)
class BacktestEngine(Base):
    """Manage backtest simulation setup, historical trade downloads, and visualization serving.

    Parameters
    ----------
    _symbol : list[str]
        Sequence of trading symbols for backtesting.
    _tick_size : list[str]
        Sequence of asset price tick sizes.
    _lot_size : list[str]
        Sequence of asset order quantity lot sizes.
    _start_date : list[str]
        Sequence of backtest start date strings in ``YYYY-MM-DD`` format.
    _end_date : list[str]
        Sequence of backtest end date strings in ``YYYY-MM-DD`` format.
    _account : AccountBatch
        Account batch configuration parameters.

    Attributes
    ----------
    _coins : list[Coin]
        Compiled sequence of coin configurations.
    _accounts : list[Account]
        Compiled sequence of account simulation configurations.
    """

    _symbol: list[str]
    _tick_size: list[str]
    _lot_size: list[str]
    _start_date: list[str]
    _end_date: list[str]
    _account: cfg.AccountBatch
    _trades_loader: type[TradesLoader]

    _coins: list[cfg.Coin] = field(init=False)
    _accounts: list[cfg.Account] = field(init=False)

    @override
    def _post_init(self) -> None:
        """Initialize shared memory, prepare coin/account configurations, and download historical trade data."""
        self._coins = []
        self._accounts = []

        self._prepare_coin_config()
        self._other_configs.append(self._coins)

        self._prepare_account_config()
        self._other_configs.append(self._accounts)

        try:
            loader: TradesLoader = self._trades_loader()
            for coin, setup in zip_longest(
                self._coins, self._setups, fillvalue=None
            ):
                if not coin:
                    coin = self._coins[-1]
                if not setup:
                    setup = self._setups[-1]

                loader._download(
                    symbol=coin.symbol,
                    start_date_str=setup.backtest_start_date,
                    end_date_str=setup.backtest_end_date,
                    price_mult=coin.price_mult,
                    qty_mult=coin.qty_mult,
                )
        except TradesLoadError as e:
            raise InitFailed(f"Download agg trades data, failed: {e}") from e

    @override
    def _prepare_setup_config(self) -> None:
        """Construct setup configurations with historical start and end date boundaries."""
        super()._prepare_setup_config()

        for idx, (st, ed) in enumerate(
            zip_longest(self._start_date, self._end_date, fillvalue=None)
        ):
            setup: cfg.Setup | None = self._list_get(self._setups, idx)
            if not setup:
                setup = deepcopy(self._setups[-1])
                self._setups.append(setup)

            if isinstance(st, str):
                setup.backtest_start_date = st
            if isinstance(ed, str):
                setup.backtest_end_date = ed

    def _prepare_coin_config(self) -> None:
        """Construct coin metadata configurations for target backtest symbols."""
        for sym, ts, ls in zip_longest(
            self._symbol, self._tick_size, self._lot_size, fillvalue=None
        ):
            coin: cfg.Coin = (
                deepcopy(self._coins[-1]) if self._coins else cfg.Coin()
            )
            self._coins.append(coin)

            if isinstance(sym, str):
                coin.symbol = sym
            if isinstance(ts, str):
                coin.tick_size = ts
            if isinstance(ls, str):
                coin.lot_size = ls

    def _prepare_account_config(self) -> None:
        """Construct account state configurations from account batch parameter sequences."""
        _ = self._account
        # - - -
        for b, lev, mos, mc, tc, aol, scp, lm, slp in zip_longest(
            _.balance,
            _.leverage,
            _.min_order_size,
            _.maker_commission,
            _.taker_commission,
            _.active_order_limit,
            _.scale_prec,
            _.latency_ms,
            _.slippage,
            fillvalue=None,
        ):
            account: cfg.Account = (
                deepcopy(self._accounts[-1])
                if self._accounts
                else cfg.Account()
            )
            self._accounts.append(account)

            if isinstance(b, float):
                account.balance = b
            if isinstance(lev, int):
                account.leverage = lev
            if isinstance(mos, float):
                account.min_order_size = mos
            if isinstance(mc, cfg.Percent):
                account.maker_commission = mc
            if isinstance(tc, cfg.Percent):
                account.taker_commission = tc
            if isinstance(aol, int):
                account.active_order_limit = aol
            if isinstance(scp, int):
                account.scale_prec = scp
            if isinstance(lm, int):
                account.latency_ms = lm
            if isinstance(slp, cfg.Percent):
                account.slippage = slp


@final
@dataclass(slots=True)
class BacktestBuilder:
    """Fluent builder for configuring and instantiating multi-symbol backtest engines."""

    symbols: list[str]
    start_date: list[str]
    end_date: list[str]
    tick_size: list[str]
    lot_size: list[str]
    with_execution: bool
    trades_loader: type[TradesLoader] = BinanceAggTradesLoader

    _account: cfg.AccountBatch = field(
        default_factory=lambda: cfg.AccountBatch(), init=False
    )
    _footprint: cfg.FootprintBatch = field(
        default_factory=lambda: cfg.FootprintBatch(), init=False
    )
    _risk_management: cfg.RiskManagementBatch = field(
        default_factory=lambda: cfg.RiskManagementBatch(), init=False
    )
    _algorithm: list[type[StrategyEngine]] = field(init=False)
    _execution: list[type[ExecutionEngine]] = field(init=False)
    _engine: BacktestEngine | None = field(default=None, init=False)

    @property
    def account(self) -> type[cfg.AccountBatch]:
        """Bind and configure account parameters for backtesting.

        Returns
        -------
        BoundFactory
            Factory interface for setting account batch attributes.
        """
        return BoundFactory(cfg.AccountBatch, self, "_account")  # ty: ignore[invalid-explicit-return]

    @property
    def footprint(self) -> type[cfg.FootprintBatch]:
        """Bind and configure footprint chart aggregation parameters.

        Returns
        -------
        BoundFactory
            Factory interface for setting footprint batch attributes.
        """
        return BoundFactory(cfg.FootprintBatch, self, "_footprint")  # ty: ignore[invalid-explicit-return]

    @property
    def risk_management(self) -> type[cfg.RiskManagementBatch]:
        """Bind and configure risk management and execution timeout parameters.

        Returns
        -------
        BoundFactory
            Factory interface for setting risk management batch attributes.
        """
        return BoundFactory(cfg.RiskManagementBatch, self, "_risk_management")  # ty: ignore[invalid-explicit-return]

    def strategy(
        self,
        algorithm: list[type[StrategyEngine]],
        execution: list[type[ExecutionEngine]],
    ) -> BacktestBuilder:
        """Assign strategy algorithms and execution engines to the backtest builder."""
        self._algorithm = algorithm
        self._execution = execution
        return self

    def build(self) -> None:
        """Construct and initialize the backtest engine instance from accumulated configurations.

        Raises
        ------
        InitFailed
            If historical data download or configuration validation fails.
        """
        if self._engine is None:
            self._engine = BacktestEngine(
                _algorithm=self._algorithm,
                _execution=self._execution,
                _footprint=self._footprint,
                _risk_management=self._risk_management,
                _with_execution=self.with_execution,
                _symbol=self.symbols,
                _tick_size=self.tick_size,
                _lot_size=self.lot_size,
                _start_date=self.start_date,
                _end_date=self.end_date,
                _account=self._account,
                _trades_loader=self.trades_loader,
            )

    @property
    def engine(self) -> BacktestEngine:
        """Retrieve the built backtest engine instance.

        Raises
        ------
        EngineNotBuilded
            If build() has not been called prior to accessing the engine.
        """
        if self._engine is not None:
            return self._engine
        else:
            raise EngineNotBuilded
