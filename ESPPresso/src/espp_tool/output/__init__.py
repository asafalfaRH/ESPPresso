"""
Output Module for ESPP Tool
===========================

Provides formatted output for console display and file reports.
"""

from .console import ConsoleOutput
from .reports import ReportGenerator

__all__ = [
    "ConsoleOutput",
    "ReportGenerator",
]
