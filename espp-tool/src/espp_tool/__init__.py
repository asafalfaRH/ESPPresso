"""
ESPP Tool - IBM ESPP Stock Management Tool
==========================================

A professional-grade tool for managing IBM ESPP (Employee Stock Purchase Plan)
shares, calculating Fair Market Value (FMV), and preparing tax documentation.

Features:
- Semi-automatic data extraction from EquatePlus (READ-ONLY)
- FMV calculation with validation
- Cost basis calculation for IBKR
- Safety guards to prevent accidental transactions

Author: ESPP Tool Contributors
License: MIT
"""

__version__ = "1.0.0"
__author__ = "ESPP Tool Contributors"

from .models import ESPPPurchase, CalculatedLot, SyncResult
from .calculator import FMVCalculator
from .exceptions import (
    ESPPToolError,
    ValidationError,
    SafetyError,
    BrowserError,
    LoginTimeoutError,
)

__all__ = [
    "ESPPPurchase",
    "CalculatedLot", 
    "SyncResult",
    "FMVCalculator",
    "ESPPToolError",
    "ValidationError",
    "SafetyError",
    "BrowserError",
    "LoginTimeoutError",
]
