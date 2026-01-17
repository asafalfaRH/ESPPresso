"""
Browser Automation Module for ESPP Tool
=======================================

Provides semi-automatic browser automation for extracting data
from EquatePlus and validating IBKR cost basis.

Read-only operations have safety guards.
"""

from .safety import SafetyGuard, SafetyConfig
from .equateplus import EquatePlusReader
from .ibkr import IBKRReader, IBKRCostBasisLot, IBKRValidationResult, validate_ibkr_cost_basis
from .ibkr_updater import IBKRUpdater, propose_update, build_fmv_lookup, TransferUpdate, LotUpdate

__all__ = [
    # Safety
    "SafetyGuard",
    "SafetyConfig", 
    # EquatePlus
    "EquatePlusReader",
    # IBKR Read-Only
    "IBKRReader",
    "IBKRCostBasisLot",
    "IBKRValidationResult",
    "validate_ibkr_cost_basis",
    # IBKR Update (calculations only)
    "IBKRUpdater",
    "propose_update",
    "build_fmv_lookup",
    "TransferUpdate",
    "LotUpdate",
]
