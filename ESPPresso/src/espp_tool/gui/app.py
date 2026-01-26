"""
ESPPresso - ESPP Tool & Espresso ☕
==========================

Professional GUI with Red Hat theming
Flet 0.80+ compatible
"""

import flet as ft
from typing import Optional, List
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import threading

from .theme import Colors, Spacing, Typography


def fetch_ibm_price() -> tuple[float | None, str]:
    """
    Fetch current IBM stock price using yfinance.
    Returns (price, status_message)
    """
    try:
        import yfinance as yf
        ticker = yf.Ticker("IBM")
        # Get current price from fast_info (faster than history)
        price = ticker.fast_info.get('lastPrice')
        if price and price > 0:
            return float(price), "Live"
        # Fallback to history if fast_info fails
        hist = ticker.history(period="1d")
        if not hist.empty:
            return float(hist['Close'].iloc[-1]), "Live"
        return None, "No data"
    except ImportError:
        return None, "yfinance not installed"
    except Exception as e:
        return None, f"Error: {str(e)[:30]}"


class ESPPApp:
    """Main application controller"""
    
    def __init__(self, demo_mode: bool = False):
        self.page: Optional[ft.Page] = None
        self.current_screen_index = 0
        self.content_area: Optional[ft.Container] = None
        self.log_entries: List[ft.Control] = []
        self.log_column: Optional[ft.Column] = None
        self.nav_column: Optional[ft.Column] = None
        
        # Demo mode flag
        self.demo_mode = demo_mode
        
        # Sync data
        self.sync_data = None
        self.fmv_lookup = {}
        
        # Calculator state
        self.calc_lots = []
        
        # Calculator2 state
        self.calc2_transfer_date = ""
        self.calc2_account_number = ""
        self.calc2_lots = []  # List of {acq_date, quantity, fmv, total_cost}
        self.calc2_completed_dates = []  # List of {date, lots_count, completed_at}
        
        # IBM Stock price state
        self.ibm_price: Optional[float] = None
        self.ibm_price_status: str = "Not loaded"
        self.ibm_price_manual: Optional[float] = None  # Manual override
        
        # Sell screen instance
        self.sell_screen = None
        
        # IBKR Settings
        self.ibkr_account_id = ""
        self.ibkr_flex_token = ""
        self.ibkr_query_id = ""
        self.ibkr_username = ""
        self.ibkr_password = ""
        
        # EquatePlus credentials (for auto-login)
        self.equateplus_username = ""
        self.equateplus_password = ""
        
        self.settings_file = Path("data/ibkr_settings.json")
        
        # IBKR Validation results (populated after sync if configured)
        self.ibkr_validation = {}  # date_str -> {'status': 'ok'|'wrong'|'missing', 'ibkr_cost': float, 'correct_cost': float}
        self.ibkr_validation_summary = None  # {'total': int, 'ok': int, 'wrong': int, 'missing': int}
        self.ibkr_lots_validated = []  # List of IBKR lots with validation info (source of truth for display)
        
        # Load saved data
        self._load_calc2_data()
        self._load_ibkr_settings()
    
    def main(self, page: ft.Page):
        """Main entry point called by Flet"""
        self.page = page
        
        # Configure page - responsive layout
        title = "ESPPresso ☕ - IBM Cost Basis Calculator"
        if self.demo_mode:
            title = "🎭 DEMO MODE - ESPPresso ☕"
        page.title = title
        page.bgcolor = Colors.BG_DARK
        page.theme_mode = ft.ThemeMode.DARK
        page.padding = 0
        page.spacing = 0
        
        # Make page scrollable and responsive
        page.scroll = ft.ScrollMode.AUTO
        
        # Load sync data (demo or real)
        if self.demo_mode:
            self._load_demo_data()
        else:
            self._load_sync_data()
        
        # Build UI
        page.add(self._build_layout())
        page.update()
        
        if self.demo_mode:
            self._log("🎭 DEMO MODE - Using fake data for demonstration", "warning")
        self._log("ESPPresso GUI started ☕", "success")
        
        # Fetch IBM price in background (after UI is ready)
        self._fetch_ibm_price_async()
        
        # Auto-run IBKR validation if we have sync data and IBKR is configured
        if self.sync_data and self.sync_data.calculated_lots and self._is_ibkr_configured():
            self._log("🔄 Auto-running IBKR validation with saved data...", "info")
            self._run_ibkr_validation()
    
    def _fetch_ibm_price_async(self):
        """Fetch IBM price in background thread"""
        import time
        
        def fetch():
            # Wait for UI to be fully initialized
            time.sleep(2)
            
            try:
                if self.log_column:
                    self._log("Fetching IBM stock price...", "info")
                
                price, status = fetch_ibm_price()
                self.ibm_price = price
                self.ibm_price_status = status
                
                if self.log_column:
                    if price:
                        self._log(f"IBM: ${price:.2f} ({status})", "success")
                    else:
                        self._log(f"Could not fetch IBM price: {status}", "warning")
                    
                    # Add welcome/guidance messages for new users
                    self._log("", "info")
                    self._log("═" * 40, "info")
                    self._log("👋 Welcome to ESPPresso!", "info")
                    self._log("═" * 40, "info")
                    
                    # Check if IBKR is configured
                    if not self._is_ibkr_configured():
                        self._log("", "info")
                        self._log("⚙️ FIRST: Go to Settings (bottom left)", "warning")
                        self._log("   • Fill in IBKR Flex Token & Query ID", "info")
                        self._log("   • (Optional) Add Username & Password", "info")
                        self._log("", "info")
                        self._log("🔄 THEN: Click 'Start Sync' to begin", "info")
                    else:
                        self._log("", "info")
                        self._log("✓ IBKR configured! Click 'Start Sync' to begin", "success")
                
                # Update sell screen if it exists
                if self.sell_screen and price:
                    self.sell_screen.update_ibm_price(price)
                
                # Refresh sync screen if visible
                if self.current_screen_index == 0 and self.page and self.content_area:
                    self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO)
                    self.page.update()
            except Exception as e:
                pass  # UI not ready yet, ignore
        
        thread = threading.Thread(target=fetch, daemon=True)
        thread.start()
    
    def _refresh_ibm_price(self, e=None):
        """Refresh IBM price on button click"""
        self._fetch_ibm_price_async()
    
    def _on_manual_price_change(self, e):
        """Handle manual IBM price input"""
        try:
            val = float(e.control.value)
            if val > 0:
                self.ibm_price_manual = val
                self.ibm_price = val
                self.ibm_price_status = "Manual"
                self._log(f"IBM price set manually: ${val:.2f}", "info")
                # Update sell screen if it exists
                if self.sell_screen:
                    self.sell_screen.update_ibm_price(val)
                self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO)
                self.page.update()
        except ValueError:
            pass  # Invalid input, ignore
    
    def _show_manual_price_dialog(self, e):
        """Show dialog for manual IBM price input"""
        price_field = ft.TextField(
            hint_text="e.g., 250.00",
            width=150,
            text_size=14,
            content_padding=10,
            autofocus=True,
            input_filter=ft.InputFilter(allow=True, regex_string=r"[0-9\.]", replacement_string=""),
        )
        
        def on_submit(e):
            try:
                val = float(price_field.value)
                if val > 0:
                    self.ibm_price_manual = val
                    self.ibm_price = val
                    self.ibm_price_status = "Manual"
                    self._log(f"IBM price set manually: ${val:.2f}", "info")
                    # Update sell screen if it exists
                    if self.sell_screen:
                        self.sell_screen.update_ibm_price(val)
                    self.page.close(dialog)
                    self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO)
                    self.page.update()
            except ValueError:
                pass
        
        def on_cancel(e):
            self.page.close(dialog)
        
        dialog = ft.AlertDialog(
            title=ft.Text("Enter IBM Price Manually", size=16),
            content=ft.Column([
                ft.Text("Enter the current IBM stock price:", size=13, color=Colors.TEXT_SECONDARY),
                price_field,
            ], tight=True, spacing=12),
            actions=[
                ft.TextButton("Cancel", on_click=on_cancel),
                ft.ElevatedButton("Set Price", on_click=on_submit, bgcolor=Colors.RED),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        
        self.page.open(dialog)
    
    def _get_current_ibm_price(self) -> Optional[float]:
        """Get current IBM price (manual override takes precedence)"""
        return self.ibm_price_manual if self.ibm_price_manual else self.ibm_price
    
    def _load_sync_data(self):
        """Load the most recent sync data if available"""
        try:
            from ..models import SyncResult
            
            data_dir = Path("data")
            if data_dir.exists():
                sync_files = list(data_dir.glob("equateplus_sync_*.json"))
                if sync_files:
                    latest = sorted(sync_files)[-1]
                    self.sync_data = SyncResult.load_from_file(str(latest))
                    for lot in self.sync_data.calculated_lots:
                        date_key = lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, 'strftime') else str(lot.acquisition_date)
                        self.fmv_lookup[date_key] = float(lot.fmv)
        except Exception as e:
            pass  # Will show "No data" in UI
    
    def _load_demo_data(self):
        """Load demo data for demonstration mode"""
        try:
            from ..demo import generate_demo_sync_result, get_demo_fmv_lookup
            
            # Generate demo sync data
            self.sync_data = generate_demo_sync_result(num_lots=12)
            
            # Build FMV lookup from demo data
            self.fmv_lookup = get_demo_fmv_lookup(self.sync_data.calculated_lots)
            
        except Exception as e:
            pass  # Fall back to empty
    
    def _activate_demo_mode(self, e=None):
        """Activate demo mode - load demo data and refresh UI"""
        from ..demo import generate_demo_sync_result, get_demo_fmv_lookup
        
        self.demo_mode = True
        self._log("🎭 Loading demo data...", "info")
        
        # Generate demo data with a brief animation effect
        self.sync_data = generate_demo_sync_result(num_lots=12)
        self.fmv_lookup = get_demo_fmv_lookup(self.sync_data.calculated_lots)
        
        self._log(f"✓ Loaded {len(self.sync_data.calculated_lots)} demo lots", "success")
        self._log("🎭 DEMO MODE ACTIVE - Data is fake!", "warning")
        
        # Update page title
        self.page.title = "🎭 DEMO MODE - ESPPresso ☕"
        
        # Refresh the sync screen
        self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO)
        
        # Reset the sell screen so it reloads with demo data
        self.sell_screen = None
        
        self.page.update()
        
        # Run IBKR validation (demo mode will generate fake results)
        if self._is_ibkr_configured():
            self._log("🔄 Running demo IBKR validation...", "info")
            self._run_ibkr_validation()
        else:
            self._log("💡 Configure IBKR in Settings to see validation demo", "info")
    
    def _deactivate_demo_mode(self, e=None):
        """Deactivate demo mode - reload real data"""
        self.demo_mode = False
        self._log("Exiting demo mode...", "info")
        
        # Clear and reload real data
        self.sync_data = None
        self.fmv_lookup = {}
        self._load_sync_data()
        
        # Update page title
        self.page.title = "ESPPresso ☕ - IBM Cost Basis Calculator"
        
        if self.sync_data:
            self._log(f"✓ Loaded {len(self.sync_data.calculated_lots)} real lots", "success")
        else:
            self._log("No sync data found - sync from EquatePlus to load", "info")
        
        # Refresh the sync screen
        self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO)
        
        # Reset the sell screen
        self.sell_screen = None
        
        self.page.update()
    
    def _build_layout(self):
        """Build the main layout"""
        # Log viewer column - needs explicit height for scrolling to work
        self.log_column = ft.Column(
            controls=[],
            spacing=2,
            scroll=ft.ScrollMode.ALWAYS,  # Always show scrollbar
            auto_scroll=True,
            height=550,  # Fixed height enables scrolling
        )
        
        # Navigation items
        self.nav_column = ft.Column(
            controls=self._build_nav_items(),
            spacing=4,
        )
        
        # Content area - scrollable for different screen sizes
        self.content_area = ft.Container(
            content=ft.Column(
                [self._build_sync_screen()],
                scroll=ft.ScrollMode.AUTO,
            ),
            expand=True,
            padding=Spacing.XL,
            bgcolor=Colors.BG_DARK,
        )
        
        return ft.Column([
            # Main content row - aligned to top
            ft.Row([
                # Left: Navigation rail
                ft.Container(
                    content=ft.Column([
                        # Logo section
                        ft.Container(
                            content=ft.Row([
                                ft.Text("☕", size=28),
                                ft.Container(width=8),
                                ft.Column([
                                    ft.Text("ESPPresso", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                                    ft.Text("ESPP Tool & Espresso", size=11, color=Colors.TEXT_TERTIARY),
                                ], spacing=0),
                            ]),
                            padding=Spacing.LG,
                            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
                        ),
                        # Nav items
                        ft.Container(
                            content=self.nav_column,
                            padding=Spacing.MD,
                            expand=True,
                        ),
                        # Version
                        ft.Container(
                            content=ft.Text("v1.0.0", size=11, color=Colors.TEXT_TERTIARY),
                            padding=Spacing.MD,
                        ),
                    ], spacing=0, expand=True),
                    width=220,
                    bgcolor=Colors.BG_SURFACE,
                    border=ft.border.only(right=ft.BorderSide(1, Colors.BORDER)),
                ),
                
                # Center: Content area
                self.content_area,
                
                # Right: Log viewer - full height, top aligned
                ft.Container(
                    content=ft.Column([
                        # Header row
                        ft.Container(
                            content=ft.Row([
                                ft.Text("📜 Activity Log", size=12, weight=ft.FontWeight.W_600, color=Colors.TEXT_SECONDARY),
                                ft.Container(expand=True),
                                ft.TextButton("Clear", on_click=self._clear_logs),
                            ]),
                            padding=ft.padding.only(bottom=4),
                        ),
                        # Log content - takes all remaining space
                        ft.Container(
                            content=self.log_column,
                            expand=True,
                            padding=8,
                        ),
                    ], spacing=0, expand=True),
                    width=520,
                    padding=8,
                    bgcolor=Colors.BG_DARK,  # Entire panel is dark/black
                    border=ft.border.only(left=ft.BorderSide(1, Colors.BORDER)),
                ),
            ], expand=True, spacing=0, vertical_alignment=ft.CrossAxisAlignment.START),
            
            # Footer
            ft.Container(
                content=ft.Row([
                    ft.Text("🔴 For Red Hat Users", size=11, color=Colors.TEXT_TERTIARY),
                    ft.Container(expand=True),
                    ft.Column([
                        ft.Text("Build & Design by Asaf Alfandary", size=11, color=Colors.TEXT_TERTIARY, italic=True),
                        ft.Row([
                            ft.Text("Contribute: ", size=9, color=Colors.TEXT_SECONDARY),
                            ft.TextButton(
                                content=ft.Text("gitlab.cee.redhat.com/aalfanda/ESPPresso", size=9, color=Colors.TEXT_SECONDARY),
                                url="https://gitlab.cee.redhat.com/aalfanda/ESPPresso",
                                style=ft.ButtonStyle(padding=0),
                            ),
                        ], spacing=0),
                    ], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.END),
                ]),
                padding=ft.padding.symmetric(horizontal=Spacing.LG, vertical=Spacing.SM),
                bgcolor=Colors.BG_SURFACE,
                border=ft.border.only(top=ft.BorderSide(1, Colors.BORDER)),
            ),
        ], spacing=0, expand=True)
    
    def _build_nav_items(self):
        """Build navigation items"""
        items = [
            (0, "📊", "Sync", "Extract from EquatePlus"),
            (1, "🧮", "Calculator", "IBKR Cost Basis"),
            (2, "💵", "Sell", "Sale Calculator"),
            (3, "⚙️", "Settings", "Configuration"),
        ]
        
        return [self._nav_item(i, icon, title, sub) for i, icon, title, sub in items]
    
    def _nav_item(self, index: int, icon: str, title: str, subtitle: str):
        """Create a navigation item"""
        is_selected = index == self.current_screen_index
        
        return ft.Container(
            content=ft.Row([
                ft.Text(icon, size=20),
                ft.Container(width=8),
                ft.Column([
                    ft.Text(
                        title,
                        size=15,
                        weight=ft.FontWeight.W_600 if is_selected else ft.FontWeight.NORMAL,
                        color=Colors.TEXT_PRIMARY if is_selected else Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(subtitle, size=11, color=Colors.TEXT_TERTIARY),
                ], spacing=0, expand=True),
                ft.Container(
                    width=4,
                    height=36,
                    bgcolor=Colors.RED if is_selected else "transparent",
                    border_radius=2,
                ),
            ]),
            padding=ft.padding.symmetric(horizontal=Spacing.MD, vertical=Spacing.SM),
            border_radius=8,
            bgcolor=Colors.BG_ELEVATED if is_selected else "transparent",
            on_click=lambda e, i=index: self._on_navigate(i),
            ink=True,
        )
    
    def _on_navigate(self, index: int):
        """Handle navigation"""
        if index == self.current_screen_index:
            return
        
        self.current_screen_index = index
        
        # Update nav
        self.nav_column.controls = self._build_nav_items()
        
        # Update content - wrap in scrollable column for responsiveness
        screens = [
            self._build_sync_screen,
            self._build_calculator2_screen,  # Now the main Calculator
            self._build_sell_screen,  # Sale Calculator
            self._build_settings_screen,
        ]
        # Get screen content
        screen_content = screens[index]()
        
        # Wrap in scrollable Column consistently
        self.content_area.content = ft.Column([screen_content], scroll=ft.ScrollMode.AUTO)
        
        screen_names = ["Sync", "Calculator", "Sell", "Settings"]
        self._log(f"Switched to {screen_names[index]}", "info")
        
        self.page.update()
    
    # =========================================================================
    # SYNC SCREEN
    # =========================================================================
    
    def _build_sync_screen(self):
        """Build the sync screen"""
        # Stats
        purchases = str(len(self.sync_data.calculated_lots)) if self.sync_data else "—"
        total_shares = self.sync_data.total_shares if self.sync_data else 0
        shares = f"{total_shares:.2f}" if self.sync_data else "—"
        
        # Calculate FMV cost basis (sum of FMV × quantity) - for IBKR
        fmv_cost_basis_num = 0
        fmv_cost_basis = "—"
        if self.sync_data and self.sync_data.calculated_lots:
            fmv_cost_basis_num = sum(float(lot.cost_basis) for lot in self.sync_data.calculated_lots)
            fmv_cost_basis = f"${fmv_cost_basis_num:,.0f}"
        
        # Calculate total paid (sum of discounted price × quantity) - what you actually paid
        total_paid_num = 0
        total_paid = "—"
        if self.sync_data and self.sync_data.calculated_lots:
            # Discounted price = FMV × 0.85
            total_paid_num = sum(float(lot.fmv) * 0.85 * float(lot.quantity) for lot in self.sync_data.calculated_lots)
            total_paid = f"${total_paid_num:,.0f}"
        
        # Calculate market value (total shares × current IBM price)
        current_price = self._get_current_ibm_price()
        market_value = "—"
        market_value_num = 0
        if current_price and total_shares:
            # Convert Decimal to float for multiplication
            market_value_num = float(total_shares) * current_price
            market_value = f"${market_value_num:,.0f}"
        
        # Calculate return percentage (based on FMV cost basis)
        return_pct = "—"
        return_color = Colors.TEXT_SECONDARY
        if fmv_cost_basis_num > 0 and market_value_num > 0:
            gain = market_value_num - fmv_cost_basis_num
            pct = (gain / fmv_cost_basis_num) * 100
            if pct >= 0:
                return_pct = f"+{pct:.1f}%"
                return_color = Colors.SUCCESS
            else:
                return_pct = f"{pct:.1f}%"
                return_color = Colors.RED
        
        # Last sync timestamp
        last_sync = "Never"
        if self.sync_data:
            ts = getattr(self.sync_data, 'sync_timestamp', None)
            if ts:
                # Handle both datetime objects and strings
                if hasattr(ts, 'strftime'):
                    last_sync = ts.strftime("%Y-%m-%d %H:%M")
                elif isinstance(ts, str):
                    last_sync = ts[:16].replace("T", " ")
                else:
                    last_sync = str(ts)[:16]
            else:
                last_sync = datetime.now().strftime("%Y-%m-%d %H:%M")
        
        # Demo mode indicator
        mode_badge = ft.Container(
            content=ft.Text("READ-ONLY", size=11, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
            bgcolor=Colors.SUCCESS,
            padding=ft.padding.symmetric(horizontal=8, vertical=4),
            border_radius=4,
        )
        
        if self.demo_mode:
            mode_badge = ft.Container(
                content=ft.Row([
                    ft.Text("🎭", size=14),
                    ft.Text("DEMO MODE", size=11, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
                ], spacing=4),
                bgcolor=Colors.WARNING,
                padding=ft.padding.symmetric(horizontal=8, vertical=4),
                border_radius=4,
            )
        
        # Build Purchase History section explicitly before returning
        purchase_history = self._build_sync_results_card()
        print(f"[DEBUG] _build_sync_screen: Purchase History type = {type(purchase_history)}")
        
        return ft.Column([
            # Header with IBM price
            ft.Row([
                ft.Column([
                    ft.Text("📊 Sync from EquatePlus", size=24, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Text("Extract your ESPP purchase history", size=13, color=Colors.TEXT_SECONDARY),
                ], spacing=4),
                ft.Container(expand=True),
                # IBM Price display
                self._build_ibm_price_widget(),
                ft.Container(width=12),
                mode_badge,
            ]),
            ft.Container(height=Spacing.LG),
            
            # Stats row - 7 cards in responsive rows
            ft.Row([
                self._stat_card(purchases, "Purchases", "📋", Colors.RED),
                self._stat_card(shares, "Total Shares", "📈", Colors.SUCCESS),
                self._stat_card(total_paid, "Total Paid", "💸", Colors.WARNING),
                self._stat_card(fmv_cost_basis, "FMV Cost Basis", "💵", Colors.INFO),
                self._stat_card(market_value, "Market Value", "💰", Colors.SUCCESS),
                self._stat_card_colored(return_pct, "Return", "🚀", return_color),
                self._stat_card(last_sync, "Last Sync", "🕐", Colors.TEXT_SECONDARY),
            ], spacing=10, wrap=True),
            ft.Container(height=Spacing.LG),
            
            # Sync Control on top
            self._build_sync_control_card(),
            ft.Container(height=Spacing.LG),
            # Purchase History below
            purchase_history,
        ], spacing=0)  # No expand=True - let content flow naturally in scrollable area
    
    def _build_ibm_price_widget(self):
        """Build IBM price display with refresh and manual input"""
        current_price = self._get_current_ibm_price()
        price_text = f"${current_price:.2f}" if current_price else "—"
        status_color = Colors.SUCCESS if self.ibm_price_status == "Live" else (
            Colors.WARNING if self.ibm_price_status == "Manual" else Colors.TEXT_TERTIARY
        )
        
        return ft.Container(
            content=ft.Row([
                ft.Column([
                    ft.Row([
                        ft.Text("IBM", size=11, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                        ft.Text("●", size=8, color=status_color),
                    ], spacing=4),
                    ft.Text(price_text, size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.END),
                ft.Container(width=8),
                ft.Column([
                    ft.TextButton(
                        content=ft.Text("🔄", size=14),
                        tooltip="Refresh IBM price",
                        on_click=self._refresh_ibm_price,
                        style=ft.ButtonStyle(padding=2),
                    ),
                    ft.TextButton(
                        content=ft.Text("✏️", size=12),
                        tooltip="Enter price manually",
                        on_click=self._show_manual_price_dialog,
                        style=ft.ButtonStyle(padding=2),
                    ),
                ], spacing=0),
            ], spacing=0),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            padding=ft.padding.symmetric(horizontal=12, vertical=6),
            border=ft.border.all(1, Colors.BORDER),
        )
    
    def _stat_card_colored(self, value: str, label: str, icon: str, value_color: str):
        """Create a statistics card with custom value color"""
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text(icon, size=24),
                    ft.Container(expand=True),
                    ft.Text("●", color=value_color, size=8),
                ]),
                ft.Container(height=6),
                ft.Text(value, size=22, weight=ft.FontWeight.BOLD, color=value_color),
                ft.Text(label, size=11, color=Colors.TEXT_SECONDARY),
            ], spacing=2),
            bgcolor=Colors.BG_SURFACE,
            border_radius=10,
            padding=ft.padding.all(12),
            border=ft.border.all(1, Colors.BORDER),
            width=160,  # Fixed width for consistent layout
            height=110,
        )
    
    def _stat_card(self, value: str, label: str, icon: str, color: str):
        """Create a statistics card"""
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text(icon, size=24),
                    ft.Container(expand=True),
                    ft.Text("●", color=color, size=8),
                ]),
                ft.Container(height=6),
                ft.Text(value, size=22, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text(label, size=11, color=Colors.TEXT_SECONDARY),
            ], spacing=2),
            bgcolor=Colors.BG_SURFACE,
            border_radius=10,
            padding=ft.padding.all(12),
            border=ft.border.all(1, Colors.BORDER),
            width=160,  # Fixed width for consistent layout
            height=110,
        )
    
    def _build_sync_control_card(self):
        """Build the sync control card"""
        # Status text changes based on mode
        if self.demo_mode:
            status_text = "🎭 Demo data loaded"
            status_color = Colors.WARNING
        elif self.sync_data:
            status_text = "✓ Sync data loaded"
            status_color = Colors.SUCCESS
        else:
            status_text = "🚀 Ready to start"
            status_color = Colors.TEXT_PRIMARY
        
        # Demo button - toggle between demo/real mode
        if self.demo_mode:
            demo_button = ft.OutlinedButton(
                content=ft.Text("Exit Demo Mode", color=Colors.WARNING),
                style=ft.ButtonStyle(
                    padding=ft.padding.symmetric(horizontal=16, vertical=8),
                    shape=ft.RoundedRectangleBorder(radius=8),
                    side=ft.BorderSide(1, Colors.WARNING),
                ),
                on_click=self._deactivate_demo_mode,
            )
        else:
            demo_button = ft.OutlinedButton(
                content=ft.Text("🎭 Load Demo Data", color=Colors.TEXT_SECONDARY),
                style=ft.ButtonStyle(
                    padding=ft.padding.symmetric(horizontal=16, vertical=8),
                    shape=ft.RoundedRectangleBorder(radius=8),
                    side=ft.BorderSide(1, Colors.BORDER),
                ),
                tooltip="Load fake data for demonstration (presentations)",
                on_click=self._activate_demo_mode,
            )
        
        # Check if IBKR is configured
        ibkr_configured = self._is_ibkr_configured()
        
        # Build first-time setup guide (when IBKR not configured and no data)
        first_time_guide = ft.Container(
            content=ft.Column([
                ft.Text("🎯 First Time Setup Required", size=13, weight=ft.FontWeight.BOLD, color=Colors.WARNING),
                ft.Container(height=8),
                ft.Text("Before you can sync, configure IBKR settings:", size=11, color=Colors.TEXT_SECONDARY),
                ft.Container(height=4),
                ft.Row([ft.Text("1️⃣", size=14), ft.Text("Go to Settings (bottom left)", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                ft.Row([ft.Text("2️⃣", size=14), ft.Text("Fill in IBKR Flex Token & Query ID", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                ft.Row([ft.Text("3️⃣", size=14), ft.Text("(Optional) Add Username & Password", size=11, color=Colors.TEXT_TERTIARY)], spacing=8),
                ft.Row([ft.Text("4️⃣", size=14), ft.Text("Come back and click Start Sync", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
            ], spacing=6),
            padding=Spacing.MD,
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            border=ft.border.all(1, Colors.WARNING),
            visible=not self.sync_data and not self.demo_mode and not ibkr_configured,
        )
        
        # Build step-by-step instructions (show when IBKR is configured)
        steps_instructions = ft.Container(
            content=ft.Column([
                ft.Text("📍 STEP 1: Sync Your Data", size=14, weight=ft.FontWeight.BOLD, color=Colors.RED),
                ft.Container(height=8),
                ft.Text("This is the first step to calculate your cost basis.", size=11, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
                ft.Container(height=8),
                ft.Container(
                    content=ft.Column([
                        ft.Text("✅ Prerequisites (from Settings):", size=11, color=Colors.WARNING, weight=ft.FontWeight.BOLD),
                        ft.Text("  • IBKR Account ID", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Text("  • IBKR Flex Token", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Text("  • IBKR Query ID", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Text("  • IBKR Username & Password (optional)", size=10, color=Colors.TEXT_TERTIARY),
                    ], spacing=4),
                    padding=ft.padding.all(8),
                    bgcolor="#3d2e1a",  # Dark orange
                    border_radius=6,
                ),
                ft.Container(height=8),
                ft.Text("What happens when you click 'Start Sync':", size=11, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
                ft.Container(height=6),
                ft.Row([
                    ft.Text("🌐", size=13),
                    ft.Column([
                        ft.Text("Browser Opens: EquatePlus Login", size=11, color=Colors.TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                        ft.Text("A browser window will open to the EquatePlus login page", size=10, color=Colors.TEXT_TERTIARY),
                    ], spacing=2),
                ], spacing=8),
                ft.Row([
                    ft.Text("🔐", size=13),
                    ft.Column([
                        ft.Text("You Login: Enter credentials + 2FA", size=11, color=Colors.TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                        ft.Text("Complete login with your username, password, and 2FA code", size=10, color=Colors.TEXT_TERTIARY),
                    ], spacing=2),
                ], spacing=8),
                ft.Row([
                    ft.Text("📥", size=13),
                    ft.Column([
                        ft.Text("Data Extraction: Reading your ESPP purchases", size=11, color=Colors.TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                        ft.Text("Extract all allocation dates, quantities, and FMV values", size=10, color=Colors.TEXT_TERTIARY),
                    ], spacing=2),
                ], spacing=8),
                ft.Row([
                    ft.Text("🔗", size=13),
                    ft.Column([
                        ft.Text("Auto-Matching: IBKR transfers to EquatePlus", size=11, color=Colors.TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                        ft.Text("Fetch IBKR transfers and match to allocation dates", size=10, color=Colors.TEXT_TERTIARY),
                    ], spacing=2),
                ], spacing=8),
                ft.Container(height=6),
                ft.Container(
                    content=ft.Column([
                        ft.Text("✅ Result: Purchase History Table Below", size=11, color=Colors.SUCCESS, weight=ft.FontWeight.BOLD),
                        ft.Text("  • Year tabs to organize transfers", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Text("  • Matched acquisition dates for each lot", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Text("  • Calculated FMV-based cost basis", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Text("  • Dropdowns to adjust dates if needed", size=10, color=Colors.TEXT_TERTIARY),
                    ], spacing=4),
                    padding=ft.padding.all(10),
                    bgcolor="#1a3d2e",  # Dark green with opacity
                    border_radius=6,
                ),
                ft.Container(height=6),
                ft.Row([ft.Text("🔒", size=13), ft.Text("Safe: Read-only access (no changes to accounts)", size=10, color=Colors.TEXT_TERTIARY)], spacing=8),
                ft.Row([ft.Text("⏱️", size=13), ft.Text("Timeout: 5 minutes to complete 2FA", size=10, color=Colors.TEXT_TERTIARY)], spacing=8),
            ], spacing=6),
            padding=Spacing.MD,
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            visible=not self.demo_mode and ibkr_configured,  # Always show when IBKR configured (removed sync_data check)
        )
        
        # Quick link buttons for IBKR and EquatePlus
        async def open_ibkr_portal(e):
            self._log("🌐 Opening IBKR Client Portal...", "info")
            self._log("💡 Note: Use 'Start Sync' button for auto-fill login with Playwright", "info")
            # Open URL - async handler allows awaiting
            await self.page.launch_url("https://portal.interactivebrokers.com")
        
        async def open_equateplus_portal(e):
            self._log("🌐 Opening EquatePlus Portal...", "info")
            # Open URL - async handler allows awaiting
            await self.page.launch_url("https://www.na.equateplus.com/EquatePlusParticipant2/?login")
        
        ibkr_button = ft.ElevatedButton(
            content=ft.Row([
                ft.Text("🏦", size=14),
                ft.Text("IBKR", size=11, color=Colors.TEXT_PRIMARY),
            ], spacing=4, tight=True),
            tooltip="Quick Link: Open IBKR Client Portal\n(Opens in new tab - manual login)",
            on_click=open_ibkr_portal,
            bgcolor=Colors.BG_ELEVATED,
            style=ft.ButtonStyle(padding=8),
        )
        
        equateplus_button = ft.ElevatedButton(
            content=ft.Row([
                ft.Text("🏢", size=14),
                ft.Text("EquatePlus", size=11, color=Colors.TEXT_PRIMARY),
            ], spacing=4, tight=True),
            tooltip="Quick Link: Open EquatePlus Portal",
            on_click=open_equateplus_portal,
            bgcolor=Colors.BG_ELEVATED,
            style=ft.ButtonStyle(padding=8),
        )
        
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("🔄", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("Sync Control", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("Connect to EquatePlus", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                    ft.Container(expand=True),
                    # Quick links in top right corner
                    ft.Column([
                        ft.Row([
                            ft.Text("Quick Links:", size=10, color=Colors.TEXT_TERTIARY),
                        ]),
                        ft.Row([
                            ibkr_button,
                            equateplus_button,
                        ], spacing=4),
                    ], horizontal_alignment=ft.CrossAxisAlignment.END, spacing=2),
                ]),
                ft.Container(height=Spacing.LG),
                
                # Status area
                ft.Container(
                    content=ft.Column([
                        ft.Text(status_text, size=15, color=status_color),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=Spacing.MD,
                ),
                
                # First-time setup guide (when IBKR not configured)
                first_time_guide,
                
                # Step-by-step instructions (when IBKR configured)
                steps_instructions,
                
                # Demo mode info
                ft.Container(
                    content=ft.Column([
                        ft.Row([ft.Text("🎭", size=14), ft.Text("Demo Mode: Using fake data", size=11, color=Colors.WARNING)], spacing=8),
                        ft.Row([ft.Text("📊", size=14), ft.Text("All calculations work normally", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                        ft.Row([ft.Text("🔐", size=14), ft.Text("Safe for presentations", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                    ], spacing=8),
                    padding=Spacing.MD,
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                    border=ft.border.all(1, Colors.WARNING),
                    visible=self.demo_mode,
                ),
                ft.Container(height=Spacing.LG),
                
                # Buttons
                ft.Row([
                    ft.Button(
                        content=ft.Text("🔄 Start Sync", color=Colors.TEXT_PRIMARY),
                        bgcolor=Colors.RED,
                        style=ft.ButtonStyle(
                            padding=ft.padding.symmetric(horizontal=24, vertical=12),
                            shape=ft.RoundedRectangleBorder(radius=8),
                        ),
                        on_click=self._on_sync_click,
                        disabled=self.demo_mode,  # Disable sync in demo mode
                    ),
                ], alignment=ft.MainAxisAlignment.CENTER),
                ft.Container(height=Spacing.SM),
                ft.Row([
                    demo_button,
                ], alignment=ft.MainAxisAlignment.CENTER),
            ]),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    def _build_sync_results_card(self):
        """Build the sync results card - shows IBKR transfer groups only"""
        
        # Debug logging
        has_groups = hasattr(self, 'ibkr_transfer_groups')
        group_count = len(self.ibkr_transfer_groups) if has_groups and self.ibkr_transfer_groups else 0
        print(f"[DEBUG] _build_sync_results_card: has_groups={has_groups}, group_count={group_count}")
        
        # Use IBKR transfer groups if available (new grouped layout)
        if hasattr(self, 'ibkr_transfer_groups') and self.ibkr_transfer_groups:
            try:
                return self._build_ibkr_lots_table()
            except Exception as ex:
                import traceback
                print(f"[ERROR] Failed to build IBKR lots table: {ex}")
                traceback.print_exc()
                # Return error message instead of crashing
                return ft.Container(
                    content=ft.Column([
                        ft.Text("❌ Error displaying Purchase History", size=14, color=Colors.ERROR),
                        ft.Text(f"Error: {str(ex)}", size=11, color=Colors.TEXT_SECONDARY),
                        ft.Text("Check terminal for details", size=11, color=Colors.TEXT_TERTIARY),
                    ]),
                    bgcolor=Colors.BG_SURFACE,
                    border_radius=12,
                    padding=Spacing.LG,
                )
        
        # Check if sync is in progress (button shows "Syncing...")
        is_syncing = hasattr(self, '_sync_in_progress') and self._sync_in_progress
        
        # Sync data exists and IBKR is configured - validation in progress
        if self.sync_data and self.sync_data.calculated_lots and self._is_ibkr_configured():
            return ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Text("📋", size=24),
                        ft.Container(width=8),
                        ft.Column([
                            ft.Text("Purchase History", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                            ft.Text("IBKR Transfers matched to EquatePlus", size=13, color=Colors.TEXT_SECONDARY),
                        ], spacing=2),
                    ]),
                    ft.Container(height=Spacing.LG),
                    ft.Column([
                        ft.ProgressRing(width=30, height=30, stroke_width=3, color=Colors.RED),
                        ft.Container(height=12),
                        ft.Text("Matching IBKR transfers...", size=14, color=Colors.TEXT_SECONDARY),
                        ft.Text("Fetching transfers from IBKR Flex API and matching to EquatePlus lots", size=12, color=Colors.TEXT_TERTIARY),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                ]),
                bgcolor=Colors.BG_SURFACE,
                border_radius=12,
                padding=Spacing.LG,
                border=ft.border.all(1, Colors.BORDER),
            )
        
        # Sync data exists but IBKR not configured
        if self.sync_data and self.sync_data.calculated_lots:
            return ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Text("📋", size=24),
                        ft.Container(width=8),
                        ft.Column([
                            ft.Text("Purchase History", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                            ft.Text("IBKR Transfers matched to EquatePlus", size=13, color=Colors.TEXT_SECONDARY),
                        ], spacing=2),
                    ]),
                    ft.Container(height=Spacing.LG),
                    ft.Column([
                        ft.Text("⚙️", size=48),
                        ft.Container(height=12),
                        ft.Text("IBKR not configured", size=14, color=Colors.WARNING),
                        ft.Text("Go to Settings to configure IBKR Flex API", size=12, color=Colors.TEXT_TERTIARY),
                        ft.Container(height=8),
                        ft.Text(f"✓ EquatePlus data loaded: {len(self.sync_data.calculated_lots)} lots", size=11, color=Colors.SUCCESS),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                ]),
                bgcolor=Colors.BG_SURFACE,
                border_radius=12,
                padding=Spacing.LG,
                border=ft.border.all(1, Colors.BORDER),
            )
        
        # No data at all - show waiting message
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("📋", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("Purchase History", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("IBKR Transfers matched to EquatePlus", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.LG),
                ft.Column([
                    ft.Text("📊", size=48),
                    ft.Container(height=12),
                    ft.Text("Waiting for data...", size=14, color=Colors.TEXT_SECONDARY),
                    ft.Container(height=8),
                    ft.Text("Start sync to see your purchase history", size=12, color=Colors.TEXT_TERTIARY),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            ]),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    def _build_ibkr_lots_table(self):
        """
        Build table showing IBKR transfers grouped by Year with tabs.
        
        NEW LAYOUT:
        [2025] [2026] <- Year tabs
        📅 Transfer: 2026-01-14 | 4.0000 shares | $1200.29
        ┌─────────┬──────────┬────────────────┬─────────────┬────────────┬────────┐
        │ Lot     │ Quantity │ Acq. Date (EQ) │ FMV/Sh (EQ) │ Cost Basis │ Action │
        ├─────────┼──────────┼────────────────┼─────────────┼────────────┼────────┤
        │ Lot A   │ 3.2117   │ 2026-01-01     │ $298.87     │ $959.88    │ 📋Copy │
        │ Lot B   │ 0.7883   │ 2025-12-01     │ $304.96     │ $240.40    │ 📋Copy │
        └─────────┴──────────┴────────────────┴─────────────┴────────────┴────────┘
        """
        if not hasattr(self, 'ibkr_transfer_groups') or not self.ibkr_transfer_groups:
            return ft.Container(
                content=ft.Column([
                    ft.Text("📊 No IBKR transfer data available", size=14, color=Colors.TEXT_SECONDARY),
                    ft.Text("Click 'Start Sync' to fetch data from IBKR", size=12, color=Colors.TEXT_TERTIARY),
                ]),
                bgcolor=Colors.BG_SURFACE,
                border_radius=12,
                padding=Spacing.LG,
            )
        
        # Build EquatePlus date/FMV lookup for the dropdown options
        eq_date_fmv_map = {}  # date_str -> {fmv, purchase_price, quantity}
        if self.sync_data and self.sync_data.calculated_lots:
            for lot in self.sync_data.calculated_lots:
                date_str = lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, 'strftime') else str(lot.acquisition_date)
                if date_str not in eq_date_fmv_map:
                    eq_date_fmv_map[date_str] = {
                        'fmv': float(lot.fmv),
                        'purchase_price': float(lot.purchase_price),
                        'date_obj': lot.acquisition_date,
                    }
        
        # Sort dates for dropdown (oldest to newest)
        available_dates = sorted(eq_date_fmv_map.keys())
        
        # Group transfers by year
        transfers_by_year = {}
        for group in self.ibkr_transfer_groups:
            year = group['transfer_date'].year if hasattr(group['transfer_date'], 'year') else int(group['transfer_date_str'][:4])
            if year not in transfers_by_year:
                transfers_by_year[year] = []
            transfers_by_year[year].append(group)
        
        # Sort years (newest first)
        years = sorted(transfers_by_year.keys(), reverse=True)
        
        if not years:
            return ft.Container(
                content=ft.Text("No transfer data found", size=14, color=Colors.TEXT_SECONDARY),
                bgcolor=Colors.BG_SURFACE,
                border_radius=12,
                padding=Spacing.LG,
            )
        
        # Copy handler
        def make_copy_handler(value):
            def handler(e):
                self.page.set_clipboard(str(value))
                self._log(f"📋 Copied ${value} to clipboard", "success")
            return handler
        
        # Build content for each year tab
        def build_year_content(year):
            """Build the transfer table for a specific year"""
            all_rows = []
            year_groups = transfers_by_year[year]
            
            for group in year_groups:
                transfer_date_str = group['transfer_date_str']
                total_qty = group['total_qty']
                total_cost = group['total_expected_cost']
                lots = group['lots']
                matched = group['matched_count']
                unmatched = group['unmatched_count']
                
                # Transfer date header
                status_icon = "✅" if unmatched == 0 else "⚠️"
                status_color = Colors.SUCCESS if unmatched == 0 else Colors.WARNING
                
                # Create CSV download handler for this transfer
                def make_csv_download_handler(transfer_group):
                    def handler(e):
                        self._download_transfer_csv(transfer_group)
                    return handler
                
                # CSV download button (only if we have matched lots)
                csv_button = ft.Container(
                    content=ft.TextButton(
                        content=ft.Row([
                            ft.Text("📥", size=12),
                            ft.Text("CSV", size=10, color=Colors.TEXT_PRIMARY),
                        ], spacing=2, tight=True),
                        on_click=make_csv_download_handler(group),
                        tooltip="Download CSV for IBKR cost basis upload",
                    ),
                    visible=matched > 0,
                )
                
                all_rows.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Text("🗓️", size=14),
                            ft.Text(f"Transfer: {transfer_date_str}", size=13, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                            ft.Container(expand=True),
                            ft.Text(f"{total_qty:.4f} shares", size=12, color=Colors.TEXT_SECONDARY),
                            ft.Text(f"${total_cost:.2f}", size=12, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS),
                            csv_button,
                            ft.Text(status_icon, size=12),
                        ], spacing=10),
                        bgcolor=Colors.BG_ELEVATED,
                        padding=ft.padding.symmetric(vertical=10, horizontal=12),
                        border_radius=ft.border_radius.only(top_left=8, top_right=8),
                        margin=ft.margin.only(top=12),
                    )
                )
                
                # Lot header row
                all_rows.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Text("Lot", size=10, color=Colors.TEXT_TERTIARY, width=55),
                            ft.Text("Quantity", size=10, color=Colors.TEXT_TERTIARY, width=80),
                            ft.Text("Acq. Date (Allocation)", size=10, color=Colors.TEXT_TERTIARY, width=180),
                            ft.Text("FMV/Sh", size=10, color=Colors.TEXT_TERTIARY, width=80),
                            ft.Text("Cost Basis", size=10, color=Colors.TEXT_TERTIARY, width=100),
                            ft.Text("Action", size=10, color=Colors.TEXT_TERTIARY, width=120),
                        ]),
                        padding=ft.padding.symmetric(vertical=6, horizontal=12),
                        bgcolor=Colors.BG_DARK,
                    )
                )
                
                # Individual lot rows (INSIDE the group loop)
                for i, lot in enumerate(lots):
                    lot_letter = chr(65 + i)  # A, B, C...
                    qty = lot['quantity']
                    acq_date_str = lot['acquisition_date_str']
                    fmv = lot['fmv']
                    expected_cost = lot['expected_cost']
                    status = lot['status']
                    
                    # Check for browser verification data
                    verification_status = lot.get('verification_status')
                    ibkr_actual_cost = lot.get('ibkr_actual_cost')
                    cost_delta = lot.get('cost_delta')
                    
                    # Create dropdown handler for changing acquisition date
                    def make_date_change_handler(transfer_group, lot_index, lot_ref):
                        def handler(e):
                            selected_date_str = e.control.value
                            if selected_date_str and selected_date_str in eq_date_fmv_map:
                                # Update lot data with new acquisition date and FMV
                                eq_data = eq_date_fmv_map[selected_date_str]
                                lot_ref['acquisition_date_str'] = selected_date_str
                                lot_ref['acquisition_date'] = eq_data['date_obj']
                                lot_ref['fmv'] = eq_data['fmv']
                                lot_ref['expected_cost'] = lot_ref['quantity'] * eq_data['fmv']
                                lot_ref['status'] = 'matched'
                                
                                # Recalculate transfer group total
                                transfer_group['total_expected_cost'] = sum(
                                    l.get('expected_cost', 0) or 0 for l in transfer_group['lots']
                                )
                                transfer_group['matched_count'] = sum(
                                    1 for l in transfer_group['lots'] if l['status'] == 'matched'
                                )
                                transfer_group['unmatched_count'] = sum(
                                    1 for l in transfer_group['lots'] if l['status'] == 'unmatched'
                                )
                                
                                # Recalculate summary
                                total_matched = sum(g['matched_count'] for g in self.ibkr_transfer_groups)
                                total_unmatched = sum(g['unmatched_count'] for g in self.ibkr_transfer_groups)
                                total_expected_cost = sum(g['total_expected_cost'] for g in self.ibkr_transfer_groups)
                                
                                if self.ibkr_validation_summary:
                                    self.ibkr_validation_summary['matched'] = total_matched
                                    self.ibkr_validation_summary['unmatched'] = total_unmatched
                                    self.ibkr_validation_summary['total_expected_cost'] = total_expected_cost
                                
                                # Log the change
                                self._log(f"📝 Updated Lot {chr(65 + lot_index)} → {selected_date_str} @ ${eq_data['fmv']:.2f} = ${lot_ref['expected_cost']:.2f}", "info")
                                
                                # Rebuild and refresh the screen
                                new_screen = self._build_sync_screen()
                                self.content_area.content = ft.Column([new_screen], scroll=ft.ScrollMode.AUTO)
                                self.page.update()
                        return handler
                    
                    # Build acquisition date widget (dropdown or text)
                    if available_dates and len(available_dates) > 0:
                        # Build dropdown options
                        dropdown_options = []
                        for date_str in available_dates:
                            eq_data = eq_date_fmv_map[date_str]
                            dropdown_options.append(
                                ft.dropdown.Option(
                                    key=date_str,
                                    text=f"{date_str} (${eq_data['fmv']:.2f})"
                                )
                            )
                        
                        # Determine colors based on status
                        if verification_status == 'ok':
                            row_color = Colors.BG_SURFACE
                            acq_color = Colors.SUCCESS
                        elif verification_status == 'wrong':
                            row_color = "#3d1a1a"  # Dark red with opacity
                            acq_color = Colors.ERROR
                        elif status == 'matched' and expected_cost:
                            row_color = Colors.BG_SURFACE
                            acq_color = Colors.SUCCESS
                        else:
                            row_color = Colors.BG_DARK
                            acq_color = Colors.WARNING
                        
                        acq_date_widget = ft.Dropdown(
                            value=acq_date_str if acq_date_str != 'Unknown' else None,
                            options=dropdown_options,
                            width=175,
                            height=32,
                            text_size=11,
                            dense=True,
                            bgcolor=Colors.BG_DARK,
                            border_color=acq_color,
                            focused_border_color=Colors.RED,
                            hint_text="Select date...",
                        )
                        # Attach event handler after creation (Flet 0.80+ compatibility)
                        acq_date_widget.on_change = make_date_change_handler(group, i, lot)
                    else:
                        # No dates available, show text
                        acq_date_widget = ft.Text(acq_date_str, size=11, color=acq_color)
                    
                    # Build action widget based on status
                    if verification_status == 'ok':
                        # Verified correct in IBKR
                        action_widget = ft.Text("✅ Verified", size=10, color=Colors.SUCCESS)
                    elif verification_status == 'wrong':
                        # IBKR has wrong cost
                        delta_str = f"+${cost_delta:.2f}" if cost_delta > 0 else f"-${abs(cost_delta):.2f}"
                        action_widget = ft.Row([
                            ft.Text("❌", size=10),
                            ft.Text(delta_str, size=10, color=Colors.ERROR, weight=ft.FontWeight.BOLD),
                        ], spacing=2)
                        action_widget = ft.Tooltip(
                            content=action_widget,
                            message=f"IBKR has ${ibkr_actual_cost:.2f}\nExpected: ${expected_cost:.2f}\nDelta: {delta_str}",
                        )
                    elif status == 'matched' and expected_cost:
                        # Not verified yet, show copy button
                        cost_str = f"{expected_cost:.2f}"
                        action_widget = ft.TextButton(
                            content=ft.Row([
                                ft.Text("📋", size=10),
                                ft.Text(f"Copy ${cost_str}", size=10, color=Colors.RED),
                            ], spacing=4),
                            on_click=make_copy_handler(cost_str),
                            style=ft.ButtonStyle(padding=4),
                            tooltip=f"Copy ${cost_str} to clipboard\nUse this as the cost basis in IBKR",
                        )
                    else:
                        action_widget = ft.Text("⚠️ No match", size=10, color=Colors.WARNING)
                    
                    all_rows.append(
                        ft.Container(
                            content=ft.Row([
                                ft.Text(f"Lot {lot_letter}", size=11, color=Colors.TEXT_PRIMARY, width=55),
                                ft.Text(f"{qty:.4f}", size=11, color=Colors.TEXT_SECONDARY, width=80),
                                ft.Container(content=acq_date_widget, width=180),
                                ft.Text(f"${fmv:.2f}" if fmv else "—", size=11, color=Colors.TEXT_SECONDARY, width=80),
                                ft.Text(f"${expected_cost:.2f}" if expected_cost else "—", size=11, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS if expected_cost else Colors.TEXT_TERTIARY, width=100),
                                ft.Container(content=action_widget, width=120),
                            ]),
                            padding=ft.padding.symmetric(vertical=8, horizontal=12),
                            bgcolor=row_color,
                            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
                        )
                    )
            
            return ft.Column(all_rows, spacing=0)
        
        # Create tabs for each year (Flet 0.80+ uses TabBar + TabBarView)
        tab_labels = []  # For TabBar
        tab_contents = []  # For TabBarView
        
        for year in years:
            year_transfers = transfers_by_year[year]
            transfer_count = len(year_transfers)
            total_shares = sum(g['total_qty'] for g in year_transfers)
            
            # Tab label
            tab_labels.append(
                ft.Tab(label=f"{year}")
            )
            
            # Tab content - scrollable
            tab_contents.append(
                ft.Container(
                    content=ft.Column(
                        controls=[build_year_content(year)],
                        scroll=ft.ScrollMode.AUTO,
                        expand=True,
                    ),
                    padding=ft.padding.only(top=Spacing.MD),
                    expand=True,
                )
            )
        
        # Summary banner
        summary = self.ibkr_validation_summary or {}
        total_matched = summary.get('matched', 0)
        total_unmatched = summary.get('unmatched', 0)
        total_expected = summary.get('total_expected_cost', 0)
        
        if total_unmatched > 0:
            banner = ft.Container(
                content=ft.Row([
                    ft.Text("⚠️", size=16),
                    ft.Text(f"{total_matched} lots matched", size=12, color=Colors.SUCCESS),
                    ft.Text(f"• {total_unmatched} unmatched", size=12, color=Colors.WARNING),
                    ft.Text(f"• Total: ${total_expected:.2f}", size=12, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
                ], spacing=8),
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                padding=ft.padding.all(12),
                border=ft.border.all(1, Colors.WARNING),
            )
        else:
            banner = ft.Container(
                content=ft.Row([
                    ft.Text("✅", size=16),
                    ft.Text(f"All {total_matched} lots matched!", size=12, color=Colors.SUCCESS),
                    ft.Text(f"• Total Cost Basis: ${total_expected:.2f}", size=12, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
                ], spacing=8),
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                padding=ft.padding.all(12),
                border=ft.border.all(1, Colors.SUCCESS),
            )
        
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("📋", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("Purchase History", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("IBKR Transfers matched to EquatePlus acquisition dates", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.MD),
                banner,
                ft.Container(height=Spacing.SM),
                # Year tabs (Flet 0.80+ structure)
                ft.Tabs(
                    length=len(years),
                    selected_index=0,
                    animation_duration=200,
                    content=ft.Column(
                        controls=[
                            ft.TabBar(
                                tabs=tab_labels,
                            ),
                            ft.Container(
                                content=ft.TabBarView(
                                    controls=tab_contents,
                                ),
                                height=600,  # Taller height for more rows visible
                                expand=True,
                            ),
                        ],
                    ),
                ),
            ]),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    
    def _on_sync_click(self, e):
        """Handle sync button click - actually run the sync"""
        import asyncio
        import threading
        
        self._log("═" * 40, "info")
        self._log("🚀 STEP 1: Syncing EquatePlus Data", "info")
        self._log("═" * 40, "info")
        self._log("📂 Opening browser to EquatePlus login page...", "info")
        self._log("⏳ Please log in with your credentials and 2FA", "warning")
        
        # Store button reference for later
        sync_button = e.control
        sync_button.disabled = True
        sync_button.content = ft.Text("🔄 Syncing...", color=Colors.TEXT_PRIMARY)
        self.page.update()
        
        def update_ui():
            """Force UI update from main thread"""
            try:
                self.page.update()
            except:
                pass
        
        def run_sync():
            try:
                from ..browser.equateplus import sync_equateplus
                from decimal import Decimal
                
                login_detected = False
                last_countdown = 999
                
                def on_countdown(remaining: int):
                    nonlocal login_detected, last_countdown
                    if not login_detected and remaining % 10 == 0 and remaining != last_countdown:
                        last_countdown = remaining
                        self._log(f"⏳ Waiting for login... ({remaining}s remaining)", "info")
                        update_ui()
                
                def on_status(message: str):
                    nonlocal login_detected
                    msg_lower = message.lower()
                    
                    if "login successful" in msg_lower or "extracting data" in msg_lower:
                        login_detected = True
                        self._log("✅ Login successful!", "success")
                        self._log("📊 Navigating to Share Activity page...", "info")
                        update_ui()
                    elif "starting browser" in msg_lower:
                        self._log("🌐 Starting browser...", "info")
                        update_ui()
                    elif "browser started" in msg_lower:
                        self._log("🌐 Browser opened! Please log in...", "info")
                        update_ui()
                    elif "extracted" in msg_lower:
                        self._log(f"📥 {message}", "info")
                        update_ui()
                    elif "calculating" in msg_lower:
                        self._log(f"🔢 {message}", "info")
                        update_ui()
                    elif "sync complete" in msg_lower:
                        pass  # We'll handle this ourselves
                    else:
                        self._log(f"📋 {message}", "info")
                        update_ui()
                
                # Run sync
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                
                result = loop.run_until_complete(
                    sync_equateplus(
                        login_url="https://www.na.equateplus.com/EquatePlusParticipant2/?login",
                        login_timeout=300,
                        discount_rate=Decimal("0.15"),
                        on_countdown=on_countdown,
                        on_status=on_status,
                        username=self.equateplus_username,
                        password=self.equateplus_password,
                    )
                )
                
                loop.close()
                
                # Update app state - THIS IS CRITICAL
                self.sync_data = result
                self.fmv_lookup = {}
                for lot in result.calculated_lots:
                    date_key = lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, 'strftime') else str(lot.acquisition_date)
                    self.fmv_lookup[date_key] = float(lot.fmv)
                
                # Calculate total value
                total_value = sum(float(lot.cost_basis) for lot in result.calculated_lots)
                
                self._log("═" * 40, "success")
                self._log(f"✅ SYNC COMPLETE!", "success")
                self._log(f"📋 Found {len(result.calculated_lots)} ESPP purchases", "success")
                self._log(f"📊 Total shares: {result.total_shares:.4f}", "success")
                self._log(f"💰 Total cost basis: ${total_value:,.2f}", "success")
                self._log("═" * 40, "success")
                
                # CRITICAL: Rebuild the sync screen with the new data
                new_screen = self._build_sync_screen()
                self.content_area.content = ft.Column([new_screen], scroll=ft.ScrollMode.AUTO)
                
                # Re-enable button
                sync_button.disabled = False
                sync_button.content = ft.Text("🔄 Start Sync", color=Colors.TEXT_PRIMARY)
                
                # Force full page update
                self.page.update()
                
                # Run IBKR validation if configured
                if self._is_ibkr_configured():
                    self._log("", "info")
                    self._log("═" * 40, "info")
                    self._log("🔄 STEP 2: Matching IBKR Transfers", "info")
                    self._log("═" * 40, "info")
                    self._log("📡 Fetching transfers from IBKR Flex API...", "info")
                    self._log("🔗 Will match each transfer to EquatePlus acquisition date", "info")
                    update_ui()
                    self._run_ibkr_validation()
                else:
                    self._log("", "info")
                    self._log("═" * 40, "warning")
                    self._log("⚠️ IBKR Not Configured", "warning")
                    self._log("═" * 40, "warning")
                    self._log("💡 Go to Settings to configure IBKR Flex API", "info")
                    self._log("📋 This will auto-match transfers to acquisition dates", "info")
                
            except Exception as ex:
                import traceback
                self._log(f"❌ Sync failed: {str(ex)}", "error")
                self._log("💡 Tip: Make sure browser is open and you logged in", "warning")
                traceback.print_exc()
                
                # Re-enable button on error
                sync_button.disabled = False
                sync_button.content = ft.Text("🔄 Start Sync", color=Colors.TEXT_PRIMARY)
                self.page.update()
        
        # Run in background thread
        thread = threading.Thread(target=run_sync, daemon=True)
        thread.start()
    
    # =========================================================================
    # CALCULATOR SCREEN
    # =========================================================================
    
    def _build_calculator_screen(self):
        """Build the calculator screen"""
        has_data = bool(self.fmv_lookup)
        
        return ft.Column([
            # Header
            ft.Row([
                ft.Column([
                    ft.Text("💰 IBKR Cost Basis Calculator", size=24, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Text("Calculate FMV-based cost for position transfers", size=13, color=Colors.TEXT_SECONDARY),
                ], spacing=4),
                ft.Container(expand=True),
                ft.Container(
                    content=ft.Text(f"{len(self.fmv_lookup)} dates" if has_data else "No FMV data", 
                                   size=11, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
                    bgcolor=Colors.SUCCESS if has_data else Colors.WARNING,
                    padding=ft.padding.symmetric(horizontal=8, vertical=4),
                    border_radius=4,
                ),
            ]),
            ft.Container(height=Spacing.LG),
            
            # Main content
            ft.Row([
                # Input card
                self._build_calc_input_card(),
                ft.Container(width=Spacing.LG),
                # Result card
                self._build_calc_result_card(),
            ], expand=True),
        ], expand=True)
    
    def _build_calc_input_card(self):
        """Build calculator input card"""
        # Available dates dropdown
        date_options = [ft.dropdown.Option(d) for d in sorted(self.fmv_lookup.keys(), reverse=True)]
        
        self.calc_date_dropdown = ft.Dropdown(
            label="Acquisition Date",
            options=date_options if date_options else [ft.dropdown.Option("No dates available")],
            width=200,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            on_select=self._on_calc_date_change,
        )
        
        self.calc_qty_field = ft.TextField(
            label="Quantity",
            hint_text="0.0000",
            width=150,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            on_change=self._on_calc_qty_change,
        )
        
        self.calc_fmv_display = ft.Text("FMV: —", size=14, color=Colors.TEXT_SECONDARY)
        self.calc_cost_display = ft.Text("$0.00", size=32, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS)
        
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("📝", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("Lot Details", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("Enter acquisition info from IBKR", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.LG),
                
                # Date and quantity
                ft.Row([
                    self.calc_date_dropdown,
                    ft.Container(width=Spacing.MD),
                    self.calc_qty_field,
                ]),
                
                ft.Container(height=Spacing.LG),
                ft.Divider(height=1, color=Colors.BORDER),
                ft.Container(height=Spacing.LG),
                
                # Result preview
                ft.Container(
                    content=ft.Column([
                        self.calc_fmv_display,
                        ft.Container(height=8),
                        self.calc_cost_display,
                        ft.Container(height=4),
                        ft.Text("Total Cost Basis", size=12, color=Colors.TEXT_TERTIARY),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=Spacing.LG,
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                ),
                
                ft.Container(height=Spacing.LG),
                
                # Copy button
                ft.Row([
                    ft.Button(
                        content=ft.Text("📋 Copy to Clipboard", color=Colors.TEXT_PRIMARY),
                        bgcolor=Colors.RED,
                        style=ft.ButtonStyle(
                            padding=ft.padding.symmetric(horizontal=24, vertical=12),
                            shape=ft.RoundedRectangleBorder(radius=8),
                        ),
                        on_click=self._on_copy_click,
                    ),
                ], alignment=ft.MainAxisAlignment.CENTER),
            ], expand=True),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            expand=True,
        )
    
    def _build_calc_result_card(self):
        """Build calculator result card"""
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("📋", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("Instructions", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("How to enter in IBKR", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.LG),
                
                ft.Container(
                    content=ft.Column([
                        ft.Text("1. Login to IBKR Client Portal", size=13, color=Colors.TEXT_SECONDARY),
                        ft.Container(height=4),
                        ft.Text("2. Go to Performance & Reports → Tax Documents → Cost Basis", size=13, color=Colors.TEXT_SECONDARY),
                        ft.Container(height=4),
                        ft.Text("3. Select your account and click Continue", size=13, color=Colors.TEXT_SECONDARY),
                        ft.Container(height=4),
                        ft.Text("4. Click 'Position Transfer' tab", size=13, color=Colors.TEXT_SECONDARY),
                        ft.Container(height=4),
                        ft.Text("5. Select the transfer date", size=13, color=Colors.TEXT_SECONDARY),
                        ft.Container(height=4),
                        ft.Text("6. Enter the Total Cost value for each lot", size=13, color=Colors.TEXT_SECONDARY),
                        ft.Container(height=4),
                        ft.Text("7. Click Save", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=4),
                    padding=Spacing.MD,
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                ),
                
                ft.Container(expand=True),
                
                ft.Container(
                    content=ft.Row([
                        ft.Text("💡", size=16),
                        ft.Container(width=8),
                        ft.Text("Use 'Copy to Clipboard' then paste (Ctrl+V) in IBKR", 
                               size=12, color=Colors.TEXT_TERTIARY),
                    ]),
                    padding=Spacing.MD,
                    bgcolor=Colors.BG_DARK,
                    border_radius=8,
                ),
            ], expand=True),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            expand=True,
        )
    
    def _on_calc_date_change(self, e):
        """Handle date selection change"""
        self._update_calc_result()
    
    def _on_calc_qty_change(self, e):
        """Handle quantity change"""
        self._update_calc_result()
    
    def _update_calc_result(self):
        """Update the calculator result"""
        date = self.calc_date_dropdown.value
        qty_str = self.calc_qty_field.value
        
        if date and date in self.fmv_lookup and qty_str:
            try:
                qty = Decimal(qty_str)
                fmv = Decimal(str(self.fmv_lookup[date]))
                cost = qty * fmv
                
                self.calc_fmv_display.value = f"FMV: ${fmv:.2f}/share"
                self.calc_cost_display.value = f"${cost:.2f}"
                
                self._log(f"Calculated: {qty} × ${fmv:.2f} = ${cost:.2f}", "success")
            except:
                self.calc_fmv_display.value = "FMV: —"
                self.calc_cost_display.value = "$0.00"
        else:
            self.calc_fmv_display.value = "FMV: —"
            self.calc_cost_display.value = "$0.00"
        
        self.page.update()
    
    def _on_copy_click(self, e):
        """Copy result to clipboard"""
        try:
            import pyperclip
            cost = self.calc_cost_display.value.replace("$", "").replace(",", "")
            pyperclip.copy(cost)
            self._log(f"Copied to clipboard: {cost}", "success")
        except ImportError:
            self._log("pyperclip not installed", "error")
        except Exception as ex:
            self._log(f"Copy failed: {ex}", "error")
    
    # =========================================================================
    # CALCULATOR2 SCREEN - Enhanced Calculator with Transfer Date Tracking
    # =========================================================================
    
    def _load_calc2_data(self):
        """Load Calculator2 data from persistent storage"""
        import json
        try:
            data_file = Path("data/calc2_completed.json")
            if data_file.exists():
                with open(data_file, 'r') as f:
                    data = json.load(f)
                    self.calc2_completed_dates = data.get('completed_dates', [])
        except Exception:
            self.calc2_completed_dates = []
    
    def _save_calc2_data(self):
        """Save Calculator2 data to persistent storage"""
        import json
        try:
            data_file = Path("data/calc2_completed.json")
            data_file.parent.mkdir(parents=True, exist_ok=True)
            with open(data_file, 'w') as f:
                json.dump({
                    'completed_dates': self.calc2_completed_dates
                }, f, indent=2)
        except Exception as ex:
            self._log(f"Failed to save data: {ex}", "error")
    
    def _load_ibkr_settings(self):
        """Load IBKR and EquatePlus settings from persistent storage"""
        import json
        try:
            if self.settings_file.exists():
                with open(self.settings_file, 'r') as f:
                    data = json.load(f)
                    self.ibkr_account_id = data.get('account_id', '')
                    self.ibkr_flex_token = data.get('flex_token', '')
                    self.ibkr_query_id = data.get('query_id', '')
                    self.ibkr_username = data.get('username', '')
                    self.ibkr_password = data.get('password', '')
                    # EquatePlus credentials
                    self.equateplus_username = data.get('equateplus_username', '')
                    self.equateplus_password = data.get('equateplus_password', '')
        except Exception:
            self.ibkr_account_id = ""
            self.ibkr_flex_token = ""
            self.ibkr_query_id = ""
            self.ibkr_username = ""
            self.ibkr_password = ""
            self.equateplus_username = ""
            self.equateplus_password = ""
    
    def _save_ibkr_settings(self):
        """Save IBKR and EquatePlus settings to persistent storage (locally on user's computer)"""
        import json
        try:
            self.settings_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.settings_file, 'w') as f:
                json.dump({
                    'account_id': self.ibkr_account_id,
                    'flex_token': self.ibkr_flex_token,
                    'query_id': self.ibkr_query_id,
                    'username': self.ibkr_username,
                    'password': self.ibkr_password,
                    'equateplus_username': self.equateplus_username,
                    'equateplus_password': self.equateplus_password,
                }, f, indent=2)
            return True
        except Exception as ex:
            self._log(f"Failed to save settings: {ex}", "error")
            return False
    
    def _is_ibkr_configured(self) -> bool:
        """Check if IBKR Flex API is fully configured"""
        return bool(self.ibkr_account_id and self.ibkr_flex_token and self.ibkr_query_id)
    
    async def _validate_ibkr_async(self):
        """
        Validate IBKR cost basis against EquatePlus data using Flex API.
        
        NEW APPROACH: Group by IBKR Transfer Date, then match individual lots
        to EquatePlus acquisition dates by EXACT QUANTITY matching.
        """
        from decimal import Decimal
        from datetime import datetime
        from ..ibkr_flex import IBKRFlexClient
        import xml.etree.ElementTree as ET
        
        self.ibkr_validation = {}
        self.ibkr_validation_summary = None
        self.ibkr_transfer_groups = []  # New: grouped by transfer date
        
        if not self._is_ibkr_configured():
            return
        
        if not self.sync_data or not self.sync_data.calculated_lots:
            return
        
        # In demo mode, generate fake IBKR validation results
        if self.demo_mode:
            await self._generate_demo_ibkr_validation()
            return
        
        try:
            self._log("📡 Connecting to IBKR Flex Web Service...", "info")
            
            # Create Flex client
            client = IBKRFlexClient(token=self.ibkr_flex_token)
            
            # Fetch report
            self._log("📤 Requesting IBKR Flex report...", "info")
            xml_content = await client.get_report(self.ibkr_query_id)
            
            if not xml_content:
                self._log("⚠️ Could not fetch IBKR data", "warning")
                return
            
            self._log(f"📥 Received IBKR data ({len(xml_content)} bytes)", "info")
            
            # Save raw XML for debugging
            try:
                from pathlib import Path
                debug_path = Path("data/ibkr_flex_response.xml")
                debug_path.parent.mkdir(exist_ok=True)
                with open(debug_path, 'w') as f:
                    f.write(xml_content)
            except:
                pass
            
            # Parse XML to extract TransferLot elements with quantities
            root = ET.fromstring(xml_content)
            
            # Build transfer groups: transfer_date -> list of {quantity, ...}
            transfer_lots_by_date = {}  # date_str -> list of quantities
            
            for lot_elem in root.findall('.//TransferLot'):
                symbol = lot_elem.get('symbol', '').upper()
                direction = lot_elem.get('direction', '').upper()
                
                if symbol != 'IBM' or direction != 'IN':
                    continue
                
                date_str = lot_elem.get('date', '')
                if not date_str:
                    continue
                
                try:
                    transfer_date = datetime.strptime(date_str, '%Y%m%d').date()
                    quantity = Decimal(lot_elem.get('quantity', '0'))
                    
                    if quantity > 0:
                        date_key = transfer_date.strftime('%Y-%m-%d')
                        if date_key not in transfer_lots_by_date:
                            transfer_lots_by_date[date_key] = []
                        transfer_lots_by_date[date_key].append({
                            'quantity': float(quantity),
                            'transfer_date': transfer_date,
                        })
                except Exception as e:
                    self._log(f"   Parse error: {e}", "warning")
            
            self._log(f"📊 Found {len(transfer_lots_by_date)} IBKR transfer dates", "info")
            
            if len(transfer_lots_by_date) == 0:
                self._log("⚠️ No IBKR transfers found in the Flex report", "warning")
                self._log("💡 Make sure your Flex Query includes Transfer data", "info")
                return
            
            # Build EquatePlus lookup by EXACT quantity (rounded to 4 decimals)
            # This allows matching IBKR lots to EQ lots by quantity
            eq_lots = []
            for lot in self.sync_data.calculated_lots:
                eq_lots.append({
                    'acquisition_date': lot.acquisition_date,
                    'acquisition_date_str': lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, 'strftime') else str(lot.acquisition_date),
                    'quantity': float(lot.quantity),
                    'quantity_rounded': round(float(lot.quantity), 4),
                    'fmv': float(lot.fmv),
                    'purchase_price': float(lot.purchase_price),
                    'used': False,  # Track if already matched
                })
            
            self._log(f"📊 EquatePlus has {len(eq_lots)} lots", "info")
            
            # Process each transfer date group
            self.ibkr_transfer_groups = []
            total_matched = 0
            total_unmatched = 0
            total_expected_cost = Decimal('0')
            total_ibkr_cost = Decimal('0')
            
            # Process transfers CHRONOLOGICALLY (oldest first) for proper FIFO matching
            # Then reverse for display (newest first)
            for transfer_date_str in sorted(transfer_lots_by_date.keys()):
                ibkr_lots = transfer_lots_by_date[transfer_date_str]
                transfer_date = datetime.strptime(transfer_date_str, '%Y-%m-%d').date()
                
                group_total_qty = sum(lot['quantity'] for lot in ibkr_lots)
                group_lots = []
                group_expected_cost = Decimal('0')
                
                self._log(f"", "info")
                self._log(f"📅 Transfer {transfer_date_str}: {group_total_qty:.4f} shares ({len(ibkr_lots)} lots)", "info")
                
                # Sort IBKR lots by quantity (to match in order)
                sorted_ibkr_lots = sorted(ibkr_lots, key=lambda x: x['quantity'])
                
                for ibkr_lot in sorted_ibkr_lots:
                    qty = ibkr_lot['quantity']
                    qty_rounded = round(qty, 4)
                    
                    # Find matching EquatePlus lot
                    # Strategy: Match by exact quantity first, then by partial fit
                    matched_eq = None
                    
                    # 1. Try EXACT quantity match first
                    for eq_lot in eq_lots:
                        if not eq_lot['used']:
                            if abs(eq_lot['quantity_rounded'] - qty_rounded) < 0.01:
                                if eq_lot['acquisition_date'] <= transfer_date:
                                    matched_eq = eq_lot
                                    eq_lot['used'] = True
                                    break
                    
                    # 2. If no exact match, find a lot with REMAINING qty that fits this sub-lot
                    # This handles partial transfers (e.g., 0.3884 from 6.28610 lot)
                    if not matched_eq:
                        # Find lots acquired before transfer with enough remaining
                        candidates = []
                        for eq_lot in eq_lots:
                            if eq_lot['acquisition_date'] <= transfer_date:
                                remaining = eq_lot.get('remaining', eq_lot['quantity'])
                                if remaining >= qty - 0.01:
                                    candidates.append((eq_lot, remaining))
                        
                        # Sort by remaining (prefer lots where this qty uses most of remaining)
                        candidates.sort(key=lambda x: x[1])
                        
                        if candidates:
                            matched_eq = candidates[0][0]
                            # Deduct from remaining
                            if 'remaining' not in matched_eq:
                                matched_eq['remaining'] = matched_eq['quantity']
                            matched_eq['remaining'] -= qty
                            if matched_eq['remaining'] < 0.01:
                                matched_eq['used'] = True
                    
                    if matched_eq:
                        total_matched += 1
                        expected_cost = Decimal(str(qty)) * Decimal(str(matched_eq['fmv']))
                        group_expected_cost += expected_cost
                        total_expected_cost += expected_cost
                        
                        self._log(f"   ✅ {qty:.4f} → {matched_eq['acquisition_date_str']} @ ${matched_eq['fmv']:.2f} = ${float(expected_cost):.2f}", "success")
                        
                        group_lots.append({
                            'quantity': qty,
                            'acquisition_date': matched_eq['acquisition_date'],
                            'acquisition_date_str': matched_eq['acquisition_date_str'],
                            'fmv': matched_eq['fmv'],
                            'expected_cost': float(expected_cost),
                            'status': 'matched',
                        })
                    else:
                        total_unmatched += 1
                        self._log(f"   ⚠️ {qty:.4f} → No matching EQ lot found!", "warning")
                        
                        group_lots.append({
                            'quantity': qty,
                            'acquisition_date': None,
                            'acquisition_date_str': 'Unknown',
                            'fmv': None,
                            'expected_cost': None,
                            'status': 'unmatched',
                        })
                
                # Add transfer group
                self.ibkr_transfer_groups.append({
                    'transfer_date': transfer_date,
                    'transfer_date_str': transfer_date_str,
                    'total_qty': group_total_qty,
                    'lots': group_lots,
                    'total_expected_cost': float(group_expected_cost),
                    'matched_count': sum(1 for l in group_lots if l['status'] == 'matched'),
                    'unmatched_count': sum(1 for l in group_lots if l['status'] == 'unmatched'),
                })
            
            # Reverse for display (newest first)
            self.ibkr_transfer_groups.reverse()
            
            # Calculate totals
            total_eq_shares = sum(Decimal(str(lot.quantity)) for lot in self.sync_data.calculated_lots)
            total_eq_fmv_cost = sum(Decimal(str(lot.quantity)) * Decimal(str(lot.fmv)) for lot in self.sync_data.calculated_lots)
            
            self._log("", "info")
            self._log("═" * 50, "success")
            self._log("✅ STEP 2 COMPLETE: IBKR Matching Done!", "success")
            self._log("═" * 50, "success")
            self._log(f"📊 Results:", "info")
            self._log(f"   • {len(self.ibkr_transfer_groups)} transfer dates from IBKR", "info")
            self._log(f"   • {sum(g['total_qty'] for g in self.ibkr_transfer_groups):.4f} total shares transferred", "info")
            self._log(f"   • {total_matched} lots matched to EquatePlus acquisition dates", "success")
            if total_unmatched > 0:
                self._log(f"   • {total_unmatched} lots could not be matched", "warning")
            self._log(f"   • Total FMV Cost Basis: ${float(total_expected_cost):,.2f}", "info")
            self._log("", "info")
            self._log("👆 See Purchase History for detailed breakdown", "info")
            
            # Store summary
            self.ibkr_validation_summary = {
                'total_transfers': len(self.ibkr_transfer_groups),
                'total_lots': total_matched + total_unmatched,
                'matched': total_matched,
                'unmatched': total_unmatched,
                'total_expected_cost': float(total_expected_cost),
                'eq_total_shares': float(total_eq_shares),
                'eq_total_fmv_cost': float(total_eq_fmv_cost),
            }
            
        except Exception as ex:
            self._log(f"⚠️ IBKR validation error: {ex}", "warning")
            import traceback
            traceback.print_exc()
    
    async def _verify_ibkr_browser(self):
        """
        Quick browser check to IBKR to verify actual cost basis entered.
        This supplements the Flex API data with the user's actual entries.
        """
        import asyncio
        from ..browser.ibkr import IBKRReader
        
        self._log("", "info")
        self._log("═" * 50, "info")
        self._log("🌐 IBKR Browser Verification", "info")
        self._log("═" * 50, "info")
        self._log("📋 This will open IBKR to verify your cost basis entries", "info")
        self._log("", "info")
        
        # Check if credentials are available
        has_credentials = bool(self.ibkr_username and self.ibkr_password)
        if has_credentials:
            self._log("✓ IBKR login credentials found in Settings", "success")
            self._log("🔐 Will auto-fill username and password", "info")
            self._log("📱 You will still need to complete 2FA manually", "warning")
        else:
            self._log("⚠️ No IBKR login credentials saved", "warning")
            self._log("👤 You will need to enter username/password manually", "info")
            self._log("💡 Tip: Go to Settings to save credentials for auto-login", "info")
        
        self._log("", "info")
        
        reader = None
        try:
            reader = IBKRReader(
                login_timeout=300,  # 5 minutes for login (2FA can be slow)
                headless=False,
                slow_mo=150,  # Slower for better visibility and stability
                username=self.ibkr_username,
                password=self.ibkr_password,
            )
            
            # Start browser
            self._log("▶️ Step 1: Launching Chrome browser...", "info")
            self._log("   Opening IBKR Client Portal login page", "info")
            await reader.start_browser()
            
            self._log("", "info")
            self._log("▶️ Step 2: Waiting for login...", "info")
            if has_credentials:
                self._log("   ✓ Auto-filling username and password", "info")
                self._log("   📱 Complete 2FA on your device", "warning")
            else:
                self._log("   👤 Please enter your IBKR credentials", "info")
                self._log("   📱 Complete 2FA after login", "warning")
            self._log("   ⏱️ You have 5 minutes to complete login", "info")
            
            # Wait for login
            login_success = await reader.wait_for_login()
            if not login_success:
                self._log("", "info")
                self._log("❌ Login timeout - 5 minutes elapsed", "error")
                self._log("   Try again or save credentials in Settings", "info")
                await reader.close()
                return
            
            self._log("", "info")
            self._log("✅ Login successful!", "success")
            
            # Portal loading
            self._log("", "info")
            self._log("▶️ Step 3: Loading IBKR Client Portal...", "info")
            self._log("   Waiting for dashboard to fully load", "info")
            
            # Navigate to cost basis
            self._log("", "info")
            self._log("▶️ Step 4: Navigating to Cost Basis page...", "info")
            self._log("   Menu → Reports → Tax Documents → Cost Basis", "info")
            await reader.navigate_to_cost_basis()
            
            # Select account
            if self.ibkr_account_id:
                self._log("", "info")
                self._log("▶️ Step 5: Selecting your account...", "info")
                self._log(f"   Account: {self.ibkr_account_id}", "info")
                await reader.select_account(self.ibkr_account_id)
                
                self._log("   Clicking Continue...", "info")
                await reader.click_continue()
            
            # Navigate to Position Transfer
            self._log("", "info")
            self._log("▶️ Step 6: Opening Position Transfer tab...", "info")
            self._log("   This shows transferred-in positions (ESPP shares)", "info")
            await reader.navigate_to_position_transfer()
            
            # Extract lots
            self._log("", "info")
            self._log("▶️ Step 7: Extracting cost basis data...", "info")
            self._log("   Reading your ESPP lots from IBKR page", "info")
            ibkr_lots = await reader.extract_lots()
            
            self._log(f"   ✓ Found {len(ibkr_lots)} lots in IBKR", "success")
            
            # Log any warnings from the reader
            if reader.warnings:
                self._log("   ⚠️ Some warnings during extraction:", "warning")
                for warning in reader.warnings[-5:]:  # Last 5 warnings
                    self._log(f"      {warning}", "info")
            
            # Store for comparison
            self.ibkr_browser_lots = ibkr_lots
            
            # Add to transfer groups with actual IBKR cost
            self._log("", "info")
            self._log("▶️ Step 8: Comparing with EquatePlus FMV...", "info")
            self._log("   Checking if IBKR cost basis matches FMV", "info")
            
            matched_count = 0
            wrong_count = 0
            for group in self.ibkr_transfer_groups:
                for lot in group['lots']:
                    # Find matching IBKR lot by quantity
                    for ibkr_lot in ibkr_lots:
                        if abs(lot['quantity'] - float(ibkr_lot.quantity)) < 0.01:
                            lot['ibkr_actual_cost'] = float(ibkr_lot.total_cost)
                            lot['ibkr_actual_acq_date'] = ibkr_lot.acquisition_date.strftime('%Y-%m-%d')
                            
                            # Check if matches expected
                            if lot['expected_cost']:
                                delta = lot['ibkr_actual_cost'] - lot['expected_cost']
                                lot['cost_delta'] = delta
                                if abs(delta) < 1.0:
                                    lot['verification_status'] = 'ok'
                                    matched_count += 1
                                else:
                                    lot['verification_status'] = 'wrong'
                                    wrong_count += 1
                            break
            
            # Close browser
            self._log("", "info")
            self._log("▶️ Step 9: Closing browser...", "info")
            await reader.close()
            
            # Final summary
            self._log("", "info")
            self._log("═" * 50, "success")
            self._log("✅ IBKR Browser Verification Complete!", "success")
            self._log("═" * 50, "success")
            self._log(f"📊 Results:", "info")
            self._log(f"   • {len(ibkr_lots)} lots found in IBKR", "info")
            self._log(f"   • {matched_count} lots have correct cost basis ✓", "success")
            if wrong_count > 0:
                self._log(f"   • {wrong_count} lots need cost basis update ⚠️", "warning")
            self._log("", "info")
            self._log("👆 See Purchase History for details on each lot", "info")
            
        except Exception as e:
            self._log("", "info")
            self._log("═" * 50, "error")
            self._log("❌ Browser Verification Failed", "error")
            self._log("═" * 50, "error")
            self._log(f"   Error: {e}", "error")
            self._log("", "info")
            self._log("💡 Troubleshooting:", "info")
            self._log("   • Make sure you complete 2FA within 5 minutes", "info")
            self._log("   • Check your IBKR credentials in Settings", "info")
            self._log("   • Try logging into IBKR manually first", "info")
            import traceback
            traceback.print_exc()
            if reader:
                try:
                    await reader.close()
                except:
                    pass
    
    async def _generate_demo_ibkr_validation(self):
        """Generate fake IBKR validation results for demo mode with transfer groups"""
        import asyncio
        import random
        from datetime import datetime, timedelta
        from decimal import Decimal
        
        self._log("🎭 Demo mode: Generating fake IBKR validation...", "info")
        
        # Simulate API delay
        await asyncio.sleep(1.5)
        
        # Build transfer groups from demo data
        self.ibkr_transfer_groups = []
        
        # Group lots by simulated transfer dates (every 2-3 lots = 1 transfer)
        transfer_date = datetime.now().date() - timedelta(days=180)  # Start 6 months ago
        current_transfer_lots = []
        current_transfer_qty = 0.0
        
        matched_count = 0
        unmatched_count = 0
        total_expected_cost = 0.0
        
        for i, lot in enumerate(self.sync_data.calculated_lots):
            # Split into sub-lots (simulate IBKR splitting shares)
            if float(lot.quantity) > 1:
                # Split into 2 sub-lots
                qty1 = float(lot.quantity) * 0.3
                qty2 = float(lot.quantity) * 0.7
                sub_lots = [
                    {'qty': qty1, 'lot': lot},
                    {'qty': qty2, 'lot': lot},
                ]
            else:
                sub_lots = [{'qty': float(lot.quantity), 'lot': lot}]
            
            for sub_lot_data in sub_lots:
                qty = sub_lot_data['qty']
                eq_lot = sub_lot_data['lot']
                acq_date_str = eq_lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(eq_lot.acquisition_date, 'strftime') else str(eq_lot.acquisition_date)
                fmv = float(eq_lot.fmv)
                expected_cost = qty * fmv
                
                # 80% matched, 20% unmatched for demo
                if random.random() < 0.8:
                    status = 'matched'
                    matched_count += 1
                    total_expected_cost += expected_cost
                else:
                    status = 'unmatched'
                    acq_date_str = 'Unknown'
                    fmv = None
                    expected_cost = None
                    unmatched_count += 1
                
                current_transfer_lots.append({
                    'quantity': qty,
                    'acquisition_date': eq_lot.acquisition_date if status == 'matched' else None,
                    'acquisition_date_str': acq_date_str,
                    'fmv': fmv,
                    'expected_cost': expected_cost,
                    'status': status,
                })
                current_transfer_qty += qty
            
            # Every 2-3 lots, create a new transfer group
            if (i + 1) % 2 == 0 or i == len(self.sync_data.calculated_lots) - 1:
                if current_transfer_lots:
                    # Create transfer group
                    transfer_date_str = transfer_date.strftime("%Y-%m-%d")
                    group_expected_cost = sum(l.get('expected_cost', 0) or 0 for l in current_transfer_lots)
                    
                    self.ibkr_transfer_groups.append({
                        'transfer_date': transfer_date,
                        'transfer_date_str': transfer_date_str,
                        'total_qty': current_transfer_qty,
                        'lots': current_transfer_lots,
                        'total_expected_cost': group_expected_cost,
                        'matched_count': sum(1 for l in current_transfer_lots if l['status'] == 'matched'),
                        'unmatched_count': sum(1 for l in current_transfer_lots if l['status'] == 'unmatched'),
                    })
                    
                    # Reset for next transfer
                    current_transfer_lots = []
                    current_transfer_qty = 0.0
                    transfer_date += timedelta(days=random.randint(25, 35))  # Next transfer in ~1 month
        
        # Reverse for display (newest first)
        self.ibkr_transfer_groups.reverse()
        
        # Store summary
        total_transfers = len(self.ibkr_transfer_groups)
        total_lots = matched_count + unmatched_count
        
        self.ibkr_validation_summary = {
            'total_transfers': total_transfers,
            'total_lots': total_lots,
            'matched': matched_count,
            'unmatched': unmatched_count,
            'total_expected_cost': total_expected_cost,
        }
        
        # Log results
        self._log(f"🎭 Demo IBKR Validation: {total_transfers} transfers, {matched_count} lots matched, {unmatched_count} unmatched", "warning")
        self._log(f"🎭 Total FMV Cost Basis: ${total_expected_cost:,.2f}", "info")
    
    def _download_transfer_csv(self, transfer_group: dict):
        """
        Generate CSV and save to Downloads folder.
        
        Automatically detects:
        - WSL: Saves to Windows Downloads folder via /mnt/c/Users/...
        - Pure Linux: Saves to ~/Downloads or ./data
        
        CSV Format for IBKR Cost Basis:
        Symbol,Quantity,Acquisition Date,Cost Basis,FMV Per Share,Transfer Date
        
        Args:
            transfer_group: Dictionary with transfer details and lots
        """
        import csv
        from pathlib import Path
        import os
        
        transfer_date_str = transfer_group['transfer_date_str']
        lots = transfer_group['lots']
        
        # Filter only matched lots (with valid acquisition dates and FMV)
        matched_lots = [lot for lot in lots if lot['status'] == 'matched' and lot['fmv'] is not None]
        
        if not matched_lots:
            self._log(f"⚠️ No matched lots to export for transfer {transfer_date_str}", "warning")
            return
        
        try:
            # Detect environment and find best download location
            output_dir = None
            location_type = None
            display_path = None
            
            # 1. Try WSL Windows Downloads folder
            # Check for WSL by looking for /mnt/c
            if Path("/mnt/c").exists():
                # Find Windows username
                users_path = Path("/mnt/c/Users")
                if users_path.exists():
                    for user_dir in users_path.iterdir():
                        if user_dir.is_dir() and user_dir.name not in ['Public', 'Default', 'Default User', 'All Users']:
                            windows_downloads = user_dir / "Downloads"
                            if windows_downloads.exists():
                                output_dir = windows_downloads
                                location_type = "wsl"
                                display_path = f"C:\\Users\\{user_dir.name}\\Downloads"
                                break
            
            # 2. Try Linux ~/Downloads folder
            if output_dir is None:
                linux_downloads = Path.home() / "Downloads"
                if linux_downloads.exists():
                    output_dir = linux_downloads
                    location_type = "linux"
                    display_path = str(linux_downloads)
            
            # 3. Fallback to local data folder
            if output_dir is None:
                output_dir = Path("data")
                output_dir.mkdir(exist_ok=True)
                location_type = "local"
                display_path = str(output_dir.absolute())
            
            filename = f"ibkr_cost_basis_{transfer_date_str}.csv"
            filepath = output_dir / filename
            
            # Write CSV file
            with open(filepath, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                
                # Write header - IBKR compatible format
                writer.writerow([
                    "Symbol",
                    "Quantity",
                    "Acquisition Date",
                    "Cost Basis",
                    "FMV Per Share",
                    "Transfer Date",
                    "Lot"
                ])
                
                # Write each lot
                for i, lot in enumerate(matched_lots):
                    lot_letter = chr(65 + i)  # A, B, C...
                    qty = lot['quantity']
                    acq_date = lot['acquisition_date_str']
                    fmv = lot['fmv']
                    cost_basis = lot['expected_cost']
                    
                    # Format acquisition date as YYYYMMDD for IBKR
                    acq_date_formatted = acq_date.replace('-', '')
                    
                    writer.writerow([
                        "IBM",
                        f"{qty:.5f}",
                        acq_date_formatted,
                        f"{cost_basis:.2f}",
                        f"{fmv:.2f}",
                        transfer_date_str.replace('-', ''),
                        f"Lot {lot_letter}"
                    ])
            
            # Log success with clear location info
            self._log(f"", "info")
            self._log(f"═══════════════════════════════════════════════════════", "success")
            self._log(f"📥 CSV DOWNLOADED SUCCESSFULLY", "success")
            self._log(f"═══════════════════════════════════════════════════════", "success")
            self._log(f"📄 File: {filename}", "info")
            self._log(f"📁 Location: {display_path}", "info")
            
            if location_type == "wsl":
                self._log(f"💡 Open Windows File Explorer → Downloads folder", "info")
            elif location_type == "linux":
                self._log(f"💡 Open your file manager → Downloads folder", "info")
            else:
                self._log(f"💡 File saved in application data folder", "info")
            
            self._log(f"📊 Contains {len(matched_lots)} lots for transfer {transfer_date_str}", "info")
            self._log(f"═══════════════════════════════════════════════════════", "success")
            
            # Show snackbar notification
            snack_msg = f"✅ CSV saved to Downloads: {filename}"
            if location_type == "wsl":
                snack_msg = f"✅ CSV saved to Windows Downloads: {filename}"
            
            self.page.snack_bar = ft.SnackBar(
                content=ft.Text(snack_msg),
                action="OK",
                duration=5000,
            )
            self.page.snack_bar.open = True
            self.page.update()
                
        except Exception as e:
            self._log(f"❌ Failed to generate CSV: {str(e)}", "error")
            import traceback
            traceback.print_exc()
    
    def _run_ibkr_validation(self):
        """Run IBKR validation in background (wrapper for async method)"""
        import asyncio
        import threading
        
        def run_validation():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self._validate_ibkr_async())
                self._log("", "info")
                self._log("📊 IBKR validation complete - refreshing UI...", "info")
            except Exception as ex:
                import traceback
                self._log(f"❌ IBKR validation error: {str(ex)}", "error")
                traceback.print_exc()
            finally:
                loop.close()
            
            # Refresh the sync screen to show validation results
            try:
                # Debug log
                transfer_count = len(self.ibkr_transfer_groups) if hasattr(self, 'ibkr_transfer_groups') else 0
                self._log(f"🔄 Rebuilding UI with {transfer_count} transfer groups...", "info")
                
                new_screen = self._build_sync_screen()
                self.content_area.content = ft.Column([new_screen], scroll=ft.ScrollMode.AUTO)
                self.page.update()
                
                self._log("✅ UI refresh complete!", "success")
            except Exception as ui_ex:
                import traceback
                self._log(f"❌ UI refresh error: {str(ui_ex)}", "error")
                traceback.print_exc()
        
        thread = threading.Thread(target=run_validation)
        thread.daemon = True
        thread.start()
    
    def _build_calculator2_screen(self):
        """Build the enhanced Calculator2 screen"""
        # Get acquisition dates from sync data
        acq_dates = []
        if self.sync_data and self.sync_data.calculated_lots:
            acq_dates = sorted(set(
                lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, 'strftime') else str(lot.acquisition_date)
                for lot in self.sync_data.calculated_lots
            ), reverse=True)
        
        # Build instructions
        instructions = ft.Container(
            content=ft.Column([
                ft.Text("Instructions", size=16, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Container(height=8),
                self._calc2_step("Step 1:", "Log in to IBKR Portal"),
                self._calc2_step("Step 2:", "Go to Performance & Reports > Tax Documents"),
                self._calc2_step("Step 3:", "Click 'Cost Basis' tab"),
                self._calc2_step("Step 4:", "Click 'Position Transfer' section"),
                self._calc2_step("Step 5:", "Select your account from the dropdown"),
                self._calc2_step("Step 6:", "Fill in the Transfer Date from IBKR below", is_new=True),
                ft.Container(
                    content=ft.Text("Example format: Jan 15, 2025 or Dec 04, 2025", size=12, color=Colors.TEXT_TERTIARY, italic=True),
                    padding=ft.padding.only(left=20, top=5),
                ),
            ]),
            bgcolor=Colors.BG_SURFACE,
            padding=15,
            border_radius=8,
            border=ft.border.all(1, Colors.BORDER),
        )
        
        # Transfer date input
        self.calc2_date_input = ft.TextField(
            label="Transfer Date (as shown in IBKR)",
            hint_text="e.g., Dec 04, 2025",
            value=self.calc2_transfer_date,
            on_change=self._on_calc2_date_change,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            expand=True,
        )
        
        # Account number input
        self.calc2_account_input = ft.TextField(
            label="Account Number",
            hint_text="e.g., U12345678",
            value=getattr(self, 'calc2_account_number', ''),
            on_change=self._on_calc2_account_change,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            width=150,
        )
        
        transfer_date_card = ft.Container(
            content=ft.Column([
                ft.Text("Step 7: Enter Transfer Date & Account", size=14, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS),
                ft.Container(height=8),
                ft.Row([
                    self.calc2_date_input,
                    self.calc2_account_input,
                ], spacing=10),
                ft.Container(height=10),
                ft.ElevatedButton(
                    content=ft.Text("Save Transfer Date"),
                    bgcolor=Colors.RED,
                    color="white",
                    on_click=self._on_calc2_save_date,
                ),
            ]),
            bgcolor=Colors.BG_SURFACE,
            padding=15,
            border_radius=8,
            border=ft.border.all(2, Colors.RED),
        )
        
        # Lots entry section
        self.calc2_lots_column = ft.Column([], spacing=10)
        self._rebuild_calc2_lots(acq_dates)
        
        lots_card = ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("Step 8: Add Lots", size=14, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS),
                    ft.Container(expand=True),
                    ft.Text(f"Transfer: {self.calc2_transfer_date or 'Not set'}", size=12, color=Colors.TEXT_TERTIARY),
                ]),
                ft.Container(height=10),
                self.calc2_lots_column,
                ft.Container(height=10),
                ft.OutlinedButton(
                    content=ft.Text("+ Add Another Lot"),
                    on_click=lambda e: self._add_calc2_lot(acq_dates),
                ),
                ft.Container(height=15),
                ft.Row([
                    ft.Container(expand=True),
                    ft.ElevatedButton(
                        content=ft.Text("Mark as Done"),
                        bgcolor=Colors.SUCCESS,
                        color="white",
                        on_click=self._on_calc2_mark_done,
                    ),
                ]),
            ]),
            bgcolor=Colors.BG_SURFACE,
            padding=15,
            border_radius=8,
            border=ft.border.all(2, Colors.SUCCESS),
        )
        
        # Completed dates list (clickable)
        completed_items = []
        for idx, item in enumerate(self.calc2_completed_dates):
            account_str = item.get('account', '')
            item_idx = idx  # Capture for closure
            
            def on_click(e, i=item_idx):
                self._show_completed_details(i)
            
            completed_items.append(
                ft.Container(
                    content=ft.Row([
                        ft.Text("▶", size=12, color=Colors.TEXT_TERTIARY),
                        ft.Text(item.get('date', ''), size=13, weight=ft.FontWeight.W_500, color=Colors.TEXT_PRIMARY),
                        ft.Text(f"({account_str})" if account_str else "", size=11, color=Colors.TEXT_TERTIARY),
                        ft.Text(f"{item.get('lots_count', 0)} lots", size=12, color=Colors.TEXT_TERTIARY),
                        ft.Container(expand=True),
                        ft.Text("✓ Done", size=12, color=Colors.SUCCESS),
                    ]),
                    bgcolor=Colors.BG_DARK,
                    padding=10,
                    border_radius=6,
                    border=ft.border.only(left=ft.BorderSide(3, Colors.SUCCESS)),
                    on_click=on_click,
                    ink=True,
                )
            )
        
        if not completed_items:
            completed_items.append(
                ft.Text("No completed dates yet", size=12, color=Colors.TEXT_TERTIARY, italic=True)
            )
        
        completed_card = ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("Completed Transfer Dates", size=14, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Container(expand=True),
                    ft.Container(
                        content=ft.Text(f"{len(self.calc2_completed_dates)} completed", size=12, color=Colors.SUCCESS),
                        bgcolor=Colors.BG_DARK,
                        padding=ft.padding.symmetric(horizontal=10, vertical=4),
                        border_radius=12,
                    ),
                ]),
                ft.Text("Click on a date to view details, edit, or delete", size=12, color=Colors.TEXT_TERTIARY),
                ft.Container(height=10),
                ft.Column(completed_items, spacing=8),
            ]),
            bgcolor=Colors.BG_SURFACE,
            padding=15,
            border_radius=8,
            border=ft.border.all(1, Colors.BORDER),
        )
        
        # Main layout
        return ft.Column([
            ft.Row([
                ft.Text("Calculator - IBKR Cost Basis", size=24, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
            ]),
            ft.Text("Track transfer dates and calculate cost basis for IBKR", size=13, color=Colors.TEXT_SECONDARY),
            ft.Container(height=15),
            instructions,
            ft.Container(height=15),
            transfer_date_card,
            ft.Container(height=15),
            lots_card,
            ft.Container(height=15),
            completed_card,
        ], scroll=ft.ScrollMode.AUTO)
    
    def _calc2_step(self, number: str, text: str, is_new: bool = False):
        """Create a step item"""
        return ft.Container(
            content=ft.Row([
                ft.Text(number, size=13, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS if is_new else Colors.RED),
                ft.Container(width=8),
                ft.Text(text, size=13, color=Colors.TEXT_PRIMARY),
                ft.Container(
                    content=ft.Text("NEW", size=10, color="white"),
                    bgcolor=Colors.SUCCESS,
                    padding=ft.padding.symmetric(horizontal=6, vertical=2),
                    border_radius=3,
                    visible=is_new,
                ),
            ]),
            padding=ft.padding.symmetric(vertical=6, horizontal=12),
            bgcolor=Colors.BG_DARK if is_new else Colors.BG_ELEVATED,
            border_radius=4,
            border=ft.border.only(left=ft.BorderSide(3, Colors.SUCCESS if is_new else Colors.RED)),
        )
    
    def _rebuild_calc2_lots(self, acq_dates: list):
        """Rebuild the lots column"""
        self.calc2_lots_column.controls.clear()
        
        if not self.calc2_lots:
            # Add one empty lot by default
            self.calc2_lots.append({'acq_date': '', 'quantity': '', 'fmv': 0, 'total': 0})
        
        for i, lot in enumerate(self.calc2_lots):
            self.calc2_lots_column.controls.append(
                self._build_calc2_lot_row(i, lot, acq_dates)
            )
    
    def _build_calc2_lot_row(self, index: int, lot: dict, acq_dates: list):
        """Build a single lot entry row"""
        # Dropdown options
        options = [ft.dropdown.Option("", "Select date...")]
        for d in acq_dates:
            options.append(ft.dropdown.Option(d, d))
        
        # Get FMV for selected date
        fmv = self.fmv_lookup.get(lot.get('acq_date', ''), 0)
        # Safe float conversion with error handling
        try:
            quantity = float(lot.get('quantity', 0) or 0)
        except (ValueError, TypeError):
            quantity = 0
        total = fmv * quantity
        
        # Copy button
        def on_copy(e, idx=index):
            self._copy_calc2_lot(idx)
        
        # Date change handler
        def on_date_change(e, idx=index):
            self.calc2_lots[idx]['acq_date'] = e.control.value
            self._refresh_calc2_lots(acq_dates)
        
        # Quantity change handler (on_blur to avoid losing focus on each keystroke)
        def on_qty_blur(e, idx=index):
            self.calc2_lots[idx]['quantity'] = e.control.value
            self._refresh_calc2_lots(acq_dates)
        
        return ft.Container(
            content=ft.Row([
                # Copy button
                ft.TextButton(
                    "Copy",
                    tooltip="Copy total cost to clipboard",
                    on_click=on_copy,
                    style=ft.ButtonStyle(bgcolor=Colors.BG_DARK),
                ),
                # Acquisition Date dropdown
                ft.Container(
                    content=ft.Column([
                        ft.Text("Acquisition Date", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Dropdown(
                            value=lot.get('acq_date', ''),
                            options=options,
                            on_select=on_date_change,
                            width=150,
                            text_size=12,
                            content_padding=8,
                        ),
                    ], spacing=2),
                ),
                # Quantity input
                ft.Container(
                    content=ft.Column([
                        ft.Text("Quantity", size=10, color=Colors.TEXT_TERTIARY),
                        ft.TextField(
                            value=str(lot.get('quantity', '')),
                            on_blur=on_qty_blur,
                            on_submit=on_qty_blur,  # Also trigger on Enter
                            width=100,
                            text_size=12,
                            content_padding=8,
                            hint_text="0.0000",
                        ),
                    ], spacing=2),
                ),
                # FMV (auto-filled)
                ft.Container(
                    content=ft.Column([
                        ft.Text("FMV/Share", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Container(
                            content=ft.Text(f"${fmv:.2f}" if fmv else "-", size=12, color=Colors.TEXT_SECONDARY),
                            bgcolor=Colors.BG_DARK,
                            padding=8,
                            border_radius=4,
                            width=90,
                        ),
                    ], spacing=2),
                ),
                # Total Cost (calculated)
                ft.Container(
                    content=ft.Column([
                        ft.Text("Total Cost", size=10, color=Colors.TEXT_TERTIARY),
                        ft.Container(
                            content=ft.Text(f"${total:.2f}" if total else "-", size=12, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS),
                            bgcolor=Colors.BG_DARK,
                            padding=8,
                            border_radius=4,
                            width=100,
                        ),
                    ], spacing=2),
                ),
            ], spacing=10),
            bgcolor=Colors.BG_ELEVATED,
            padding=12,
            border_radius=8,
        )
    
    def _refresh_calc2_lots(self, acq_dates: list):
        """Refresh lots display"""
        self._rebuild_calc2_lots(acq_dates)
        if self.page:
            self.page.update()
    
    def _add_calc2_lot(self, acq_dates: list):
        """Add a new lot entry"""
        self.calc2_lots.append({'acq_date': '', 'quantity': '', 'fmv': 0, 'total': 0})
        self._rebuild_calc2_lots(acq_dates)
        if self.page:
            self.page.update()
    
    def _copy_calc2_lot(self, index: int):
        """Copy lot total cost to clipboard"""
        try:
            import pyperclip
            lot = self.calc2_lots[index]
            fmv = self.fmv_lookup.get(lot.get('acq_date', ''), 0)
            quantity = float(lot.get('quantity', 0) or 0)
            total = fmv * quantity
            pyperclip.copy(f"{total:.2f}")
            self._log(f"Copied: ${total:.2f}", "success")
        except Exception as ex:
            self._log(f"Copy failed: {ex}", "error")
    
    def _on_calc2_date_change(self, e):
        """Handle transfer date change"""
        self.calc2_transfer_date = e.control.value
    
    def _on_calc2_account_change(self, e):
        """Handle account number change"""
        self.calc2_account_number = e.control.value
    
    def _on_calc2_save_date(self, e):
        """Save transfer date"""
        if self.calc2_transfer_date:
            self._log(f"Transfer date saved: {self.calc2_transfer_date}", "success")
            # Clear lots for new date
            self.calc2_lots = [{'acq_date': '', 'quantity': '', 'fmv': 0, 'total': 0}]
            # Refresh screen
            self.content_area.content = ft.Column([self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO)
            self.page.update()
        else:
            self._log("Please enter a transfer date", "warning")
    
    def _on_calc2_mark_done(self, e):
        """Mark current transfer date as done"""
        if not self.calc2_transfer_date:
            self._log("Please enter a transfer date first", "warning")
            return
        
        # Count valid lots
        valid_lots = sum(1 for lot in self.calc2_lots if lot.get('acq_date') and lot.get('quantity'))
        
        if valid_lots == 0:
            self._log("Please add at least one lot", "warning")
            return
        
        # Collect valid lots with their details
        saved_lots = []
        for lot in self.calc2_lots:
            if lot.get('acq_date') and lot.get('quantity'):
                fmv = self.fmv_lookup.get(lot.get('acq_date', ''), 0)
                try:
                    qty = float(lot.get('quantity', 0) or 0)
                except (ValueError, TypeError):
                    qty = 0
                saved_lots.append({
                    'acq_date': lot.get('acq_date'),
                    'quantity': lot.get('quantity'),
                    'fmv': fmv,
                    'total': fmv * qty,
                })
        
        # Add to completed list with full lot details
        self.calc2_completed_dates.append({
            'date': self.calc2_transfer_date,
            'account': self.calc2_account_number,
            'lots_count': valid_lots,
            'lots': saved_lots,  # Store actual lot details
            'completed_at': datetime.now().isoformat(),
        })
        
        # Save to file
        self._save_calc2_data()
        
        self._log(f"Marked as done: {self.calc2_transfer_date} ({valid_lots} lots)", "success")
        
        # Reset for next date (keep account number for convenience)
        self.calc2_transfer_date = ""
        self.calc2_lots = []
        
        # Refresh screen
        self.content_area.content = ft.Column([self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO)
        self.page.update()
    
    def _show_completed_details(self, index: int):
        """Show details dialog for a completed transfer date"""
        if index < 0 or index >= len(self.calc2_completed_dates):
            return
        
        item = self.calc2_completed_dates[index]
        lots = item.get('lots', [])
        
        # Build lot detail rows
        lot_rows = []
        total_cost = 0
        for i, lot in enumerate(lots):
            try:
                qty = float(lot.get('quantity', 0) or 0)
            except (ValueError, TypeError):
                qty = 0
            fmv = lot.get('fmv', 0)
            lot_total = lot.get('total', fmv * qty)
            total_cost += lot_total
            
            lot_rows.append(
                ft.Container(
                    content=ft.Row([
                        ft.Text(f"Lot {i+1}", size=12, weight=ft.FontWeight.W_500, color=Colors.TEXT_PRIMARY, width=50),
                        ft.Text(lot.get('acq_date', '-'), size=12, color=Colors.TEXT_SECONDARY, width=100),
                        ft.Text(f"Qty: {lot.get('quantity', '-')}", size=12, color=Colors.TEXT_SECONDARY, width=80),
                        ft.Text(f"FMV: ${fmv:.2f}", size=12, color=Colors.TEXT_SECONDARY, width=90),
                        ft.Text(f"Total: ${lot_total:.2f}", size=12, weight=ft.FontWeight.W_500, color=Colors.SUCCESS),
                    ]),
                    bgcolor=Colors.BG_DARK,
                    padding=10,
                    border_radius=4,
                )
            )
        
        if not lot_rows:
            lot_rows.append(ft.Text("No lot details available", size=12, color=Colors.TEXT_TERTIARY, italic=True))
        
        def close_dialog(e):
            dialog.open = False
            self.page.update()
        
        def on_edit(e):
            dialog.open = False
            self.page.update()
            self._edit_completed_date(index)
        
        def on_delete(e):
            dialog.open = False
            self.page.update()
            self._delete_completed_date(index)
        
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(f"Transfer Date: {item.get('date', 'Unknown')}", weight=ft.FontWeight.BOLD),
            content=ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Text("Account:", size=13, color=Colors.TEXT_TERTIARY),
                        ft.Text(item.get('account', '-'), size=13, color=Colors.TEXT_PRIMARY),
                    ]),
                    ft.Row([
                        ft.Text("Completed:", size=13, color=Colors.TEXT_TERTIARY),
                        ft.Text(item.get('completed_at', '-')[:16] if item.get('completed_at') else '-', size=13, color=Colors.TEXT_PRIMARY),
                    ]),
                    ft.Container(height=10),
                    ft.Text("Lot Details:", size=14, weight=ft.FontWeight.W_500, color=Colors.TEXT_PRIMARY),
                    ft.Container(height=5),
                    ft.Column(lot_rows, spacing=5),
                    ft.Container(height=10),
                    ft.Container(
                        content=ft.Row([
                            ft.Text("Total Cost Basis:", size=14, weight=ft.FontWeight.W_500, color=Colors.TEXT_PRIMARY),
                            ft.Container(expand=True),
                            ft.Text(f"${total_cost:.2f}", size=16, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS),
                        ]),
                        bgcolor=Colors.BG_DARK,
                        padding=12,
                        border_radius=6,
                    ),
                ], spacing=5),
                width=450,
            ),
            actions=[
                ft.TextButton("Edit", on_click=on_edit, style=ft.ButtonStyle(color=Colors.RED)),
                ft.TextButton("Delete", on_click=on_delete, style=ft.ButtonStyle(color="#FF6B6B")),
                ft.TextButton("Close", on_click=close_dialog),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        
        self.page.overlay.append(dialog)
        dialog.open = True
        self.page.update()
    
    def _edit_completed_date(self, index: int):
        """Load completed date back into the editor for modification"""
        if index < 0 or index >= len(self.calc2_completed_dates):
            return
        
        item = self.calc2_completed_dates[index]
        
        # Load data into current editor
        self.calc2_transfer_date = item.get('date', '')
        self.calc2_account_number = item.get('account', '')
        self.calc2_lots = []
        
        for lot in item.get('lots', []):
            self.calc2_lots.append({
                'acq_date': lot.get('acq_date', ''),
                'quantity': lot.get('quantity', ''),
                'fmv': lot.get('fmv', 0),
                'total': lot.get('total', 0),
            })
        
        if not self.calc2_lots:
            self.calc2_lots.append({'acq_date': '', 'quantity': '', 'fmv': 0, 'total': 0})
        
        # Remove from completed list (will be re-added when marked done again)
        del self.calc2_completed_dates[index]
        self._save_calc2_data()
        
        self._log(f"Editing: {item.get('date', '')} - make changes and click 'Mark as Done'", "info")
        
        # Refresh screen
        self.content_area.content = ft.Column([self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO)
        self.page.update()
    
    def _delete_completed_date(self, index: int):
        """Delete a completed transfer date"""
        if index < 0 or index >= len(self.calc2_completed_dates):
            return
        
        item = self.calc2_completed_dates[index]
        date_str = item.get('date', 'Unknown')
        
        # Confirm deletion
        def on_confirm(e):
            confirm_dialog.open = False
            self.page.update()
            
            # Delete the item
            del self.calc2_completed_dates[index]
            self._save_calc2_data()
            
            self._log(f"Deleted: {date_str}", "warning")
            
            # Refresh screen
            self.content_area.content = ft.Column([self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO)
            self.page.update()
        
        def on_cancel(e):
            confirm_dialog.open = False
            self.page.update()
        
        confirm_dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Confirm Delete", weight=ft.FontWeight.BOLD, color="#FF6B6B"),
            content=ft.Text(f"Are you sure you want to delete '{date_str}'?\n\nThis action cannot be undone."),
            actions=[
                ft.TextButton("Cancel", on_click=on_cancel),
                ft.ElevatedButton(
                    content=ft.Text("Delete", color="white"),
                    bgcolor="#FF6B6B",
                    on_click=on_confirm,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        
        self.page.overlay.append(confirm_dialog)
        confirm_dialog.open = True
        self.page.update()
    
    # =========================================================================
    # SELL SCREEN (Sale Calculator)
    # =========================================================================
    
    def _build_sell_screen(self):
        """Build the sell/sale calculator screen"""
        from .screens.sell_screen import SellScreen
        
        # Always create a fresh instance to ensure sync data is loaded
        # Pass sync data so sell screen doesn't have to reload from file
        self.sell_screen = SellScreen(
            flet_page=self.page, 
            log_callback=self._log,
            demo_mode=self.demo_mode,
            demo_sync_data=self.sync_data,  # Always pass sync_data if available
        )
        
        # Update IBM price if available
        if self.ibm_price:
            self.sell_screen.update_ibm_price(self.ibm_price)
        
        return self.sell_screen
    
    # =========================================================================
    # SETTINGS SCREEN
    # =========================================================================
    
    def _build_settings_screen(self):
        """Build the settings screen"""
        return ft.Column([
            # Header
            ft.Row([
                ft.Column([
                    ft.Text("⚙️ Settings", size=24, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Text("Configure your API credentials and preferences", size=13, color=Colors.TEXT_SECONDARY),
                ], spacing=4),
            ]),
            ft.Container(height=Spacing.LG),
            
            # Settings cards
            ft.Row([
                # Left column
                ft.Container(
                    content=ft.Column([
                        self._build_ibkr_settings_card(),
                        ft.Container(height=Spacing.MD),
                        self._build_about_card(),
                    ]),
                    expand=True,
                ),
                ft.Container(width=Spacing.LG),
                # Right column
                ft.Container(
                    content=ft.Column([
                        self._build_status_card(),
                    ]),
                    expand=True,
                ),
            ], expand=True),
        ], expand=True)
    
    def _build_ibkr_settings_card(self):
        """Build IBKR settings card with setup instructions"""
        # Create text fields with stored references
        self.account_id_field = ft.TextField(
            label="Account ID",
            hint_text="UXXXXXXXX",
            value=self.ibkr_account_id,
            width=300,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
        )
        
        self.flex_token_field = ft.TextField(
            label="Flex Token",
            hint_text="Your Flex Web Service token",
            value=self.ibkr_flex_token,
            width=300,
            password=True,
            can_reveal_password=True,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
        )
        
        self.query_id_field = ft.TextField(
            label="Query ID",
            hint_text="Your Flex Query ID (e.g., 123456)",
            value=self.ibkr_query_id,
            width=300,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
        )
        
        # Username/Password for browser auto-login (optional)
        self.ibkr_username_field = ft.TextField(
            label="IBKR Username (optional)",
            hint_text="Your IBKR username for auto-login",
            value=self.ibkr_username,
            width=300,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
        )
        
        self.ibkr_password_field = ft.TextField(
            label="IBKR Password (optional)",
            hint_text="Your IBKR password for auto-login",
            value=self.ibkr_password,
            width=300,
            password=True,
            can_reveal_password=True,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
        )
        
        # EquatePlus credentials for auto-login
        self.equateplus_username_field = ft.TextField(
            label="EquatePlus Username",
            hint_text="Your EquatePlus username for auto-login",
            value=self.equateplus_username,
            width=300,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
        )
        
        self.equateplus_password_field = ft.TextField(
            label="EquatePlus Password",
            hint_text="Your EquatePlus password for auto-login",
            value=self.equateplus_password,
            width=300,
            password=True,
            can_reveal_password=True,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
        )
        
        def on_save_click(e):
            # Read values from fields
            self.ibkr_account_id = self.account_id_field.value or ""
            self.ibkr_flex_token = self.flex_token_field.value or ""
            self.ibkr_query_id = self.query_id_field.value or ""
            self.ibkr_username = self.ibkr_username_field.value or ""
            self.ibkr_password = self.ibkr_password_field.value or ""
            self.equateplus_username = self.equateplus_username_field.value or ""
            self.equateplus_password = self.equateplus_password_field.value or ""
            
            # Save to file
            if self._save_ibkr_settings():
                self._log("✓ Settings saved successfully!", "success")
                # Update status indicator
                if self._is_ibkr_configured():
                    self._log("✓ IBKR Flex API fully configured - will validate on next sync", "success")
                if self.ibkr_username and self.ibkr_password:
                    self._log("✓ IBKR login credentials saved - browser verification will auto-login", "success")
                else:
                    self._log("ℹ️ No IBKR login credentials - browser verification will require manual login", "info")
                if self.equateplus_username and self.equateplus_password:
                    self._log("✓ EquatePlus login credentials saved - sync will auto-login", "success")
                else:
                    self._log("ℹ️ No EquatePlus credentials - sync will require manual login", "info")
            else:
                self._log("Failed to save settings", "error")
        
        # Setup instructions - collapsible section with FULL details
        setup_content = ft.Container(
            content=ft.Column([
                ft.Container(
                    content=ft.Text("📋 Complete Setup Guide", size=14, weight=ft.FontWeight.BOLD, color=Colors.RED),
                    padding=ft.padding.only(bottom=12),
                ),
                
                ft.Text("STEP 1: Login to IBKR Client Portal", size=13, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("1. Open your browser and go to: portal.interactivebrokers.com", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("2. Login with your IBKR username and password", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("3. Complete 2FA authentication", size=11, color=Colors.TEXT_SECONDARY),
                ft.Container(height=12),
                
                ft.Text("STEP 2: Navigate to Flex Queries", size=13, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("1. On the top menu, hover over 'Performance & Reports'", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("2. Click on 'Flex Queries' in the dropdown menu", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("   (You will see the Flex Query page with existing queries)", size=10, color=Colors.TEXT_TERTIARY),
                ft.Container(height=12),
                
                ft.Text("STEP 3: Create a New Flex Query", size=13, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("1. Click the '➕ Create' button (top right corner)", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("2. Select 'Activity Flex Query'", size=11, color=Colors.TEXT_SECONDARY),
                ft.Container(height=8),
                ft.Text("Query Settings:", size=11, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("  • Query Name: 'IBM ESPP Cost Basis' (or any name you prefer)", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("  • Date Format: yyyyMMdd", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("  • Date Period: Last 365 Calendar Days (or longer)", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("  • Include: Closed/Open Positions", size=11, color=Colors.TEXT_TERTIARY),
                ft.Container(height=8),
                ft.Text("CRITICAL: What to Include:", size=11, weight=ft.FontWeight.BOLD, color=Colors.WARNING),
                ft.Text("  1. Scroll down to the 'Sections' area", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("  2. Find and CHECK these sections:", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("     ☑️  Transfers", size=11, color=Colors.SUCCESS),
                ft.Text("     ☑️  Transfer Lot (IMPORTANT!)", size=11, color=Colors.SUCCESS),
                ft.Text("     ☑️  Open Positions (optional, for verification)", size=11, color=Colors.TEXT_TERTIARY),
                ft.Container(height=8),
                ft.Text("  3. For each checked section, configure fields:", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("     • Transfers section: Include ALL fields (default is fine)", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("     • Transfer Lot section: Include ALL fields (default is fine)", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("  4. Under 'Symbols': Leave blank or enter 'IBM' to filter", size=11, color=Colors.TEXT_TERTIARY),
                ft.Container(height=8),
                ft.Text("  5. Under 'Delivery Configuration':", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("     • Format: XML", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("     • Include Header: Yes", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("     • Include Trailer: Yes", size=11, color=Colors.TEXT_TERTIARY),
                ft.Container(height=8),
                ft.Text("  6. Click 'Save' at the bottom", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("  7. IMPORTANT: Note the Query ID (6-digit number shown)", size=11, color=Colors.WARNING, weight=ft.FontWeight.BOLD),
                ft.Container(height=12),
                
                ft.Text("STEP 4: Enable Flex Web Service & Generate Token", size=13, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("1. On the Flex Queries page, look for the gear icon (⚙️) in the top right", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("2. Click 'Configure Flex Web Service' or 'Settings'", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("3. Toggle the 'Enable Flex Web Service' switch to ON", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("4. Click the 'Generate Token' button", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("5. ⚠️ CRITICAL: Copy the token immediately!", size=11, color=Colors.ERROR, weight=ft.FontWeight.BOLD),
                ft.Text("   (The token is shown ONLY ONCE and cannot be recovered)", size=10, color=Colors.TEXT_TERTIARY),
                ft.Text("6. Save the token somewhere safe (you'll paste it below)", size=11, color=Colors.TEXT_SECONDARY),
                ft.Container(height=12),
                
                ft.Text("STEP 5: Get Your Account ID", size=13, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("1. Look at the top right of the IBKR Client Portal page", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("2. You'll see your account ID (format: UXXXXXXXX)", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("3. Copy this Account ID", size=11, color=Colors.TEXT_SECONDARY),
                ft.Container(height=12),
                
                ft.Text("STEP 6: Fill in the Form Above", size=13, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("1. Account ID: Paste your UXXXXXXXX account number", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("2. Flex Token: Paste the token from Step 4", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("3. Query ID: Enter the 6-digit Query ID from Step 3", size=11, color=Colors.TEXT_SECONDARY),
                ft.Text("4. IBKR Username (optional): For auto-login during verification", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("5. IBKR Password (optional): For auto-login during verification", size=11, color=Colors.TEXT_TERTIARY),
                ft.Text("6. Click the 'Save Settings' button", size=11, color=Colors.TEXT_SECONDARY),
                ft.Container(height=12),
                
                ft.Container(
                    content=ft.Column([
                        ft.Text("✅ You're Done!", size=12, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS),
                        ft.Text("Return to the Sync tab and click 'Start Sync' to begin.", size=11, color=Colors.TEXT_SECONDARY),
                    ], spacing=4),
                    padding=ft.padding.all(10),
                    bgcolor="#1a3d2e",
                    border_radius=6,
                ),
            ], spacing=4, scroll=ft.ScrollMode.AUTO),
            padding=ft.padding.all(12),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            visible=False,
        )
        
        def toggle_setup(e):
            setup_content.visible = not setup_content.visible
            e.control.content.value = "▼ Hide Full Setup Guide" if setup_content.visible else "📖 Show Full Setup Guide (Complete Step-by-Step Instructions) ▶"
            self.page.update()
        
        setup_instructions = ft.Column([
            ft.TextButton(
                content=ft.Text("📖 Show Full Setup Guide (Complete Step-by-Step Instructions) ▶", color=Colors.RED, weight=ft.FontWeight.BOLD),
                on_click=toggle_setup,
            ),
            setup_content,
        ])
        
        # Configuration status
        is_configured = self._is_ibkr_configured()
        status_text = "✓ Configured - will validate on sync" if is_configured else "⚠️ Not configured - fill in all fields"
        status_color = Colors.SUCCESS if is_configured else Colors.WARNING
        
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("🏦", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("IBKR Flex API Configuration", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("Auto-validate cost basis after sync", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.SM),
                ft.Text(status_text, size=12, color=status_color),
                ft.Container(height=Spacing.LG),
                
                self.account_id_field,
                ft.Container(height=Spacing.SM),
                self.flex_token_field,
                ft.Container(height=Spacing.SM),
                self.query_id_field,
                
                ft.Container(height=Spacing.LG),
                ft.Divider(height=1, color=Colors.BORDER),
                ft.Container(height=Spacing.MD),
                
                # Browser auto-login section
                ft.Text("Browser Auto-Login (Optional)", size=14, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("Credentials stored locally for automatic login during browser verification", size=11, color=Colors.TEXT_TERTIARY),
                ft.Container(height=Spacing.SM),
                
                self.ibkr_username_field,
                ft.Container(height=Spacing.SM),
                self.ibkr_password_field,
                
                ft.Container(height=Spacing.LG),
                ft.Divider(height=1, color=Colors.BORDER),
                ft.Container(height=Spacing.MD),
                
                # EquatePlus auto-login section
                ft.Row([
                    ft.Text("📊", size=18),
                    ft.Container(width=8),
                    ft.Text("EquatePlus Auto-Login", size=14, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ]),
                ft.Text("Credentials for automatic login during sync", size=11, color=Colors.TEXT_TERTIARY),
                ft.Container(height=Spacing.SM),
                
                self.equateplus_username_field,
                ft.Container(height=Spacing.SM),
                self.equateplus_password_field,
                
                ft.Container(height=Spacing.SM),
                ft.Container(
                    content=ft.Row([
                        ft.Text("🔒", size=12),
                        ft.Text("Credentials stored locally on your computer only - never sent to any server", size=11, color=Colors.TEXT_TERTIARY),
                    ], spacing=4),
                    bgcolor=Colors.BG_ELEVATED,
                    padding=8,
                    border_radius=6,
                ),
                
                ft.Container(height=Spacing.LG),
                
                ft.Row([
                    ft.Button(
                        content=ft.Text("Save All Settings", color=Colors.TEXT_PRIMARY),
                        bgcolor=Colors.RED,
                        on_click=on_save_click,
                    ),
                ]),
                
                ft.Container(height=Spacing.LG),
                setup_instructions,
            ]),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    def _build_status_card(self):
        """Build status card"""
        has_sync = bool(self.sync_data)
        has_fmv = bool(self.fmv_lookup)
        
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("🔍", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("Status", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("System health check", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.LG),
                
                self._status_row("Sync Data", "✓ Available" if has_sync else "✗ Not found", has_sync),
                self._status_row("FMV Lookup", f"✓ {len(self.fmv_lookup)} dates" if has_fmv else "✗ Empty", has_fmv),
                self._status_row("Browser", "✓ Playwright ready", True),
            ]),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    def _status_row(self, label: str, status: str, is_ok: bool):
        """Create a status row"""
        return ft.Container(
            content=ft.Row([
                ft.Text(label, size=13, color=Colors.TEXT_SECONDARY, expand=True),
                ft.Text(status, size=13, color=Colors.SUCCESS if is_ok else Colors.ERROR),
            ]),
            padding=ft.padding.symmetric(vertical=Spacing.SM),
            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
        )
    
    def _build_about_card(self):
        """Build about card"""
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("☕", size=32),
                    ft.Container(width=12),
                    ft.Column([
                        ft.Text("ESPPresso", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("Version 1.0.0", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.MD),
                ft.Divider(height=1, color=Colors.BORDER),
                ft.Container(height=Spacing.MD),
                ft.Text(
                    "Calculate accurate FMV-based cost basis for IBM ESPP shares transferred to Interactive Brokers.",
                    size=13,
                    color=Colors.TEXT_SECONDARY,
                ),
            ]),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    # =========================================================================
    # LOGGING
    # =========================================================================
    
    def _log(self, message: str, type: str = "info"):
        """Add log entry with text wrapping and auto-scroll to bottom"""
        # Guard: ensure log_column is initialized
        if not self.log_column:
            return
            
        colors = {
            "success": Colors.SUCCESS,
            "warning": Colors.WARNING,
            "error": Colors.ERROR,
            "info": Colors.TEXT_SECONDARY,
        }
        
        timestamp = datetime.now().strftime("%H:%M:%S")
        
        # Single line entry with wrapping enabled
        entry = ft.Text(
            f"[{timestamp}] {message}",
            size=10,
            color=colors.get(type, Colors.TEXT_SECONDARY),
            selectable=True,
            no_wrap=False,  # Allow text to wrap
        )
        
        self.log_entries.append(entry)
        
        if len(self.log_entries) > 100:
            self.log_entries = self.log_entries[-100:]
        
        self.log_column.controls = self.log_entries
        
        if self.page:
            try:
                self.log_column.update()
                # Force scroll to bottom to show new entry
                self.log_column.scroll_to(offset=-1, duration=0)
            except:
                pass
    
    def _clear_logs(self, e):
        """Clear all logs"""
        self.log_entries = []
        self.log_column.controls = []
        self.log_column.update()


def run_gui(web: bool = False, demo: bool = False):
    """Run the GUI application
    
    Args:
        web: Run as web app in browser
        demo: Start in demo mode with fake data
    """
    import random
    
    app = ESPPApp(demo_mode=demo)
    
    if web:
        port = random.randint(40000, 50000)
        print(f"Launching ESPP Tool GUI in browser...")
        if demo:
            print("🎭 DEMO MODE - Using fake data for demonstration")
        print(f"Open in browser: http://127.0.0.1:{port}")
        
        # Try to open browser (non-blocking)
        try:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{port}")
        except Exception:
            pass
        
        # Use uvicorn to keep server running (ft.app exits on WSL when browser can't open)
        try:
            import uvicorn
            asgi_app = ft.app(target=app.main, export_asgi_app=True)
            uvicorn.run(asgi_app, host="127.0.0.1", port=port, log_level="warning")
        except ImportError:
            # uvicorn not available, fall back to default
            ft.app(target=app.main, port=port, view=ft.AppView.WEB_BROWSER)
    else:
        try:
            ft.app(target=app.main)
        except Exception:
            # Fall back to web mode if desktop fails
            run_gui(web=True, demo=demo)


if __name__ == "__main__":
    import sys
    web_mode = "--web" in sys.argv
    run_gui(web=web_mode)
