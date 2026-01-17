"""
Custom Exceptions for ESPP Tool
===============================

Provides specific exception types for different error scenarios,
enabling precise error handling and clear error messages.
"""

from typing import Optional, List


class ESPPToolError(Exception):
    """Base exception for all ESPP Tool errors."""
    
    def __init__(self, message: str, details: Optional[str] = None):
        self.message = message
        self.details = details
        super().__init__(self.message)
    
    def __str__(self) -> str:
        if self.details:
            return f"{self.message}\nDetails: {self.details}"
        return self.message


class ValidationError(ESPPToolError):
    """Raised when input validation fails."""
    
    def __init__(
        self, 
        message: str, 
        field: Optional[str] = None,
        value: Optional[str] = None,
        expected: Optional[str] = None
    ):
        self.field = field
        self.value = value
        self.expected = expected
        
        details_parts = []
        if field:
            details_parts.append(f"Field: {field}")
        if value:
            details_parts.append(f"Value: {value}")
        if expected:
            details_parts.append(f"Expected: {expected}")
        
        details = ", ".join(details_parts) if details_parts else None
        super().__init__(message, details)


class CalculationError(ESPPToolError):
    """Raised when a calculation produces invalid results."""
    
    def __init__(
        self,
        message: str,
        calculation: Optional[str] = None,
        inputs: Optional[dict] = None,
        result: Optional[str] = None
    ):
        self.calculation = calculation
        self.inputs = inputs
        self.result = result
        
        details_parts = []
        if calculation:
            details_parts.append(f"Calculation: {calculation}")
        if inputs:
            details_parts.append(f"Inputs: {inputs}")
        if result:
            details_parts.append(f"Result: {result}")
        
        details = ", ".join(details_parts) if details_parts else None
        super().__init__(message, details)


class SafetyError(ESPPToolError):
    """
    Raised when a safety guard is triggered.
    
    This is a CRITICAL exception that indicates the tool attempted
    to navigate to a blocked page or click a blocked button.
    """
    
    def __init__(
        self,
        message: str,
        blocked_item: str,
        action_attempted: str
    ):
        self.blocked_item = blocked_item
        self.action_attempted = action_attempted
        
        details = (
            f"SAFETY VIOLATION!\n"
            f"Blocked item: {blocked_item}\n"
            f"Action attempted: {action_attempted}\n"
            f"The tool has been stopped to prevent unintended actions."
        )
        super().__init__(message, details)


class BrowserError(ESPPToolError):
    """Raised when browser automation fails."""
    
    def __init__(
        self,
        message: str,
        url: Optional[str] = None,
        selector: Optional[str] = None
    ):
        self.url = url
        self.selector = selector
        
        details_parts = []
        if url:
            details_parts.append(f"URL: {url}")
        if selector:
            details_parts.append(f"Selector: {selector}")
        
        details = ", ".join(details_parts) if details_parts else None
        super().__init__(message, details)


class LoginTimeoutError(BrowserError):
    """Raised when login timeout is exceeded."""
    
    def __init__(self, timeout_seconds: int):
        self.timeout_seconds = timeout_seconds
        message = f"Login timeout exceeded ({timeout_seconds} seconds)"
        details = (
            "Please ensure you:\n"
            "1. Entered your User ID correctly\n"
            "2. Entered your Password correctly\n"
            "3. Approved the MFA request on your phone (EquateAccess app)"
        )
        super().__init__(message)
        self.details = details


class DataExtractionError(BrowserError):
    """Raised when data extraction from a page fails."""
    
    def __init__(
        self,
        message: str,
        page_name: str,
        expected_elements: Optional[List[str]] = None
    ):
        self.page_name = page_name
        self.expected_elements = expected_elements
        
        details = f"Page: {page_name}"
        if expected_elements:
            details += f"\nExpected elements: {', '.join(expected_elements)}"
        
        super().__init__(message)
        self.details = details


class ConfigurationError(ESPPToolError):
    """Raised when configuration is invalid or missing."""
    
    def __init__(self, message: str, config_key: Optional[str] = None):
        self.config_key = config_key
        details = f"Config key: {config_key}" if config_key else None
        super().__init__(message, details)
