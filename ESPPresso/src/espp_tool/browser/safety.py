"""
Safety Guards for Browser Automation
====================================

Provides multiple layers of protection to ensure the browser
automation never performs unintended actions like transfers or trades.

CRITICAL: These guards are the last line of defense against
accidental financial transactions.
"""

import re
from typing import List, Set, Optional
from dataclasses import dataclass, field
from urllib.parse import urlparse

from ..exceptions import SafetyError


@dataclass
class SafetyConfig:
    """Configuration for safety guards."""
    
    # READ-ONLY mode - master switch
    read_only: bool = True
    
    # URL patterns that are BLOCKED (regex patterns)
    blocked_url_patterns: List[str] = field(default_factory=lambda: [
        r".*/transact.*",
        r".*/transfer.*",
        r".*/sell.*",
        r".*/buy.*",
        r".*/trade.*",
        r".*/order.*",
        r".*/withdraw.*",
        r".*/execute.*",
        r".*/submit.*",
        r".*/confirm.*",
    ])
    
    # Button texts that are NEVER clicked
    blocked_button_texts: List[str] = field(default_factory=lambda: [
        "Place Order",
        "Submit",
        "Confirm",
        "Transfer",
        "Sell",
        "Buy",
        "Execute",
        "Proceed",
        "Complete",
        "Finalize",
        "Send",
        "Withdraw",
    ])
    
    # Safe URL patterns (whitelisted for navigation)
    allowed_url_patterns: List[str] = field(default_factory=lambda: [
        r".*equateplus\.com.*login.*",
        r".*equateplus\.com.*home.*",
        r".*equateplus\.com.*dashboard.*",
        r".*equateplus\.com.*plan.*details.*",
        r".*equateplus\.com.*documents.*",
        r".*equateplus\.com.*tax.*",
        r".*equateplus\.com.*history.*",
        r".*equateplus\.com.*overview.*",
        r".*equateplus\.com.*shares.*",
    ])
    
    # Maximum number of page navigations (prevent infinite loops)
    max_navigations: int = 50
    
    # Timeout for operations (seconds)
    operation_timeout: int = 30


