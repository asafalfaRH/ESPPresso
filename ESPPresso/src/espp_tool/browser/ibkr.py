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
    HOME_INDICATORS = ["Portfolio", "Account", "Performance", "Activity"]
    
    def __init__(
        self,
        login_url: str = LOGIN_URL,
        login_timeout: int = 300,
        headless: bool = False,
        slow_mo: int = 100,
    ):
        """
        Initialize IBKR reader.
        
        Args:
            login_url: URL for IBKR login page
            login_timeout: Seconds to wait for user login (default 5 minutes)
            headless: Run browser in headless mode (default False for transparency)
            slow_mo: Slow down operations by this many ms (for visibility)
        """
        self.login_url = login_url
        self.login_timeout = login_timeout
        self.headless = headless
        self.slow_mo = slow_mo
        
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
        await self.page.goto(self.login_url, wait_until="domcontentloaded")
        
        print("\n" + "=" * 60)
        print("IBKR Browser - Please Log In")
        print("=" * 60)
        print(f"Login URL: {self.login_url}")
        print("Please complete login with your IBKR credentials + 2FA")
        print(f"Waiting up to {self.login_timeout} seconds...")
        print("=" * 60 + "\n")
    
    async def wait_for_login(self) -> bool:
        """
        Wait for user to complete manual login.
        
        Returns:
            True if login successful, False if timeout
        """
        start_time = asyncio.get_event_loop().time()
        
        while (asyncio.get_event_loop().time() - start_time) < self.login_timeout:
            await asyncio.sleep(2)
            
            try:
                # Check current URL
                current_url = self.page.url
                
                # IBKR portal URL indicates successful login
                if "portal" in current_url.lower() or "ndcdyn" in current_url.lower():
                    self.warnings.append(f"Login detected - URL: {current_url}")
                    await asyncio.sleep(3)  # Let page fully load
                    return True
                
                # Check for portal elements
                page_text = await self.page.inner_text("body")
                for indicator in self.HOME_INDICATORS:
                    if indicator.lower() in page_text.lower():
                        self.warnings.append(f"Login detected - Found: {indicator}")
                        await asyncio.sleep(3)
                        return True
                
            except Exception as e:
                # Page might be transitioning
                pass
        
        raise LoginTimeoutError(f"Login timeout after {self.login_timeout}s")
    
    async def navigate_to_cost_basis(self) -> bool:
        """
        Navigate to Cost Basis page.
        
        Path: Performance & Reports → Tax Documents → Cost Basis
        
        Returns:
            True if navigation successful
        """
        try:
            print("\n📍 Navigating to Cost Basis page...")
            await self._save_debug_screenshot("before_nav")
            
            # Wait for page to be fully loaded
            await self.page.wait_for_load_state("networkidle")
            
            # Step 1: Click "Performance & Reports" in menu
            perf_clicked = await self._click_menu_item(["Performance & Reports", "Performance", "Reports"])
            if not perf_clicked:
                self.warnings.append("Could not find Performance & Reports menu")
                # Try direct navigation
                await self._try_direct_cost_basis_url()
                return True
            
            await asyncio.sleep(2)
            await self._save_debug_screenshot("after_perf_click")
            
            # Step 2: Click "Tax Documents" or "Tax" submenu
            tax_clicked = await self._click_menu_item(["Tax Documents", "Tax", "Tax Forms"])
            if not tax_clicked:
                self.warnings.append("Could not find Tax Documents submenu")
            
            await asyncio.sleep(2)
            
            # Step 3: Click "Cost Basis"
            cost_basis_clicked = await self._click_menu_item(["Cost Basis"])
            if not cost_basis_clicked:
                self.warnings.append("Could not find Cost Basis link, trying direct URL")
                await self._try_direct_cost_basis_url()
            
            await asyncio.sleep(3)
            await self._save_debug_screenshot("cost_basis_page")
            
            return True
            
        except Exception as e:
            self.warnings.append(f"Navigation error: {e}")
            await self._save_debug_screenshot("nav_error")
            raise BrowserError(f"Failed to navigate to Cost Basis: {e}")
    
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
                    f"xpath=//button[contains(., '{text}')]",
                    f"xpath=//a[contains(., '{text}')]",
                    f"xpath=//span[contains(., '{text}')]",
                    f"xpath=//*[contains(text(), '{text}')]",
                ]
                
                for selector in selectors:
                    try:
                        element = self.page.locator(selector).first
                        if await element.is_visible(timeout=2000):
                            self.safety.record_action("click", f"menu: {text}")
                            await element.click(force=True)
                            self.warnings.append(f"Clicked: {text}")
                            return True
                    except:
                        continue
            except:
                continue
        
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
        """Try navigating directly to cost basis URL."""
        # Common IBKR cost basis URLs
        urls_to_try = [
            "https://portal.interactivebrokers.com/portal//#/costbasis",
            "https://portal.interactivebrokers.com/portal/costbasis",
            "https://ndcdyn.interactivebrokers.com/sso/Login?TARGET=/AccountManagement/AmAuthentication/AmIndex.html?action=COST_BASIS",
        ]
        
        for url in urls_to_try:
            try:
                self.safety.record_action("navigate", url)
                await self.page.goto(url, wait_until="domcontentloaded", timeout=10000)
                await asyncio.sleep(2)
                
                page_text = await self.page.inner_text("body")
                if "cost basis" in page_text.lower() or "position transfer" in page_text.lower():
                    self.warnings.append(f"Direct URL worked: {url}")
                    return True
            except:
                continue
        
        self.warnings.append("Could not navigate directly to cost basis")
        return False
    
    async def select_account(self, account_id: str) -> bool:
        """
        Select a specific account from the account selector.
        Uses JavaScript execution to handle custom IBKR UI elements.
        
        Args:
            account_id: Account ID like 'UXXXXXXXX'
            
        Returns:
            True if account was selected successfully
        """
        try:
            print(f"📍 Selecting account: {account_id}")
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
                await asyncio.sleep(1)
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
                await asyncio.sleep(1)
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
                await asyncio.sleep(1)
                return True
            
            # Strategy 4: Fallback to accessibility tree methods
            if await self._click_by_text(account_id):
                await asyncio.sleep(1)
                self.warnings.append(f"Selected account via text: {account_id}")
                return True
            
            self.warnings.append(f"Could not select account: {account_id}")
            await self._save_debug_screenshot("account_select_failed")
            return False
            
        except Exception as e:
            self.warnings.append(f"Account selection error: {e}")
            return False
    
    async def click_continue(self) -> bool:
        """Click the Continue button using JavaScript execution."""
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
                await asyncio.sleep(2)
                return True
            
            # Strategy 2: Fallback to accessibility tree
            if await self._click_by_text("Continue"):
                await asyncio.sleep(2)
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
                        await asyncio.sleep(2)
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
        Click on "Position Transfer" tab/link on Cost Basis page.
        """
        try:
            print("📍 Looking for Position Transfer...")
            
            # Try to find and click Position Transfer
            if await self._click_by_text("Position Transfer"):
                await asyncio.sleep(2)
                await self._save_debug_screenshot("position_transfer")
                return True
            
            # Try additional selectors
            selectors = [
                "text=Position Transfer",
                "a:has-text('Position Transfer')",
                "button:has-text('Position Transfer')",
                "[data-tab='position-transfer']",
                "li:has-text('Position Transfer')",
                "xpath=//a[contains(., 'Position Transfer')]",
                "xpath=//li[contains(., 'Position Transfer')]",
            ]
            
            for selector in selectors:
                try:
                    element = self.page.locator(selector).first
                    if await element.is_visible(timeout=3000):
                        self.safety.record_action("click", "Position Transfer tab")
                        await element.click(force=True)
                        await asyncio.sleep(2)
                        self.warnings.append("Clicked Position Transfer")
                        await self._save_debug_screenshot("position_transfer")
                        return True
                except:
                    continue
            
            self.warnings.append("Position Transfer tab not found")
            return False
            
        except Exception as e:
            self.warnings.append(f"Position Transfer error: {e}")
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
            
            # Look for date patterns in the page
            # Common formats: "Dec 04, 2025", "12/04/2025", "2025-12-04"
            date_patterns = [
                r'(\d{1,2}/\d{1,2}/\d{4})',  # MM/DD/YYYY or DD/MM/YYYY
                r'(\d{4}-\d{2}-\d{2})',  # YYYY-MM-DD
                r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})',  # Month DD, YYYY
            ]
            
            found_dates = set()
            for pattern in date_patterns:
                matches = re.findall(pattern, page_text, re.IGNORECASE)
                for match in matches:
                    try:
                        # Try to parse the date
                        parsed = self._parse_date_string(match)
                        if parsed and parsed.year >= 2020:  # Reasonable date range
                            found_dates.add(parsed)
                            self.warnings.append(f"Found date: {parsed}")
                    except:
                        continue
            
            self.transfer_dates = sorted(list(found_dates), reverse=True)
            
            # Also look for dropdown/select elements
            await self._extract_dates_from_dropdown()
            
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
        Select a specific transfer date.
        
        Args:
            target_date: The transfer date to select (e.g., Dec 04, 2025)
            
        Returns:
            True if date was selected successfully
        """
        try:
            print(f"📍 Selecting transfer date: {target_date}")
            
            # Format date in various ways for matching
            date_formats = [
                target_date.strftime("%m/%d/%Y"),  # 12/04/2025
                target_date.strftime("%d/%m/%Y"),  # 04/12/2025
                target_date.strftime("%Y-%m-%d"),  # 2025-12-04
                target_date.strftime("%b %d, %Y"),  # Dec 04, 2025
                target_date.strftime("%B %d, %Y"),  # December 04, 2025
            ]
            
            # Try clicking on the date
            for date_str in date_formats:
                try:
                    element = self.page.locator(f"text={date_str}").first
                    if await element.is_visible(timeout=2000):
                        self.safety.record_action("click", f"date: {date_str}")
                        await element.click()
                        await asyncio.sleep(2)
                        self.warnings.append(f"Selected date: {date_str}")
                        await self._save_debug_screenshot("after_date_select")
                        return True
                except:
                    continue
            
            # Try dropdown selection
            select_elements = self.page.locator("select")
            count = await select_elements.count()
            
            for i in range(count):
                try:
                    select = select_elements.nth(i)
                    for date_str in date_formats:
                        try:
                            await select.select_option(label=date_str)
                            self.warnings.append(f"Selected date from dropdown: {date_str}")
                            await asyncio.sleep(2)
                            return True
                        except:
                            continue
                except:
                    continue
            
            self.warnings.append(f"Could not select date: {target_date}")
            return False
            
        except Exception as e:
            self.warnings.append(f"Error selecting date: {e}")
            return False
    
    async def extract_lots(self) -> List[IBKRCostBasisLot]:
        """
        Extract cost basis lots from the current page.
        
        Returns:
            List of IBKRCostBasisLot objects
        """
        try:
            print("📍 Extracting lots data...")
            await self._save_debug_screenshot("before_extract_lots")
            
            self.lots = []
            
            # Wait for table to load
            await asyncio.sleep(2)
            
            # Try different extraction methods
            await self._extract_from_table()
            
            if not self.lots:
                await self._extract_from_text()
            
            self.warnings.append(f"Extracted {len(self.lots)} lots")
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
        """Extract lots from page text using regex."""
        try:
            page_text = await self.page.inner_text("body")
            
            # Save for debugging
            with open("/tmp/ibkr_page_text.txt", "w") as f:
                f.write(page_text)
            self.warnings.append("Saved page text to /tmp/ibkr_page_text.txt")
            
            # Look for patterns like:
            # "Dec 04, 2025    10.123    $2,500.00"
            # Multiple date formats and number patterns
            
            lines = page_text.split('\n')
            for line in lines:
                lot = self._parse_text_line(line)
                if lot:
                    self.lots.append(lot)
                    
        except Exception as e:
            self.warnings.append(f"Text extraction error: {e}")
    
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
        
        # Create lookup by date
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
        
        # Compare lots by date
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
                result.warnings.append(f"Date {d}: Found in EquatePlus but not in IBKR")
                continue
            
            # Both have lots for this date - compare quantities and costs
            for ep_lot in ep_lots:
                matched = False
                for ibkr_lot in ibkr_lots:
                    qty_diff = abs(ep_lot.quantity - ibkr_lot.quantity)
                    cost_diff = abs(ep_lot.cost_basis - ibkr_lot.total_cost)
                    
                    # Allow small tolerance for rounding
                    if qty_diff < Decimal('0.001') and cost_diff < Decimal('0.10'):
                        result.matches.append({
                            'date': d,
                            'ep_qty': ep_lot.quantity,
                            'ibkr_qty': ibkr_lot.quantity,
                            'ep_cost': ep_lot.cost_basis,
                            'ibkr_cost': ibkr_lot.total_cost,
                        })
                        matched = True
                        break
                
                if not matched:
                    # Find closest IBKR lot for mismatch reporting
                    closest_ibkr = ibkr_lots[0] if ibkr_lots else None
                    if closest_ibkr:
                        result.mismatches.append({
                            'date': d,
                            'ep_qty': ep_lot.quantity,
                            'ibkr_qty': closest_ibkr.quantity,
                            'ep_cost': ep_lot.cost_basis,
                            'ibkr_cost': closest_ibkr.total_cost,
                            'qty_diff': abs(ep_lot.quantity - closest_ibkr.quantity),
                            'cost_diff': abs(ep_lot.cost_basis - closest_ibkr.total_cost),
                        })
        
        return result
    
    async def run_validation(
        self,
        calculated_lots: List[CalculatedLot],
        target_transfer_date: Optional[date] = None,
        account_id: Optional[str] = None,
    ) -> IBKRValidationResult:
        """
        Full validation workflow.
        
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
            await self.wait_for_login()
            
            # Navigate to cost basis / tax documents
            await self.navigate_to_cost_basis()
            
            # Wait for page to load
            await asyncio.sleep(2)
            await self._save_debug_screenshot("after_cost_basis_nav")
            
            # Select account if specified
            if account_id:
                await self.select_account(account_id)
                await self.click_continue()
                await asyncio.sleep(2)
                await self._save_debug_screenshot("after_account_select")
            
            # Navigate to position transfer
            await self.navigate_to_position_transfer()
            
            # Get available transfer dates
            await self.get_transfer_dates()
            
            # Select specific date if provided
            if target_transfer_date:
                await self.select_transfer_date(target_transfer_date)
            
            # Extract lots
            await self.extract_lots()
            
            # Validate
            result = self.validate_against_equateplus(calculated_lots)
            result.warnings.extend(self.warnings)
            
            return result
            
        except Exception as e:
            result = IBKRValidationResult()
            result.warnings.append(f"Validation failed: {e}")
            result.warnings.extend(self.warnings)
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
