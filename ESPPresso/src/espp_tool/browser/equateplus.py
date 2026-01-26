"""
EquatePlus Browser Automation (READ-ONLY)
=========================================

Semi-automatic browser automation for extracting ESPP data
from EquatePlus. User must manually complete login with MFA.

CRITICAL: This module operates in READ-ONLY mode and will
NEVER navigate to transaction pages or click submit buttons.
"""

import asyncio
from datetime import datetime, date
from decimal import Decimal
from typing import List, Optional, Tuple
from pathlib import Path

from playwright.async_api import async_playwright, Page, Browser, BrowserContext

from ..models import ESPPPurchase, CalculatedLot, SyncResult
from ..calculator import FMVCalculator
from ..exceptions import (
    BrowserError, 
    LoginTimeoutError, 
    DataExtractionError,
    SafetyError
)
from .safety import SafetyGuard, SafetyConfig


class EquatePlusReader:
    """
    READ-ONLY browser automation for EquatePlus.
    
    Flow:
    1. Opens browser to login page
    2. User manually logs in (with MFA)
    3. Tool detects successful login
    4. Tool navigates to READ-ONLY pages to extract data
    5. Tool calculates FMV and returns results
    
    Safety:
    - Never navigates to /transact, /transfer, /sell pages
    - Never clicks Submit, Confirm, Place Order buttons
    - All actions are logged for audit
    """
    
    # EquatePlus page identifiers
    LOGIN_URL = "https://www.na.equateplus.com/EquatePlusParticipant2/?login"
    # Multiple variants to handle different locales and page variations
    HOME_INDICATORS = [
        "IBM Employees Stock Purchase Plan",   # Plural form
        "IBM Employee Stock Purchase Plan",    # Singular form
        "Stock Purchase Plan",                 # Partial match
        "ESPP",                                # Common abbreviation
        "Overview",                            # Dashboard indicators
        "Dashboard",
        "My Holdings",                         # Alternative page indicators
        "Portfolio",
    ]
    
    def __init__(
        self,
        login_url: str = LOGIN_URL,
        login_timeout: int = 300,
        headless: bool = False,
        slow_mo: int = 100,
        discount_rate: Decimal = Decimal("0.15"),
        username: str = "",
        password: str = "",
    ):
        """
        Initialize EquatePlus reader.
        
        Args:
            login_url: URL for EquatePlus login page
            login_timeout: Seconds to wait for user login (default 5 minutes)
            headless: Run browser in headless mode (default False for transparency)
            slow_mo: Slow down operations by this many ms (for visibility)
            discount_rate: ESPP discount rate for FMV calculation
            username: EquatePlus username for auto-login (optional)
            password: EquatePlus password for auto-login (optional)
        """
        self.login_url = login_url
        self.login_timeout = login_timeout
        self.headless = headless
        self.slow_mo = slow_mo
        self.username = username
        self.password = password
        
        # Initialize safety guard with strict settings
        self.safety = SafetyGuard(SafetyConfig(
            read_only=True,
            max_navigations=30,
        ))
        
        # Initialize calculator
        self.calculator = FMVCalculator(discount_rate=discount_rate)
        
        # Browser state
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        
        # Extracted data
        self.purchases: List[ESPPPurchase] = []
        self.warnings: List[str] = []
        
        # Browser protection state
        self._expected_url: Optional[str] = None
        self._extraction_active: bool = False
        self._overlay_shown: bool = False
        self._recovery_attempts: int = 0
        self._max_recovery_attempts: int = 3
    
    async def __aenter__(self):
        """Async context manager entry."""
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit - cleanup browser."""
        await self.close()
        return False
    
    async def close(self):
        """Close browser and cleanup resources."""
        # Remove overlays before closing
        if self.page and self._overlay_shown:
            try:
                await self._remove_overlays()
            except:
                pass
        
        if self.page:
            await self.page.close()
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()
    
    # =========================================================================
    # BROWSER PROTECTION METHODS
    # =========================================================================
    
    async def _show_warning_banner(self) -> None:
        """
        Show a warning banner at the top of the page telling user not to touch.
        
        Protection #1: Visual warning to user
        """
        if not self.page:
            return
        
        try:
            await self.page.evaluate("""
                () => {
                    // Remove existing banner if any
                    const existing = document.getElementById('espp-warning-banner');
                    if (existing) existing.remove();
                    
                    // Create warning banner
                    const banner = document.createElement('div');
                    banner.id = 'espp-warning-banner';
                    banner.innerHTML = `
                        <div style="
                            position: fixed;
                            top: 0;
                            left: 0;
                            right: 0;
                            background: linear-gradient(90deg, #ff4444, #cc0000);
                            color: white;
                            padding: 15px 20px;
                            font-family: Arial, sans-serif;
                            font-size: 16px;
                            font-weight: bold;
                            text-align: center;
                            z-index: 999998;
                            box-shadow: 0 4px 12px rgba(0,0,0,0.3);
                            animation: pulse 2s infinite;
                        ">
                            ⚠️ ESPP SYNC IN PROGRESS - DO NOT TOUCH THE BROWSER ⚠️
                            <br>
                            <span style="font-size: 12px; font-weight: normal;">
                                The tool is extracting your data. Please wait until completion.
                            </span>
                        </div>
                        <style>
                            @keyframes pulse {
                                0%, 100% { opacity: 1; }
                                50% { opacity: 0.85; }
                            }
                        </style>
                    `;
                    document.body.insertBefore(banner, document.body.firstChild);
                }
            """)
            self.warnings.append("Warning banner displayed")
        except Exception as e:
            self.warnings.append(f"Could not show warning banner: {str(e)[:30]}")
    
    async def _show_lock_overlay(self) -> None:
        """
        Show a status overlay indicating extraction is in progress.
        
        Protection #4: Visual status indicator
        
        NOTE: This overlay does NOT block clicks - it uses pointer-events: none
        so our programmatic clicks still work. It's just a visual indicator.
        """
        if not self.page:
            return
        
        try:
            await self.page.evaluate("""
                () => {
                    // Remove existing overlay if any
                    const existing = document.getElementById('espp-lock-overlay');
                    if (existing) existing.remove();
                    
                    // Create status overlay (does NOT block clicks - pointer-events: none)
                    const overlay = document.createElement('div');
                    overlay.id = 'espp-lock-overlay';
                    overlay.innerHTML = `
                        <div style="
                            position: fixed;
                            bottom: 20px;
                            right: 20px;
                            background: white;
                            padding: 20px 30px;
                            border-radius: 10px;
                            box-shadow: 0 10px 40px rgba(0,0,0,0.3);
                            text-align: center;
                            font-family: Arial, sans-serif;
                            z-index: 999997;
                            pointer-events: none;
                            border: 3px solid #0066cc;
                        ">
                            <div style="font-size: 32px; margin-bottom: 10px;">🔄</div>
                            <div style="font-size: 16px; font-weight: bold; color: #333;">
                                Extracting Data...
                            </div>
                            <div id="espp-status-text" style="
                                font-size: 12px; 
                                color: #0066cc; 
                                margin-top: 10px;
                                min-height: 20px;
                                max-width: 200px;
                            ">Please wait</div>
                        </div>
                    `;
                    
                    document.body.appendChild(overlay);
                }
            """)
            self._overlay_shown = True
            self.warnings.append("Status overlay displayed")
        except Exception as e:
            self.warnings.append(f"Could not show overlay: {str(e)[:30]}")
    
    async def _update_overlay_status(self, status: str) -> None:
        """Update the status text shown in the lock overlay."""
        if not self.page or not self._overlay_shown:
            return
        
        try:
            await self.page.evaluate(f"""
                () => {{
                    const statusEl = document.getElementById('espp-status-text');
                    if (statusEl) {{
                        statusEl.textContent = "{status}";
                    }}
                }}
            """)
        except:
            pass
    
    async def _remove_overlays(self) -> None:
        """Remove all protection overlays from the page."""
        if not self.page:
            return
        
        try:
            await self.page.evaluate("""
                () => {
                    const banner = document.getElementById('espp-warning-banner');
                    const overlay = document.getElementById('espp-lock-overlay');
                    if (banner) banner.remove();
                    if (overlay) overlay.remove();
                }
            """)
            self._overlay_shown = False
        except:
            pass
    
    async def _temporarily_remove_overlay(self) -> None:
        """No longer needed - overlay doesn't block clicks."""
        pass
    
    async def _restore_overlay(self) -> None:
        """No longer needed - overlay doesn't block clicks."""
        pass
    
    def _save_expected_state(self) -> None:
        """
        Save the current page state as expected state.
        
        Protection #2: State tracking
        """
        if self.page:
            self._expected_url = self.page.url
    
    async def _validate_state(self) -> bool:
        """
        Check if the page is still in the expected state.
        
        Protection #2: State validation
        
        IMPORTANT: Only fails if user navigates AWAY from EquatePlus entirely.
        Navigation within EquatePlus is allowed (our code does that).
        
        Returns:
            True if state is valid (still on EquatePlus), False if user left
        """
        if not self.page:
            return True
        
        try:
            current_url = self.page.url
            
            # ONLY fail if we completely left EquatePlus
            if 'equateplus.com' not in current_url.lower():
                self.warnings.append(f"⚠️ User navigated away from EquatePlus to: {current_url[:50]}")
                return False
            
            # Still on EquatePlus - that's fine, our code navigates within the site
            return True
            
        except Exception as e:
            self.warnings.append(f"State validation error: {str(e)[:30]}")
            # Don't fail on errors - continue extraction
            return True
    
    async def _attempt_recovery(self) -> bool:
        """
        Attempt to recover from user interference.
        
        Protection #3: Auto-recovery
        
        IMPORTANT: Only triggers if user navigated AWAY from EquatePlus.
        Does NOT re-navigate within EquatePlus to avoid loops.
        
        Returns:
            True if recovery successful, False otherwise
        """
        if self._recovery_attempts >= self._max_recovery_attempts:
            self.warnings.append("Max recovery attempts reached - continuing anyway")
            return True  # Don't block extraction, just continue
        
        self._recovery_attempts += 1
        
        try:
            # Check if we're still on EquatePlus
            current_url = self.page.url if self.page else ""
            
            if 'equateplus.com' not in current_url.lower():
                # User navigated completely away - try to go back
                self.warnings.append(f"Recovery {self._recovery_attempts}: navigating back to EquatePlus...")
                await self.page.goto(self.login_url)
                await asyncio.sleep(3)
                
                # Check if we're logged in
                if await self._is_logged_in():
                    self.warnings.append("✓ Recovery successful - back on EquatePlus")
                    # Re-show overlays
                    await self._show_warning_banner()
                    await self._show_lock_overlay()
                    return True
                else:
                    self.warnings.append("Recovery failed - need to re-login")
                    return False
            
            # Still on EquatePlus - no recovery needed, just continue
            # DON'T navigate to plan details - that causes loops!
            self.warnings.append("Still on EquatePlus - continuing extraction")
            return True
            
        except Exception as e:
            self.warnings.append(f"Recovery error: {str(e)[:30]} - continuing anyway")
            return True  # Don't block extraction on errors
    
    async def _safe_click(self, element, description: str = "element") -> bool:
        """
        Safely click an element with timeout handling.
        
        Protection #5: Better timeout handling
        
        Args:
            element: Playwright element to click
            description: Human-readable description for logging
            
        Returns:
            True if click successful, False otherwise
        """
        try:
            # Wait for element to be visible and clickable
            await element.wait_for_element_state("visible", timeout=5000)
            
            # Scroll into view
            await element.scroll_into_view_if_needed()
            await asyncio.sleep(0.3)
            
            # Click with timeout
            await element.click(timeout=5000)
            
            self.warnings.append(f"✓ Clicked: {description[:30]}")
            return True
            
        except Exception as e:
            self.warnings.append(f"Click failed ({description[:20]}): {str(e)[:30]}")
            return False
    
    async def _safe_wait_for_selector(
        self, 
        selector: str, 
        timeout: int = 10000,
        state: str = "visible"
    ):
        """
        Safely wait for a selector with proper timeout handling.
        
        Protection #5: Better timeout handling
        
        Args:
            selector: CSS selector to wait for
            timeout: Timeout in milliseconds
            state: State to wait for (visible, attached, hidden)
            
        Returns:
            Element if found, None otherwise
        """
        try:
            element = await self.page.wait_for_selector(
                selector, 
                timeout=timeout,
                state=state
            )
            return element
        except Exception as e:
            self.warnings.append(f"Timeout waiting for: {selector[:30]}")
            return None
    
    async def _protected_action(self, action_func, description: str = "action"):
        """
        Execute an action with full protection (validation, recovery, etc.)
        
        Combines all protections for a safe action execution.
        
        Args:
            action_func: Async function to execute
            description: Human-readable description
            
        Returns:
            Result of action_func, or None if failed
        """
        # Validate state before action
        if not await self._validate_state():
            # Attempt recovery
            if not await self._attempt_recovery():
                self.warnings.append(f"Cannot execute {description}: recovery failed")
                return None
        
        # Update overlay status
        await self._update_overlay_status(description)
        
        try:
            result = await action_func()
            return result
        except Exception as e:
            self.warnings.append(f"Action failed ({description[:20]}): {str(e)[:30]}")
            
            # Try recovery and retry once
            if await self._attempt_recovery():
                try:
                    result = await action_func()
                    return result
                except:
                    pass
            
            return None
    
    # =========================================================================
    # END BROWSER PROTECTION METHODS
    # =========================================================================
    
    # =========================================================================
    # SMART WAITING METHODS
    # =========================================================================
    
    async def _smart_wait_for_load(self, timeout_ms: int = 10000) -> bool:
        """
        Wait for page to be fully loaded using network idle detection.
        
        Much faster than fixed sleep - returns immediately when ready!
        
        Args:
            timeout_ms: Maximum time to wait in milliseconds
            
        Returns:
            True if loaded, False if timeout
        """
        try:
            await self.page.wait_for_load_state("networkidle", timeout=timeout_ms)
            return True
        except Exception:
            # Timeout - page might still be usable
            self.warnings.append(f"Page load timeout ({timeout_ms}ms) - continuing anyway")
            return False
    
    async def _smart_wait_for_element(
        self, 
        selector: str, 
        timeout_ms: int = 10000,
        description: str = "element"
    ):
        """
        Wait for an element to appear, then return it.
        
        Faster than sleep - returns immediately when element found!
        
        Args:
            selector: CSS/text selector
            timeout_ms: Maximum time to wait
            description: For logging
            
        Returns:
            Element if found, None otherwise
        """
        try:
            element = await self.page.wait_for_selector(selector, timeout=timeout_ms)
            return element
        except Exception:
            self.warnings.append(f"Element not found: {description} ({selector[:30]})")
            return None
    
    async def _smart_click_and_wait(
        self, 
        selector: str, 
        wait_for_navigation: bool = True,
        timeout_ms: int = 10000,
        description: str = "button"
    ) -> bool:
        """
        Click an element and wait for the result (navigation or content change).
        
        Smart waiting - fast when page responds quickly!
        
        Args:
            selector: CSS/text selector to click
            wait_for_navigation: Whether to wait for page load after click
            timeout_ms: Maximum time to wait
            description: For logging
            
        Returns:
            True if successful, False otherwise
        """
        try:
            # Wait for element to be clickable
            element = await self._smart_wait_for_element(selector, timeout_ms, description)
            if not element:
                return False
            
            # Click the element
            await element.click()
            self.warnings.append(f"✓ Clicked: {description}")
            
            # Wait for result
            if wait_for_navigation:
                await self._smart_wait_for_load(timeout_ms)
            else:
                # Just wait for any network activity to settle
                await asyncio.sleep(0.5)  # Minimal wait for dynamic content
            
            return True
            
        except Exception as e:
            self.warnings.append(f"Click failed ({description}): {str(e)[:30]}")
            return False
    
    async def _smart_wait_for_content(
        self,
        check_func,
        timeout_ms: int = 10000,
        poll_interval_ms: int = 500,
        description: str = "content"
    ) -> bool:
        """
        Wait until a condition is true (e.g., data appears on page).
        
        Polls quickly, returns immediately when condition met!
        
        Args:
            check_func: Async function that returns True when ready
            timeout_ms: Maximum time to wait
            poll_interval_ms: How often to check
            description: For logging
            
        Returns:
            True if condition met, False if timeout
        """
        import time
        start = time.time()
        timeout_sec = timeout_ms / 1000
        poll_sec = poll_interval_ms / 1000
        
        while (time.time() - start) < timeout_sec:
            try:
                if await check_func():
                    return True
            except:
                pass
            await asyncio.sleep(poll_sec)
        
        self.warnings.append(f"Timeout waiting for: {description}")
        return False
    
    async def _quick_sleep(self, seconds: float = 0.5) -> None:
        """
        Minimal sleep for UI responsiveness.
        Use sparingly - prefer smart waiting methods!
        """
        await asyncio.sleep(seconds)
    
    # =========================================================================
    # END SMART WAITING METHODS
    # =========================================================================
    
    async def start_browser(self) -> None:
        """Start browser and navigate to login page."""
        playwright = await async_playwright().start()
        
        self.browser = await playwright.chromium.launch(
            headless=self.headless,
            slow_mo=self.slow_mo,
            args=[
                '--start-maximized',           # Start maximized
                '--window-position=100,100',   # Position window at top-left
                '--disable-gpu-sandbox',       # For WSL2 compatibility
                '--no-sandbox',                # For WSL2 compatibility
            ],
        )
        
        self.context = await self.browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="en-US",
            no_viewport=True,  # Allow window to be maximized
        )
        
        self.page = await self.context.new_page()
        
        # Safety check before navigation
        self.safety.safe_navigate(self.page, self.login_url)
        await self.page.goto(self.login_url)
    
    async def _auto_fill_credentials(self, on_status: Optional[callable] = None) -> bool:
        """
        Auto-fill username and password if provided.
        
        EquatePlus uses a TWO-STEP login:
        1. Enter username → Click "Continue"
        2. Password field appears → Enter password → Click "Log In"
        
        Returns:
            True if credentials were filled and submitted
        """
        if not self.username or not self.password:
            return False
        
        def log(msg: str):
            if on_status:
                on_status(msg)
            self.warnings.append(msg)
        
        try:
            log("🔐 Auto-filling EquatePlus credentials...")
            
            # Wait for page to be ready
            await asyncio.sleep(1.5)
            
            # ═══════════════════════════════════════════════════════════════
            # STEP 1: Fill username and click Continue
            # ═══════════════════════════════════════════════════════════════
            username_selectors = [
                "input[name='username']",
                "input[name='user']",
                "input[id='username']",
                "input[id='user']",
                "input[id='userName']",
                "input[name='userName']",
                "input[type='text']:first-of-type",
                "input[placeholder*='user' i]",
                "input[placeholder*='ID' i]",
                "input[autocomplete='username']",
            ]
            
            username_filled = False
            for selector in username_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=2000):
                        await element.fill(self.username)
                        log(f"✅ Auto-filled username")
                        username_filled = True
                        break
                except:
                    continue
            
            if not username_filled:
                log("⚠️ Could not find username field for auto-fill")
                return False
            
            # Click "Continue" button (first step of two-step login)
            continue_selectors = [
                "button:has-text('Continue')",
                "input[value='Continue']",
                "button[type='submit']",
                "input[type='submit']",
                "a:has-text('Continue')",
                "button:has-text('Next')",
            ]
            
            continue_clicked = False
            for selector in continue_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=2000):
                        await element.click()
                        log("✅ Clicked 'Continue' - waiting for password field...")
                        continue_clicked = True
                        break
                except:
                    continue
            
            if not continue_clicked:
                log("⚠️ Could not find 'Continue' button - please click it manually")
                return False
            
            # ═══════════════════════════════════════════════════════════════
            # STEP 2: Wait for password field and fill it
            # ═══════════════════════════════════════════════════════════════
            # Wait for the password page to load
            await asyncio.sleep(2.0)
            
            password_selectors = [
                "input[name='password']",
                "input[name='pass']",
                "input[id='password']",
                "input[type='password']",
                "input[autocomplete='current-password']",
            ]
            
            password_filled = False
            # Try multiple times as the page might take time to load
            for attempt in range(3):
                for selector in password_selectors:
                    try:
                        element = self.page.locator(selector).first
                        if await element.is_visible(timeout=2000):
                            await element.fill(self.password)
                            log(f"✅ Auto-filled password")
                            password_filled = True
                            break
                    except:
                        continue
                if password_filled:
                    break
                await asyncio.sleep(1.0)
            
            if not password_filled:
                log("⚠️ Could not find password field - please enter it manually")
                return False
            
            # Click the final login button
            login_selectors = [
                "button:has-text('Log In')",
                "button:has-text('Login')",
                "button:has-text('Sign In')",
                "input[value='Log In']",
                "input[value='Login']",
                "button[type='submit']",
                "input[type='submit']",
            ]
            
            for selector in login_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=2000):
                        await element.click()
                        log("✅ Clicked 'Log In' - waiting for 2FA or redirect...")
                        return True
                except:
                    continue
            
            log("⚠️ Could not find 'Log In' button - please click it manually")
            return False
            
        except Exception as e:
            log(f"⚠️ Auto-fill error: {str(e)[:50]}")
            return False
    
    async def wait_for_login(
        self, 
        on_countdown: Optional[callable] = None,
        on_status: Optional[callable] = None
    ) -> bool:
        """
        Wait for user to complete login.
        
        Args:
            on_countdown: Callback function for countdown display (receives seconds_remaining)
            on_status: Callback function for status messages
            
        Returns:
            True if login successful
            
        Raises:
            LoginTimeoutError: If timeout exceeded
        """
        # Try auto-fill if credentials are available
        if self.username and self.password:
            await self._auto_fill_credentials(on_status)
        else:
            if on_status:
                on_status("⏳ No saved credentials - please log in manually")
        
        start_time = datetime.now()
        
        while True:
            elapsed = (datetime.now() - start_time).total_seconds()
            remaining = self.login_timeout - int(elapsed)
            
            if remaining <= 0:
                raise LoginTimeoutError(self.login_timeout)
            
            # Call countdown callback if provided
            if on_countdown:
                on_countdown(remaining)
            
            # Check if we're past login page
            if await self._is_logged_in():
                return True
            
            # Wait before checking again
            await asyncio.sleep(1)
    
    async def _is_logged_in(self) -> bool:
        """Check if user has successfully logged in."""
        try:
            # Check URL - should not be on login page
            current_url = self.page.url
            if "login" in current_url.lower():
                return False
            
            # Check for home page indicators
            page_content = await self.page.content()
            for indicator in self.HOME_INDICATORS:
                if indicator in page_content:
                    return True
            
            return False
        except Exception:
            return False
    
    async def extract_purchase_data(self) -> List[ESPPPurchase]:
        """
        Extract ESPP purchase data from EquatePlus.
        
        This method navigates through READ-ONLY pages to extract
        purchase history data.
        
        PROTECTED: Uses overlay to prevent user interference.
        
        Returns:
            List of ESPPPurchase objects
            
        Raises:
            DataExtractionError: If data extraction fails
            SafetyError: If safety violation detected
        """
        self.purchases = []
        self._extraction_active = True
        self._recovery_attempts = 0
        
        # Helper to report status (updates both callback and overlay)
        async def report_status(msg: str):
            if hasattr(self, '_on_status') and self._on_status:
                self._on_status(msg)
            await self._update_overlay_status(msg)
        
        try:
            # Show protection overlays
            await self._show_warning_banner()
            await self._show_lock_overlay()
            
            await report_status("Waiting for page to load...")
            
            # Save initial state for validation
            self._save_expected_state()
            
            # Wait for page to fully load with timeout handling
            try:
                await self.page.wait_for_load_state("networkidle", timeout=30000)
            except Exception as e:
                self.warnings.append(f"Page load timeout: {str(e)[:30]}")
            
            await self._quick_sleep(1.0)  # Brief wait for dynamic content
            
            # Validate state after load
            if not await self._validate_state():
                await report_status("⚠️ Page state changed - attempting recovery...")
                if not await self._attempt_recovery():
                    self.warnings.append("Could not recover from state change")
                    return self.purchases
            
            await report_status("Page loaded. Saving debug info...")
            
            # Take debug screenshot
            debug_path = Path("data/debug_after_login.png")
            debug_path.parent.mkdir(parents=True, exist_ok=True)
            await self.page.screenshot(path=str(debug_path))
            self.warnings.append(f"Debug screenshot saved: {debug_path}")
            
            # Save page content for debugging
            content = await self.page.content()
            content_path = Path("data/debug_page_content.html")
            content_path.write_text(content, encoding='utf-8')
            self.warnings.append(f"Page content saved: {content_path}")
            
            await report_status("Looking for ESPP data on main page...")
            
            # Step 1: Try to find IBM ESPP section on main page
            await self._extract_from_main_page()
            
            # Step 2: Navigate to plan details if needed
            if not self.purchases:
                await report_status("Navigating to Plan Details...")
                await self._navigate_to_plan_details()
                await self._extract_from_current_page()
            
            # Quick state check - only recover if user left EquatePlus
            if not await self._validate_state():
                await report_status("⚠️ Left EquatePlus - recovering...")
                if not await self._attempt_recovery():
                    await report_status("❌ Could not recover - extraction may be incomplete")
            
            # Step 3: Try shares details page
            if not self.purchases:
                await report_status("Navigating to Shares Details...")
                await self._navigate_to_shares_details()
            
            if self.purchases:
                await report_status(f"✅ Found {len(self.purchases)} purchase records!")
            else:
                await report_status("⚠️ No purchases found - check debug files")
            
            return self.purchases
            
        except SafetyError:
            # Re-raise safety errors
            raise
        except Exception as e:
            self.warnings.append(f"Extraction error: {str(e)}")
            # Don't raise - return what we have
            return self.purchases
        finally:
            # Always remove overlays when done
            self._extraction_active = False
            await self._remove_overlays()
    
    async def _extract_from_main_page(self) -> None:
        """
        Extract ESPP purchase data from EquatePlus.
        
        Flow:
        1. From Overview page, click "Plan details" button
        2. On Plan Details page, click "See more" to expand Shares table
        3. Extract purchase data from the expanded table
        
        Table columns:
        Participation | Allocation date | Quantity | Purchase FMV | Purchase price | ...
        
        IMPORTANT: EquatePlus already provides FMV! We extract it directly.
        """
        # Helper to report status to activity log
        def report_status(msg: str):
            if hasattr(self, '_on_status') and self._on_status:
                self._on_status(msg)
            self.warnings.append(msg)
        
        try:
            # Quick wait for SPA content - reduced timeout
            report_status("📄 Loading Overview page...")
            await self._smart_wait_for_load(timeout_ms=2000)
            
            page_text = await self.page.inner_text("body")
            report_status(f"✅ Overview page loaded ({len(page_text)} chars)")
            
            # Save initial page text for debugging
            Path("data/debug_initial_text.txt").write_text(page_text, encoding='utf-8')
            
            # ═══════════════════════════════════════════════════════════════
            # STEP 1: Navigate to Plan Details page
            # ═══════════════════════════════════════════════════════════════
            report_status("📍 STEP 1: Navigating to Plan Details page...")
            plan_details_clicked = await self._click_plan_details()
            
            if plan_details_clicked:
                report_status("✅ Clicked 'Plan details' - loading page...")
                # Quick wait for Plan Details page to load - reduced timeout
                await self._smart_wait_for_load(timeout_ms=2000)
                
                report_status("📄 Plan Details page loaded")
                
                # Take screenshot (fast operation)
                await self.page.screenshot(path="data/debug_plan_details.png")
                
                # Save Plan Details page text
                plan_details_text = await self.page.inner_text("body")
                Path("data/debug_plan_details_text.txt").write_text(plan_details_text, encoding='utf-8')
            else:
                report_status("⚠️ Could not find 'Plan details' button")
            
            # ═══════════════════════════════════════════════════════════════
            # STEP 2: Click "See more" to expand AVAILABLE > Shares table
            # ═══════════════════════════════════════════════════════════════
            report_status("📍 STEP 2: Looking for 'See more' button...")
            see_more_clicked = await self._click_see_more()
            
            if see_more_clicked:
                report_status("✅ Shares table expanded!")
                # Quick wait for table expansion (reduced)
                await self._quick_sleep(0.5)
                
                # Take screenshot (fast operation)
                await self.page.screenshot(path="data/debug_after_see_more.png")
                
                # Save expanded page text
                expanded_text = await self.page.inner_text("body")
                Path("data/debug_expanded_text.txt").write_text(expanded_text, encoding='utf-8')
            else:
                report_status("⚠️ Could not find 'See more' button")
            
            # ═══════════════════════════════════════════════════════════════
            # STEP 3: Extract current holdings from Shares table
            # ═══════════════════════════════════════════════════════════════
            report_status("📍 STEP 3: Extracting current holdings from Shares table...")
            purchases_before = len(self.purchases)
            await self._extract_from_shares_table()
            purchases_after = len(self.purchases)
            new_purchases = purchases_after - purchases_before
            
            if new_purchases > 0:
                report_status(f"✅ Extracted {new_purchases} entries from Shares table:")
                # Log each new purchase
                for p in self.purchases[purchases_before:]:
                    report_status(f"   • {p.acquisition_date}: {p.quantity} shares @ FMV ${p.fmv_per_share}")
            else:
                report_status("⚠️ No new entries from Shares table")
            
            # ═══════════════════════════════════════════════════════════════
            # STEP 4: Extract from Purchase History / Archive sections
            # ═══════════════════════════════════════════════════════════════
            report_status("📍 STEP 4: Checking Purchase History & Archive sections...")
            purchases_before = len(self.purchases)
            await self._try_archived_section()
            purchases_after = len(self.purchases)
            new_purchases = purchases_after - purchases_before
            
            if new_purchases > 0:
                report_status(f"✅ Extracted {new_purchases} entries from Purchase History/Archive")
            else:
                report_status("ℹ️ No additional entries from Purchase History/Archive")
            
            # ═══════════════════════════════════════════════════════════════
            # STEP 5: Try CSV download if needed
            # ═══════════════════════════════════════════════════════════════
            if not self.purchases or len(self.purchases) < 3:
                report_status("📍 STEP 5: Trying CSV download as backup...")
                await self._try_csv_download()
            else:
                report_status(f"📍 STEP 5: Skipping CSV (already have {len(self.purchases)} purchases)")
            
            # ═══════════════════════════════════════════════════════════════
            # STEP 6: Text extraction fallback if needed
            # ═══════════════════════════════════════════════════════════════
            if not self.purchases:
                report_status("📍 STEP 6: Trying text extraction fallback...")
                page_text = await self.page.inner_text("body")
                self._extract_purchase_shares_from_text(page_text)
            
            # ═══════════════════════════════════════════════════════════════
            # SUMMARY
            # ═══════════════════════════════════════════════════════════════
            report_status(f"═══════════════════════════════════════════════════════")
            report_status(f"📊 EXTRACTION COMPLETE: {len(self.purchases)} total purchases found")
            if self.purchases:
                # Group by year
                years = {}
                for p in self.purchases:
                    year = p.acquisition_date.year if hasattr(p.acquisition_date, 'year') else str(p.acquisition_date)[:4]
                    years[year] = years.get(year, 0) + 1
                for year, count in sorted(years.items()):
                    report_status(f"   • {year}: {count} purchases")
            report_status(f"═══════════════════════════════════════════════════════")
                    
        except Exception as e:
            self.warnings.append(f"Main page extraction error: {str(e)}")
    
    async def _try_archived_section(self) -> None:
        """
        Extract from Purchase History and Archive sections.
        
        PURCHASE CYCLES table (after "Show purchase history") has full data:
        - Contribution date | Status | Contribution amount | Purchase price | Purchased shares
        - Has pagination (1234) for multiple pages
        """
        # Helper to report status
        def report_status(msg: str):
            if hasattr(self, '_on_status') and self._on_status:
                self._on_status(msg)
        
        try:
            # Step 1: Click "Show purchase history" to expand PURCHASE CYCLES table
            report_status("Looking for Purchase History section...")
            
            element = await self._smart_wait_for_element(
                "text='Show purchase history'", 
                timeout_ms=5000, 
                description="Show purchase history button"
            )
            if not element:
                element = await self.page.query_selector("text=Show purchase history")
            
            if element:
                report_status("Opening Purchase History table...")
                self.warnings.append("Clicking 'Show purchase history'")
                await element.click()
                await self._smart_wait_for_load(timeout_ms=8000)
                
                await self.page.screenshot(path="data/debug_purchase_history.png")
                self.warnings.append("Screenshot: data/debug_purchase_history.png")
                
                page_text = await self.page.inner_text("body")
                Path("data/debug_purchase_history_text.txt").write_text(page_text, encoding='utf-8')
                self.warnings.append(f"Purchase history: {len(page_text)} chars")
                
                report_status("Reading Purchase Cycles table...")
                # Extract from PURCHASE CYCLES table (has dates, prices, quantities!)
                await self._extract_from_purchase_cycles_table()
                
                report_status("Checking for additional pages...")
                # Handle pagination (pages: 1234)
                await self._handle_purchase_cycles_pagination()
            
            # Step 2: Also check Archive for transacted quantities
            report_status("Looking for Archive section...")
            
            archive_element = await self._smart_wait_for_element(
                "text='Open Archive'",
                timeout_ms=5000,
                description="Open Archive button"
            )
            if not archive_element:
                archive_element = await self.page.query_selector("text=Open Archive")
            
            if archive_element:
                report_status("Opening Archive table...")
                self.warnings.append("Clicking 'Open Archive'")
                await archive_element.click()
                await self._smart_wait_for_load(timeout_ms=8000)
                
                await self.page.screenshot(path="data/debug_archived.png")
                self.warnings.append("Screenshot: data/debug_archived.png")
                
                report_status("Reading Archive entries with pagination...")
                # Extract archive data with pagination
                await self._extract_archive_with_pagination()
                
                # Save final archived text
                archived_text = await self.page.inner_text("body")
                Path("data/debug_archived_text.txt").write_text(archived_text, encoding='utf-8')
                self.warnings.append(f"Archived page: {len(archived_text)} chars")
                
                # SKIP CSV download - CSV uses Contribution dates (trans=0)
                # We already have better data from table pagination (Allocation dates with trans values)
                # await self._try_archived_csv_download()
                
                report_status("Cross-referencing Archive with purchases...")
                # Cross-reference with purchases to add transacted quantities
                self._cross_reference_with_archive()
                report_status(f"✅ Cross-reference complete! {len(self.purchases)} purchases found")
                    
        except Exception as e:
            self.warnings.append(f"History/Archive error: {str(e)}")
    
    async def _extract_archive_with_pagination(self) -> None:
        """
        Extract transacted entries from Archive table with pagination.
        
        Archive table columns:
        Plan | Instrument | Allocation date | Allocation quantity | Transacted quantity | Archive status
        
        Pagination buttons: 1 2 3 4 (at bottom of table)
        """
        import re
        
        try:
            # Initialize archive data list
            if not hasattr(self, 'archive_data'):
                self.archive_data = []
            
            page_num = 1
            max_pages = 10  # Safety limit
            
            while page_num <= max_pages:
                self.warnings.append(f"Archive page {page_num}: extracting...")
                
                # Get current page text
                page_text = await self.page.inner_text("body")
                
                # Parse archive entries from current page
                entries_found = self._parse_archive_page_text(page_text)
                self.warnings.append(f"Archive page {page_num}: found {entries_found} entries")
                
                if entries_found == 0 and page_num > 1:
                    # No new entries, probably reached the end
                    break
                
                # Try to click next page button
                next_page = page_num + 1
                next_clicked = await self._click_archive_page(next_page)
                
                if not next_clicked:
                    self.warnings.append(f"Archive: no page {next_page}, pagination complete")
                    break
                
                page_num += 1
                await self._smart_wait_for_load(timeout_ms=5000)  # Smart wait for page
            
            self.warnings.append(f"Archive pagination complete: {len(self.archive_data)} total entries")
            
        except Exception as e:
            self.warnings.append(f"Archive pagination error: {str(e)[:50]}")
    
    def _parse_archive_page_text(self, page_text: str) -> int:
        """
        Parse archive entries from page text.
        
        Example line (from table):
        "IBM Employees Stock Purchase Plan...Purchase Shares	1 בדצמ׳ 2025	10.39989	10.39989	Distributed"
        
        Returns: number of new entries found
        """
        import re
        
        entries_before = len(self.archive_data)
        
        # Split into lines
        lines = page_text.split('\n')
        
        for line in lines:
            # Skip non-archive lines
            if 'Distributed' not in line:
                continue
            if 'Purchase Shares' not in line:
                continue
            
            # Try to extract: date, allocation qty, transacted qty
            date_match = re.search(r'(\d{1,2}\s+ב[א-ת]+׳?\s+\d{4})', line)
            if not date_match:
                continue
            
            archive_date = self._parse_hebrew_date(date_match.group(1))
            if not archive_date:
                continue
            
            # Find decimal numbers (allocation qty and transacted qty)
            numbers = re.findall(r'(\d+\.\d+)', line)
            
            if len(numbers) >= 2:
                alloc_qty = Decimal(numbers[0])
                transact_qty = Decimal(numbers[1])
                
                # Check for duplicates
                is_duplicate = any(
                    e['date'] == archive_date and abs(e['allocation_quantity'] - alloc_qty) < Decimal("0.001")
                    for e in self.archive_data
                )
                
                if not is_duplicate:
                    self.archive_data.append({
                        'date': archive_date,
                        'allocation_quantity': alloc_qty,
                        'transacted_quantity': transact_qty,
                    })
        
        return len(self.archive_data) - entries_before
    
    async def _click_archive_page(self, page_num: int) -> bool:
        """
        Click a specific page number in Archive pagination.
        
        IMPORTANT: There are TWO pagination sections on the page:
        1. Purchase Cycles pagination (FIRST "1234")
        2. Archive pagination (SECOND "1234")
        
        We need to click the SECOND one (Archive).
        
        Returns: True if clicked successfully, False otherwise
        """
        try:
            # Smart wait for page to be ready
            await self._smart_wait_for_load(timeout_ms=3000)
            
            # Find ALL elements with the page number
            all_page_buttons = await self.page.query_selector_all(f"text='{page_num}'")
            
            if not all_page_buttons:
                all_page_buttons = await self.page.query_selector_all(f"text={page_num}")
            
            self.warnings.append(f"Archive page {page_num}: found {len(all_page_buttons)} total '{page_num}' elements")
            
            # Filter to only those that are exactly the page number
            valid_buttons = []
            for elem in all_page_buttons:
                try:
                    elem_text = (await elem.inner_text()).strip()
                    if elem_text == str(page_num):
                        is_visible = await elem.is_visible()
                        if is_visible:
                            valid_buttons.append(elem)
                except:
                    continue
            
            self.warnings.append(f"Archive page {page_num}: {len(valid_buttons)} visible buttons with exact text")
            
            if len(valid_buttons) >= 2:
                # Click the SECOND one (Archive pagination, not Purchase Cycles)
                elem = valid_buttons[1]  # Index 1 = second button
                self.warnings.append(f"Clicking Archive page {page_num} (2nd button)")
                
                await elem.scroll_into_view_if_needed()
                await self._quick_sleep(0.3)
                await elem.click()
                await self._smart_wait_for_load(timeout_ms=5000)
                
                # Save debug files
                await self.page.screenshot(path=f"data/debug_archive_page{page_num}.png")
                page_text = await self.page.inner_text("body")
                Path(f"data/debug_archive_page{page_num}_text.txt").write_text(page_text, encoding='utf-8')
                
                return True
            
            elif len(valid_buttons) == 1:
                # Only one button, might be Archive only
                elem = valid_buttons[0]
                self.warnings.append(f"Clicking Archive page {page_num} (only button)")
                
                await elem.scroll_into_view_if_needed()
                await self._quick_sleep(0.3)
                await elem.click()
                await self._smart_wait_for_load(timeout_ms=5000)
                
                return True
            
            self.warnings.append(f"Archive page {page_num}: no valid button found")
            return False
            
        except Exception as e:
            self.warnings.append(f"Archive page click error: {str(e)[:50]}")
            return False
    
    async def _try_archived_csv_download(self) -> None:
        """Download the Archived section CSV."""
        try:
            download_path = Path("data")
            
            # Look for download button in Archive section
            download_selectors = [
                "button[aria-label*='Download']",
                "button[class*='download']",
                "[aria-label*='Download']",
                "[title*='Download']",
            ]
            
            for selector in download_selectors:
                try:
                    elements = await self.page.query_selector_all(selector)
                    for elem in elements:
                        try:
                            aria_label = await elem.get_attribute("aria-label") or ""
                            
                            if 'download' in aria_label.lower():
                                self.warnings.append(f"Clicking Archive download: {aria_label[:30]}")
                                
                                async with self.page.expect_download(timeout=10000) as download_info:
                                    await elem.click()
                                    download = await download_info.value
                                    
                                    filename = "Archive_" + (download.suggested_filename or "export.csv")
                                    save_path = download_path / filename
                                    await download.save_as(str(save_path))
                                    
                                    self.warnings.append(f"✓ Archive CSV downloaded: {save_path}")
                                    
                                    # Parse the archive CSV
                                    await self._parse_archive_csv(save_path)
                                    return
                                    
                        except Exception as e:
                            continue
                except:
                    continue
                    
        except Exception as e:
            self.warnings.append(f"Archive CSV download error: {str(e)[:40]}")
    
    async def _parse_archive_csv(self, csv_path: Path) -> None:
        """Parse the Archive CSV to get transacted quantities."""
        import csv
        
        try:
            # Store archive data for cross-referencing
            self.archive_data = []
            
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                
                self.warnings.append(f"Archive CSV columns: {list(reader.fieldnames)[:5]}...")
                
                for row in reader:
                    try:
                        # Look for date and transacted quantity columns
                        date_col = None
                        alloc_qty_col = None
                        transact_qty_col = None
                        
                        for col in row.keys():
                            col_lower = col.lower()
                            if 'allocation date' in col_lower or 'date' in col_lower:
                                date_col = col
                            elif 'allocation quantity' in col_lower or 'alloc' in col_lower and 'qty' in col_lower:
                                alloc_qty_col = col
                            elif 'transacted' in col_lower or 'transact' in col_lower:
                                transact_qty_col = col
                        
                        if date_col:
                            date_str = row.get(date_col, '')
                            alloc_qty = row.get(alloc_qty_col, '0') if alloc_qty_col else '0'
                            transact_qty = row.get(transact_qty_col, '0') if transact_qty_col else '0'
                            
                            # Parse date
                            archive_date = self._parse_hebrew_date(date_str)
                            
                            if archive_date:
                                alloc_qty_dec = Decimal(alloc_qty.replace(',', '').strip() or '0')
                                transact_qty_dec = Decimal(transact_qty.replace(',', '').strip() or '0')
                                
                                # Check for duplicate before adding
                                # CSV uses Contribution dates, table uses Allocation dates
                                # If we already have better data from table, don't overwrite
                                is_duplicate = any(
                                    e['date'] == archive_date and abs(e['allocation_quantity'] - alloc_qty_dec) < Decimal("0.001")
                                    for e in self.archive_data
                                )
                                
                                if not is_duplicate:
                                    self.archive_data.append({
                                        'date': archive_date,
                                        'allocation_quantity': alloc_qty_dec,
                                        'transacted_quantity': transact_qty_dec,
                                    })
                                
                    except Exception as e:
                        continue
            
            self.warnings.append(f"Archive CSV: {len(self.archive_data)} total entries")
            
            # The CSV doesn't have transacted quantities - need to parse from table text
            await self._parse_archive_table_for_transacted()
            
        except Exception as e:
            self.warnings.append(f"Archive CSV parse error: {str(e)[:40]}")
    
    async def _parse_archive_table_for_transacted(self) -> None:
        """
        Parse the Archive table text to get transacted quantities AND
        the Current Shares table for allocation dates with FMV.
        
        Current Shares table (after "See more"):
        Participation | Allocation date | Quantity | Purchase FMV | Purchase price | ...
        
        Archive table:
        Plan | Instrument | Allocation date | Allocation quantity | Transacted quantity | Archive status
        """
        import re
        
        try:
            # Read the saved archive text
            archive_text_file = Path("data/debug_archived_text.txt")
            if not archive_text_file.exists():
                self.warnings.append("No archive text file to parse")
                return
            
            archive_text = archive_text_file.read_text(encoding='utf-8')
            
            # DON'T reset archive_data if we already have entries from pagination!
            # Only initialize if it doesn't exist
            if not hasattr(self, 'archive_data') or self.archive_data is None:
                self.archive_data = []
            
            entries_before = len(self.archive_data)
            self.warnings.append(f"Archive text parsing (existing entries: {entries_before})")
            
            # First, parse the Current Shares table for FMV data (still held)
            # The format is: "\t31 בדצמ׳ 2025\t0.08135\t$ 298.86\t$ 254.04"
            # Pattern: date qty $ fmv $ price (using [$] character class)
            current_shares_pattern = r'(\d{1,2}\s+ב[א-ת]+׳?\s+\d{4})\s+(\d+\.\d+)\s+[$]\s*([\d,.]+)\s+[$]\s*([\d,.]+)'
            current_matches = re.findall(current_shares_pattern, archive_text)
            
            self.warnings.append(f"Current shares pattern matches: {len(current_matches)}")
            
            for match in current_matches:
                try:
                    date_str, qty_str, fmv_str, price_str = match
                    alloc_date = self._parse_hebrew_date(date_str)
                    fmv_val = Decimal(fmv_str.replace(',', ''))
                    price_val = Decimal(price_str.replace(',', ''))
                    qty_val = Decimal(qty_str)
                    
                    if alloc_date and price_val > 100:  # Filter valid prices
                        # Check if purchase already exists
                        existing = None
                        for p in self.purchases:
                            if p.acquisition_date == alloc_date and abs(p.quantity - qty_val) < Decimal("0.001"):
                                existing = p
                                break
                        
                        if existing:
                            # Update existing with FMV
                            existing.fmv_per_share = fmv_val
                            if existing.purchase_price == 0:
                                existing.purchase_price = price_val
                            self.warnings.append(f"✓ Updated current: {alloc_date}, FMV=${fmv_val}")
                        else:
                            # Create new purchase from current shares
                            # These are shares still held (not yet transacted)
                            new_purchase = ESPPPurchase(
                                acquisition_date=alloc_date,
                                purchase_price=price_val,
                                quantity=qty_val,
                                fmv_per_share=fmv_val,
                                status="Current/Held",
                                transacted_quantity=Decimal("0"),
                                remaining_quantity=qty_val,
                            )
                            self.purchases.append(new_purchase)
                            self.warnings.append(f"✓ NEW current share: {alloc_date}, qty={qty_val}, FMV=${fmv_val}, price=${price_val}")
                except Exception as e:
                    self.warnings.append(f"Current share parse error: {str(e)[:50]}")
                    continue
            
            # Then parse Archive table for transacted data
            lines = archive_text.split('\n')
            
            for line in lines:
                # Skip non-data lines
                if 'Distributed' not in line:
                    continue
                if 'Purchase Shares' not in line:
                    continue
                
                # Try to extract date, quantities
                date_match = re.search(r'(\d{1,2}\s+ב[א-ת]+׳?\s+\d{4})', line)
                if not date_match:
                    continue
                
                archive_date = self._parse_hebrew_date(date_match.group(1))
                if not archive_date:
                    continue
                
                # Find all decimal numbers in the line
                numbers = re.findall(r'(\d+\.\d+)', line)
                
                if len(numbers) >= 2:
                    alloc_qty = Decimal(numbers[0])
                    transact_qty = Decimal(numbers[1])
                    
                    # Check for duplicates before adding
                    is_duplicate = any(
                        e['date'] == archive_date and abs(e['allocation_quantity'] - alloc_qty) < Decimal("0.001")
                        for e in self.archive_data
                    )
                    
                    if not is_duplicate:
                        self.archive_data.append({
                            'date': archive_date,
                            'allocation_quantity': alloc_qty,
                            'transacted_quantity': transact_qty,
                        })
                        self.warnings.append(f"Archive text: {archive_date}, alloc={alloc_qty}, trans={transact_qty}")
            
            new_entries = len(self.archive_data) - entries_before
            self.warnings.append(f"Archive text parsed: {new_entries} new entries (total: {len(self.archive_data)})")
            
        except Exception as e:
            self.warnings.append(f"Archive table parse error: {str(e)[:40]}")
    
    def _cross_reference_with_archive(self) -> None:
        """
        Cross-reference purchases with archive data to add transacted quantities.
        
        OPTIMIZED: Uses date-indexed lookup with smart fallback for O(n) performance
        instead of O(n×m) nested loops.
        
        Note: Archive TABLE uses ALLOCATION dates, CSV uses CONTRIBUTION dates.
        These can differ by several days for the same purchase.
        
        Strategy:
        1. Build date index for O(1) lookups
        2. Try exact date match first
        3. Fall back to ±7 day window if needed
        4. Early exit on perfect matches
        5. Prioritize entries with trans > 0
        """
        from datetime import timedelta
        from collections import defaultdict
        
        if not hasattr(self, 'archive_data') or not self.archive_data:
            self.warnings.append("No archive data to cross-reference")
            return
        
        # Build date index: date -> list of (idx, entry) sorted by quality (trans>0 first)
        date_index = defaultdict(list)
        for idx, entry in enumerate(self.archive_data):
            date_index[entry['date']].append((idx, entry))
        
        # Sort each date's entries: trans>0 first, then by index
        for date in date_index:
            date_index[date].sort(key=lambda x: (0 if x[1]['transacted_quantity'] > 0 else 1, x[0]))
        
        trans_count = sum(1 for e in self.archive_data if e['transacted_quantity'] > 0)
        self.warnings.append(f"Archive entries with trans>0: {trans_count}")
        
        matched = 0
        used_archive_indices = set()
        
        def is_qty_match(purchase_qty: Decimal, archive_qty: Decimal) -> bool:
            """Check if quantities match within 0.1%"""
            if purchase_qty == 0:
                return archive_qty == 0
            return abs(purchase_qty - archive_qty) < purchase_qty * Decimal("0.001")
        
        def get_candidates(target_date, window_days: int = 7):
            """Get archive candidates for a date range, sorted by quality"""
            candidates = []
            for day_offset in range(window_days + 1):
                # Check exact date first, then expand outward
                if day_offset == 0:
                    dates_to_check = [target_date]
                else:
                    dates_to_check = [
                        target_date + timedelta(days=day_offset),
                        target_date - timedelta(days=day_offset)
                    ]
                
                for check_date in dates_to_check:
                    if check_date in date_index:
                        for idx, entry in date_index[check_date]:
                            if idx not in used_archive_indices:
                                candidates.append((idx, entry, day_offset))
            return candidates
        
        for purchase in self.purchases:
            if purchase.transacted_quantity is not None and purchase.transacted_quantity > 0:
                continue  # Already has valid transacted data
            
            # Get candidates within ±7 day window, starting with exact date
            candidates = get_candidates(purchase.acquisition_date, window_days=7)
            
            if not candidates:
                continue
            
            best_match = None
            
            for idx, archive_entry, day_offset in candidates:
                archive_qty = archive_entry['allocation_quantity']
                archive_trans = archive_entry['transacted_quantity']
                
                qty_match = is_qty_match(purchase.quantity, archive_qty)
                exact_date = (day_offset == 0)
                
                # Scoring: trans>0 (1000) + exact_date (100) + qty_match (50) + close_date (10)
                score = 0
                if archive_trans > 0:
                    score += 1000
                if exact_date:
                    score += 100
                if qty_match:
                    score += 50
                if not exact_date and day_offset <= 7:
                    score += max(0, 10 - day_offset)  # Closer dates score higher
                
                # Must have at least qty match OR exact date
                if not (qty_match or exact_date):
                    continue
                
                # EARLY EXIT: Perfect match found (trans>0, exact date, qty match)
                if score >= 1150:  # 1000 + 100 + 50
                    best_match = (score, archive_entry, idx)
                    break  # Can't do better than this!
                
                if best_match is None or score > best_match[0]:
                    best_match = (score, archive_entry, idx)
            
            if best_match:
                score, archive_entry, idx = best_match
                purchase.transacted_quantity = archive_entry['transacted_quantity']
                purchase.remaining_quantity = purchase.quantity - archive_entry['transacted_quantity']
                used_archive_indices.add(idx)
                matched += 1
                
                has_trans = "✓" if archive_entry['transacted_quantity'] > 0 else "✗"
                self.warnings.append(
                    f"{has_trans} Match: {purchase.acquisition_date} ↔ {archive_entry['date']}: "
                    f"trans={purchase.transacted_quantity}"
                )
        
        self.warnings.append(f"Cross-referenced {matched}/{len(self.purchases)} purchases")
    
    async def _extract_from_purchase_cycles_table(self) -> None:
        """
        Extract from PURCHASE CYCLES table which has full price data.
        
        Table format (tab-separated, may span multiple lines):
        - English: "1 Jan 2026  Allocated  US$ 1,302.18  US$ 1,302.18  US$ 254.04  5.12588"
        - Hebrew:  "1 באוק׳ 2025  Allocated  $ 1,522.88  $ 1,522.88  $ 240.87  6.32241"
        
        Columns:
        - Contribution date (English or Hebrew format)
        - Status (Allocated)
        - Contribution amount
        - Amount available
        - Purchase price (in $100-$500 range) ← THIS IS THE PRICE WE NEED
        - Purchased shares (decimal like 5.12588)
        
        Handles multiple locales and currency formats (US$, $, USD, etc.)
        """
        import re
        
        try:
            page_text = await self.page.inner_text("body")
            
            # Normalize whitespace for easier pattern matching
            normalized_text = page_text.replace('\n', ' ').replace('\t', ' ')
            normalized_text = re.sub(r'\s+', ' ', normalized_text)
            
            all_matches = []
            
            # Pattern 1: English dates with US$ format
            # Example: "1 Jan 2026 Allocated US$ 1,302.18 US$ 1,302.18 US$ 254.04 5.12588"
            english_us_pattern = r'(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})\s+Allocated\s+US\$\s*([\d,]+\.?\d*)\s*US\$\s*([\d,]+\.?\d*)\s*US\$\s*([\d,]+\.?\d*)\s*([\d.]+)'
            matches = re.findall(english_us_pattern, normalized_text, re.IGNORECASE)
            if matches:
                self.warnings.append(f"English US$ pattern: found {len(matches)} matches")
                all_matches.extend(matches)
            
            # Pattern 2: English dates with $ format (no US prefix)
            # Example: "1 Jan 2026 Allocated $ 1,302.18 $ 1,302.18 $ 254.04 5.12588"
            english_dollar_pattern = r'(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})\s+Allocated\s+\$\s*([\d,]+\.?\d*)\s*\$\s*([\d,]+\.?\d*)\s*\$\s*([\d,]+\.?\d*)\s*([\d.]+)'
            matches = re.findall(english_dollar_pattern, normalized_text, re.IGNORECASE)
            if matches:
                self.warnings.append(f"English $ pattern: found {len(matches)} matches")
                all_matches.extend(matches)
            
            # Pattern 3: Hebrew dates with US$ format
            # Example: "1 באוק׳ 2025 Allocated US$ 1,522.88 US$ 1,522.88 US$ 240.87 6.32241"
            hebrew_us_pattern = r'(\d{1,2}\s+ב?[א-ת]+׳?\s+\d{4})\s+Allocated\s+US\$\s*([\d,]+\.?\d*)\s*US\$\s*([\d,]+\.?\d*)\s*US\$\s*([\d,]+\.?\d*)\s*([\d.]+)'
            matches = re.findall(hebrew_us_pattern, normalized_text)
            if matches:
                self.warnings.append(f"Hebrew US$ pattern: found {len(matches)} matches")
                all_matches.extend(matches)
            
            # Pattern 4: Hebrew dates with $ format (original pattern)
            # Example: "1 באוק׳ 2025 Allocated $ 1,522.88 $ 1,522.88 $ 240.87 6.32241"
            hebrew_dollar_pattern = r'(\d{1,2}\s+ב?[א-ת]+׳?\s+\d{4})\s+Allocated\s+\$\s*([\d,]+\.?\d*)\s*\$?\s*([\d,]+\.?\d*)\s*\$\s*([\d,]+\.?\d*)\s*([\d.]+)'
            matches = re.findall(hebrew_dollar_pattern, normalized_text)
            if matches:
                self.warnings.append(f"Hebrew $ pattern: found {len(matches)} matches")
                all_matches.extend(matches)
            
            # Pattern 5: Generic flexible pattern (fallback)
            # Matches any date-like string followed by Allocated and currency amounts
            generic_pattern = r'(\d{1,2}[/\-\s]+\w+[/\-\s]+\d{4})\s+Allocated\s+(?:US\s*)?\$?\s*([\d,]+\.?\d*)\s*(?:US\s*)?\$?\s*([\d,]+\.?\d*)\s*(?:US\s*)?\$\s*([\d,]+\.?\d*)\s*([\d.]+)'
            matches = re.findall(generic_pattern, normalized_text, re.IGNORECASE)
            if matches:
                self.warnings.append(f"Generic pattern: found {len(matches)} matches")
                all_matches.extend(matches)
            
            self.warnings.append(f"Total purchase cycle matches: {len(all_matches)}")
            
            for match in all_matches:
                try:
                    date_str, contrib1, contrib2, price_str, qty_str = match
                    
                    # Parse date using flexible parser
                    acquisition_date = self._parse_hebrew_date(date_str)
                    if not acquisition_date:
                        self.warnings.append(f"Could not parse date: {date_str[:30]}")
                        continue
                    
                    # Price is the third dollar amount (contribution, available, PRICE)
                    purchase_price = Decimal(price_str.replace(',', ''))
                    quantity = Decimal(qty_str)
                    
                    # Validate price is in expected range ($50-$1000 to be more flexible)
                    if not (Decimal("50") < purchase_price < Decimal("1000")):
                        self.warnings.append(f"Skipping unusual price: ${purchase_price}")
                        continue
                    
                    # Check for duplicates
                    is_duplicate = any(
                        p.acquisition_date == acquisition_date and 
                        abs(p.quantity - quantity) < Decimal("0.001")
                        for p in self.purchases
                    )
                    
                    if not is_duplicate:
                        purchase = ESPPPurchase(
                            acquisition_date=acquisition_date,
                            purchase_price=purchase_price,
                            quantity=quantity,
                            status="Allocated (Purchase Cycles)",
                        )
                        self.purchases.append(purchase)
                        self.warnings.append(f"✓ Purchase cycle: {acquisition_date}, qty={quantity}, price=${purchase_price}")
                        
                except Exception as e:
                    self.warnings.append(f"Match parse error: {str(e)[:30]}")
                    continue
            
        except Exception as e:
            self.warnings.append(f"Purchase cycles error: {str(e)[:50]}")
    
    def _parse_purchase_cycle_line(self, line: str) -> Optional[ESPPPurchase]:
        """
        Parse a purchase cycle line.
        
        Examples (multiple locales/formats):
        - Hebrew: "1 באוק׳ 2025  Allocated  $ 1,522.88  $ 1,522.88  $ 240.87  6.32241"
        - English: "1 Jan 2026  Allocated  US$ 1,302.18  US$ 1,302.18  US$ 254.04  5.12588"
        
        Handles multiple currency formats: $, US$, USD, etc.
        """
        import re
        
        try:
            # Extract date using flexible parser
            acquisition_date = self._parse_hebrew_date(line)
            if not acquisition_date:
                return None
            
            # Find all currency amounts (handles $, US$, USD, etc.)
            # Pattern matches: $123.45, US$123.45, US$ 123.45, USD 123.45, etc.
            currency_pattern = r'(?:US\s*)?\$\s*([\d,]+\.?\d*)|USD\s*([\d,]+\.?\d*)'
            raw_matches = re.findall(currency_pattern, line, re.IGNORECASE)
            
            # Flatten matches (regex returns tuples for alternation)
            dollar_amounts = []
            for match in raw_matches:
                for val in match:
                    if val:
                        try:
                            dollar_amounts.append(Decimal(val.replace(',', '')))
                        except:
                            continue
            
            if len(dollar_amounts) < 2:
                return None
            
            # Find purchase price ($50-$1000 range to be more flexible)
            purchase_price = None
            for amount in dollar_amounts:
                if Decimal("50") < amount < Decimal("1000"):
                    purchase_price = amount
                    break
            
            if not purchase_price:
                return None
            
            # Find quantity (decimal number, not a dollar amount)
            all_decimals = re.findall(r'(\d+\.\d{2,})', line)
            quantity = None
            for num_str in all_decimals:
                try:
                    val = Decimal(num_str)
                    # Quantity is typically 0.01 to 100 range (more flexible)
                    if Decimal("0.01") < val < Decimal("100") and val not in dollar_amounts:
                        quantity = val
                        break
                except:
                    continue
            
            if not quantity:
                return None
            
            return ESPPPurchase(
                acquisition_date=acquisition_date,
                purchase_price=purchase_price,
                quantity=quantity,
                status="Allocated (Purchase Cycles)",
            )
            
        except Exception as e:
            return None
    
    async def _handle_purchase_cycles_pagination(self) -> None:
        """Handle pagination in Purchase Cycles (pages: 1234)."""
        try:
            previous_count = len(self.purchases)
            
            for page_num in range(2, 10):  # Try pages 2-9
                try:
                    # Smart wait for any previous page change to settle
                    await self._smart_wait_for_load(timeout_ms=3000)
                    
                    # Look for page number - be more specific
                    # The pagination is like "1234" where each number is clickable
                    page_btn = None
                    
                    # Try to find the exact page number link
                    all_elements = await self.page.query_selector_all("a, button, span")
                    for elem in all_elements:
                        try:
                            text = await elem.inner_text()
                            # Must be exactly the page number
                            if text.strip() == str(page_num):
                                # Check if it's clickable (not the current page)
                                class_name = await elem.get_attribute("class") or ""
                                if "active" not in class_name.lower() and "current" not in class_name.lower():
                                    page_btn = elem
                                    break
                        except:
                            continue
                    
                    if page_btn:
                        self.warnings.append(f"Clicking page {page_num}")
                        await page_btn.click()
                        await self._smart_wait_for_load(timeout_ms=5000)
                        
                        # Save page text for debugging
                        page_text = await self.page.inner_text("body")
                        Path(f"data/debug_page{page_num}_text.txt").write_text(page_text, encoding='utf-8')
                        
                        # Extract from this page
                        before_extract = len(self.purchases)
                        await self._extract_from_purchase_cycles_table()
                        after_extract = len(self.purchases)
                        
                        self.warnings.append(f"Page {page_num}: added {after_extract - before_extract} new entries")
                    else:
                        self.warnings.append(f"No more pages after {page_num - 1}")
                        break
                        
                except Exception as e:
                    self.warnings.append(f"Page {page_num} error: {str(e)[:30]}")
                    break
            
            self.warnings.append(f"Total purchases after pagination: {len(self.purchases)}")
                    
        except Exception as e:
            self.warnings.append(f"Pagination error: {str(e)[:40]}")
    
    async def _handle_pagination(self, max_pages: int = 5) -> None:
        """Handle pagination to get all historical purchases."""
        try:
            page_num = 1
            
            while page_num < max_pages:
                # Look for "Next" or pagination controls
                next_selectors = [
                    "text=Next",
                    "button:has-text('Next')",
                    "a:has-text('Next')",
                    "[aria-label='Next page']",
                    "[class*='next']",
                    "[class*='pagination'] button:last-child",
                ]
                
                next_found = False
                for selector in next_selectors:
                    try:
                        next_btn = await self.page.query_selector(selector)
                        if next_btn:
                            # Check if button is disabled
                            is_disabled = await next_btn.get_attribute("disabled")
                            if is_disabled:
                                self.warnings.append("Next button disabled - end of pages")
                                return
                            
                            self.warnings.append(f"Clicking Next page ({page_num + 1})")
                            await next_btn.click()
                            await asyncio.sleep(2)
                            
                            # Extract from this page
                            await self._extract_from_shares_table()
                            
                            page_num += 1
                            next_found = True
                            break
                    except:
                        continue
                
                if not next_found:
                    break
                    
        except Exception as e:
            self.warnings.append(f"Pagination error: {str(e)}")
    
    async def _try_csv_download(self) -> None:
        """
        Try to find and click CSV download icon/button.
        The icon looks like a spreadsheet with download arrow.
        """
        try:
            # Setup download handling
            download_path = Path("data")
            download_path.mkdir(parents=True, exist_ok=True)
            
            # Look for download icons/buttons - various selectors
            download_selectors = [
                # Icon-based selectors
                "svg[class*='download']",
                "svg[class*='export']",
                "[class*='download-icon']",
                "[class*='export-icon']",
                "[class*='csv']",
                # Button/link with download icon
                "button[aria-label*='download' i]",
                "button[aria-label*='export' i]",
                "a[aria-label*='download' i]",
                "a[aria-label*='export' i]",
                "[title*='download' i]",
                "[title*='export' i]",
                "[title*='CSV' i]",
                # Generic icon buttons near tables
                "button svg",
                "a svg",
                # Look for specific icon patterns
                "[class*='icon'][class*='file']",
                "[class*='spreadsheet']",
            ]
            
            for selector in download_selectors:
                try:
                    elements = await self.page.query_selector_all(selector)
                    for elem in elements:
                        try:
                            # Check if this looks like a download button
                            parent = await elem.evaluate_handle("el => el.parentElement")
                            parent_text = await parent.inner_text() if parent else ""
                            
                            # Get element attributes
                            aria_label = await elem.get_attribute("aria-label") or ""
                            title = await elem.get_attribute("title") or ""
                            class_name = await elem.get_attribute("class") or ""
                            
                            # Log what we found
                            self.warnings.append(f"Found element: {selector}, aria={aria_label[:30]}, title={title[:30]}, class={class_name[:30]}")
                            
                            # If it looks like a download, try clicking
                            if any(kw in (aria_label + title + class_name + parent_text).lower() 
                                   for kw in ['download', 'export', 'csv', 'excel']):
                                self.warnings.append(f"Clicking download: {selector}")
                                
                                # Setup download listener
                                async with self.page.expect_download(timeout=10000) as download_info:
                                    await elem.click()
                                    download = await download_info.value
                                    
                                    # Save the downloaded file
                                    filename = download.suggested_filename or f"download_{datetime.now().strftime('%H%M%S')}.csv"
                                    save_path = download_path / filename
                                    await download.save_as(str(save_path))
                                    
                                    self.warnings.append(f"✓ CSV downloaded: {save_path}")
                                    
                                    # Parse the CSV if it's a CSV file
                                    if filename.endswith('.csv'):
                                        await self._parse_downloaded_csv(save_path)
                                    
                                    return  # Success!
                                    
                        except Exception as e:
                            # Download might not have started, try next element
                            continue
                except Exception:
                    continue
            
            # If no download found, try clicking any icon-like elements near tables
            self.warnings.append("No download button found - trying icon search")
            
            # Look for icon images with download-like appearance
            icons = await self.page.query_selector_all("img, svg, i, span[class*='icon']")
            for icon in icons[:20]:  # Limit search
                try:
                    # Check if near a table or header
                    bbox = await icon.bounding_box()
                    if bbox and bbox['y'] < 500:  # Upper part of page
                        class_name = await icon.get_attribute("class") or ""
                        src = await icon.get_attribute("src") or ""
                        if any(kw in (class_name + src).lower() for kw in ['download', 'export', 'file', 'csv']):
                            self.warnings.append(f"Found icon: class={class_name[:30]}")
                except:
                    continue
                    
        except Exception as e:
            self.warnings.append(f"CSV download error: {str(e)[:50]}")
    
    async def _parse_downloaded_csv(self, csv_path: Path) -> None:
        """
        Parse a downloaded CSV file and extract purchase data.
        
        Handles:
        - UTF-8 with BOM (common from Excel exports)
        - Multiple column name variations
        - Various date formats
        - Different currency formats
        """
        import csv
        
        # Try multiple encodings (Excel exports often have BOM)
        encodings_to_try = ['utf-8-sig', 'utf-8', 'latin-1', 'cp1252']
        
        for encoding in encodings_to_try:
            try:
                with open(csv_path, 'r', encoding=encoding) as f:
                    reader = csv.DictReader(f)
                    
                    if not reader.fieldnames:
                        continue
                    
                    self.warnings.append(f"CSV columns ({encoding}): {list(reader.fieldnames)[:8]}")
                    
                    # Identify columns with flexible matching
                    date_col = None
                    price_col = None
                    qty_col = None
                    
                    for col in reader.fieldnames:
                        col_lower = col.lower().strip()
                        col_clean = col_lower.replace('_', ' ').replace('-', ' ')
                        
                        # Date column - be specific to avoid "Contribution amount"
                        if date_col is None:
                            if col_clean in ['contribution date', 'date', 'purchase date', 'allocation date', 'transaction date']:
                                date_col = col
                            elif 'date' in col_clean and 'amount' not in col_clean and 'modified' not in col_clean:
                                date_col = col
                        
                        # Price column - be specific to avoid "Purchase price (unit)" or similar
                        if price_col is None:
                            if col_clean in ['purchase price', 'price', 'unit price', 'cost']:
                                price_col = col
                            elif 'purchase' in col_clean and 'price' in col_clean and 'unit' not in col_clean:
                                price_col = col
                        
                        # Quantity column - be specific to get "Purchased shares"
                        if qty_col is None:
                            if col_clean in ['purchased shares', 'quantity', 'shares', 'units', 'share quantity']:
                                qty_col = col
                            elif ('share' in col_clean or 'quantity' in col_clean) and 'transact' not in col_clean:
                                qty_col = col
                    
                    self.warnings.append(f"CSV column mapping: date={date_col}, price={price_col}, qty={qty_col}")
                    
                    if not (date_col and price_col and qty_col):
                        self.warnings.append(f"Missing required columns in CSV")
                        continue
                    
                    row_count = 0
                    for row in reader:
                        try:
                            row_count += 1
                            
                            # Parse values with flexible currency handling
                            date_str = row.get(date_col, '').strip()
                            price_raw = row.get(price_col, '').strip()
                            qty_raw = row.get(qty_col, '').strip()
                            
                            if not (date_str and price_raw and qty_raw):
                                continue
                            
                            # Clean price - remove currency symbols and formatting
                            price_str = self._clean_currency_value(price_raw)
                            qty_str = qty_raw.replace(',', '').strip()
                            
                            if not (price_str and qty_str):
                                continue
                            
                            # Parse date using flexible parser
                            acquisition_date = self._parse_hebrew_date(date_str)
                            
                            if acquisition_date:
                                try:
                                    purchase = ESPPPurchase(
                                        acquisition_date=acquisition_date,
                                        purchase_price=Decimal(price_str),
                                        quantity=Decimal(qty_str),
                                        status="From CSV",
                                    )
                                    
                                    # Check for duplicates
                                    is_dup = any(
                                        p.acquisition_date == purchase.acquisition_date and 
                                        abs(p.quantity - purchase.quantity) < Decimal("0.001")
                                        for p in self.purchases
                                    )
                                    
                                    if not is_dup:
                                        self.purchases.append(purchase)
                                        self.warnings.append(f"✓ CSV: {acquisition_date}, qty={qty_str}")
                                except (ValueError, InvalidOperation) as e:
                                    self.warnings.append(f"CSV row {row_count} value error: {str(e)[:30]}")
                            else:
                                self.warnings.append(f"CSV row {row_count}: could not parse date '{date_str[:20]}'")
                                        
                        except Exception as e:
                            continue
                            
                    self.warnings.append(f"CSV parsing complete. Total purchases: {len(self.purchases)}")
                    return  # Success - exit the encoding loop
                    
            except UnicodeDecodeError:
                continue
            except Exception as e:
                self.warnings.append(f"CSV parse error ({encoding}): {str(e)[:50]}")
                continue
        
        self.warnings.append("Failed to parse CSV with any encoding")
    
    def _clean_currency_value(self, value: str) -> str:
        """
        Clean a currency value string, removing symbols and formatting.
        
        Handles: $, US$, USD, €, EUR, £, GBP, ₪, ILS, etc.
        """
        import re
        
        if not value:
            return ''
        
        # Remove common currency symbols and codes
        cleaned = value.strip()
        
        # Remove currency codes and symbols
        currency_patterns = [
            r'US\s*\$',      # US$ or US $
            r'USD\s*',       # USD
            r'EUR\s*',       # EUR
            r'GBP\s*',       # GBP
            r'ILS\s*',       # ILS
            r'₪',            # Israeli Shekel symbol
            r'€',            # Euro symbol
            r'£',            # Pound symbol
            r'\$',           # Dollar symbol (last to not interfere with US$)
        ]
        
        for pattern in currency_patterns:
            cleaned = re.sub(pattern, '', cleaned, flags=re.IGNORECASE)
        
        # Remove thousands separators and normalize
        cleaned = cleaned.replace(',', '').replace(' ', '').strip()
        
        return cleaned
    
    async def _click_plan_details(self) -> bool:
        """Click 'Plan details' button to navigate to Plan Details page."""
        plan_details_selectors = [
            "text=Plan details",
            "button:has-text('Plan details')",
            "a:has-text('Plan details')",
            "span:has-text('Plan details')",
            "[class*='plan-details']",
            "text=Plan Details",
        ]
        
        for selector in plan_details_selectors:
            try:
                elements = await self.page.query_selector_all(selector)
                for element in elements:
                    try:
                        button_text = await element.inner_text()
                        if 'plan details' in button_text.lower():
                            self.warnings.append(f"Clicking 'Plan details' ({selector})")
                            self.safety.safe_click(element, button_text, selector)
                            await element.click()
                            # Use domcontentloaded instead of networkidle - MUCH faster
                            await self.page.wait_for_load_state("domcontentloaded", timeout=3000)
                            await self._quick_sleep(0.5)  # Brief pause for SPA rendering
                            return True
                    except:
                        continue
            except:
                continue
        
        self.warnings.append("Could not find 'Plan details' button")
        return False
    
    async def _click_see_more(self) -> bool:
        """Click the 'See more' button to expand the Shares table (under AVAILABLE section)."""
        try:
            print("[DEBUG] _click_see_more: Starting...")
            
            # First, scroll down to find the AVAILABLE/Shares section
            await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            await self._quick_sleep(0.2)  # Minimal scroll settle time
            
            print("[DEBUG] _click_see_more: Scrolled, looking for 'See more'...")
            
            # Try the fastest approach first - direct text locator
            try:
                see_more = self.page.get_by_text("See more", exact=True).first
                if await see_more.is_visible():
                    print("[DEBUG] _click_see_more: Found via get_by_text, clicking...")
                    await see_more.click()
                    await self._quick_sleep(0.3)
                    print("[DEBUG] _click_see_more: Clicked!")
                    return True
            except Exception as e:
                print(f"[DEBUG] _click_see_more: get_by_text failed: {e}")
            
            # Fallback: query selector
            print("[DEBUG] _click_see_more: Trying query_selector...")
            elements = await self.page.query_selector_all("text=See more")
            print(f"[DEBUG] _click_see_more: Found {len(elements)} elements")
            
            for i, element in enumerate(elements):
                try:
                    is_visible = await element.is_visible()
                    if is_visible:
                        print(f"[DEBUG] _click_see_more: Clicking element {i}...")
                        await element.click()
                        await self._quick_sleep(0.3)
                        print("[DEBUG] _click_see_more: Success!")
                        return True
                except Exception as e:
                    print(f"[DEBUG] _click_see_more: Element {i} failed: {e}")
                    continue
            
            print("[DEBUG] _click_see_more: No elements worked")
            return False
        except Exception as e:
            print(f"[DEBUG] _click_see_more: Exception: {e}")
            self.warnings.append(f"See more click error: {str(e)[:50]}")
            return False
    
    async def _extract_from_shares_table(self) -> None:
        """
        Extract purchase data from the expanded Shares table.
        
        Table columns (from screenshot):
        [0] Participation: "Purchase Shares" or "Dividend Shares"
        [1] Allocation date: "31 2025 בדצמ'" (Hebrew date)
        [2] Quantity: "0.08135"
        [3] Purchase FMV: "$ 298.86" (THE FMV - provided by EquatePlus!)
        [4] Purchase price: "$ 254.04" (discounted price)
        [5] Gain per share: "$ 46.50"
        [6] Estimated value: "$ 24.45"
        [7] Qualified from: "2 2027 ביולי"
        """
        import re
        
        purchases_found = 0
        
        try:
            # First, try text-based extraction (more reliable for EquatePlus SPA)
            page_text = await self.page.inner_text("body")
            self.warnings.append(f"Shares table text extraction: {len(page_text)} chars")
            
            # Look for "Purchase Shares" entries in the text
            # Format in page text:
            # Purchase Shares
            # Click here for more details.
            # 	31 בדצמ׳ 2025	0.08135	$ 298.86	$ 254.04
            
            lines = page_text.split('\n')
            self.warnings.append(f"Scanning {len(lines)} lines for Purchase Shares...")
            print(f"[DEBUG] Scanning {len(lines)} lines for Purchase Shares...")
            
            i = 0
            while i < len(lines):
                line = lines[i].strip()
                
                # Found a "Purchase Shares" entry
                if line == "Purchase Shares":
                    self.warnings.append(f"📍 Found 'Purchase Shares' at line {i}")
                    print(f"[DEBUG] 📍 Found 'Purchase Shares' at line {i}")
                    
                    # Look for the data line (usually 1-3 lines after, starts with tab or has date pattern)
                    for j in range(i+1, min(i+5, len(lines))):
                        data_line = lines[j]
                        print(f"[DEBUG]    Checking line {j}: '{data_line[:60]}...' has_tab={chr(9) in data_line}")
                        
                        # Check if this line has the data (contains tab-separated values or date pattern)
                        # Hebrew date patterns: "31 בדצמ׳ 2025" or numbers followed by Hebrew text
                        if '\t' in data_line or re.search(r'\d+\s+\d{4}', data_line) or re.search(r'\d+\s+ב[א-ת]', data_line):
                            self.warnings.append(f"   Data line {j}: {data_line[:80]}...")
                            print(f"[DEBUG]    ✓ Data line found at {j}")
                            
                            # Split by tabs and parse
                            parts = [p.strip() for p in data_line.split('\t') if p.strip()]
                            self.warnings.append(f"   Parts ({len(parts)}): {parts[:4]}...")
                            print(f"[DEBUG]    Parts ({len(parts)}): {parts[:4]}")
                            
                            if len(parts) >= 3:
                                print(f"[DEBUG]    Calling _parse_shares_text_row...")
                                purchase = self._parse_shares_text_row(parts)
                                if purchase:
                                    self.purchases.append(purchase)
                                    purchases_found += 1
                                    self.warnings.append(f"   ✅ Parsed: {purchase.acquisition_date}, qty={purchase.quantity}, FMV=${purchase.fmv_per_share}")
                                    print(f"[DEBUG]    ✅ SUCCESS: {purchase.acquisition_date}")
                                else:
                                    self.warnings.append(f"   ❌ Failed to parse row")
                                    print(f"[DEBUG]    ❌ FAILED to parse row")
                            else:
                                self.warnings.append(f"   ⚠️ Not enough parts ({len(parts)})")
                                print(f"[DEBUG]    ⚠️ Not enough parts")
                            break
                    
                    i += 1
                else:
                    i += 1
            
            self.warnings.append(f"✅ Text extraction found {purchases_found} Purchase Shares entries")
            
            # Fallback: Try HTML table selectors if text extraction found nothing
            if purchases_found == 0:
                self.warnings.append("Trying HTML table selectors as fallback...")
                table_selectors = [
                    "table tbody tr",
                    "table tr",
                    "[role='row']",
                    "tr",
                ]
                
                for selector in table_selectors:
                    rows = await self.page.query_selector_all(selector)
                    self.warnings.append(f"Found {len(rows)} rows with '{selector}'")
                    
                    if len(rows) > 0:
                        for row in rows:
                            try:
                                row_text = await row.inner_text()
                                
                                # Only process "Purchase Shares" rows (skip Dividend Shares)
                                if "Purchase Shares" not in row_text:
                                    continue
                                
                                self.warnings.append(f"Found Purchase row: {row_text[:80]}...")
                                
                                # Get all cells
                                cells = await row.query_selector_all("td, [role='cell']")
                                cell_values = []
                                for cell in cells:
                                    cell_text = await cell.inner_text()
                                    cell_values.append(cell_text.strip())
                                
                                self.warnings.append(f"Cells: {cell_values}")
                                
                                # Parse the row
                                purchase = self._parse_shares_table_row(cell_values)
                                if purchase:
                                    self.purchases.append(purchase)
                                    self.warnings.append(f"✓ Extracted: {purchase.acquisition_date}, qty={purchase.quantity}, price=${purchase.purchase_price}")
                                    
                            except Exception as e:
                                self.warnings.append(f"Row error: {str(e)[:40]}")
                                continue
                        
                        # If we found rows, don't try other selectors
                        if self.purchases:
                            break
            
        except Exception as e:
            self.warnings.append(f"Table extraction error: {str(e)}")
    
    def _parse_shares_text_row(self, parts: List[str]) -> Optional[ESPPPurchase]:
        """
        Parse a Purchase Shares row from text extraction.
        
        Parts from tab-separated text:
        [0] Date: "31 בדצמ׳ 2025" (Hebrew date)
        [1] Quantity: "0.08135"
        [2] FMV: "$ 298.86"
        [3] Purchase price: "$ 254.04"
        ...
        """
        import re
        from datetime import date
        
        try:
            self.warnings.append(f"   🔍 Parsing row with {len(parts)} parts")
            print(f"[DEBUG]       🔍 Parsing row with {len(parts)} parts: {parts[:4]}")
            
            if len(parts) < 3:
                self.warnings.append(f"   ❌ Not enough parts: {parts}")
                print(f"[DEBUG]       ❌ Not enough parts")
                return None
            
            # Parse date (first part)
            self.warnings.append(f"   📅 Parsing date: '{parts[0]}'")
            print(f"[DEBUG]       📅 Parsing date: '{parts[0]}'")
            purchase_date = self._parse_hebrew_date(parts[0])
            print(f"[DEBUG]       Date result: {purchase_date}")
            if not purchase_date:
                self.warnings.append(f"   ❌ Could not parse date: '{parts[0]}'")
                print(f"[DEBUG]       ❌ Date is None, returning")
                return None
            self.warnings.append(f"   ✅ Date parsed: {purchase_date}")
            print(f"[DEBUG]       ✅ Date OK: {purchase_date}")
            
            # Parse quantity (second part)
            self.warnings.append(f"   📊 Parsing quantity: '{parts[1]}'")
            print(f"[DEBUG]       📊 Parsing quantity: '{parts[1]}'")
            qty_match = re.search(r'([\d.]+)', parts[1])
            if not qty_match:
                self.warnings.append(f"   ❌ Could not parse quantity: '{parts[1]}'")
                print(f"[DEBUG]       ❌ Quantity parse failed")
                return None
            quantity = Decimal(qty_match.group(1))
            self.warnings.append(f"   ✅ Quantity: {quantity}")
            print(f"[DEBUG]       ✅ Quantity: {quantity}")
            
            # Parse FMV (third part) - this is the Purchase FMV
            fmv = Decimal("0")
            if len(parts) > 2 and parts[2]:
                self.warnings.append(f"   💰 Parsing FMV: '{parts[2]}'")
                print(f"[DEBUG]       💰 Parsing FMV: '{parts[2]}'")
                fmv_match = re.search(r'(?:US\s*)?\$?\s*([\d.]+)', parts[2].replace(',', ''))
                if fmv_match:
                    fmv = Decimal(fmv_match.group(1))
                    self.warnings.append(f"   ✅ FMV: ${fmv}")
                    print(f"[DEBUG]       ✅ FMV: ${fmv}")
            
            # Parse purchase price (fourth part) - discounted price
            purchase_price = Decimal("0")
            if len(parts) > 3 and parts[3]:
                price_match = re.search(r'(?:US\s*)?\$?\s*([\d.]+)', parts[3].replace(',', ''))
                if price_match:
                    purchase_price = Decimal(price_match.group(1))
                    print(f"[DEBUG]       ✅ Price: ${purchase_price}")
            
            self.warnings.append(f"   ✅ Creating ESPPPurchase: date={purchase_date}, qty={quantity}, fmv=${fmv}")
            print(f"[DEBUG]       ✅ Creating ESPPPurchase: date={purchase_date}, qty={quantity}, fmv=${fmv}, price=${purchase_price}")
            
            purchase = ESPPPurchase(
                acquisition_date=purchase_date,
                quantity=quantity,
                purchase_price=purchase_price,
                fmv_per_share=fmv
            )
            print(f"[DEBUG]       ✅ ESPPPurchase created successfully!")
            return purchase
            
        except Exception as e:
            import traceback
            self.warnings.append(f"   ❌ Parse error: {str(e)}")
            print(f"[DEBUG]       ❌ EXCEPTION: {str(e)}")
            print(f"[DEBUG]       Traceback: {traceback.format_exc()}")
            return None
    
    def _parse_shares_table_row(self, cells: List[str]) -> Optional[ESPPPurchase]:
        """
        Parse a row from the Shares table.
        
        CURRENT SHARES TABLE (Plan Details page - after clicking "See more"):
        [0] "Purchase Shares" (Participation type)
        [1] "31 2025 בדצמ'" (Allocation date)
        [2] "0.08135" (Quantity)
        [3] "$ 298.86" (Purchase FMV)
        [4] "$ 254.04" (Purchase price - discounted)
        [5] "$ 46.16" (Gain per share)
        [6] "$ 24.42" (Estimated value)
        [7] "2 ביולי 2027" (Qualified from - important for tax!)
        
        ARCHIVED TABLE (Open Archive page):
        [0] Plan name ("IBM Employees Stock Purchase Plan...")
        [1] Type ("Purchase Shares")
        [2] Date ("1 בדצמ׳ 2025")
        [3] Quantity ("10.39989")
        [4] Quantity again
        [5] Status ("Distributed")
        """
        import re
        
        try:
            if len(cells) < 4:
                return None
            
            # Determine which table format we're dealing with
            # Archived table: cells[1] == "Purchase Shares", date is in cells[2]
            # Current shares: cells[0] starts with "Purchase", date is in cells[1]
            
            if cells[1] == "Purchase Shares" or "Purchase Shares" in cells[1]:
                # ARCHIVED TABLE FORMAT
                # [0] = Plan name
                # [1] = "Purchase Shares"
                # [2] = Date
                # [3] = Quantity
                
                acquisition_date = self._parse_hebrew_date(cells[2])
                if not acquisition_date:
                    self.warnings.append(f"Could not parse date: {cells[2]}")
                    return None
                
                qty_match = re.search(r'([\d.]+)', cells[3])
                if not qty_match:
                    return None
                quantity = Decimal(qty_match.group(1))
                
                # Archived table doesn't have price/FMV - we'll calculate later
                # Use a placeholder that will be replaced by calculator
                status = "Archived/Distributed"
                
                self.warnings.append(f"✓ Archived: {acquisition_date}, qty={quantity}")
                
                return ESPPPurchase(
                    acquisition_date=acquisition_date,
                    purchase_price=Decimal("0"),  # Will need to be looked up
                    quantity=quantity,
                    status=status,
                )
                
            elif "Purchase" in cells[0]:
                # CURRENT SHARES TABLE FORMAT
                acquisition_date = self._parse_hebrew_date(cells[1])
                if not acquisition_date:
                    self.warnings.append(f"Could not parse date: {cells[1]}")
                    return None
                
                qty_match = re.search(r'([\d.]+)', cells[2])
                if not qty_match:
                    return None
                quantity = Decimal(qty_match.group(1))
                
                # Parse FMV (cells[3]) - handles $, US$, USD formats
                fmv = None
                if len(cells) > 3 and cells[3]:
                    fmv_match = re.search(r'(?:US\s*)?\$?\s*([\d.]+)', cells[3].replace(',', ''))
                    if fmv_match:
                        fmv = Decimal(fmv_match.group(1))
                        self.warnings.append(f"Found FMV: ${fmv}")
                
                # Parse purchase price (cells[4]) - handles $, US$, USD formats
                purchase_price = Decimal("0")
                if len(cells) > 4 and cells[4]:
                    price_match = re.search(r'(?:US\s*)?\$?\s*([\d.]+)', cells[4].replace(',', ''))
                    if price_match:
                        purchase_price = Decimal(price_match.group(1))
                
                # Parse "Qualified from" date (cells[7])
                qualified_from = None
                if len(cells) > 7 and cells[7]:
                    qualified_from = self._parse_hebrew_date(cells[7])
                
                status_parts = []
                if fmv:
                    status_parts.append(f"FMV=${fmv}")
                if qualified_from:
                    status_parts.append(f"Qualified from {qualified_from}")
                status = ", ".join(status_parts) if status_parts else "Allocated"
                
                purchase = ESPPPurchase(
                    acquisition_date=acquisition_date,
                    purchase_price=purchase_price,
                    quantity=quantity,
                    status=status,
                )
                
                if fmv:
                    purchase.fmv_per_share = fmv
                
                self.warnings.append(f"✓ Current: {acquisition_date}, qty={quantity}, price=${purchase_price}")
                
                return purchase
            
            return None
            
        except Exception as e:
            self.warnings.append(f"Parse error: {str(e)}")
            return None
    
    def _extract_purchase_shares_from_text(self, page_text: str) -> None:
        """
        Fallback: Extract Purchase Shares from page text.
        
        Looks for patterns like:
        "Purchase Shares 31 2025 בדצמ' 0.08135 $ 298.86 $ 254.04 ..."
        """
        import re
        
        lines = page_text.split('\n')
        
        for i, line in enumerate(lines):
            line = line.strip()
            
            # Only look for Purchase Shares lines
            if "Purchase Shares" not in line:
                continue
            
            self.warnings.append(f"Text extraction found: {line[:80]}...")
            
            # Get context (this line and next few)
            context = ' '.join(lines[i:min(len(lines), i+3)])
            
            # Find date (Hebrew: "31 2025 בדצמ'")
            acquisition_date = self._parse_hebrew_date(context)
            if not acquisition_date:
                continue
            
            # Find all decimal numbers
            numbers = re.findall(r'([\d,]+\.[\d]+)', context)
            numbers = [n.replace(',', '') for n in numbers]
            
            if len(numbers) < 3:
                continue
            
            # First number is usually quantity (small), next two are FMV and price (larger)
            try:
                # Sort to identify quantity (smallest) vs prices (larger)
                float_nums = [(float(n), n) for n in numbers]
                float_nums.sort()
                
                # Quantity is smallest (0.08135)
                quantity = Decimal(float_nums[0][1])
                
                # FMV and price are larger ($200-$400 range)
                prices = [Decimal(n) for f, n in float_nums if 100 < f < 500]
                
                if len(prices) >= 2:
                    fmv = max(prices[:2])
                    purchase_price = min(prices[:2])
                elif len(prices) == 1:
                    purchase_price = prices[0]
                    fmv = None
                else:
                    continue
                
                purchase = ESPPPurchase(
                    acquisition_date=acquisition_date,
                    purchase_price=purchase_price,
                    quantity=quantity,
                    status=f"FMV=${fmv}" if fmv else "Allocated",
                )
                
                if fmv:
                    purchase.fmv_per_share = fmv
                
                self.purchases.append(purchase)
                self.warnings.append(f"✓ Text extracted: {acquisition_date}, qty={quantity}")
                
            except Exception as e:
                self.warnings.append(f"Text parse error: {str(e)[:40]}")
    
    def _extract_from_text(self, page_text: str) -> None:
        """
        Extract purchase data from raw page text.
        Works better for SPAs where DOM selectors might not work.
        
        Looks for patterns like:
        - "Purchase Shares" followed by date, quantity, FMV, price
        - Hebrew dates like "31 2025 בדצמ'"
        - Price patterns like "$ 298.86" or "$254.04"
        
        FILTERS OUT:
        - Stock price chart data (has timestamps like "22:32")
        - Current dates (today/yesterday) 
        """
        import re
        from datetime import datetime, timedelta
        
        # Filter out lines that are stock price data (not ESPP purchases)
        # Stock prices have timestamps like "בשעה 22:32" (Hebrew for "at time")
        def is_stock_price_data(line: str) -> bool:
            # Has timestamp pattern (time of day)
            if re.search(r'בשעה\s*\d{1,2}:\d{2}', line):
                return True
            # Has time pattern HH:MM without date context
            if re.search(r'\d{1,2}:\d{2}(?:\s|$)', line):
                return True
            return False
        
        # ESPP purchases have specific quantities (fractional shares)
        def looks_like_espp_quantity(text: str) -> bool:
            # ESPP quantities are usually 0.xxx to small numbers with many decimals
            match = re.search(r'\b(\d+\.\d{2,})\b', text)
            if match:
                val = float(match.group(1))
                # Typical ESPP purchase quantities
                return 0.01 < val < 50
            return False
        
        # Split into lines and look for purchase-related lines
        lines = page_text.split('\n')
        
        for i, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue
            
            # Skip stock price data
            if is_stock_price_data(line):
                continue
            
            # Look for lines that might contain ESPP purchase data
            # Must have: year AND dollar amount AND looks like ESPP quantity
            if re.search(r'\b202[4-6]\b', line) and '$' in line:
                # Additional filter: should have fractional quantity
                if looks_like_espp_quantity(line):
                    self.warnings.append(f"Potential ESPP purchase: {line[:100]}...")
                    
                    # Try to parse this line
                    purchase = self._parse_text_line(line)
                    if purchase:
                        self.purchases.append(purchase)
                        continue
                    
                    # Maybe the data spans multiple lines - look at context
                    context = '\n'.join(lines[max(0, i-2):min(len(lines), i+3)])
                    purchase = self._parse_text_line(context)
                    if purchase and purchase not in self.purchases:
                        self.purchases.append(purchase)
    
    def _parse_text_line(self, text: str) -> Optional[ESPPPurchase]:
        """
        Parse a text line/block for ESPP purchase data.
        
        Valid ESPP purchases have:
        - Past dates (not today)
        - Fractional quantities (like 0.1023, 5.8977)
        - Discounted prices ($200-400 range)
        """
        import re
        from datetime import datetime
        
        try:
            # Skip if this looks like stock price data (has time)
            if re.search(r'\d{1,2}:\d{2}', text):
                return None
            
            # Find year
            year_match = re.search(r'\b(202[4-6])\b', text)
            if not year_match:
                return None
            year = int(year_match.group(1))
            
            # Find day (1-31 at start or after space)
            day_match = re.search(r'(?:^|\s)([1-9]|[12][0-9]|3[01])(?:\s|$)', text)
            day = int(day_match.group(1)) if day_match else None
            
            # Find month (Hebrew or English)
            month = self._find_month(text)
            
            if not all([year, month, day]):
                return None
            
            acquisition_date = date(year, month, day)
            
            # Skip if date is too recent (last 7 days) - likely stock price data
            today = datetime.now().date()
            if (today - acquisition_date).days < 7:
                return None
            
            # Find all decimal numbers
            numbers = re.findall(r'[\d,]+\.\d+', text)
            numbers = [float(n.replace(',', '')) for n in numbers if n]
            
            if len(numbers) < 2:
                return None
            
            # Separate prices and quantities
            # Prices: $100-500 range (IBM stock prices)
            # Quantities: typically small fractional numbers for ESPP
            prices = [n for n in numbers if 100 < n < 500]
            
            # Quantities should be fractional (has multiple decimal places)
            quantities = []
            for n in numbers:
                if 0.01 < n < 50 and n not in prices:
                    # Check if it has meaningful decimal places (not just .00)
                    str_n = str(n)
                    if '.' in str_n:
                        decimals = str_n.split('.')[1]
                        # ESPP quantities usually have 4-6 decimal places
                        if len(decimals) >= 2:
                            quantities.append(n)
            
            if not prices or not quantities:
                return None
            
            # FMV is usually higher than purchase price (discounted)
            fmv = max(prices) if len(prices) >= 2 else prices[0]
            purchase_price = min(prices) if len(prices) >= 2 else prices[0]
            quantity = quantities[0]
            
            return ESPPPurchase(
                acquisition_date=acquisition_date,
                purchase_price=Decimal(str(purchase_price)),
                quantity=Decimal(str(quantity)),
                fmv_per_share=Decimal(str(fmv)),
            )
            
        except Exception as e:
            self.warnings.append(f"Text parse error: {str(e)[:50]}")
            return None
    
    def _find_month(self, text: str) -> Optional[int]:
        """Find month number from Hebrew or English text."""
        hebrew_months = {
            'ינואר': 1, 'ינו': 1, 'Jan': 1,
            'פברואר': 2, 'פבר': 2, 'Feb': 2,
            'מרץ': 3, 'מרס': 3, 'Mar': 3,
            'אפריל': 4, 'אפר': 4, 'Apr': 4,
            'מאי': 5, 'May': 5,
            'יוני': 6, 'יונ': 6, 'Jun': 6,
            'יולי': 7, 'יול': 7, 'Jul': 7,
            'אוגוסט': 8, 'אוג': 8, 'Aug': 8,
            'ספטמבר': 9, 'ספט': 9, 'Sep': 9,
            'אוקטובר': 10, 'אוק': 10, 'Oct': 10,
            'נובמבר': 11, 'נוב': 11, 'Nov': 11,
            'דצמבר': 12, 'דצמ': 12, 'Dec': 12,
        }
        
        for name, num in hebrew_months.items():
            if name in text:
                return num
        return None

    async def _extract_from_plan_details_table(self) -> None:
        """
        Extract purchase data from the Plan Details table.
        
        The table has columns:
        - Participation (Purchase Shares / Dividend Shares)
        - Allocation date
        - Quantity
        - Purchase FMV (Fair Market Value - this is what we need!)
        - Purchase price (discounted price)
        - Gain per share
        - Estimated value
        """
        try:
            # Wait longer for dynamic content
            await asyncio.sleep(3)
            
            # Get page text (more reliable than DOM for SPAs)
            page_text = await self.page.inner_text("body")
            self.warnings.append(f"Plan details page text: {len(page_text)} chars")
            
            # Save for debugging
            Path("data/debug_plan_details_text.txt").write_text(page_text, encoding='utf-8')
            self.warnings.append("Saved: data/debug_plan_details_text.txt")
            
            # Try text-based extraction first
            self._extract_from_text(page_text)
            
            if self.purchases:
                self.warnings.append(f"Found {len(self.purchases)} from text extraction")
                return
            
            # Save current page content for debugging
            content = await self.page.content()
            Path("data/debug_plan_details_page.html").write_text(content, encoding='utf-8')
            self.warnings.append("Saved: data/debug_plan_details_page.html")
            
            # Find all table rows
            rows = await self.page.query_selector_all("table tbody tr, tr")
            self.warnings.append(f"Found {len(rows)} table rows")
            
            for row in rows:
                try:
                    row_text = await row.inner_text()
                    
                    # Skip header rows and dividend rows (we only want Purchase Shares)
                    if 'Participation' in row_text or 'Dividend' in row_text.split('\n')[0]:
                        continue
                    
                    # Check if this is a Purchase Shares row
                    if 'Purchase' in row_text or 'Shares' in row_text:
                        self.warnings.append(f"Found purchase row: {row_text[:100]}...")
                        
                        # Get all cells in this row
                        cells = await row.query_selector_all("td")
                        cell_texts = []
                        for cell in cells:
                            cell_text = await cell.inner_text()
                            cell_texts.append(cell_text.strip())
                        
                        self.warnings.append(f"Row cells: {cell_texts}")
                        
                        # Parse the row data
                        # Expected order: Participation, Date, Quantity, FMV, Price, Gain, Value
                        purchase = self._parse_plan_details_row(cell_texts, row_text)
                        if purchase:
                            self.purchases.append(purchase)
                            self.warnings.append(f"Extracted purchase: {purchase.acquisition_date}, qty={purchase.quantity}")
                            
                except Exception as e:
                    self.warnings.append(f"Row parse error: {str(e)[:50]}")
                    continue
                    
            self.warnings.append(f"Total purchases extracted: {len(self.purchases)}")
            
        except Exception as e:
            self.warnings.append(f"Table extraction error: {str(e)}")
    
    def _parse_plan_details_row(self, cells: List[str], full_row_text: str) -> Optional[ESPPPurchase]:
        """
        Parse a row from the Plan Details table.
        
        Columns (based on screenshot):
        [0] Participation - "Purchase Shares"
        [1] Allocation date - "31 2025 בדצמ'" (Hebrew date)
        [2] Quantity - "0.08135"
        [3] Purchase FMV - "$ 298.86"
        [4] Purchase price - "$ 254.04"
        [5] Gain per share - "$ 48.80"
        [6] Estimated value - "$ 24.64"
        """
        import re
        
        try:
            # We need at least date, quantity, and price
            if len(cells) < 5:
                return None
            
            # Find the date - look for year 2024/2025/2026
            acquisition_date = None
            for cell in cells:
                if re.search(r'\b202[4-6]\b', cell):
                    acquisition_date = self._parse_hebrew_date(cell)
                    if acquisition_date:
                        break
            
            # Find quantity (small decimal number, typically 0.xxx to xx.xxx)
            quantity = None
            for cell in cells:
                clean = cell.replace('$', '').replace(',', '').strip()
                if re.match(r'^[\d]+\.[\d]+$', clean):
                    val = float(clean)
                    # Quantity is typically between 0.01 and 50
                    if 0.01 < val < 50:
                        quantity = Decimal(clean)
                        break
            
            # Find purchase price (larger number with $, typically $200-$400)
            purchase_price = None
            fmv = None
            for cell in cells:
                if '$' in cell:
                    clean = cell.replace('$', '').replace(',', '').strip()
                    try:
                        val = float(clean)
                        # Price is typically $100-$500
                        if 100 < val < 500:
                            if fmv is None:
                                fmv = Decimal(clean)  # First price is FMV
                            elif purchase_price is None:
                                purchase_price = Decimal(clean)  # Second is purchase price
                    except ValueError:
                        continue
            
            if acquisition_date and quantity and purchase_price:
                return ESPPPurchase(
                    acquisition_date=acquisition_date,
                    purchase_price=purchase_price,
                    quantity=quantity,
                    fmv_per_share=fmv,  # Store FMV if we have it
                )
            
            return None
            
        except Exception as e:
            self.warnings.append(f"Row parse error: {str(e)[:50]}")
            return None
    
    def _parse_hebrew_date(self, text: str) -> Optional[date]:
        """
        Parse date from multiple formats (Hebrew, English, ISO, etc.)
        
        Supports:
        - Hebrew: '31 2025 בדצמ'', '1 בינו׳ 2026'
        - English: '1 Jan 2026', 'Jan 1, 2026', '1 January 2026', 'January 1, 2026'
        - ISO: '2026-01-01'
        - Slash formats: '01/01/2026', '1/1/2026'
        
        This method is locale-agnostic and tries multiple formats.
        """
        import re
        from datetime import datetime as dt
        
        if not text or not text.strip():
            return None
        
        text_clean = text.strip()
        
        # Hebrew month mappings (full and abbreviated, with/without geresh ׳)
        hebrew_months = {
            'ינואר': 1, 'ינו': 1, 'בינו': 1, "ינו׳": 1, "בינו׳": 1,
            'פברואר': 2, 'פבר': 2, 'בפבר': 2, "פבר׳": 2, "בפבר׳": 2,
            'מרץ': 3, 'מרס': 3, 'במרץ': 3, 'במרס': 3, "מרץ׳": 3, "במרץ׳": 3,
            'אפריל': 4, 'אפר': 4, 'באפר': 4, "אפר׳": 4, "באפר׳": 4,
            'מאי': 5, 'במאי': 5,
            'יוני': 6, 'יונ': 6, 'ביונ': 6, "יונ׳": 6, "ביונ׳": 6, 'ביוני': 6,
            'יולי': 7, 'יול': 7, 'ביול': 7, "יול׳": 7, "ביול׳": 7, 'ביולי': 7,
            'אוגוסט': 8, 'אוג': 8, 'באוג': 8, "אוג׳": 8, "באוג׳": 8,
            'ספטמבר': 9, 'ספט': 9, 'בספט': 9, "ספט׳": 9, "בספט׳": 9,
            'אוקטובר': 10, 'אוק': 10, 'באוק': 10, "אוק׳": 10, "באוק׳": 10,
            'נובמבר': 11, 'נוב': 11, 'בנוב': 11, "נוב׳": 11, "בנוב׳": 11,
            'דצמבר': 12, 'דצמ': 12, 'בדצמ': 12, "דצמ׳": 12, "בדצמ׳": 12,
        }
        
        # English month mappings (full and abbreviated, case-insensitive)
        english_months = {
            'jan': 1, 'january': 1,
            'feb': 2, 'february': 2,
            'mar': 3, 'march': 3,
            'apr': 4, 'april': 4,
            'may': 5,
            'jun': 6, 'june': 6,
            'jul': 7, 'july': 7,
            'aug': 8, 'august': 8,
            'sep': 9, 'sept': 9, 'september': 9,
            'oct': 10, 'october': 10,
            'nov': 11, 'november': 11,
            'dec': 12, 'december': 12,
        }
        
        try:
            # Strategy 1: Try standard date formats first (most reliable)
            standard_formats = [
                '%d %b %Y',      # 1 Jan 2026
                '%d %B %Y',      # 1 January 2026
                '%b %d, %Y',     # Jan 1, 2026
                '%B %d, %Y',     # January 1, 2026
                '%b %d %Y',      # Jan 1 2026
                '%B %d %Y',      # January 1 2026
                '%Y-%m-%d',      # 2026-01-01 (ISO)
                '%d/%m/%Y',      # 01/01/2026 (European)
                '%m/%d/%Y',      # 01/01/2026 (US)
                '%d-%m-%Y',      # 01-01-2026
                '%m-%d-%Y',      # 01-01-2026
                '%d.%m.%Y',      # 01.01.2026 (German/European)
            ]
            
            for fmt in standard_formats:
                try:
                    return dt.strptime(text_clean, fmt).date()
                except ValueError:
                    continue
            
            # Strategy 2: Extract components manually (for Hebrew and mixed formats)
            print(f"[DEBUG]          Strategy 2: manual parsing of '{text}'")
            
            # Find year (2020-2030 range to be future-proof)
            year_match = re.search(r'(20[2-3][0-9])', text)
            if not year_match:
                self.warnings.append(f"      Date parse: no year found in '{text}'")
                print(f"[DEBUG]          ❌ No year found")
                return None
            year = int(year_match.group(1))
            self.warnings.append(f"      Date parse: year={year}")
            print(f"[DEBUG]          Year: {year}")
            
            # Find day (1-31) - look for numbers that aren't the year
            # Remove year from text first to avoid matching year digits
            text_without_year = text.replace(str(year), '')
            day_match = re.search(r'(\d{1,2})', text_without_year)
            if not day_match:
                self.warnings.append(f"      Date parse: no day found in '{text_without_year}'")
                print(f"[DEBUG]          ❌ No day found in '{text_without_year}'")
                return None
            day = int(day_match.group(1))
            self.warnings.append(f"      Date parse: day={day}")
            print(f"[DEBUG]          Day: {day}")
            
            # Find month - try Hebrew first
            month = None
            for heb, num in hebrew_months.items():
                if heb in text:
                    month = num
                    self.warnings.append(f"      Date parse: Hebrew month '{heb}'={month}")
                    print(f"[DEBUG]          Hebrew month: '{heb}'={month}")
                    break
            
            # If no Hebrew month found, try English
            if not month:
                text_lower = text.lower()
                for eng, num in english_months.items():
                    if eng in text_lower:
                        month = num
                        break
            
            if not month:
                # Last resort: try to find numeric month in common patterns
                # Like "01/15/2026" or "2026-01-15"
                numeric_patterns = [
                    r'(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})',  # d/m/y or m/d/y
                    r'(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})',  # y/m/d
                ]
                for pattern in numeric_patterns:
                    match = re.search(pattern, text)
                    if match:
                        groups = match.groups()
                        if len(groups[0]) == 4:  # Year first (ISO-like)
                            month = int(groups[1])
                            day = int(groups[2])
                        else:
                            # Assume day/month/year (European) or month/day/year (US)
                            # Try to be smart: if first number > 12, it's the day
                            first, second = int(groups[0]), int(groups[1])
                            if first > 12:
                                day, month = first, second
                            elif second > 12:
                                month, day = first, second
                            else:
                                # Ambiguous - default to day/month (more common internationally)
                                day, month = first, second
                        break
            
            if not month:
                return None
            
            # Validate and return
            if 1 <= month <= 12 and 1 <= day <= 31:
                return date(year, month, day)
            
            return None
            
        except Exception:
            return None
    
    async def _extract_purchase_entries(self) -> None:
        """Extract individual purchase entries from the Shares page."""
        try:
            # Look for clickable rows/entries that represent purchases
            # These typically have dates like "Oct 1, 2025" or Hebrew dates
            
            # Try to find all clickable elements that might be purchases
            clickable_selectors = [
                "table tbody tr",
                "[class*='row']",
                "[class*='entry']",
                "[class*='record']",
                "[class*='item']",
                "li",
            ]
            
            page_content = await self.page.content()
            Path("data/debug_shares_page.html").write_text(page_content, encoding='utf-8')
            self.warnings.append("Saved: data/debug_shares_page.html")
            
            for selector in clickable_selectors:
                try:
                    elements = await self.page.query_selector_all(selector)
                    if elements:
                        self.warnings.append(f"Found {len(elements)} elements with: {selector}")
                        
                        for elem in elements[:30]:  # Check first 30
                            try:
                                text = await elem.inner_text()
                                
                                # Check if this looks like a purchase entry
                                # It should have a date and possibly a price
                                if self._looks_like_purchase_entry(text):
                                    self.warnings.append(f"Potential purchase: {text[:100]}...")
                                    
                                    # Try to click to get details
                                    try:
                                        # Safety check before clicking
                                        if not any(blocked in text.lower() for blocked in ['sell', 'transfer', 'submit']):
                                            await elem.click()
                                            await asyncio.sleep(1)
                                            
                                            # Extract details from popup/expanded view
                                            detail_text = await self.page.inner_text("body")
                                            purchase = self._parse_purchase_details(detail_text)
                                            if purchase:
                                                self.purchases.append(purchase)
                                                self.warnings.append(f"Extracted: {purchase.acquisition_date}")
                                            
                                            # Close popup or go back
                                            close_btn = await self.page.query_selector("[class*='close']")
                                            if close_btn:
                                                await close_btn.click()
                                            else:
                                                await self.page.keyboard.press("Escape")
                                            await asyncio.sleep(0.5)
                                    except Exception as e:
                                        self.warnings.append(f"Click failed: {str(e)[:50]}")
                            except Exception:
                                continue
                except Exception:
                    continue
                    
        except Exception as e:
            self.warnings.append(f"Purchase extraction error: {str(e)}")
    
    def _looks_like_purchase_entry(self, text: str) -> bool:
        """Check if text looks like a purchase entry."""
        import re
        
        if not text or len(text) < 5:
            return False
        
        # Must have a year (2024, 2025, 2026)
        has_year = bool(re.search(r'\b202[4-6]\b', text))
        
        # Should have some numbers (price or quantity)
        has_numbers = bool(re.search(r'\d+\.\d+', text))
        
        # Should not be a header
        header_words = ['date', 'price', 'quantity', 'status', 'action', 'currency']
        is_header = any(h in text.lower() for h in header_words) and len(text) < 100
        
        return has_year and has_numbers and not is_header
    
    def _parse_purchase_details(self, text: str) -> Optional[ESPPPurchase]:
        """Parse purchase details from expanded view or popup."""
        import re
        
        try:
            # Look for acquisition/purchase date
            date_patterns = [
                r'Acquisition Date[:\s]+(\d{1,2}[/-]\d{1,2}[/-]\d{4})',
                r'Purchase Date[:\s]+(\d{1,2}[/-]\d{1,2}[/-]\d{4})',
                r'Date[:\s]+(\d{4}-\d{2}-\d{2})',
            ]
            
            acquisition_date = None
            for pattern in date_patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    acquisition_date = match.group(1)
                    break
            
            # Look for purchase price - handles $, US$, USD formats
            price_patterns = [
                r'Purchase Price[:\s]+(?:US\s*)?\$?([\d,]+\.?\d*)',
                r'Price[:\s]+(?:US\s*)?\$?([\d,]+\.?\d*)',
                r'Cost[:\s]+(?:US\s*)?\$?([\d,]+\.?\d*)',
                r'(?:US\s*)?\$\s*([\d,]+\.?\d*)',  # Generic currency pattern
            ]
            
            purchase_price = None
            for pattern in price_patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    purchase_price = match.group(1).replace(',', '')
                    break
            
            # Look for quantity
            qty_patterns = [
                r'Quantity[:\s]+([\d,]+\.?\d*)',
                r'Shares[:\s]+([\d,]+\.?\d*)',
                r'Units[:\s]+([\d,]+\.?\d*)',
            ]
            
            quantity = None
            for pattern in qty_patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    quantity = match.group(1).replace(',', '')
                    break
            
            if acquisition_date and purchase_price and quantity:
                return ESPPPurchase(
                    acquisition_date=acquisition_date,
                    purchase_price=Decimal(purchase_price),
                    quantity=Decimal(quantity),
                )
                
        except Exception as e:
            self.warnings.append(f"Parse error: {str(e)[:50]}")
        
        return None
    
    async def _navigate_to_plan_details(self) -> None:
        """Navigate to plan details page (READ-ONLY)."""
        # Look for the ESPP plan link/section
        try:
            # Wait for page to load
            await self.page.wait_for_load_state("networkidle")
            
            # Try to find and click on plan details
            # These are safe navigation links, not transaction buttons
            selectors_to_try = [
                "text=IBM Employee Stock Purchase Plan",
                "text=Plan Details",
                "text=View Details",
                "[data-testid='plan-details']",
            ]
            
            for selector in selectors_to_try:
                try:
                    element = await self.page.query_selector(selector)
                    if element:
                        button_text = await element.inner_text()
                        # Safety check
                        self.safety.safe_click(element, button_text, selector)
                        await element.click()
                        await self.page.wait_for_load_state("networkidle")
                        break
                except Exception:
                    continue
                    
        except Exception as e:
            self.warnings.append(f"Could not navigate to plan details: {str(e)}")
    
    async def _navigate_to_shares_details(self) -> None:
        """Navigate to shares detail page for FMV data."""
        try:
            # Look for "See More" or "Shares" link
            selectors = [
                "text=See More",
                "text=Shares",
                "text=View Shares",
            ]
            
            for selector in selectors:
                try:
                    element = await self.page.query_selector(selector)
                    if element:
                        button_text = await element.inner_text()
                        self.safety.safe_click(element, button_text, selector)
                        await element.click()
                        await self.page.wait_for_load_state("networkidle")
                        
                        # Extract data from this page too
                        await self._extract_from_current_page()
                        break
                except Exception:
                    continue
                    
        except Exception as e:
            self.warnings.append(f"Could not navigate to shares details: {str(e)}")
    
    async def _extract_from_current_page(self) -> None:
        """Extract purchase data from current page."""
        try:
            # Try to find tables with purchase data
            tables = await self.page.query_selector_all("table")
            
            for table in tables:
                rows = await table.query_selector_all("tr")
                headers = []
                
                for row in rows:
                    cells = await row.query_selector_all("td, th")
                    cell_texts = []
                    
                    for cell in cells:
                        text = await cell.inner_text()
                        cell_texts.append(text.strip())
                    
                    if not headers:
                        # First row might be headers
                        if any("date" in t.lower() or "price" in t.lower() for t in cell_texts):
                            headers = [t.lower() for t in cell_texts]
                            continue
                    
                    # Try to parse as purchase data
                    purchase = self._try_parse_row(cell_texts, headers)
                    if purchase:
                        self.purchases.append(purchase)
            
            # Also try to extract from other elements (divs, etc.)
            await self._extract_from_elements()
            
        except Exception as e:
            self.warnings.append(f"Partial extraction: {str(e)}")
    
    async def _extract_from_elements(self) -> None:
        """Extract data from non-table elements."""
        try:
            # Look for data in various formats
            # This handles cases where data is not in tables
            
            # Try to find contribution/purchase sections
            sections = await self.page.query_selector_all("[class*='contribution'], [class*='purchase'], [class*='allocation']")
            
            for section in sections:
                text = await section.inner_text()
                purchase = self._try_parse_text_block(text)
                if purchase:
                    self.purchases.append(purchase)
                    
        except Exception as e:
            self.warnings.append(f"Element extraction partial: {str(e)}")
    
    def _try_parse_row(
        self, 
        cells: List[str], 
        headers: List[str]
    ) -> Optional[ESPPPurchase]:
        """Try to parse a table row as purchase data."""
        if len(cells) < 3:
            return None
        
        try:
            # Find date, price, quantity columns by header or position
            date_val = None
            price_val = None
            quantity_val = None
            
            for i, cell in enumerate(cells):
                header = headers[i] if i < len(headers) else ""
                
                # Try to identify columns
                if "date" in header or self._looks_like_date(cell):
                    date_val = cell
                elif "price" in header or self._looks_like_price(cell):
                    price_val = cell
                elif "quantity" in header or "shares" in header or self._looks_like_quantity(cell):
                    quantity_val = cell
            
            if date_val and price_val and quantity_val:
                return ESPPPurchase(
                    acquisition_date=date_val,
                    purchase_price=price_val,
                    quantity=quantity_val,
                )
                
        except Exception:
            pass
        
        return None
    
    def _try_parse_text_block(self, text: str) -> Optional[ESPPPurchase]:
        """
        Try to parse a text block for purchase data.
        
        Expected formats from EquatePlus:
        - "1 2025 אוקט Allocated 240.87 $ 6.32241"
        - Row with: date, status, amount, price, quantity
        """
        import re
        
        if not text or len(text) < 10:
            return None
        
        # Skip header rows
        header_indicators = ['date', 'status', 'quantity', 'price', 'contribution', 'currency', 'action']
        if any(h in text.lower() for h in header_indicators):
            return None
        
        try:
            # Hebrew months mapping
            hebrew_months = {
                'ינואר': 1, 'ינו': 1,
                'פברואר': 2, 'פברר': 2,
                'מרץ': 3, 'מרס': 3,
                'אפריל': 4, 'אפר': 4,
                'מאי': 5,
                'יוני': 6, 'יונ': 6,
                'יולי': 7, 'יול': 7,
                'אוגוסט': 8, 'אוגו': 8, 'אוג': 8,
                'ספטמבר': 9, 'ספטמ': 9, 'ספט': 9,
                'אוקטובר': 10, 'אוקט': 10, 'אוק': 10,
                'נובמבר': 11, 'נוב': 11,
                'דצמבר': 12, 'דצמ': 12,
            }
            
            # Find all numbers in the text
            numbers = re.findall(r'[\d,]+\.?\d*', text.replace(',', ''))
            numbers = [n for n in numbers if n and float(n) > 0]
            
            if len(numbers) < 2:
                return None
            
            # Try to find date components
            day = None
            month = None
            year = None
            
            # Look for year (2020-2030)
            year_match = re.search(r'\b(202[0-9])\b', text)
            if year_match:
                year = int(year_match.group(1))
            
            # Look for day (1-31)
            day_match = re.search(r'\b([1-9]|[12][0-9]|3[01])\b', text)
            if day_match:
                day = int(day_match.group(1))
            
            # Look for Hebrew month
            for heb_month, month_num in hebrew_months.items():
                if heb_month in text:
                    month = month_num
                    break
            
            # If we don't have a date, skip
            if not all([day, month, year]):
                return None
            
            acquisition_date = date(year, month, day)
            
            # Find price and quantity
            # Price is usually larger (e.g., 240.87), quantity smaller (e.g., 6.32)
            # But we need to be smart about it
            
            # Filter numbers to find price and quantity
            float_numbers = [float(n) for n in numbers]
            
            # Price is typically $100-$400 range for IBM
            # Quantity is typically 0.1 - 20 range
            
            price = None
            quantity = None
            
            for num in float_numbers:
                if 50 < num < 500 and price is None:
                    price = Decimal(str(num))
                elif 0 < num < 50 and quantity is None and num != day:
                    quantity = Decimal(str(num))
            
            if price and quantity:
                return ESPPPurchase(
                    acquisition_date=acquisition_date,
                    purchase_price=price,
                    quantity=quantity,
                )
                
        except Exception as e:
            # Parsing failed, return None
            pass
        
        return None
    
    def _looks_like_date(self, text: str) -> bool:
        """Check if text looks like a date."""
        import re
        date_patterns = [
            r'\d{4}-\d{2}-\d{2}',  # ISO format
            r'\d{1,2}/\d{1,2}/\d{4}',  # US format
            r'\d{1,2}\s+\d{4}\s+\w+',  # Hebrew format
        ]
        return any(re.search(p, text) for p in date_patterns)
    
    def _looks_like_price(self, text: str) -> bool:
        """Check if text looks like a price (handles $, US$, USD, €, £, etc.)."""
        import re
        # Match various currency formats
        currency_pattern = r'(?:US\s*)?\$|USD|EUR|€|GBP|£|ILS|₪'
        has_currency = bool(re.search(currency_pattern, text, re.IGNORECASE))
        has_number = bool(re.search(r'\d+\.?\d*', text.replace(',', '')))
        return has_currency and has_number
    
    def _looks_like_quantity(self, text: str) -> bool:
        """Check if text looks like a share quantity."""
        import re
        # Usually a decimal number without $ sign
        text_clean = text.replace(',', '').strip()
        if '$' in text:
            return False
        return bool(re.match(r'^\d+\.?\d*$', text_clean))
    
    async def sync(
        self,
        on_countdown: Optional[callable] = None,
        on_status: Optional[callable] = None,
    ) -> SyncResult:
        """
        Perform full sync operation.
        
        PROTECTED: During extraction, the browser will be locked to prevent
        accidental user interference. A warning overlay will be displayed.
        
        Args:
            on_countdown: Callback for login countdown
            on_status: Callback for status updates
            
        Returns:
            SyncResult with extracted and calculated data
        """
        if on_status:
            on_status("Starting browser...")
        
        await self.start_browser()
        
        if on_status:
            if self.username and self.password:
                on_status("Browser started. Attempting auto-login...")
            else:
                on_status("Browser started. Please complete login...")
        
        # Wait for user to login (will auto-fill if credentials available)
        await self.wait_for_login(on_countdown, on_status)
        
        if on_status:
            on_status("✅ Login successful!")
            on_status("⚠️ DO NOT TOUCH THE BROWSER - Data extraction starting...")
            on_status("🔒 Browser will be locked during extraction for safety")
        
        # Store the status callback for use during extraction
        self._on_status = on_status
        
        # Extract purchase data (with browser protection enabled)
        purchases = await self.extract_purchase_data()
        
        if on_status:
            on_status("🔓 Browser unlocked - Extraction complete")
        
        if on_status:
            on_status(f"Extracted {len(purchases)} purchases. Calculating FMV...")
        
        # Calculate FMV for all purchases
        calculated_lots = []
        all_warnings = list(self.warnings)
        
        processed = 0
        for purchase in purchases:
            try:
                lot, _, validations = self.calculator.process_purchase(purchase)
                
                # Only add if lot was successfully calculated (not None for archived entries)
                if lot is not None:
                    calculated_lots.append(lot)
                    processed += 1
                    
                    # Report progress every 5 lots
                    if on_status and processed % 5 == 0:
                        on_status(f"Processed {processed}/{len(purchases)} lots...")
                
                # Add any validation warnings
                for v in validations:
                    if v.severity == "warning":
                        all_warnings.append(v.message)
                        
            except Exception as e:
                all_warnings.append(f"Failed to process {purchase.acquisition_date}: {str(e)}")
        
        if on_status:
            on_status(f"FMV calculation complete. {len(calculated_lots)} lots ready.")
        
        # Calculate total shares
        total_shares = sum(p.quantity for p in purchases)
        
        result = SyncResult(
            source_url=self.login_url,
            total_shares=total_shares,
            purchases=purchases,
            calculated_lots=calculated_lots,
            warnings=all_warnings,
        )
        
        if on_status:
            on_status("Sync complete!")
        
        return result
    
    def get_audit_log(self) -> str:
        """Get safety guard audit log."""
        return self.safety.get_audit_log()


# Convenience function for CLI
async def sync_equateplus(
    login_url: str = EquatePlusReader.LOGIN_URL,
    login_timeout: int = 300,
    discount_rate: Decimal = Decimal("0.15"),
    on_countdown: Optional[callable] = None,
    on_status: Optional[callable] = None,
    username: str = "",
    password: str = "",
) -> SyncResult:
    """
    Convenience function to sync from EquatePlus.
    
    Args:
        login_url: EquatePlus login URL
        login_timeout: Seconds to wait for login
        discount_rate: ESPP discount rate
        on_countdown: Countdown callback
        on_status: Status callback
        username: EquatePlus username for auto-login (optional)
        password: EquatePlus password for auto-login (optional)
        
    Returns:
        SyncResult with all data
    """
    async with EquatePlusReader(
        login_url=login_url,
        login_timeout=login_timeout,
        discount_rate=discount_rate,
        username=username,
        password=password,
    ) as reader:
        return await reader.sync(
            on_countdown=on_countdown,
            on_status=on_status,
        )
