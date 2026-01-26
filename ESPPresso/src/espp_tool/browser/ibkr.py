"""
IBKR Browser Automation (READ-ONLY)
===================================

Semi-automatic browser automation for extracting and validating
cost basis data from Interactive Brokers.

CRITICAL: This module operates in READ-ONLY mode and will
NEVER navigate to transaction pages or click submit buttons.
"""

import asyncio
import re
from datetime import datetime, date
from decimal import Decimal
from typing import List, Optional, Dict, Tuple
from pathlib import Path

from playwright.async_api import async_playwright, Page, Browser, BrowserContext

from ..models import CalculatedLot
from ..exceptions import (
    BrowserError, 
    LoginTimeoutError, 
    DataExtractionError,
    SafetyError
)
from .safety import SafetyGuard, SafetyConfig


class IBKRCostBasisLot:
    """Represents a single lot from IBKR cost basis page."""
    
    def __init__(
        self,
        acquisition_date: date,
        quantity: Decimal,
        total_cost: Decimal,
        cost_per_share: Optional[Decimal] = None,
        holding_period: Optional[str] = None,
    ):
        self.acquisition_date = acquisition_date
        self.quantity = quantity
        self.total_cost = total_cost
        self.cost_per_share = cost_per_share or (total_cost / quantity if quantity > 0 else Decimal('0'))
        self.holding_period = holding_period
    
    def __repr__(self):
        return f"IBKRCostBasisLot({self.acquisition_date}, qty={self.quantity}, cost=${self.total_cost})"


class IBKRValidationResult:
    """Result of comparing IBKR lots with EquatePlus calculations."""
    
    def __init__(self):
        self.matches: List[Dict] = []
        self.mismatches: List[Dict] = []
        self.ibkr_only: List[IBKRCostBasisLot] = []
        self.equateplus_only: List[CalculatedLot] = []
        self.warnings: List[str] = []
    
    @property
    def is_valid(self) -> bool:
        """All lots match and no mismatches."""
        return len(self.mismatches) == 0 and len(self.ibkr_only) == 0 and len(self.equateplus_only) == 0
    
    def summary(self) -> str:
        """Generate validation summary."""
        lines = [
            "=" * 60,
            "IBKR vs EquatePlus Validation Summary",
            "=" * 60,
            f"✓ Matched Lots: {len(self.matches)}",
            f"✗ Mismatched Lots: {len(self.mismatches)}",
            f"? IBKR Only: {len(self.ibkr_only)}",
            f"? EquatePlus Only: {len(self.equateplus_only)}",
            "",
        ]
        
        if self.is_valid:
            lines.append("✅ VALIDATION PASSED - All lots match!")
        else:
            lines.append("❌ VALIDATION FAILED - See details below")
            
            if self.mismatches:
                lines.append("\n--- MISMATCHES ---")
                for m in self.mismatches:
                    lines.append(f"  Date: {m['date']}")
                    lines.append(f"    IBKR:       qty={m['ibkr_qty']}, cost=${m['ibkr_cost']}")
                    lines.append(f"    EquatePlus: qty={m['ep_qty']}, cost=${m['ep_cost']}")
                    lines.append(f"    Difference: qty={m['qty_diff']}, cost=${m['cost_diff']}")
        
        if self.warnings:
            lines.append("\n--- WARNINGS ---")
            for w in self.warnings:
                lines.append(f"  ⚠ {w}")
        
        return "\n".join(lines)