class SafetyGuard:
    """
    Multi-layer safety guard for browser automation.
    
    Provides:
    1. URL blocking - prevents navigation to dangerous pages
    2. Button blocking - prevents clicking on transaction buttons
    3. Navigation limiting - prevents infinite loops
    4. Action logging - tracks all actions for audit
    
    CRITICAL: This class is the PRIMARY defense against accidental
    financial transactions. Any changes must be carefully reviewed.
    """
    
    def __init__(self, config: Optional[SafetyConfig] = None):
        """
        Initialize safety guard with configuration.
        
        Args:
            config: Safety configuration (uses strict defaults if None)
        """
        self.config = config or SafetyConfig()
        self.navigation_count = 0
        self.action_log: List[str] = []
        self.blocked_attempts: List[str] = []
        
        # Compile regex patterns for efficiency
        self._blocked_patterns = [
            re.compile(p, re.IGNORECASE) 
            for p in self.config.blocked_url_patterns
        ]
        self._allowed_patterns = [
            re.compile(p, re.IGNORECASE)
            for p in self.config.allowed_url_patterns
        ]
        
        # Normalize blocked button texts
        self._blocked_buttons: Set[str] = {
            text.lower().strip() 
            for text in self.config.blocked_button_texts
        }
        
        self._log("SafetyGuard initialized in READ-ONLY mode" if self.config.read_only else "SafetyGuard initialized (WARNING: write mode enabled)")
    
    def _log(self, message: str) -> None:
        """Add message to action log."""
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.action_log.append(f"[{timestamp}] {message}")
    
    def check_url(self, url: str) -> bool:
        """
        Check if URL is safe to navigate to.
        
        Args:
            url: URL to check
            
        Returns:
            True if safe, raises SafetyError if blocked
            
        Raises:
            SafetyError: If URL matches a blocked pattern
        """
        self._log(f"Checking URL: {url}")
        
        # Check against blocked patterns
        for pattern in self._blocked_patterns:
            if pattern.search(url):
                self.blocked_attempts.append(f"URL blocked: {url}")
                self._log(f"BLOCKED URL: {url} (matched pattern: {pattern.pattern})")
                raise SafetyError(
                    "Attempted to navigate to blocked URL",
                    blocked_item=url,
                    action_attempted="navigate"
                )
        
        self._log(f"URL approved: {url}")
        return True
    
    def check_button(self, button_text: str, element_info: str = "") -> bool:
        """
        Check if button is safe to click.
        
        Args:
            button_text: Text content of the button
            element_info: Additional info about the element
            
        Returns:
            True if safe, raises SafetyError if blocked
            
        Raises:
            SafetyError: If button text matches blocked list
        """
        normalized_text = button_text.lower().strip()
        self._log(f"Checking button: '{button_text}'")
        
        # Check against blocked button texts
        for blocked in self._blocked_buttons:
            if blocked in normalized_text:
                self.blocked_attempts.append(f"Button blocked: {button_text}")
                self._log(f"BLOCKED BUTTON: '{button_text}' (matched: {blocked})")
                raise SafetyError(
                    "Attempted to click blocked button",
                    blocked_item=button_text,
                    action_attempted=f"click on {element_info}" if element_info else "click"
                )
        
        self._log(f"Button approved: '{button_text}'")
        return True
    
    def check_navigation_limit(self) -> bool:
        """
        Check if navigation limit has been reached.
        
        Returns:
            True if under limit, raises SafetyError if exceeded
            
        Raises:
            SafetyError: If navigation limit exceeded
        """
        self.navigation_count += 1
        self._log(f"Navigation #{self.navigation_count}")
        
        if self.navigation_count > self.config.max_navigations:
            self._log(f"NAVIGATION LIMIT EXCEEDED: {self.navigation_count}")
            raise SafetyError(
                "Navigation limit exceeded",
                blocked_item=f"navigation #{self.navigation_count}",
                action_attempted=f"exceeded max of {self.config.max_navigations}"
            )
        
        return True
    
    def check_read_only(self, action: str) -> bool:
        """
        Check if action is allowed in read-only mode.
        
        Args:
            action: Description of the action
            
        Returns:
            True if allowed, raises SafetyError if blocked
            
        Raises:
            SafetyError: If action is a write action in read-only mode
        """
        write_actions = [
            "submit", "transfer", "sell", "buy", "trade",
            "order", "execute", "withdraw", "modify", "delete"
        ]
        
        action_lower = action.lower()
        
        if self.config.read_only:
            for write_action in write_actions:
                if write_action in action_lower:
                    self._log(f"BLOCKED WRITE ACTION: {action}")
                    raise SafetyError(
                        "Write action blocked in read-only mode",
                        blocked_item=action,
                        action_attempted="write operation"
                    )
        
        self._log(f"Action approved: {action}")
        return True
    
    def safe_navigate(self, page, url: str) -> None:
        """
        Safely navigate to a URL with all checks.
        
        Args:
            page: Playwright page object
            url: URL to navigate to
            
        Raises:
            SafetyError: If any safety check fails
        """
        self.check_navigation_limit()
        self.check_url(url)
        self.check_read_only(f"navigate to {url}")
        
        self._log(f"Navigating to: {url}")
        # Actual navigation happens in caller
    
    def safe_click(self, element, button_text: str, element_info: str = "") -> None:
        """
        Safely click an element with all checks.
        
        Args:
            element: Playwright element to click
            button_text: Text of the button
            element_info: Additional context about the element
            
        Raises:
            SafetyError: If any safety check fails
        """
        self.check_button(button_text, element_info)
        self.check_read_only(f"click on {button_text}")
        
        self._log(f"Clicking: '{button_text}'")
        # Actual click happens in caller
    
    def get_audit_log(self) -> str:
        """Get full action log for audit purposes."""
        return "\n".join(self.action_log)
    
    def get_blocked_attempts(self) -> List[str]:
        """Get list of all blocked attempts."""
        return self.blocked_attempts.copy()
    
    def reset_counters(self) -> None:
        """Reset navigation counter (use with caution)."""
        self._log("Counters reset")
        self.navigation_count = 0
    
    def record_action(self, action_type: str, details: str) -> None:
        """
        Record an action for audit trail.
        
        Args:
            action_type: Type of action (e.g., 'navigate', 'click')
            details: Details about the action
        """
        self._log(f"ACTION: {action_type} - {details}")
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - log any exceptions."""
        if exc_type is not None:
            self._log(f"Exception occurred: {exc_type.__name__}: {exc_val}")
        return False
