"""
IBKR Cost Basis Updater
=======================

Updates Position Transfer cost basis in IBKR using browser automation.
REQUIRES EXPLICIT APPROVAL before making any changes.

Safety Features:
- Always shows calculation and proposed changes BEFORE updating
- Requires explicit "APPROVE" command from user
- Takes screenshots before/after for audit trail
- Only modifies Total Cost field - never touches quantities or dates
"""

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import List, Dict, Optional, Tuple, Callable
from playwright.async_api import async_playwright, Page, Browser

from ..models import CalculatedLot


@dataclass
class LotUpdate:
    """Represents a single lot update."""
    acquisition_date: date
    quantity: Decimal
    current_cost: Optional[Decimal]
    new_cost: Decimal  # FMV-based cost
    fmv_per_share: Decimal = Decimal('0')  # FMV per share
    
    @property
    def cost_per_share(self) -> Decimal:
        """Calculate cost per share."""
        if self.quantity > 0:
            return self.new_cost / self.quantity
        return Decimal('0')
    
    @property
    def diff(self) -> Optional[Decimal]:
        """Calculate difference from current cost."""
        if self.current_cost is not None:
            return self.new_cost - self.current_cost
        return None


@dataclass
class TransferUpdate:
    """Represents updates for a transfer date."""
    account_id: str
    transfer_date: date
    lots: List[LotUpdate] = field(default_factory=list)
    status: str = "pending"  # pending, approved, completed, failed
    screenshot_before: Optional[str] = None
    screenshot_after: Optional[str] = None
    error_message: Optional[str] = None
    
    @property
    def total_quantity(self) -> Decimal:
        return sum(lot.quantity for lot in self.lots)
    
    @property
    def total_new_cost(self) -> Decimal:
        return sum(lot.new_cost for lot in self.lots)
    
    @property
    def total_current_cost(self) -> Optional[Decimal]:
        if all(lot.current_cost is not None for lot in self.lots):
            return sum(lot.current_cost for lot in self.lots)
        return None
    
    def format_proposal(self) -> str:
        """Format the update proposal for user review."""
        lines = []
        lines.append("=" * 90)
        lines.append(f"📋 PROPOSED COST BASIS UPDATE")
        lines.append("=" * 90)
        lines.append(f"Account:       {self.account_id}")
        lines.append(f"Transfer Date: {self.transfer_date}")
        lines.append(f"Total Shares:  {self.total_quantity}")
        lines.append("")
        
        # Lot details table
        lines.append(f"{'─' * 90}")
        lines.append(f"{'Acquisition Date':<18} {'Quantity':>12} {'CURRENT Cost':>16} {'NEW Cost (FMV)':>18} {'DIFF':>14}")
        lines.append(f"{'─' * 90}")
        
        for lot in self.lots:
            current_str = f"${lot.current_cost:,.2f}" if lot.current_cost is not None else "N/A"
            diff_str = f"${lot.diff:+,.2f}" if lot.diff is not None else ""
            lines.append(
                f"{lot.acquisition_date}         {lot.quantity:>12.6f}   {current_str:>14}   ${lot.new_cost:>14,.6f}   {diff_str:>12}"
            )
        
        lines.append(f"{'─' * 90}")
        
        # Totals
        current_total_str = f"${self.total_current_cost:,.2f}" if self.total_current_cost is not None else "N/A"
        diff_total = self.total_new_cost - self.total_current_cost if self.total_current_cost is not None else None
        diff_total_str = f"${diff_total:+,.2f}" if diff_total is not None else ""
        lines.append(
            f"{'TOTAL':<18} {self.total_quantity:>12.6f}   {current_total_str:>14}   ${self.total_new_cost:>14,.2f}   {diff_total_str:>12}"
        )
        lines.append("=" * 90)
        
        lines.append("")
        lines.append("⚠️  This will UPDATE the cost basis in your IBKR account!")
        lines.append("    Type 'APPROVE' to proceed or 'CANCEL' to abort.")
        lines.append("")
        
        return "\n".join(lines)