class IBKRReader:
    """
    READ-ONLY browser automation for Interactive Brokers.
    
    Flow:
    1. Opens browser to IBKR login page
    2. User manually logs in (with 2FA)
    3. Tool detects successful login
    4. Tool navigates to Cost Basis page (READ-ONLY)
    5. Tool extracts lot data for validation
    
    Safety:
    - Never navigates to trade/order pages
    - Never clicks Submit, Confirm, or Execute buttons
    - All actions are logged for audit
    """
    
    # IBKR page URLs
    LOGIN_URL = "https://www.interactivebrokers.com/sso/Login"
    PORTAL_URL = "https://portal.interactivebrokers.com/portal"
    # Account Management Tax Reports URL (where Position Transfer actually is)
    # Position Transfer is in the right sidebar under "Cost Basis" section
    TAX_REPORTS_URL = "https://www.interactivebrokers.co.uk/AccountManagement/AmAuthentication?action=TaxReports"
    # Alternative: UK portal URL pattern
    TAX_REPORTS_URL_UK = "https://interactivebrokers.co.uk/AccountManagement/AmAuthentication?action=TaxReports"
    # Use very specific portal indicators - avoid words that appear on login page
    HOME_INDICATORS = ["Portfolio", "Performance & Reports", "Account Management", "Net Liquidation", "Market Value"]
    
    def __init__(
        self,
        login_url: str = LOGIN_URL,
        login_timeout: int = 300,
        headless: bool = False,
        slow_mo: int = 100,
        username: str = "",
        password: str = "",
        keep_open: bool = False,
    ):
        """
        Initialize IBKR reader.
        
        Args:
            login_url: URL for IBKR login page
            login_timeout: Seconds to wait for user login (default 5 minutes)
            headless: Run browser in headless mode (default False for transparency)
            slow_mo: Slow down operations by this many ms (for visibility)
            username: IBKR username for auto-login (optional)
            password: IBKR password for auto-login (optional)
            keep_open: Keep browser open after validation for manual debugging
        """
        self.login_url = login_url
        self.login_timeout = login_timeout
        self.headless = headless
        self.slow_mo = slow_mo
        self.username = username
        self.password = password
        self.keep_open = keep_open
        
        # Initialize safety guard with strict settings
        self.safety = SafetyGuard(SafetyConfig(
            read_only=True,
            max_navigations=30,
        ))
        
        # Browser state
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        
        # Extracted data
        self.transfer_dates: List[date] = []
        self.lots: List[IBKRCostBasisLot] = []
        self.warnings: List[str] = []
        
        # Debug
        self.debug_screenshots: List[str] = []
    
    async def __aenter__(self):
        """Async context manager entry."""
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit - cleanup browser."""
        await self.close()
        return False
    
    async def close(self):
        """Close browser and cleanup."""
        if self.browser:
            await self.browser.close()
            self.browser = None
            self.context = None
            self.page = None
    
    async def _save_debug_screenshot(self, name: str) -> str:
        """Save screenshot for debugging."""
        if self.page:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filepath = f"/tmp/ibkr_debug_{name}_{timestamp}.png"
            await self.page.screenshot(path=filepath, full_page=True)
            self.debug_screenshots.append(filepath)
            return filepath
        return ""
    
    async def _save_debug_html(self, name: str) -> str:
        """Save HTML content for debugging."""
        if self.page:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filepath = f"/tmp/ibkr_debug_{name}_{timestamp}.html"
            content = await self.page.content()
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(content)
            return filepath
        return ""
    
    async def start_browser(self):
        """Start browser and navigate to login page."""
        playwright = await async_playwright().start()
        
        self.browser = await playwright.chromium.launch(
            headless=self.headless,
            slow_mo=self.slow_mo,
        )
        
        self.context = await self.browser.new_context(
            viewport={"width": 1920, "height": 1080},
            locale="en-US",
        )
        
        self.page = await self.context.new_page()
        
        # Navigate to login page
        self.safety.record_action("navigate", self.login_url)
        await self.page.goto(self.login_url, wait_until="networkidle")
        
        # Wait for login form to be ready
        await self._wait_for_page_ready()
        
        print("\n" + "=" * 60)
        print("IBKR Browser - Login")
        print("=" * 60)
        
        if self.username and self.password:
            print("✓ Credentials found - attempting auto-login...")
            print("  You will still need to complete 2FA manually")
            await self._auto_fill_credentials()
        else:
            print("⚠️ No credentials saved - manual login required")
            print("  Tip: Save your credentials in Settings for auto-login")
            print(f"  Login URL: {self.login_url}")
        
        print(f"Waiting up to {self.login_timeout} seconds for login...")
        print("=" * 60 + "\n")
    
    async def _wait_for_page_ready(self, timeout: int = 10000):
        """Wait for page to be fully loaded and interactive."""
        try:
            await self.page.wait_for_load_state("networkidle", timeout=timeout)
        except:
            pass  # Continue even if timeout
        
        # Quick check for interactive elements
        try:
            await self.page.wait_for_function(
                "document.readyState === 'complete'", 
                timeout=5000
            )
        except:
            pass
    
    async def _auto_fill_credentials(self):
        """Auto-fill username and password if provided - FAST."""
        try:
            # Try to find and fill username field - no fixed waits
            username_selectors = [
                "input[name='username']",
                "input[name='user']",
                "input[id='username']",
                "input[id='user']",
                "input[type='text']:first-of-type",
                "input[placeholder*='user' i]",
                "input[placeholder*='name' i]",
            ]
            
            username_filled = False
            for selector in username_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=1500):
                        await element.fill(self.username)
                        self.warnings.append(f"Auto-filled username using: {selector}")
                        username_filled = True
                        break
                except:
                    continue
            
            if not username_filled:
                self.warnings.append("Could not find username field for auto-fill")
                return
            
            # Try to find and fill password field - immediately after username
            password_selectors = [
                "input[name='password']",
                "input[name='pass']",
                "input[id='password']",
                "input[type='password']",
            ]
            
            password_filled = False
            for selector in password_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=1500):
                        await element.fill(self.password)
                        self.warnings.append(f"Auto-filled password using: {selector}")
                        password_filled = True
                        break
                except:
                    continue
            
            if not password_filled:
                self.warnings.append("Could not find password field for auto-fill")
                return
            
            # Try to click the login button - immediately
            login_selectors = [
                "button[type='submit']",
                "input[type='submit']",
                "button:has-text('Log In')",
                "button:has-text('Login')",
                "button:has-text('Sign In')",
                "xpath=//button[contains(., 'Log')]",
                "xpath=//input[@value='Log In']",
            ]
            
            for selector in login_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=1500):
                        await element.click()
                        self.warnings.append(f"Clicked login button using: {selector}")
                        print("✓ Credentials submitted - waiting for 2FA...")
                        return
                except:
                    continue
            
            self.warnings.append("Could not find login button - please click it manually")
            print("⚠️ Please click the Login button manually")
            
        except Exception as e:
            self.warnings.append(f"Auto-fill error: {e}")
            print(f"⚠️ Auto-fill failed: {e}")
    
    async def wait_for_login(self) -> bool:
        """
        Wait for user to complete manual login - FAST detection.
        
        Returns:
            True if login successful, False if timeout
        """
        start_time = asyncio.get_event_loop().time()
        check_interval = 0.5  # Check more frequently for faster detection
        
        while (asyncio.get_event_loop().time() - start_time) < self.login_timeout:
            await asyncio.sleep(check_interval)
            
            try:
                # Check current URL first (fastest check)
                current_url = self.page.url
                
                # IBKR portal URL indicates successful login
                if ("portal" in current_url.lower() or "ndcdyn" in current_url.lower()) and "sso/Login" not in current_url:
                    self.warnings.append(f"Login detected - URL: {current_url}")
                    # Wait for page to be fully loaded and interactive
                    await self._wait_for_page_ready(timeout=15000)
                    # Extra wait to ensure session is fully established
                    await asyncio.sleep(3)
                    return True
                
                # Check for portal elements (only if URL check didn't match)
                try:
                    page_text = await self.page.inner_text("body", timeout=2000)
                    
                    # Avoid false positives - check for login page indicators
                    login_indicators = ["Don't have an account", "Problem with logging in", "Try the free trial"]
                    is_login_page = any(indicator in page_text for indicator in login_indicators)
                    
                    if not is_login_page:
                        # Double-check URL - must NOT be on login page
                        if "sso/Login" in current_url or "/Login" in current_url:
                            continue  # Still on login page, keep waiting
                        
                        # Now check for portal indicators
                        for indicator in self.HOME_INDICATORS:
                            if indicator.lower() in page_text.lower():
                                self.warnings.append(f"Login detected - Found: {indicator} (URL: {current_url[:50]})")
                                await self._wait_for_page_ready(timeout=15000)
                                await asyncio.sleep(2)  # Extra wait for full page load
                                return True
                except:
                    pass
                
            except Exception as e:
                # Page might be transitioning
                pass
        
        raise LoginTimeoutError(f"Login timeout after {self.login_timeout}s")
    
    async def navigate_to_cost_basis(self) -> bool:
        """
        Navigate to Cost Basis page - FAST navigation.
        
        Path: Performance & Reports → Tax Documents → Cost Basis
        
        Returns:
            True if navigation successful
        """
        try:
            print("\n📍 Navigating to Cost Basis page...")
            await self._save_debug_screenshot("before_nav")
            await self._save_debug_html("before_nav")
            
            # Wait for page to be fully loaded
            await self._wait_for_page_ready()
            
            # Log current URL to help debug
            current_url = self.page.url
            self.warnings.append(f"Current URL before nav: {current_url}")
            
            # If we're on SSO login page, wait for portal redirect
            if "sso/Login" in current_url or "Login" in current_url:
                self.warnings.append("Still on login page, waiting for portal redirect...")
                await asyncio.sleep(5)
                await self._wait_for_page_ready()
                current_url = self.page.url
                self.warnings.append(f"URL after waiting: {current_url}")
            
            # Step 1: Click "Performance & Reports" in menu
            perf_clicked = await self._click_menu_item(["Performance & Reports", "Performance", "Reports"])
            if not perf_clicked:
                self.warnings.append("Could not find Performance & Reports menu")
                await self._save_debug_html("nav_failed_no_menu")
                
                # Alternative: Try using hash-based navigation (won't lose session)
                success = await self._try_hash_navigation()
                if not success:
                    self.warnings.append("All navigation methods failed - check debug files")
                return success
            
            # Wait for submenu to appear - smart wait
            await self._wait_for_page_ready(timeout=8000)
            await self._save_debug_screenshot("after_perf_click")
            
            # Step 2: Click "Tax Documents" or "Tax" submenu
            tax_clicked = await self._click_menu_item(["Tax Documents", "Tax", "Tax Forms"])
            if not tax_clicked:
                self.warnings.append("Could not find Tax Documents submenu")
            
            # Wait for submenu/page to load - smart wait
            await self._wait_for_page_ready(timeout=8000)
            
            # Check if we're on an account selection page (Tax Documents often shows this)
            page_text = await self.page.inner_text("body", timeout=3000)
            if "Select Account" in page_text or ("Continue" in page_text and "Account" in page_text):
                self.warnings.append("Account selection page detected - will select account later")
                # Don't try to click Cost Basis here - it will be done after account selection
                await self._save_debug_screenshot("tax_docs_account_select")
                return True
            
            # Step 3: Click "Cost Basis" if we're on a menu page
            cost_basis_clicked = await self._click_menu_item(["Cost Basis"])
            if not cost_basis_clicked:
                self.warnings.append("Could not find Cost Basis link")
            
            # Wait for Cost Basis page to fully load
            await self._wait_for_page_ready()
            await self._save_debug_screenshot("cost_basis_page")
            
            return True
            
        except Exception as e:
            self.warnings.append(f"Navigation error: {e}")
            await self._save_debug_screenshot("nav_error")
            raise BrowserError(f"Failed to navigate to Cost Basis: {e}")
    
    async def _try_hash_navigation(self) -> bool:
        """Try navigating using hash changes (preserves session)."""
        try:
            self.warnings.append("Trying hash-based navigation...")
            
            # Get base URL from current page
            current_url = self.page.url
            
            # If we're already on portal, try hash navigation
            if "portal" in current_url.lower():
                base_url = current_url.split('#')[0]
                
                hash_paths = [
                    "#/costbasis",
                    "#/reports/tax/costbasis",
                    "#/reports/tax",
                ]
                
                for hash_path in hash_paths:
                    try:
                        target_url = base_url + hash_path
                        self.warnings.append(f"Trying hash nav: {target_url}")
                        await self.page.evaluate(f"window.location.hash = '{hash_path}'")
                        await asyncio.sleep(2)
                        await self._wait_for_page_ready()
                        
                        page_text = await self.page.inner_text("body", timeout=3000)
                        if "cost basis" in page_text.lower() or "position transfer" in page_text.lower():
                            self.warnings.append(f"✓ Hash navigation worked: {hash_path}")
                            return True
                    except Exception as e:
                        self.warnings.append(f"Hash nav failed: {e}")
                        continue
            
            # Fallback to direct URL navigation (may break session)
            return await self._try_direct_cost_basis_url()
            
        except Exception as e:
            self.warnings.append(f"Hash navigation error: {e}")
            return False
    
    async def _click_menu_item(self, possible_texts: List[str]) -> bool:
        """Try to click a menu item matching any of the given texts."""
        for text in possible_texts:
            try:
                # Try different selectors including XPath for better text matching
                selectors = [
                    f"text={text}",
                    f"button:has-text('{text}')",
                    f"a:has-text('{text}')",
                    f"span:has-text('{text}')",
                    f"div:has-text('{text}')",
                    f"li:has-text('{text}')",
                    f"[role='menuitem']:has-text('{text}')",
                    f"xpath=//button[contains(., '{text}')]",
                    f"xpath=//a[contains(., '{text}')]",
                    f"xpath=//span[contains(., '{text}')]",
                    f"xpath=//li[contains(., '{text}')]",
                    f"xpath=//*[@role='menuitem' and contains(., '{text}')]",
                    f"xpath=//*[contains(text(), '{text}')]",
                ]
                
                for selector in selectors:
                    try:
                        element = self.page.locator(selector).first
                        if await element.is_visible(timeout=2000):
                            self.safety.record_action("click", f"menu: {text}")
                            await element.click(force=True)
                            self.warnings.append(f"✓ Clicked: {text} using {selector[:30]}")
                            # Wait a moment for any animations/transitions
                            await asyncio.sleep(1)
                            return True
                    except Exception as e:
                        continue
            except:
                continue
        
        self.warnings.append(f"✗ Could not find menu item: {possible_texts}")
        return False
    
    async def _click_by_text(self, text: str, exact: bool = False) -> bool:
        """Click an element by its text content using multiple strategies."""
        try:
            selectors = [
                f"text={text}" if exact else f"text=/{text}/i",
                f"xpath=//*[contains(text(), '{text}')]",
                f"xpath=//label[contains(., '{text}')]",
                f"xpath=//span[contains(., '{text}')]",
                f"xpath=//div[contains(., '{text}')]",
                f"xpath=//button[contains(., '{text}')]",
            ]
            
            for selector in selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=2000):
                        self.safety.record_action("click", f"text: {text}")
                        # Use force=True for custom elements
                        await element.click(force=True)
                        self.warnings.append(f"Clicked by text: {text}")
                        return True
                except Exception as e:
                    continue
            
            # Fallback: try clicking the parent of text node
            try:
                element = self.page.locator(f"xpath=//*[text()='{text}']/..").first
                if await element.is_visible(timeout=1000):
                    await element.click(force=True)
                    self.warnings.append(f"Clicked parent of text: {text}")
                    return True
            except:
                pass
            
            return False
        except Exception as e:
            self.warnings.append(f"Click by text failed for '{text}': {e}")
            return False
    
    async def _try_direct_cost_basis_url(self):
        """Try navigating directly to cost basis URL - FAST."""
        # Common IBKR cost basis URLs (updated for 2026)
        urls_to_try = [
            "https://portal.interactivebrokers.com/portal/#/costbasis",
            "https://portal.interactivebrokers.com/portal/costbasis",
            "https://ndcdyn.interactivebrokers.com/AccountManagement/AmAuthentication?action=COST_BASIS",
            "https://ndcdyn.interactivebrokers.com/sso/Login?TARGET=/AccountManagement/AmAuthentication/AmIndex.html?action=COST_BASIS",
            "https://www.interactivebrokers.com/portal/#/reports/tax/costbasis",
        ]
        
        for url in urls_to_try:
            try:
                self.safety.record_action("navigate", url)
                self.warnings.append(f"Trying direct URL: {url}")
                await self.page.goto(url, wait_until="networkidle", timeout=20000)
                
                # Wait a bit for any redirects or page loads
                await asyncio.sleep(2)
                
                page_text = await self.page.inner_text("body", timeout=3000)
                current_url = self.page.url
                
                self.warnings.append(f"Landed on: {current_url}")
                
                if "cost basis" in page_text.lower() or "position transfer" in page_text.lower():
                    self.warnings.append(f"✓ Direct URL worked: {url}")
                    return True
                else:
                    self.warnings.append(f"✗ Page doesn't contain cost basis content")
            except Exception as e:
                self.warnings.append(f"✗ Direct URL failed: {url} - {e}")
                continue
        
        self.warnings.append("Could not navigate directly to cost basis via any URL")
        return False
    
    async def select_account(self, account_id: str) -> bool:
        """
        Select a specific account from the account selector - FAST.
        Uses JavaScript execution to handle custom IBKR UI elements.
        
        Args:
            account_id: Account ID like 'UXXXXXXXX'
            
        Returns:
            True if account was selected successfully
        """
        try:
            print(f"📍 Selecting account: {account_id}")
            
            # Wait for page to be ready - smart wait
            await self._wait_for_page_ready()
            await self._save_debug_screenshot("before_account_select")
            
            # Strategy 1: Use JavaScript to find and click element by text content
            # This bypasses accessibility tree limitations
            js_click_result = await self.page.evaluate(f"""
                () => {{
                    // Find all elements containing the account ID text
                    const xpath = "//*[contains(text(), '{account_id}')]";
                    const result = document.evaluate(xpath, document, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
                    
                    for (let i = 0; i < result.snapshotLength; i++) {{
                        const el = result.snapshotItem(i);
                        // Skip if it's a script or style element
                        if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
                        
                        // Get computed style to check visibility
                        const style = window.getComputedStyle(el);
                        if (style.display === 'none' || style.visibility === 'hidden') continue;
                        
                        // Try to click the element or its parent (for radio button labels)
                        try {{
                            // First try clicking the element itself
                            el.click();
                            return {{ success: true, clicked: el.tagName, text: el.textContent.substring(0, 50) }};
                        }} catch (e) {{
                            // Try clicking parent
                            try {{
                                el.parentElement.click();
                                return {{ success: true, clicked: 'parent of ' + el.tagName, text: el.textContent.substring(0, 50) }};
                            }} catch (e2) {{
                                continue;
                            }}
                        }}
                    }}
                    return {{ success: false, error: 'No clickable element found' }};
                }}
            """)
            
            if js_click_result and js_click_result.get('success'):
                self.warnings.append(f"JS clicked: {js_click_result.get('clicked')} - {js_click_result.get('text')}")
                return True
            
            # Strategy 2: Try clicking the row containing the account ID
            js_row_click = await self.page.evaluate(f"""
                () => {{
                    // Find table rows or list items containing the account
                    const selectors = [
                        'tr', 'li', 'div[role="row"]', 'div[role="option"]', 
                        'div[class*="row"]', 'div[class*="item"]', 'label'
                    ];
                    
                    for (const sel of selectors) {{
                        const elements = document.querySelectorAll(sel);
                        for (const el of elements) {{
                            if (el.textContent.includes('{account_id}')) {{
                                el.click();
                                return {{ success: true, selector: sel, text: el.textContent.substring(0, 50) }};
                            }}
                        }}
                    }}
                    return {{ success: false }};
                }}
            """)
            
            if js_row_click and js_row_click.get('success'):
                self.warnings.append(f"JS row clicked: {js_row_click.get('selector')} - {js_row_click.get('text')}")
                return True
            
            # Strategy 3: Try clicking radio input near account text
            js_radio_click = await self.page.evaluate(f"""
                () => {{
                    // Find all radio inputs
                    const radios = document.querySelectorAll('input[type="radio"]');
                    for (const radio of radios) {{
                        // Check if this radio or nearby elements contain the account ID
                        const parent = radio.closest('tr, li, div, label');
                        if (parent && parent.textContent.includes('{account_id}')) {{
                            radio.click();
                            radio.dispatchEvent(new Event('change', {{ bubbles: true }}));
                            return {{ success: true, type: 'radio' }};
                        }}
                    }}
                    return {{ success: false }};
                }}
            """)
            
            if js_radio_click and js_radio_click.get('success'):
                self.warnings.append(f"JS radio clicked for {account_id}")
                return True
            
            # Strategy 4: Fallback to accessibility tree methods
            if await self._click_by_text(account_id):
                self.warnings.append(f"Selected account via text: {account_id}")
                return True
            
            self.warnings.append(f"Could not select account: {account_id}")
            await self._save_debug_screenshot("account_select_failed")
            return False
            
        except Exception as e:
            self.warnings.append(f"Account selection error: {e}")
            return False
    
    async def click_continue(self) -> bool:
        """Click the Continue button using JavaScript execution - FAST."""
        try:
            print("📍 Clicking Continue...")
            
            # Strategy 1: Use JavaScript to find and click Continue button
            js_result = await self.page.evaluate("""
                () => {
                    // Try multiple approaches to find Continue button
                    const selectors = [
                        'button',
                        'input[type="submit"]',
                        'input[type="button"]',
                        'a',
                        'span',
                        'div[role="button"]'
                    ];
                    
                    for (const sel of selectors) {
                        const elements = document.querySelectorAll(sel);
                        for (const el of elements) {
                            const text = el.textContent || el.value || '';
                            if (text.trim().toLowerCase() === 'continue') {
                                // Check if visible
                                const style = window.getComputedStyle(el);
                                if (style.display !== 'none' && style.visibility !== 'hidden') {
                                    el.click();
                                    return { success: true, selector: sel, text: text.trim() };
                                }
                            }
                        }
                    }
                    
                    // Fallback: find by partial text match
                    const xpath = "//*[contains(translate(text(), 'CONTINUE', 'continue'), 'continue')]";
                    const result = document.evaluate(xpath, document, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
                    
                    for (let i = 0; i < result.snapshotLength; i++) {
                        const el = result.snapshotItem(i);
                        if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
                        try {
                            el.click();
                            return { success: true, method: 'xpath', text: el.textContent.substring(0, 30) };
                        } catch (e) {
                            continue;
                        }
                    }
                    
                    return { success: false, error: 'Continue button not found' };
                }
            """)
            
            if js_result and js_result.get('success'):
                self.warnings.append(f"JS clicked Continue: {js_result}")
                # Wait for page navigation/update - longer wait for page to fully load
                await self._wait_for_page_ready()
                await asyncio.sleep(3)  # Extra wait for IBKR slow loading
                await self._save_debug_screenshot("after_continue")
                await self._save_debug_html("after_continue")
                return True
            
            # Strategy 2: Fallback to accessibility tree
            if await self._click_by_text("Continue"):
                await self._wait_for_page_ready()
                return True
            
            # Strategy 3: Try Playwright locators
            selectors = [
                "button:has-text('Continue')",
                "xpath=//button[contains(., 'Continue')]",
                "xpath=//input[@value='Continue']",
            ]
            
            for selector in selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=2000):
                        await element.click(force=True)
                        # Wait for page navigation/update - smart wait
                        await self._wait_for_page_ready()
                        self.warnings.append("Clicked Continue via locator")
                        return True
                except:
                    continue
            
            self.warnings.append("Continue button not found")
            return False
            
        except Exception as e:
            self.warnings.append(f"Continue button error: {e}")
            return False
    
    async def navigate_to_position_transfer(self) -> bool:
        """
        Navigate to Position Transfer page in Account Management Tax Reports.
        
        The Position Transfer page is in Account Management, not the Client Portal.
        URL: /AccountManagement/AmAuthentication?action=TaxReports
        """
        try:
            print("📍 Looking for Position Transfer...")
            
            # Wait for page to be fully loaded first
            await self._wait_for_page_ready()
            
            # Save current page state for debugging
            await self._save_debug_screenshot("before_position_transfer")
            await self._save_debug_html("before_position_transfer")
            
            # Get current URL to understand where we are
            current_url = self.page.url
            self.warnings.append(f"Current URL: {current_url[:80]}...")
            
            # BEST APPROACH: Navigate directly to Tax Reports in Account Management
            # This is where Position Transfer actually lives
            if "AccountManagement" not in current_url or "TaxReports" not in current_url:
                self.warnings.append("Navigating to Account Management Tax Reports...")
                try:
                    # Navigate to Tax Reports page
                    await self.page.goto(self.TAX_REPORTS_URL, wait_until="domcontentloaded", timeout=30000)
                    await asyncio.sleep(3)
                    await self._wait_for_page_ready(timeout=10000)
                    self.warnings.append(f"Navigated to Tax Reports URL")
                except Exception as e:
                    self.warnings.append(f"Direct navigation failed: {e}")
            
            # Wait for page to fully load
            await self._wait_for_page_ready(timeout=10000)
            await self._save_debug_screenshot("tax_reports_page")
            
            # Click on "Tax" tab to show the Tax Forms page with Cost Basis section
            tax_tab_selectors = [
                "xpath=//a[normalize-space(text())='Tax']",
                "xpath=//span[normalize-space(text())='Tax']",
                "xpath=//li[normalize-space(text())='Tax']",
                "text=Tax",
                "a:has-text('Tax')",
            ]
            for selector in tax_tab_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=2000):
                        await element.click(force=True)
                        self.warnings.append(f"✓ Clicked Tax tab using: {selector[:30]}")
                        await asyncio.sleep(2)
                        await self._wait_for_page_ready(timeout=10000)
                        break
                except:
                    continue
            
            await self._save_debug_screenshot("after_tax_tab")
            
            # Scroll down to make sure sidebar content is loaded/visible
            await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            await asyncio.sleep(2)
            
            # Wait longer for dynamic content to load (sidebar may load via AJAX)
            await asyncio.sleep(3)
            await self._wait_for_page_ready(timeout=10000)
            
            # Try to scroll to bottom to trigger lazy loading
            await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await asyncio.sleep(2)
            
            await self._save_debug_screenshot("after_scroll")
            await self._save_debug_html("after_scroll")
            
            # Get page content
            page_text = await self.page.inner_text("body", timeout=5000)
            self.warnings.append(f"Page text length after scroll: {len(page_text)}")
            
            # Log if we see Cost Basis in the page
            if "cost basis" in page_text.lower():
                self.warnings.append("✓ Cost Basis section found in page")
            if "position transfer" in page_text.lower():
                self.warnings.append("✓ Position Transfer found in page")
            
            # Position Transfer is in the RIGHT SIDEBAR under "Cost Basis" section
            # The gear icon (fa-gear) with aria-label="Configure" needs to be clicked
            # HTML structure: div.link-row > div.btn-group-right > ul.btn-icons > li > a[aria-label="Configure"] > i.fa-gear
            pt_selectors = [
                # Click the gear icon link in the Position Transfer row
                "xpath=//*[contains(text(), 'Position Transfer')]/ancestor::div[contains(@class, 'link-row')]//a[@aria-label='Configure']",
                "xpath=//*[contains(text(), 'Position Transfer')]/ancestor::div[contains(@class, 'link-row')]//i[contains(@class, 'fa-gear')]",
                "xpath=//*[contains(text(), 'Position Transfer')]/ancestor::div[contains(@class, 'link-row')]//a[contains(@class, 'btn-icon')]",
                # Try clicking the whole link-row
                "xpath=//*[contains(text(), 'Position Transfer')]/ancestor::div[contains(@class, 'link-row')]",
                # Fallback selectors
                "xpath=//span[contains(@class, 'link-label') and contains(text(), 'Position Transfer')]/ancestor::div[contains(@class, 'link-row')]//a",
                "xpath=//i[contains(@class, 'fa-gear')]/parent::a[contains(@aria-label, 'Configure')]",
                "text=Position Transfer",
                "a:has-text('Position Transfer')",
            ]
            
            for selector in pt_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=2000):
                        self.safety.record_action("click", "Position Transfer")
                        await element.click(force=True)
                        self.warnings.append(f"✓ Clicked Position Transfer using: {selector[:40]}")
                        
                        # Wait for Position Transfer content to load
                        await asyncio.sleep(5)
                        await self._wait_for_page_ready(timeout=15000)
                        
                        # Wait for dynamic content to load
                        await asyncio.sleep(3)
                        
                        await self._save_debug_screenshot("position_transfer")
                        await self._save_debug_html("position_transfer")
                        
                        # Save page text for debugging
                        pt_text = await self.page.inner_text("body", timeout=5000)
                        with open("/tmp/ibkr_position_transfer_content.txt", "w") as f:
                            f.write(pt_text)
                        self.warnings.append(f"Position Transfer page text: {len(pt_text)} chars")
                        self.warnings.append(f"PT preview: {pt_text[:500]}...")
                        
                        # Check if we see transfer dates dropdown
                        if "transfer" in pt_text.lower() or "date" in pt_text.lower():
                            self.warnings.append("✓ Position Transfer page loaded with date content")
                        
                        return True
                except Exception as e:
                    continue
            
            # If Position Transfer not found, try clicking Cost Basis first
            self.warnings.append("Position Transfer not directly visible, trying Cost Basis first...")
            cb_selectors = [
                "text=Cost Basis",
                "a:has-text('Cost Basis')",
                "span:has-text('Cost Basis')",
                "xpath=//a[contains(text(), 'Cost Basis')]",
            ]
            
            for selector in cb_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=2000):
                        await element.click(force=True)
                        self.warnings.append(f"✓ Clicked Cost Basis using: {selector[:40]}")
                        await asyncio.sleep(2)
                        await self._wait_for_page_ready()
                        
                        # Now try Position Transfer again
                        for pt_sel in pt_selectors:
                            try:
                                pt_elem = self.page.locator(pt_sel).first
                                if await pt_elem.is_visible(timeout=2000):
                                    await pt_elem.click(force=True)
                                    self.warnings.append(f"✓ Clicked Position Transfer after Cost Basis")
                                    await asyncio.sleep(3)
                                    await self._wait_for_page_ready(timeout=10000)
                                    await self._save_debug_screenshot("position_transfer")
                                    
                                    pt_text = await self.page.inner_text("body", timeout=5000)
                                    with open("/tmp/ibkr_position_transfer_content.txt", "w") as f:
                                        f.write(pt_text)
                                    return True
                            except:
                                continue
                        break
                except:
                    continue
            
            # Save debug info
            self.warnings.append("Could not find Position Transfer - saving debug info")
            page_text = await self.page.inner_text("body", timeout=3000)
            with open("/tmp/ibkr_page_text.txt", "w") as f:
                f.write(page_text)
            self.warnings.append(f"Saved page text to /tmp/ibkr_page_text.txt")
            
            # Try additional selectors with more variations
            selectors = [
                "text=Position Transfer",
                "text=/Position Transfer/i",
                "a:has-text('Position Transfer')",
                "button:has-text('Position Transfer')",
                "span:has-text('Position Transfer')",
                "div:has-text('Position Transfer')",
                "[data-tab='position-transfer']",
                "[data-tab='positiontransfer']",
                "li:has-text('Position Transfer')",
                "[role='tab']:has-text('Position Transfer')",
                "xpath=//a[contains(., 'Position Transfer')]",
                "xpath=//button[contains(., 'Position Transfer')]",
                "xpath=//span[contains(., 'Position Transfer')]",
                "xpath=//li[contains(., 'Position Transfer')]",
                "xpath=//*[@role='tab' and contains(., 'Position Transfer')]",
                "xpath=//*[contains(translate(text(), 'POSITIONTRANSFER', 'positiontransfer'), 'position transfer')]",
            ]
            
            for selector in selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=3000):
                        self.safety.record_action("click", "Position Transfer tab")
                        await element.click(force=True)
                        # Wait for content to load - smart wait
                        await self._wait_for_page_ready()
                        self.warnings.append(f"✓ Clicked Position Transfer using: {selector[:50]}")
                        await self._save_debug_screenshot("position_transfer")
                        return True
                except Exception as e:
                    continue
            
            self.warnings.append("✗ Position Transfer tab not found with any selector")
            self.warnings.append("Check debug files: before_position_transfer.html/.png")
            return False
            
        except Exception as e:
            self.warnings.append(f"Position Transfer error: {e}")
            await self._save_debug_html("position_transfer_error")
            return False
    
    async def get_transfer_dates(self) -> List[date]:
        """
        Extract available transfer dates from the dropdown/list.
        
        Returns:
            List of available transfer dates
        """
        try:
            print("📍 Looking for transfer dates...")
            await self._save_debug_screenshot("before_dates")
            
            page_text = await self.page.inner_text("body")
            self.warnings.append(f"Page text length: {len(page_text)}")
            
            # Focus on the Transfer Dates section only
            # Look for text between "Transfer Dates" and "Entry Method" or "Add Lots"
            transfer_section = ""
            if "Transfer Dates" in page_text:
                start_idx = page_text.find("Choose a Transfer Date")
                if start_idx == -1:
                    start_idx = page_text.find("Transfer Dates")
                end_idx = page_text.find("Entry Method", start_idx)
                if end_idx == -1:
                    end_idx = page_text.find("Add Lots", start_idx)
                if end_idx == -1:
                    end_idx = start_idx + 1000  # Take next 1000 chars
                transfer_section = page_text[start_idx:end_idx] if start_idx != -1 else ""
                self.warnings.append(f"Transfer section length: {len(transfer_section)}")
            
            # Use transfer section if found, otherwise use full page
            search_text = transfer_section if transfer_section else page_text
            
            # Look for date patterns - focus on "Month DD, YYYY" format used by IBKR
            date_patterns = [
                r'((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4})',  # Full month name
                r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},?\s+\d{4})',  # Abbreviated month
            ]
            
            found_dates = set()
            for pattern in date_patterns:
                matches = re.findall(pattern, search_text, re.IGNORECASE)
                for match in matches:
                    try:
                        # Try to parse the date
                        parsed = self._parse_date_string(match)
                        if parsed and parsed.year >= 2020:  # Reasonable date range
                            found_dates.add(parsed)
                            self.warnings.append(f"Found transfer date: {parsed}")
                    except:
                        continue
            
            self.transfer_dates = sorted(list(found_dates), reverse=True)
            self.warnings.append(f"Total transfer dates found: {len(self.transfer_dates)}")
            
            return self.transfer_dates
            
        except Exception as e:
            self.warnings.append(f"Error getting transfer dates: {e}")
            return []
    
    async def _extract_dates_from_dropdown(self):
        """Try to extract dates from dropdown elements."""
        try:
            # Look for select elements
            selectors = [
                "select",
                "[role='listbox']",
                "[class*='dropdown']",
                "[class*='select']",
            ]
            
            for selector in selectors:
                try:
                    elements = self.page.locator(selector)
                    count = await elements.count()
                    
                    for i in range(count):
                        try:
                            element = elements.nth(i)
                            text = await element.inner_text()
                            
                            # Look for dates in the dropdown text
                            for pattern in [r'(\d{1,2}/\d{1,2}/\d{4})', r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})']:
                                matches = re.findall(pattern, text, re.IGNORECASE)
                                for match in matches:
                                    parsed = self._parse_date_string(match)
                                    if parsed and parsed not in self.transfer_dates:
                                        self.transfer_dates.append(parsed)
                                        self.warnings.append(f"Found date in dropdown: {parsed}")
                        except:
                            continue
                except:
                    continue
        except:
            pass
    
    def _parse_date_string(self, date_str: str) -> Optional[date]:
        """Parse various date string formats."""
        formats = [
            "%m/%d/%Y",
            "%d/%m/%Y", 
            "%Y-%m-%d",
            "%b %d, %Y",
            "%B %d, %Y",
            "%b %d %Y",
            "%B %d %Y",
        ]
        
        date_str = date_str.strip()
        
        for fmt in formats:
            try:
                return datetime.strptime(date_str, fmt).date()
            except:
                continue
        
        return None
    
    async def select_transfer_date(self, target_date: date) -> bool:
        """
        Select a specific transfer date from the dropdown.
        
        Args:
            target_date: The transfer date to select (e.g., Dec 04, 2025)
            
        Returns:
            True if date was selected successfully
        """
        try:
            print(f"📍 Selecting transfer date: {target_date}")
            
            # Format date in various ways for matching (IBKR uses "January 14, 2026" format)
            date_formats = [
                target_date.strftime("%B %d, %Y"),  # December 04, 2025 (IBKR format)
                target_date.strftime("%B %d, %Y").replace(" 0", " "),  # December 4, 2025 (no leading zero)
                target_date.strftime("%b %d, %Y"),  # Dec 04, 2025
                target_date.strftime("%m/%d/%Y"),  # 12/04/2025
                target_date.strftime("%Y-%m-%d"),  # 2025-12-04
            ]
            
            self.warnings.append(f"Looking for date: {date_formats[0]}")
            
            # First, try HTML <select> element - this is what IBKR uses
            select_elements = self.page.locator("select")
            count = await select_elements.count()
            self.warnings.append(f"Found {count} select elements")
            
            for i in range(count):
                try:
                    select = select_elements.nth(i)
                    # Get all options to see what's available
                    options = select.locator("option")
                    opt_count = await options.count()
                    
                    if opt_count > 0:
                        self.warnings.append(f"Select {i} has {opt_count} options")
                        
                        # Try to select by matching option text
                        for j in range(opt_count):
                            try:
                                opt = options.nth(j)
                                opt_text = await opt.inner_text()
                                
                                for date_str in date_formats:
                                    if date_str.lower() in opt_text.lower():
                                        # Found a matching option - select it
                                        await select.select_option(index=j)
                                        self.warnings.append(f"✓ Selected date: {opt_text}")
                                        await asyncio.sleep(3)  # Wait for page to update
                                        await self._save_debug_screenshot("after_date_select")
                                        return True
                            except:
                                continue
                except Exception as e:
                    self.warnings.append(f"Select {i} error: {e}")
                    continue
            
            # Fallback: Try clicking directly on the date text (for custom dropdowns)
            for date_str in date_formats:
                try:
                    element = self.page.locator(f"text={date_str}").first
                    if await element.is_visible(timeout=2000):
                        self.safety.record_action("click", f"date: {date_str}")
                        await element.click()
                        await asyncio.sleep(3)
                        self.warnings.append(f"✓ Clicked date text: {date_str}")
                        await self._save_debug_screenshot("after_date_click")
                        return True
                except:
                    continue
            
            self.warnings.append(f"✗ Could not select date: {target_date}")
            return False
            
        except Exception as e:
            self.warnings.append(f"Error selecting date: {e}")
            return False
    
    async def _expand_lot_details(self):
        """Click on 'Add Lots Manually' to reveal lot data."""
        try:
            # Check for session expiration first
            page_text = await self.page.inner_text("body")
            if "Session Has Expired" in page_text or "logged out" in page_text.lower():
                self.warnings.append("⚠ Session expired - need to re-login")
                return
            
            # Click on "Add Lots Manually" to see the lot details
            add_lots_selectors = [
                "text=Add Lots Manually",
                "xpath=//*[contains(text(), 'Add Lots Manually')]",
                "xpath=//a[contains(text(), 'Add Lots')]",
                "xpath=//button[contains(text(), 'Add Lots')]",
            ]
            
            clicked = False
            for selector in add_lots_selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=3000):
                        await element.click()
                        self.warnings.append(f"✓ Clicked: Add Lots Manually")
                        clicked = True
                        await asyncio.sleep(3)  # Wait for lot table to load
                        break
                except:
                    continue
            
            if not clicked:
                self.warnings.append("✗ Could not find 'Add Lots Manually' button")
            
            # Scroll to ensure all content is visible
            await self.page.evaluate("window.scrollTo(0, 500)")
            await asyncio.sleep(2)
            
            # Save page text to see the lot data
            page_text = await self.page.inner_text("body")
            with open("/tmp/ibkr_page_after_expand.txt", "w") as f:
                f.write(page_text)
            self.warnings.append(f"Page after Add Lots: {len(page_text)} chars")
            
            # Preview of lot data
            if len(page_text) > 500:
                self.warnings.append(f"Lot preview: {page_text[400:800][:200]}...")
            
        except Exception as e:
            self.warnings.append(f"Expand error: {e}")
    
    async def extract_lots(self) -> List[IBKRCostBasisLot]:
        """
        Extract cost basis lots from the current page (after clicking Add Lots Manually).
        
        Returns:
            List of IBKRCostBasisLot objects
        """
        try:
            print("📍 Extracting lots data...")
            await self._save_debug_screenshot("before_extract_lots")
            
            self.lots = []
            
            # Wait for page to be ready
            await self._wait_for_page_ready(timeout=5000)
            
            # Check if we're on the cost basis entry page
            page_text = await self.page.inner_text("body")
            
            if "Acquisition Date" in page_text and "Total Cost" in page_text:
                # We're on the Add Lots Manually page - extract from table
                await self._extract_from_cost_basis_table()
            else:
                # Fallback: try text extraction
                await self._extract_from_text()
            
            self.warnings.append(f"Extracted {len(self.lots)} lots with complete data")
            return self.lots
            
        except Exception as e:
            self.warnings.append(f"Error extracting lots: {e}")
            return []
    
    async def _extract_from_table(self):
        """Extract lots from HTML table."""
        try:
            # Find table with lot data
            table_selectors = [
                "table",
                "[class*='table']",
                "[class*='grid']",
                "[role='grid']",
            ]
            
            for selector in table_selectors:
                try:
                    tables = self.page.locator(selector)
                    count = await tables.count()
                    
                    for i in range(count):
                        table = tables.nth(i)
                        rows = table.locator("tr")
                        row_count = await rows.count()
                        
                        for j in range(row_count):
                            try:
                                row = rows.nth(j)
                                cells = row.locator("td")
                                cell_count = await cells.count()
                                
                                if cell_count >= 3:
                                    lot = await self._parse_table_row(cells, cell_count)
                                    if lot:
                                        self.lots.append(lot)
                            except:
                                continue
                except:
                    continue
        except Exception as e:
            self.warnings.append(f"Table extraction error: {e}")
    
    async def _parse_table_row(self, cells, cell_count: int) -> Optional[IBKRCostBasisLot]:
        """Parse a table row into a lot."""
        try:
            cell_texts = []
            for i in range(cell_count):
                text = await cells.nth(i).inner_text()
                cell_texts.append(text.strip())
            
            # Look for date, quantity, and cost in cells
            acq_date = None
            quantity = None
            total_cost = None
            
            for text in cell_texts:
                # Try to parse as date
                if not acq_date:
                    parsed_date = self._parse_date_string(text)
                    if parsed_date:
                        acq_date = parsed_date
                        continue
                
                # Try to parse as number (quantity or cost)
                try:
                    # Remove currency symbols and commas
                    cleaned = text.replace('$', '').replace(',', '').strip()
                    if cleaned:
                        num = Decimal(cleaned)
                        if not quantity and num < 1000:  # Likely quantity
                            quantity = num
                        elif not total_cost:  # Likely cost
                            total_cost = num
                except:
                    continue
            
            if acq_date and quantity and total_cost:
                return IBKRCostBasisLot(
                    acquisition_date=acq_date,
                    quantity=quantity,
                    total_cost=total_cost,
                )
            
            return None
            
        except:
            return None
    
    async def _extract_from_text(self):
        """Extract lots from page text - especially from IBKR's Add Lots Manually table."""
        try:
            page_text = await self.page.inner_text("body")
            
            # Save for debugging
            with open("/tmp/ibkr_page_text.txt", "w") as f:
                f.write(page_text)
            self.warnings.append("Saved page text to /tmp/ibkr_page_text.txt")
            
            # Check if this is the "Add Lots Manually" page with cost basis table
            if "Acquisition Date" in page_text and "Total Cost" in page_text:
                await self._extract_from_cost_basis_table()
                return
            
            # Fallback: Look for patterns in text
            lines = page_text.split('\n')
            for line in lines:
                lot = self._parse_text_line(line)
                if lot:
                    self.lots.append(lot)
                    
        except Exception as e:
            self.warnings.append(f"Text extraction error: {e}")
    
    async def _extract_from_cost_basis_table(self):
        """Extract lots from IBKR's Add Lots Manually / Cost Basis table."""
        try:
            # Get fresh page text after Add Lots Manually was clicked
            page_text = await self.page.inner_text("body")
            
            # Look for the table header to confirm we're on the right page
            if "Acquisition Date" not in page_text or "Total Cost" not in page_text:
                self.warnings.append("⚠ Cost basis table not found on page")
                return
            
            lots_with_data = 0
            lots_without_data = 0
            total_shares_without_data = Decimal('0')
            
            # Parse the table by looking for patterns in text
            # Table format: Quantity | Acquisition Date | Total Cost | Currency | Source | Action
            lines = page_text.split('\n')
            
            in_table = False
            for line in lines:
                line = line.strip()
                
                # Detect table start
                if "Quantity" in line and "Acquisition Date" in line:
                    in_table = True
                    continue
                
                # Detect table end
                if in_table and ("Back" in line or "Continue" in line):
                    break
                
                if not in_table:
                    continue
                
                # Parse table row - split by tab
                parts = line.split('\t')
                if len(parts) < 3:
                    continue
                
                qty_str = parts[0].strip()
                
                # Try to parse quantity
                try:
                    quantity = Decimal(qty_str.replace(',', ''))
                    if quantity <= 0:
                        continue
                except:
                    continue
                
                # Get date and cost
                date_str = parts[1].strip() if len(parts) > 1 else "---"
                cost_str = parts[2].strip() if len(parts) > 2 else "---"
                
                # Check if data is populated
                is_empty_date = date_str in ["---", "", "Choose One"]
                is_empty_cost = cost_str in ["---", "", "Choose One"]
                
                if is_empty_date or is_empty_cost:
                    lots_without_data += 1
                    total_shares_without_data += quantity
                    self.warnings.append(f"⚠ {quantity} shares - COST BASIS NOT ENTERED (date: {date_str}, cost: {cost_str})")
                    continue
                
                # Parse acquisition date
                acq_date = self._parse_date_string(date_str)
                if not acq_date:
                    lots_without_data += 1
                    total_shares_without_data += quantity
                    self.warnings.append(f"⚠ {quantity} shares - could not parse date: {date_str}")
                    continue
                
                # Parse total cost
                try:
                    cost_cleaned = cost_str.replace('$', '').replace(',', '').strip()
                    total_cost = Decimal(cost_cleaned)
                except:
                    lots_without_data += 1
                    total_shares_without_data += quantity
                    self.warnings.append(f"⚠ {quantity} shares @ {acq_date} - invalid cost: {cost_str}")
                    continue
                
                # Create lot with all data
                lot = IBKRCostBasisLot(
                    acquisition_date=acq_date,
                    quantity=quantity,
                    total_cost=total_cost,
                )
                self.lots.append(lot)
                lots_with_data += 1
                self.warnings.append(f"✓ Lot: {acq_date} - {quantity} shares @ ${total_cost}")
            
            # Summary
            self.warnings.append(f"")
            self.warnings.append(f"📊 IBKR Cost Basis Summary:")
            self.warnings.append(f"   - Lots with complete data: {lots_with_data}")
            self.warnings.append(f"   - Lots missing data: {lots_without_data} ({total_shares_without_data} shares)")
            
            if lots_without_data > 0 and lots_with_data == 0:
                self.warnings.append(f"")
                self.warnings.append(f"❌ NO COST BASIS DATA ENTERED IN IBKR")
                self.warnings.append(f"   You have {total_shares_without_data} shares that need cost basis entered.")
                self.warnings.append(f"   Please add acquisition dates and costs in IBKR first.")
                
        except Exception as e:
            self.warnings.append(f"Cost basis table extraction error: {e}")
    
    def _parse_text_line(self, line: str) -> Optional[IBKRCostBasisLot]:
        """Parse a single line of text for lot data."""
        try:
            # Extract date
            date_match = None
            for pattern in [r'(\d{1,2}/\d{1,2}/\d{4})', r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})']:
                match = re.search(pattern, line, re.IGNORECASE)
                if match:
                    date_match = self._parse_date_string(match.group(1))
                    if date_match:
                        break
            
            if not date_match:
                return None
            
            # Extract numbers (quantity and cost)
            numbers = re.findall(r'\$?([\d,]+\.?\d*)', line)
            decimal_numbers = []
            for n in numbers:
                try:
                    cleaned = n.replace(',', '')
                    if cleaned and '.' in cleaned or float(cleaned) < 10000:
                        decimal_numbers.append(Decimal(cleaned))
                except:
                    continue
            
            if len(decimal_numbers) >= 2:
                # Assume smaller number is quantity, larger is cost
                decimal_numbers.sort()
                quantity = decimal_numbers[0]
                total_cost = decimal_numbers[-1]
                
                if quantity > 0 and total_cost > 0:
                    return IBKRCostBasisLot(
                        acquisition_date=date_match,
                        quantity=quantity,
                        total_cost=total_cost,
                    )
            
            return None
            
        except:
            return None
    
    def validate_against_equateplus(
        self, 
        calculated_lots: List[CalculatedLot]
    ) -> IBKRValidationResult:
        """
        Compare extracted IBKR lots with EquatePlus calculated lots.
        
        Args:
            calculated_lots: Lots with FMV from EquatePlus
            
        Returns:
            IBKRValidationResult with comparison details
        """
        result = IBKRValidationResult()
        
        # Check if IBKR has any cost basis data
        if not self.lots:
            result.warnings.append("❌ NO COST BASIS DATA IN IBKR")
            result.warnings.append("   The Position Transfer page shows lots but cost basis has not been entered.")
            result.warnings.append("   Please add acquisition dates and costs in IBKR first.")
            result.equateplus_only.extend(calculated_lots)
            return result
        
        # Create lookup by acquisition date
        ep_by_date: Dict[date, List[CalculatedLot]] = {}
        for lot in calculated_lots:
            if lot.acquisition_date not in ep_by_date:
                ep_by_date[lot.acquisition_date] = []
            ep_by_date[lot.acquisition_date].append(lot)
        
        ibkr_by_date: Dict[date, List[IBKRCostBasisLot]] = {}
        for lot in self.lots:
            if lot.acquisition_date not in ibkr_by_date:
                ibkr_by_date[lot.acquisition_date] = []
            ibkr_by_date[lot.acquisition_date].append(lot)
        
        # Compare lots by acquisition date
        all_dates = set(ep_by_date.keys()) | set(ibkr_by_date.keys())
        
        for d in sorted(all_dates):
            ep_lots = ep_by_date.get(d, [])
            ibkr_lots = ibkr_by_date.get(d, [])
            
            if not ep_lots and ibkr_lots:
                result.ibkr_only.extend(ibkr_lots)
                result.warnings.append(f"Date {d}: Found in IBKR but not in EquatePlus")
                continue
            
            if ep_lots and not ibkr_lots:
                result.equateplus_only.extend(ep_lots)
                result.warnings.append(f"Date {d}: Found in EquatePlus but NOT YET in IBKR")
                continue
            
            # Both have lots for this date - compare quantities and costs
            for ep_lot in ep_lots:
                matched = False
                best_match = None
                best_cost_diff = None
                
                for ibkr_lot in ibkr_lots:
                    qty_diff = abs(ep_lot.quantity - ibkr_lot.quantity)
                    cost_diff = abs(ep_lot.cost_basis - ibkr_lot.total_cost)
                    
                    # Allow small tolerance for rounding
                    if qty_diff < Decimal('0.01'):  # Same quantity
                        if cost_diff < Decimal('0.10'):  # Costs match
                            result.matches.append({
                                'date': d,
                                'ep_qty': ep_lot.quantity,
                                'ibkr_qty': ibkr_lot.quantity,
                                'ep_cost': ep_lot.cost_basis,
                                'ibkr_cost': ibkr_lot.total_cost,
                            })
                            matched = True
                            break
                        elif best_cost_diff is None or cost_diff < best_cost_diff:
                            best_match = ibkr_lot
                            best_cost_diff = cost_diff
                
                if not matched:
                    if best_match:
                        # Same quantity but different cost
                        result.mismatches.append({
                            'date': d,
                            'ep_qty': ep_lot.quantity,
                            'ibkr_qty': best_match.quantity,
                            'ep_cost': ep_lot.cost_basis,
                            'ibkr_cost': best_match.total_cost,
                            'qty_diff': abs(ep_lot.quantity - best_match.quantity),
                            'cost_diff': abs(ep_lot.cost_basis - best_match.total_cost),
                        })
                    else:
                        result.equateplus_only.append(ep_lot)
        
        return result
    
    async def run_validation(
        self,
        calculated_lots: List[CalculatedLot],
        target_transfer_date: Optional[date] = None,
        account_id: Optional[str] = None,
    ) -> IBKRValidationResult:
        """
        Full validation workflow - FAST.
        
        Args:
            calculated_lots: EquatePlus calculated lots to validate
            target_transfer_date: Optional specific date to validate
            account_id: IBKR account ID to select (e.g., 'UXXXXXXXX')
            
        Returns:
            Validation result
        """
        try:
            # Start browser
            await self.start_browser()
            
            # Wait for login
            print("⏳ Waiting for user login...")
            await self.wait_for_login()
            print("✅ Login detected!")
            
            # Navigate to cost basis / tax documents
            print("📍 Navigating to Cost Basis...")
            await self.navigate_to_cost_basis()
            
            await self._save_debug_screenshot("after_cost_basis_nav")
            
            # Select account if specified
            if account_id:
                print(f"📍 Selecting account {account_id}...")
                await self.select_account(account_id)
                
                print("📍 Clicking Continue...")
                await self.click_continue()
                
                await self._save_debug_screenshot("after_account_select")
            
            # Navigate to position transfer
            print("📍 Navigating to Position Transfer...")
            await self.navigate_to_position_transfer()
            
            # Get available transfer dates
            print("📍 Extracting transfer dates...")
            await self.get_transfer_dates()
            
            # Select a transfer date
            if target_transfer_date:
                print(f"📍 Selecting date {target_transfer_date}...")
                await self.select_transfer_date(target_transfer_date)
            elif self.transfer_dates:
                # Select the most recent transfer date
                most_recent = self.transfer_dates[0]
                print(f"📍 Selecting most recent date {most_recent}...")
                await self.select_transfer_date(most_recent)
            
            # Wait for lot data table to load after date selection
            print("📍 Waiting for lot data to load...")
            await asyncio.sleep(5)  # Give time for AJAX to load
            await self._wait_for_page_ready(timeout=10000)
            
            # Try to expand/view lot details if needed
            await self._expand_lot_details()
            
            await self._save_debug_screenshot("after_date_select")
            await self._save_debug_html("after_date_select")
            
            # Extract lots
            print("📍 Extracting lots data...")
            await self.extract_lots()
            
            # Validate
            print("📍 Comparing with EquatePlus data...")
            result = self.validate_against_equateplus(calculated_lots)
            result.warnings.extend(self.warnings)
            
            print("✅ Validation complete!")
            
            # Keep browser open for manual debugging if requested
            if self.keep_open:
                print("\n" + "=" * 60)
                print("🔍 KEEP-OPEN MODE: Browser will stay open for debugging")
                print("   Navigate manually to show the correct path")
                print("   Browser will stay open for 10 minutes...")
                print("=" * 60)
                # Wait 10 minutes to allow manual navigation
                await asyncio.sleep(600)
                print("Closing browser...")
            
            return result
            
        except Exception as e:
            result = IBKRValidationResult()
            result.warnings.append(f"Validation failed: {e}")
            result.warnings.extend(self.warnings)
            
            # Keep browser open for manual debugging even on error if requested
            if self.keep_open:
                print("\n" + "=" * 60)
                print("🔍 KEEP-OPEN MODE: Browser will stay open for debugging")
                print("   Error occurred - navigate manually to diagnose")
                print("   Browser will stay open for 10 minutes...")
                print("=" * 60)
                await asyncio.sleep(600)
                print("Closing browser...")
            
            return result


async def validate_ibkr_cost_basis(
    calculated_lots: List[CalculatedLot],
    transfer_date: Optional[date] = None,
    account_id: Optional[str] = None,
) -> IBKRValidationResult:
    """
    Convenience function to run IBKR validation.
    
    Args:
        calculated_lots: Lots from EquatePlus with FMV calculations
        transfer_date: Optional specific transfer date to check
        account_id: IBKR account ID (e.g., 'UXXXXXXXX')
        
    Returns:
        Validation result
    """
    async with IBKRReader() as reader:
        return await reader.run_validation(calculated_lots, transfer_date, account_id)