class IBKRUpdater:
    """
    Updates IBKR Position Transfer cost basis.
    
    IMPORTANT: This class can modify your IBKR account. 
    Always requires explicit approval before making changes.
    """
    
    PORTAL_URL = "https://portal.interactivebrokers.com"
    
    def __init__(
        self,
        account_id: str,
        login_timeout: int = 300,
        headless: bool = False,
        slow_mo: int = 100,
        screenshot_dir: Optional[str] = None,
    ):
        self.account_id = account_id
        self.login_timeout = login_timeout
        self.headless = headless
        self.slow_mo = slow_mo
        self.screenshot_dir = Path(screenshot_dir) if screenshot_dir else Path("data/screenshots")
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None
        self._playwright = None
    
    async def __aenter__(self):
        """Async context manager entry."""
        self._playwright = await async_playwright().start()
        self.browser = await self._playwright.chromium.launch(
            headless=self.headless,
            slow_mo=self.slow_mo,
        )
        self.page = await self.browser.new_page()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        if self.browser:
            await self.browser.close()
        if self._playwright:
            await self._playwright.stop()
    
    def calculate_lot_costs(
        self,
        transfer_date: date,
        ibkr_lots: List[Dict],  # From IBKR: {quantity, acquisition_date, current_cost}
        equateplus_fmv: Dict[date, Decimal],  # acquisition_date -> FMV per share
    ) -> TransferUpdate:
        """
        Calculate the correct FMV-based costs for each lot.
        
        Args:
            transfer_date: The IBKR transfer date
            ibkr_lots: List of lots from IBKR with current cost basis
            equateplus_fmv: FMV per share by acquisition date from EquatePlus
            
        Returns:
            TransferUpdate with calculated costs
        """
        update = TransferUpdate(
            account_id=self.account_id,
            transfer_date=transfer_date,
        )
        
        for ibkr_lot in ibkr_lots:
            acq_date = ibkr_lot['acquisition_date']
            quantity = Decimal(str(ibkr_lot['quantity']))
            current_cost = Decimal(str(ibkr_lot.get('current_cost', '0')))
            
            # Find FMV for this acquisition date
            fmv_per_share = equateplus_fmv.get(acq_date)
            
            if fmv_per_share is None:
                # Try to find closest date within 3 days
                for days_offset in range(1, 4):
                    from datetime import timedelta
                    for offset in [days_offset, -days_offset]:
                        check_date = acq_date + timedelta(days=offset)
                        if check_date in equateplus_fmv:
                            fmv_per_share = equateplus_fmv[check_date]
                            break
                    if fmv_per_share:
                        break
            
            if fmv_per_share is None:
                raise ValueError(f"No FMV found for acquisition date {acq_date}")
            
            # Calculate new cost based on FMV
            new_cost = quantity * fmv_per_share
            
            lot_update = LotUpdate(
                acquisition_date=acq_date,
                quantity=quantity,
                current_cost=current_cost if current_cost > 0 else None,
                new_cost=new_cost,
            )
            update.lots.append(lot_update)
        
        return update
    
    async def navigate_to_position_transfer(self, transfer_date: date) -> bool:
        """Navigate to Position Transfer cost basis page for specific date."""
        if not self.page:
            raise RuntimeError("Browser not initialized")
        
        # Navigate to portal
        await self.page.goto(f"{self.PORTAL_URL}/portal.proxy/v1/portal/login")
        
        print(f"🔐 Please login to IBKR within {self.login_timeout} seconds...")
        print("   Navigate to: Performance & Reports → Tax Documents → Cost Basis → Position Transfer")
        print(f"   Select transfer date: {transfer_date}")
        
        # Wait for manual login and navigation
        # We'll detect we're on the right page by looking for cost basis elements
        try:
            await self.page.wait_for_selector(
                "text=Position Transfer",
                timeout=self.login_timeout * 1000
            )
            
            # Wait a bit more for the page to fully load
            await asyncio.sleep(2)
            
            return True
            
        except Exception as e:
            print(f"❌ Navigation failed: {e}")
            return False
    
    async def extract_current_lots(self, transfer_date: date) -> List[Dict]:
        """Extract current lot information from IBKR page."""
        if not self.page:
            raise RuntimeError("Browser not initialized")
        
        lots = []
        
        # Try to find lot rows on the page
        # IBKR's UI varies, so we'll try multiple approaches
        try:
            # Look for table rows with lot data
            rows = await self.page.query_selector_all("tr")
            
            for row in rows:
                text = await row.inner_text()
                
                # Look for rows that contain dates (acquisition dates)
                # and numbers (quantities, costs)
                if transfer_date.strftime("%Y") in text or transfer_date.strftime("%m/%d") in text:
                    # Try to parse lot data from the row
                    # This will need to be adjusted based on actual IBKR UI
                    pass
            
        except Exception as e:
            print(f"⚠️ Could not extract lots automatically: {e}")
        
        return lots
    
    async def take_screenshot(self, name: str) -> str:
        """Take a screenshot and save it."""
        if not self.page:
            raise RuntimeError("Browser not initialized")
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{name}_{timestamp}.png"
        filepath = self.screenshot_dir / filename
        
        await self.page.screenshot(path=str(filepath), full_page=True)
        
        return str(filepath)
    
    async def update_lot_cost(self, lot: LotUpdate) -> bool:
        """
        Update a single lot's cost basis in IBKR.
        
        This is the actual modification method - ONLY call after user approval.
        """
        if not self.page:
            raise RuntimeError("Browser not initialized")
        
        try:
            # Find the lot row by acquisition date
            # Look for input field containing the total cost
            # This needs to match IBKR's actual UI structure
            
            # Wait for the cost basis input field
            # IBKR typically has editable fields for Total Cost
            
            # Find the row with matching acquisition date
            date_str = lot.acquisition_date.strftime("%m/%d/%Y")  # IBKR uses this format
            
            # Try to find and click on the lot row
            lot_selector = f"tr:has-text('{date_str}')"
            lot_row = await self.page.query_selector(lot_selector)
            
            if lot_row:
                # Find the Total Cost input within this row
                cost_input = await lot_row.query_selector("input[type='text'], input[type='number']")
                
                if cost_input:
                    # Clear and enter new value
                    await cost_input.click()
                    await cost_input.fill("")
                    await cost_input.type(f"{lot.new_cost:.6f}")
                    
                    # Press Tab or Enter to confirm
                    await cost_input.press("Tab")
                    await asyncio.sleep(0.5)
                    
                    return True
            
            return False
            
        except Exception as e:
            print(f"❌ Failed to update lot {lot.acquisition_date}: {e}")
            return False
    
    async def save_changes(self) -> bool:
        """Click Save/Submit button to confirm changes."""
        if not self.page:
            raise RuntimeError("Browser not initialized")
        
        try:
            # Look for Save or Submit button
            save_button = await self.page.query_selector(
                "button:has-text('Save'), button:has-text('Submit'), button:has-text('Update')"
            )
            
            if save_button:
                await save_button.click()
                await asyncio.sleep(2)  # Wait for save to complete
                return True
            
            return False
            
        except Exception as e:
            print(f"❌ Failed to save changes: {e}")
            return False
    
    async def execute_update(
        self,
        transfer_update: TransferUpdate,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> TransferUpdate:
        """
        Execute the approved update.
        
        ONLY call this after user has approved the changes!
        """
        def status(msg: str):
            if on_status:
                on_status(msg)
            print(msg)
        
        try:
            # Take before screenshot
            status("📸 Taking 'before' screenshot...")
            transfer_update.screenshot_before = await self.take_screenshot("before")
            
            # Update each lot
            success_count = 0
            for i, lot in enumerate(transfer_update.lots, 1):
                status(f"✏️ Updating lot {i}/{len(transfer_update.lots)}: {lot.acquisition_date}")
                
                if await self.update_lot_cost(lot):
                    success_count += 1
                else:
                    status(f"⚠️ Could not update lot {lot.acquisition_date}")
            
            # Save changes
            status("💾 Saving changes...")
            if await self.save_changes():
                status("✅ Changes saved!")
                transfer_update.status = "completed"
            else:
                status("⚠️ Could not click Save button - please save manually")
                transfer_update.status = "manual_save_required"
            
            # Take after screenshot
            status("📸 Taking 'after' screenshot...")
            transfer_update.screenshot_after = await self.take_screenshot("after")
            
            return transfer_update
            
        except Exception as e:
            transfer_update.status = "failed"
            transfer_update.error_message = str(e)
            return transfer_update


def build_fmv_lookup(calculated_lots: List) -> Dict[date, Decimal]:
    """Build FMV lookup from EquatePlus calculated lots."""
    fmv_lookup = {}
    
    for lot in calculated_lots:
        try:
            # Handle both CalculatedLot objects and dicts
            if hasattr(lot, 'acquisition_date'):
                acq_date = lot.acquisition_date
                fmv = lot.fmv
            else:
                # Dict from JSON
                acq_date = lot.get('acquisition_date') or lot.get('date')
                fmv = lot.get('fmv') or lot.get('fmv_per_share')
            
            if isinstance(acq_date, str):
                acq_date = datetime.strptime(acq_date, "%Y-%m-%d").date()
            
            if fmv:
                fmv_lookup[acq_date] = Decimal(str(fmv))
        except Exception as e:
            print(f"⚠️ Could not process lot: {e}")
    
    return fmv_lookup


def propose_update(
    account_id: str,
    transfer_date: date,
    ibkr_lots: List[Dict],
    calculated_lots: List[CalculatedLot],
) -> TransferUpdate:
    """
    Generate a proposal for updating cost basis.
    
    This is READ-ONLY - it only calculates what WOULD be updated.
    """
    # Build FMV lookup
    fmv_lookup = build_fmv_lookup(calculated_lots)
    
    # Create transfer update with calculations
    update = TransferUpdate(
        account_id=account_id,
        transfer_date=transfer_date,
    )
    
    for ibkr_lot in ibkr_lots:
        acq_date = ibkr_lot['acquisition_date']
        quantity = Decimal(str(ibkr_lot['quantity']))
        current_cost = Decimal(str(ibkr_lot.get('current_cost', '0')))
        
        # Find FMV
        fmv = fmv_lookup.get(acq_date)
        
        if fmv is None:
            # Try nearby dates
            from datetime import timedelta
            for offset in range(1, 4):
                for sign in [1, -1]:
                    check_date = acq_date + timedelta(days=offset * sign)
                    if check_date in fmv_lookup:
                        fmv = fmv_lookup[check_date]
                        break
                if fmv:
                    break
        
        if fmv is None:
            raise ValueError(f"No FMV found for {acq_date}")
        
        new_cost = quantity * fmv
        
        update.lots.append(LotUpdate(
            acquisition_date=acq_date,
            quantity=quantity,
            current_cost=current_cost if current_cost > 0 else None,
            new_cost=new_cost,
            fmv_per_share=fmv,
        ))
    
    return update
