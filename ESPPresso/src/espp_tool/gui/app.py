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
                
                # Update sell screen if it exists
                if self.sell_screen and price:
                    self.sell_screen.update_ibm_price(price)
                
                # Refresh sync screen if visible
                if self.current_screen_index == 0 and self.page and self.content_area:
                    self.content_area.content = self._build_sync_screen()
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
                self.content_area.content = self._build_sync_screen()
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
                    self.content_area.content = self._build_sync_screen()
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
        self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
        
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
        self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
        
        # Reset the sell screen
        self.sell_screen = None
        
        self.page.update()
    
    def _build_layout(self):
        """Build the main layout"""
        # Log viewer column
        self.log_column = ft.Column(
            controls=[],
            spacing=2,
            scroll=ft.ScrollMode.AUTO,
            auto_scroll=True,
            expand=True,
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
                expand=True,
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
        
        # Simply set the screen content directly
        # The parent content_area Container already has bgcolor set
        self.content_area.content = screen_content
        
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
            
            # Main content
            ft.Row([
                # Sync card
                self._build_sync_control_card(),
                ft.Container(width=Spacing.LG),
                # Results card
                self._build_sync_results_card(),
            ], expand=True),
        ], expand=True)
    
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
            status_text = "Ready to sync"
            status_color = Colors.TEXT_SECONDARY
        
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
        
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("🔄", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("Sync Control", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("Connect to EquatePlus", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.LG),
                
                # Status area
                ft.Container(
                    content=ft.Column([
                        ft.Text(status_text, size=15, color=status_color),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=Spacing.XL,
                ),
                
                # Info (hide in demo mode)
                ft.Container(
                    content=ft.Column([
                        ft.Row([ft.Text("🔒", size=14), ft.Text("Safe Mode: Read-only access", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                        ft.Row([ft.Text("🌐", size=14), ft.Text("Browser will open for login", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                        ft.Row([ft.Text("⏱️", size=14), ft.Text("5 min timeout for 2FA", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                    ], spacing=8),
                    padding=Spacing.MD,
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                    visible=not self.demo_mode,
                ),
                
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
            ], expand=True),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            expand=True,
        )
    
    def _build_sync_results_card(self):
        """Build the sync results card with pagination - shows IBKR lots when available"""
        
        # Use IBKR lots as source of truth if available, otherwise fall back to EquatePlus
        if self.ibkr_lots_validated:
            return self._build_ibkr_lots_table()
        elif self.sync_data and self.sync_data.calculated_lots:
            return self._build_equateplus_lots_table()
        else:
            return ft.Container()
    
    def _build_ibkr_lots_table(self):
        """Build table showing IBKR lots with validation status and deltas"""
        total_lots = len(self.ibkr_lots_validated)
        page_size = 10
        total_pages = (total_lots + page_size - 1) // page_size
        
        # Initialize pagination state if not exists
        if not hasattr(self, 'history_page'):
            self.history_page = 0
        
        # Calculate current page items
        start_idx = self.history_page * page_size
        end_idx = min(start_idx + page_size, total_lots)
        current_lots = self.ibkr_lots_validated[start_idx:end_idx]
        
        # Build results table - IBKR lots with delta
        rows = []
        for lot in current_lots:
            date_str = lot['date_str']
            qty = lot['quantity']
            ibkr_cost = lot['ibkr_cost']
            ibkr_cost_per_share = lot['ibkr_cost_per_share']
            fmv = lot['fmv']
            correct_cost = lot['correct_cost']
            delta = lot['delta']
            status = lot['status']
            matched = lot['matched']
            
            # Build status widget with delta
            if status == 'ok':
                status_widget = ft.Text("✅ OK", size=10, color=Colors.SUCCESS, width=100)
                status_widget.tooltip = "IBKR cost basis matches FMV - no action needed"
            elif status == 'wrong':
                delta_str = f"+${delta:.2f}" if delta > 0 else f"-${abs(delta):.2f}"
                delta_color = Colors.ERROR if delta > 0 else Colors.WARNING
                correct_value = f"{correct_cost:.2f}"
                
                def make_copy_handler(value):
                    def handler(e):
                        self.page.clipboard = value
                        self._log(f"📋 Copied ${value} to clipboard", "success")
                    return handler
                
                status_widget = ft.Row([
                    ft.Text("❌", size=10),
                    ft.Text(delta_str, size=9, color=delta_color, weight=ft.FontWeight.BOLD),
                    ft.TextButton(
                        content=ft.Text("📋", size=9),
                        on_click=make_copy_handler(correct_value),
                        style=ft.ButtonStyle(padding=2),
                    ),
                ], spacing=2, width=100)
                status_widget.tooltip = f"Wrong cost basis!\nIBKR: ${ibkr_cost:.2f}\nCorrect: ${correct_cost:.2f}\nDelta: {delta_str}\nClick 📋 to copy correct value"
            else:  # no_fmv - non-ESPP shares
                status_widget = ft.Text("— N/A", size=10, color=Colors.TEXT_TERTIARY, width=100)
                status_widget.tooltip = "No EquatePlus FMV for this date\n(Likely non-ESPP: direct purchase, DRIP, or older lot)"
            
            # Show FMV and correct cost only if matched
            fmv_text = f"${fmv:.2f}" if fmv else "—"
            correct_text = f"${correct_cost:.2f}" if correct_cost else "—"
            fmv_color = Colors.TEXT_SECONDARY if matched else Colors.TEXT_TERTIARY
            
            rows.append(
                ft.Container(
                    content=ft.Row([
                        ft.Text(date_str, size=11, color=Colors.TEXT_PRIMARY, width=85),
                        ft.Text(f"{qty:.4f}", size=11, color=Colors.TEXT_SECONDARY, width=55),
                        ft.Text(f"${ibkr_cost:.2f}", size=11, color=Colors.TEXT_SECONDARY, width=75),
                        ft.Text(fmv_text, size=11, color=fmv_color, width=65),
                        ft.Text(correct_text, size=11, color=Colors.SUCCESS if matched else Colors.TEXT_TERTIARY, width=75),
                        status_widget,
                    ]),
                    padding=ft.padding.symmetric(vertical=6, horizontal=10),
                    border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
                    bgcolor=Colors.BG_SURFACE if matched else Colors.BG_DARK,
                )
            )
        
        # Pagination controls
        def on_prev(e):
            if self.history_page > 0:
                self.history_page -= 1
                self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
                self.page.update()
        
        def on_next(e):
            if self.history_page < total_pages - 1:
                self.history_page += 1
                self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
                self.page.update()
        
        pagination = ft.Row([
            ft.TextButton("◀ Prev", disabled=self.history_page == 0, on_click=on_prev),
            ft.Text(f"Page {self.history_page + 1} of {total_pages}", size=12, color=Colors.TEXT_SECONDARY),
            ft.TextButton("Next ▶", disabled=self.history_page >= total_pages - 1, on_click=on_next),
        ], alignment=ft.MainAxisAlignment.CENTER)
        
        # Summary banner
        ok_count = sum(1 for lot in self.ibkr_lots_validated if lot['status'] == 'ok')
        wrong_count = sum(1 for lot in self.ibkr_lots_validated if lot['status'] == 'wrong')
        no_fmv_count = sum(1 for lot in self.ibkr_lots_validated if lot['status'] == 'no_fmv')
        total_delta = sum(lot['delta'] for lot in self.ibkr_lots_validated if lot['delta'] is not None)
        
        if wrong_count > 0:
            delta_str = f"+${total_delta:.2f}" if total_delta > 0 else f"-${abs(total_delta):.2f}"
            banner = ft.Container(
                content=ft.Row([
                    ft.Text("❌", size=16),
                    ft.Text(f"IBKR Validation: {wrong_count} lots need correction", size=12, color=Colors.ERROR),
                    ft.Text(f"• Total Delta: {delta_str}", size=12, color=Colors.ERROR, weight=ft.FontWeight.BOLD),
                    ft.Text(f"• {ok_count} OK", size=12, color=Colors.SUCCESS) if ok_count > 0 else ft.Container(),
                ], spacing=8),
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                padding=ft.padding.all(12),
                border=ft.border.all(1, Colors.ERROR),
            )
        elif ok_count > 0:
            banner = ft.Container(
                content=ft.Row([
                    ft.Text("✅", size=16),
                    ft.Text(f"IBKR Validation: All {ok_count} matched lots have correct cost basis!", size=12, color=Colors.SUCCESS),
                    ft.Text(f"• {no_fmv_count} non-ESPP lots", size=12, color=Colors.TEXT_TERTIARY) if no_fmv_count > 0 else ft.Container(),
                ], spacing=8),
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                padding=ft.padding.all(12),
                border=ft.border.all(1, Colors.SUCCESS),
            )
        else:
            banner = ft.Container()
        
        # Table header for IBKR lots
        header = ft.Container(
            content=ft.Row([
                ft.Text("Date", size=10, color=Colors.TEXT_TERTIARY, width=85),
                ft.Text("Qty", size=10, color=Colors.TEXT_TERTIARY, width=55),
                ft.Text("IBKR Cost", size=10, color=Colors.TEXT_TERTIARY, width=75),
                ft.Text("FMV/Shr", size=10, color=Colors.TEXT_TERTIARY, width=65),
                ft.Text("Correct", size=10, color=Colors.TEXT_TERTIARY, width=75),
                ft.Text("Status", size=10, color=Colors.TEXT_TERTIARY, width=100),
            ]),
            padding=ft.padding.symmetric(vertical=8, horizontal=10),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=ft.border_radius.only(top_left=8, top_right=8),
        )
        
        return ft.Container(
            content=ft.Column([
                banner,
                ft.Container(height=Spacing.SM) if banner.content else ft.Container(),
                ft.Text("IBKR Lots (Source of Truth)", size=14, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Container(height=Spacing.XS),
                header,
                ft.Column(rows, spacing=0),
                ft.Container(height=Spacing.SM),
                pagination,
            ]),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.MD,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    def _build_equateplus_lots_table(self):
        """Build table showing EquatePlus lots (fallback when no IBKR data)"""
        total_lots = len(self.sync_data.calculated_lots)
        page_size = 10
        total_pages = (total_lots + page_size - 1) // page_size
        
        # Initialize pagination state if not exists
        if not hasattr(self, 'history_page'):
            self.history_page = 0
        
        # Calculate current page items
        start_idx = self.history_page * page_size
        end_idx = min(start_idx + page_size, total_lots)
        current_lots = self.sync_data.calculated_lots[start_idx:end_idx]
        
        # Build results table
        rows = []
        for lot in current_lots:
            # Format date as string (acquisition_date is a date object)
            date_str = lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, 'strftime') else str(lot.acquisition_date)
            qty = float(lot.quantity)
            fmv = float(lot.fmv)
            # Cost Basis per share = discounted price (FMV × 0.85)
            cost_per_share = fmv * 0.85
            # Totals
            total_cost = qty * cost_per_share
            total_fmv = qty * fmv
            
            # IBKR validation status with tooltips
            status_text = ft.Text("—", size=10, color=Colors.TEXT_TERTIARY, width=90)
            status_text.tooltip = "Not validated yet"
            ibkr_status_widget = status_text
            
            if date_str in self.ibkr_validation:
                validation = self.ibkr_validation[date_str]
                status = validation['status']
                
                if status == 'ok':
                    ok_text = ft.Text("✅ OK", size=10, color=Colors.SUCCESS, width=90)
                    ok_text.tooltip = "IBKR cost basis matches FMV - no action needed"
                    ibkr_status_widget = ok_text
                elif status == 'wrong':
                    # Create copy button for wrong values with delta
                    correct_value = f"{validation['correct_cost']:.2f}"
                    ibkr_value = f"{validation['ibkr_cost']:.2f}"
                    delta = validation.get('delta', 0)
                    delta_str = f"+${delta:.2f}" if delta > 0 else f"-${abs(delta):.2f}"
                    delta_color = Colors.ERROR if delta > 0 else Colors.WARNING
                    
                    def make_copy_handler(value):
                        def handler(e):
                            self.page.clipboard = value
                            self._log(f"📋 Copied ${value} to clipboard", "success")
                        return handler
                    
                    wrong_row = ft.Row([
                        ft.Text("❌", size=10),
                        ft.Text(delta_str, size=9, color=delta_color, weight=ft.FontWeight.BOLD),
                        ft.TextButton(
                            content=ft.Text(f"📋", size=9),
                            on_click=make_copy_handler(correct_value),
                            style=ft.ButtonStyle(padding=2),
                        ),
                    ], spacing=2, width=110)
                    wrong_row.tooltip = f"Wrong cost basis! Delta: {delta_str}\nIBKR shows: ${ibkr_value}\nShould be: ${correct_value}\nClick 📋 to copy correct value"
                    ibkr_status_widget = wrong_row
                elif status == 'needs_entry':
                    # Show copy button for cost basis entry
                    correct_value = f"{validation['correct_cost']:.2f}"
                    qty_val = validation.get('quantity', 0)
                    fmv_val = validation.get('fmv', 0)
                    
                    def make_copy_handler(value):
                        def handler(e):
                            self.page.clipboard = value
                            self._log(f"📋 Copied ${value} to clipboard", "success")
                        return handler
                    
                    entry_row = ft.Row([
                        ft.Text("📝", size=10),
                        ft.TextButton(
                            content=ft.Text(f"${correct_value}", size=9, color=Colors.TEXT_PRIMARY),
                            on_click=make_copy_handler(correct_value),
                            style=ft.ButtonStyle(padding=2),
                        ),
                    ], spacing=2, width=90)
                    entry_row.tooltip = f"Enter this cost basis in IBKR:\nTotal: ${correct_value}\nQty: {qty_val:.5f} × FMV: ${fmv_val:.2f}\nClick to copy"
                    ibkr_status_widget = entry_row
            
            rows.append(
                ft.Container(
                    content=ft.Row([
                        ft.Text(date_str, size=11, color=Colors.TEXT_PRIMARY, width=80),
                        ft.Text(f"{qty:.2f}", size=11, color=Colors.TEXT_SECONDARY, width=50),
                        ft.Text(f"${cost_per_share:.2f}", size=11, color=Colors.TEXT_SECONDARY, width=65),
                        ft.Text(f"${fmv:.2f}", size=11, color=Colors.TEXT_SECONDARY, width=65),
                        ft.Text(f"${total_fmv:.2f}", size=11, color=Colors.SUCCESS, width=75),
                        ibkr_status_widget,
                    ]),
                    padding=ft.padding.symmetric(vertical=6, horizontal=10),
                    border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
                )
            )
        
        # Pagination controls
        def on_prev(e):
            if self.history_page > 0:
                self.history_page -= 1
                self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
                self.page.update()
        
        def on_next(e):
            if self.history_page < total_pages - 1:
                self.history_page += 1
                self.content_area.content = ft.Column([self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
                self.page.update()
        
        pagination = ft.Row([
            ft.TextButton(
                "◀ Prev",
                disabled=self.history_page == 0,
                on_click=on_prev,
            ),
            ft.Text(
                f"Page {self.history_page + 1} of {total_pages}",
                size=12,
                color=Colors.TEXT_SECONDARY,
            ),
            ft.TextButton(
                "Next ▶",
                disabled=self.history_page >= total_pages - 1,
                on_click=on_next,
            ),
        ], alignment=ft.MainAxisAlignment.CENTER)
        
        # Build IBKR validation summary banner
        ibkr_banner = None
        if self.ibkr_validation_summary:
            summary = self.ibkr_validation_summary
            if summary['wrong'] == 0 and summary.get('missing', 0) == 0:
                ibkr_banner = ft.Container(
                    content=ft.Row([
                        ft.Text("✅", size=16),
                        ft.Text(f"IBKR Validation: All {summary['total']} lots have correct FMV cost basis", 
                               size=12, color=Colors.SUCCESS),
                    ], spacing=8),
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                    padding=ft.padding.all(12),
                    border=ft.border.all(1, Colors.SUCCESS),
                )
            else:
                ibkr_banner = ft.Container(
                    content=ft.Row([
                        ft.Text("📊", size=16),
                        ft.Text(f"IBKR Validation: {summary['ok']}/{summary['total']} correct", 
                               size=12, color=Colors.TEXT_PRIMARY),
                        ft.Text(f"• {summary['wrong']} wrong", size=12, color=Colors.ERROR) if summary['wrong'] > 0 else ft.Container(),
                        ft.Text(f"• {summary.get('missing', 0)} not in IBKR", size=12, color=Colors.WARNING) if summary.get('missing', 0) > 0 else ft.Container(),
                    ], spacing=8),
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                    padding=ft.padding.all(12),
                    border=ft.border.all(1, Colors.WARNING),
                )
        elif self._is_ibkr_configured() and self.sync_data:
            # Show "validating" state
            ibkr_banner = ft.Container(
                content=ft.Row([
                    ft.Text("🔄", size=16),
                    ft.Text("Validating IBKR cost basis...", size=12, color=Colors.TEXT_SECONDARY),
                ], spacing=8),
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                padding=ft.padding.all(12),
            )
        elif not self._is_ibkr_configured() and self.sync_data:
            # Show configure message
            ibkr_banner = ft.Container(
                content=ft.Row([
                    ft.Text("💡", size=16),
                    ft.Text("Configure IBKR in Settings to auto-validate cost basis", 
                           size=12, color=Colors.TEXT_SECONDARY),
                ], spacing=8),
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                padding=ft.padding.all(12),
            )
        
        content = ft.Column([
            # IBKR Validation banner
            ibkr_banner if ibkr_banner else ft.Container(),
            ft.Container(height=Spacing.SM) if ibkr_banner else ft.Container(),
            # Table header
            ft.Container(
                content=ft.Row([
                    ft.Text("Date", size=10, color=Colors.TEXT_TERTIARY, width=80),
                    ft.Text("Qty", size=10, color=Colors.TEXT_TERTIARY, width=50),
                    ft.Text("Cost/Shr", size=10, color=Colors.TEXT_TERTIARY, width=65),
                    ft.Text("FMV/Shr", size=10, color=Colors.TEXT_TERTIARY, width=65),
                    ft.Text("FMV Cost", size=10, color=Colors.TEXT_TERTIARY, width=75),
                    ft.Text("IBKR Status", size=10, color=Colors.TEXT_TERTIARY, width=90),
                ]),
                padding=ft.padding.symmetric(vertical=6, horizontal=10),
                bgcolor=Colors.BG_ELEVATED,
            ),
            # Table rows
            *rows,
            ft.Container(height=Spacing.SM),
            # Pagination
            pagination,
            ft.Text(
                f"Showing {start_idx + 1}-{end_idx} of {total_lots} lots", 
                size=11, 
                color=Colors.TEXT_TERTIARY,
                text_align=ft.TextAlign.CENTER,
            ),
        ], scroll=ft.ScrollMode.AUTO)
        
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("📋", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("Purchase History", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("Your ESPP lots from EquatePlus", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.LG),
                content,
            ], expand=True),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            expand=2,
        )
    
    def _on_sync_click(self, e):
        """Handle sync button click - actually run the sync"""
        import asyncio
        import threading
        
        self._log("🚀 Starting sync process...", "info")
        self._log("📂 Opening browser to EquatePlus login page...", "info")
        self._log("⏳ Please log in with your credentials", "warning")
        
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
                self.content_area.content = ft.Column([new_screen], scroll=ft.ScrollMode.AUTO, expand=True)
                
                # Re-enable button
                sync_button.disabled = False
                sync_button.content = ft.Text("🔄 Start Sync", color=Colors.TEXT_PRIMARY)
                
                # Force full page update
                self.page.update()
                
                # Run IBKR validation if configured
                if self._is_ibkr_configured():
                    self._log("", "info")
                    self._log("🔄 IBKR Flex API configured - validating cost basis...", "info")
                    update_ui()
                    self._run_ibkr_validation()
                else:
                    self._log("", "info")
                    self._log("💡 Configure IBKR in Settings to auto-validate cost basis", "info")
                    self._log("👉 Go to Calculator (Step 2) to calculate cost basis for IBKR", "warning")
                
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
        """Load IBKR settings from persistent storage"""
        import json
        try:
            if self.settings_file.exists():
                with open(self.settings_file, 'r') as f:
                    data = json.load(f)
                    self.ibkr_account_id = data.get('account_id', '')
                    self.ibkr_flex_token = data.get('flex_token', '')
                    self.ibkr_query_id = data.get('query_id', '')
        except Exception:
            self.ibkr_account_id = ""
            self.ibkr_flex_token = ""
            self.ibkr_query_id = ""
    
    def _save_ibkr_settings(self):
        """Save IBKR settings to persistent storage"""
        import json
        try:
            self.settings_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.settings_file, 'w') as f:
                json.dump({
                    'account_id': self.ibkr_account_id,
                    'flex_token': self.ibkr_flex_token,
                    'query_id': self.ibkr_query_id,
                }, f, indent=2)
            return True
        except Exception as ex:
            self._log(f"Failed to save settings: {ex}", "error")
            return False
    
    def _is_ibkr_configured(self) -> bool:
        """Check if IBKR Flex API is fully configured"""
        return bool(self.ibkr_account_id and self.ibkr_flex_token and self.ibkr_query_id)
    
    async def _validate_ibkr_async(self):
        """Validate IBKR cost basis against EquatePlus data using Flex API"""
        from decimal import Decimal
        from ..ibkr_flex import IBKRFlexClient
        import random
        
        self.ibkr_validation = {}
        self.ibkr_validation_summary = None
        
        if not self._is_ibkr_configured():
            return
        
        if not self.sync_data or not self.sync_data.calculated_lots:
            return
        
        # In demo mode, generate fake IBKR validation results
        if self.demo_mode:
            await self._generate_demo_ibkr_validation()
            return
        
        try:
            self._log("🔄 Validating IBKR cost basis...", "info")
            self._log(f"   Query ID: {self.ibkr_query_id}", "info")
            
            # Create Flex client
            client = IBKRFlexClient(token=self.ibkr_flex_token)
            
            # Fetch report (may take up to 60 seconds for IBKR to generate)
            self._log("📤 Requesting IBKR Flex report...", "info")
            self._log("⏳ Waiting for IBKR to generate report (this can take up to 60 sec)...", "info")
            xml_content = await client.get_report(self.ibkr_query_id)
            
            if not xml_content:
                self._log("⚠️ Could not fetch IBKR data - check your Flex API settings", "warning")
                for warning in client.warnings:
                    self._log(f"   {warning}", "warning")
                return
            
            self._log(f"📥 Received {len(xml_content)} bytes from IBKR", "info")
            
            # Save raw XML for debugging
            try:
                from pathlib import Path
                debug_path = Path("data/ibkr_flex_response.xml")
                debug_path.parent.mkdir(exist_ok=True)
                with open(debug_path, 'w') as f:
                    f.write(xml_content)
                self._log(f"   💾 Raw XML saved to: {debug_path}", "info")
            except Exception as save_ex:
                self._log(f"   Could not save XML: {save_ex}", "warning")
            
            # Parse IBKR lots (OpenPositions)
            ibkr_lots = client.parse_lots(xml_content, symbol="IBM")
            self._log(f"   Found {len(ibkr_lots)} IBM lots in Flex report", "info")
            
            # Also try parsing transfers
            ibkr_transfers = client.parse_transfers(xml_content, symbol="IBM", direction="IN")
            self._log(f"   Found {len(ibkr_transfers)} IBM incoming transfers", "info")
            
            # Show debug warnings from parser
            for warning in client.warnings:
                if warning.startswith("DEBUG:"):
                    self._log(f"   {warning}", "info")
                else:
                    self._log(f"   ⚠️ {warning}", "warning")
            
            # Build FMV lookup from EquatePlus (acquisition_date -> FMV per share)
            # Key by YYYYMM (month) since IBKR dates may differ slightly
            fmv_lookup = {}  # YYYYMM -> {'fmv': Decimal, 'quantity': Decimal}
            for lot in self.sync_data.calculated_lots:
                acq_date = lot.acquisition_date
                # Store by YYYYMM for month-based matching (ESPP purchases are monthly)
                month_key = acq_date.strftime("%Y%m") if hasattr(acq_date, 'strftime') else str(acq_date)[:7].replace('-', '')
                fmv_lookup[month_key] = {'fmv': Decimal(str(lot.fmv)), 'quantity': Decimal(str(lot.quantity)), 'date': acq_date}
            
            self._log(f"   Built FMV lookup with {len(fmv_lookup)} months from EquatePlus", "info")
            
            # Sum up EquatePlus totals
            total_eq_shares = sum(Decimal(str(lot.quantity)) for lot in self.sync_data.calculated_lots)
            total_eq_fmv_cost = sum(Decimal(str(lot.quantity)) * Decimal(str(lot.fmv)) for lot in self.sync_data.calculated_lots)
            
            # Process each IBKR lot - this is the SOURCE OF TRUTH for display
            # For each IBKR lot, look up the correct FMV from EquatePlus
            self.ibkr_lots_validated = []  # Clear and rebuild
            total_ibkr_shares = Decimal('0')
            total_ibkr_cost = Decimal('0')
            total_correct_cost = Decimal('0')
            total_delta = Decimal('0')
            matched_count = 0
            unmatched_count = 0
            
            for ibkr_lot in ibkr_lots:
                total_ibkr_shares += ibkr_lot.quantity
                total_ibkr_cost += ibkr_lot.cost_basis
                
                # Try to find matching FMV by month
                acq_date = ibkr_lot.acquisition_date
                month_key = acq_date.strftime("%Y%m") if hasattr(acq_date, 'strftime') else str(acq_date)[:7].replace('-', '')
                date_str = acq_date.strftime("%Y-%m-%d") if hasattr(acq_date, 'strftime') else str(acq_date)
                
                fmv_info = fmv_lookup.get(month_key)
                
                if fmv_info:
                    # Found matching FMV - calculate correct cost
                    correct_cost = ibkr_lot.quantity * fmv_info['fmv']
                    delta = float(ibkr_lot.cost_basis) - float(correct_cost)
                    total_correct_cost += correct_cost
                    total_delta += Decimal(str(delta))
                    matched_count += 1
                    
                    # Determine status
                    if abs(delta) < 1.0:
                        status = 'ok'
                    else:
                        status = 'wrong'
                    
                    self.ibkr_lots_validated.append({
                        'date': acq_date,
                        'date_str': date_str,
                        'quantity': float(ibkr_lot.quantity),
                        'ibkr_cost': float(ibkr_lot.cost_basis),
                        'ibkr_cost_per_share': float(ibkr_lot.cost_per_share),
                        'fmv': float(fmv_info['fmv']),
                        'correct_cost': float(correct_cost),
                        'delta': delta,
                        'status': status,
                        'matched': True,
                    })
                else:
                    # No matching FMV - likely non-ESPP shares (DRIP, direct purchase, older)
                    unmatched_count += 1
                    self.ibkr_lots_validated.append({
                        'date': acq_date,
                        'date_str': date_str,
                        'quantity': float(ibkr_lot.quantity),
                        'ibkr_cost': float(ibkr_lot.cost_basis),
                        'ibkr_cost_per_share': float(ibkr_lot.cost_per_share),
                        'fmv': None,  # No FMV available
                        'correct_cost': None,
                        'delta': None,
                        'status': 'no_fmv',
                        'matched': False,
                    })
            
            # Sort by date descending (newest first)
            self.ibkr_lots_validated.sort(key=lambda x: x['date'], reverse=True)
            
            self._log(f"📊 IBKR: {total_ibkr_shares:.4f} shares, ${total_ibkr_cost:.2f} total cost basis", "info")
            self._log(f"📊 EquatePlus: {total_eq_shares:.5f} shares, ${total_eq_fmv_cost:.2f} expected FMV cost", "info")
            self._log(f"📊 Matched {matched_count} IBKR lots to EquatePlus FMV", "info")
            
            if unmatched_count > 0:
                self._log(f"ℹ️ {unmatched_count} IBKR lots have no matching EquatePlus FMV (non-ESPP shares)", "warning")
            
            # Count statuses
            ok_count = sum(1 for lot in self.ibkr_lots_validated if lot['status'] == 'ok')
            wrong_count = sum(1 for lot in self.ibkr_lots_validated if lot['status'] == 'wrong')
            
            self._log("", "info")
            if wrong_count > 0:
                self._log(f"❌ COST BASIS ISSUES FOUND in {wrong_count} lots!", "error")
                self._log(f"   Total delta: ${float(total_delta):.2f}", "error")
                if total_delta > 0:
                    self._log(f"   ⚠️ IBKR cost is ${float(total_delta):.2f} HIGHER than FMV - you're OVERPAYING taxes!", "warning")
                else:
                    self._log(f"   ⚠️ IBKR cost is ${abs(float(total_delta)):.2f} LOWER than FMV - potential tax issue", "warning")
            elif ok_count > 0:
                self._log(f"✅ All {ok_count} matched lots have correct cost basis!", "success")
            
            # Also populate ibkr_validation dict for backward compatibility with existing UI
            self.ibkr_validation = {}
            for lot in self.ibkr_lots_validated:
                if lot['matched']:
                    self.ibkr_validation[lot['date_str']] = {
                        'status': lot['status'],
                        'ibkr_cost': lot['ibkr_cost'],
                        'correct_cost': lot['correct_cost'],
                        'quantity': lot['quantity'],
                        'fmv': lot['fmv'],
                        'delta': lot['delta'],
                    }
            
            needs_entry_count = 0  # Not applicable in new model
            
            # Store summary
            cost_diff = float(total_eq_fmv_cost) - float(total_ibkr_cost)
            cost_diff_pct = (cost_diff / float(total_eq_fmv_cost) * 100) if total_eq_fmv_cost > 0 else 0
            
            self.ibkr_validation_summary = {
                'total': len(self.sync_data.calculated_lots),
                'ok': ok_count,
                'wrong': wrong_count,
                'missing': 0,
                'needs_entry': needs_entry_count,
                'ibkr_total_shares': float(total_ibkr_shares),
                'ibkr_total_cost': float(total_ibkr_cost),
                'eq_total_shares': float(total_eq_shares),
                'eq_total_fmv_cost': float(total_eq_fmv_cost),
                'cost_difference': cost_diff,
                'cost_difference_pct': cost_diff_pct,
                'total_delta': float(total_delta),
                'matched_lots': len(matched_lots),
                'unmatched_lots': len(unmatched_lots),
            }
            
            if wrong_count > 0:
                self._log(f"📋 {wrong_count} lots have WRONG cost basis - click to see delta and copy correct FMV", "warning")
            elif needs_entry_count > 0:
                self._log(f"📋 {needs_entry_count} lots need cost basis verification in IBKR", "info")
            elif ok_count > 0:
                self._log(f"✅ All {ok_count} lots have correct cost basis!", "success")
            
        except Exception as ex:
            self._log(f"⚠️ IBKR validation error: {ex}", "warning")
            import traceback
            traceback.print_exc()
    
    async def _generate_demo_ibkr_validation(self):
        """Generate fake IBKR validation results for demo mode"""
        import asyncio
        import random
        
        self._log("🎭 Demo mode: Generating fake IBKR validation...", "info")
        
        # Simulate API delay
        await asyncio.sleep(1.5)
        
        ok_count = 0
        wrong_count = 0
        missing_count = 0
        
        for i, lot in enumerate(self.sync_data.calculated_lots):
            date_str = lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, 'strftime') else str(lot.acquisition_date)
            
            # Calculate correct FMV cost basis
            correct_cost = float(lot.quantity) * float(lot.fmv)
            
            # Demo: Randomly assign status (60% ok, 25% wrong, 15% missing)
            rand = random.random()
            
            if rand < 0.60:  # 60% OK
                self.ibkr_validation[date_str] = {
                    'status': 'ok',
                    'ibkr_cost': correct_cost,
                    'correct_cost': correct_cost,
                }
                ok_count += 1
            elif rand < 0.85:  # 25% Wrong (showing purchase price instead of FMV)
                # Simulate wrong cost basis (using purchase price instead of FMV)
                wrong_cost = float(lot.quantity) * float(lot.fmv) * 0.85  # Purchase price
                self.ibkr_validation[date_str] = {
                    'status': 'wrong',
                    'ibkr_cost': wrong_cost,
                    'correct_cost': correct_cost,
                }
                wrong_count += 1
            else:  # 15% Missing
                self.ibkr_validation[date_str] = {
                    'status': 'missing',
                    'ibkr_cost': 0,
                    'correct_cost': correct_cost,
                }
                missing_count += 1
        
        # Store summary
        total = ok_count + wrong_count + missing_count
        self.ibkr_validation_summary = {
            'total': total,
            'ok': ok_count,
            'wrong': wrong_count,
            'missing': missing_count,
        }
        
        # Log results
        self._log(f"🎭 Demo IBKR Validation: {ok_count}/{total} correct, {wrong_count} wrong, {missing_count} not in IBKR", "warning")
    
    def _run_ibkr_validation(self):
        """Run IBKR validation in background (wrapper for async method)"""
        import asyncio
        import threading
        
        def run_validation():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self._validate_ibkr_async())
            except Exception as ex:
                import traceback
                self._log(f"❌ IBKR validation error: {str(ex)}", "error")
                traceback.print_exc()
            finally:
                loop.close()
            
            # Refresh the sync screen to show validation results
            try:
                new_screen = self._build_sync_screen()
                self.content_area.content = ft.Column([new_screen], scroll=ft.ScrollMode.AUTO, expand=True)
                self.page.update()
            except Exception as ui_ex:
                self._log(f"❌ UI refresh error: {str(ui_ex)}", "error")
        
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
            self.content_area.content = ft.Column([self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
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
        self.content_area.content = ft.Column([self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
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
        self.content_area.content = ft.Column([self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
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
            self.content_area.content = ft.Column([self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO, expand=True)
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
        
        def on_save_click(e):
            # Read values from fields
            self.ibkr_account_id = self.account_id_field.value or ""
            self.ibkr_flex_token = self.flex_token_field.value or ""
            self.ibkr_query_id = self.query_id_field.value or ""
            
            # Save to file
            if self._save_ibkr_settings():
                self._log("✓ IBKR settings saved successfully!", "success")
                # Update status indicator
                if self._is_ibkr_configured():
                    self._log("✓ IBKR Flex API fully configured - will validate on next sync", "success")
            else:
                self._log("Failed to save settings", "error")
        
        # Setup instructions - collapsible section
        setup_content = ft.Container(
            content=ft.Column([
                ft.Text("Step 1: Login to IBKR", weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("Go to portal.interactivebrokers.com", size=12, color=Colors.TEXT_SECONDARY),
                ft.Container(height=8),
                
                ft.Text("Step 2: Navigate to Flex Queries", weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("Performance & Reports → Flex Queries", size=12, color=Colors.TEXT_SECONDARY),
                ft.Container(height=8),
                
                ft.Text("Step 3: Create a Flex Query", weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("• Click 'Create' or '+' button", size=12, color=Colors.TEXT_SECONDARY),
                ft.Text("• Name: 'Cost Basis Report'", size=12, color=Colors.TEXT_SECONDARY),
                ft.Text("• Section: Trades → Select 'Open Positions'", size=12, color=Colors.TEXT_SECONDARY),
                ft.Text("• Fields: Symbol, Quantity, Cost Basis, Date Acquired", size=12, color=Colors.TEXT_SECONDARY),
                ft.Text("• Save and note the Query ID", size=12, color=Colors.TEXT_SECONDARY),
                ft.Container(height=8),
                
                ft.Text("Step 4: Generate Flex Token", weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("• Click gear icon → 'Configure Flex Web Service'", size=12, color=Colors.TEXT_SECONDARY),
                ft.Text("• Toggle 'Enable' to ON", size=12, color=Colors.TEXT_SECONDARY),
                ft.Text("• Click 'Generate Token'", size=12, color=Colors.TEXT_SECONDARY),
                ft.Text("• Copy the token (shown only once!)", size=12, color=Colors.TEXT_SECONDARY),
                ft.Container(height=8),
                
                ft.Text("Step 5: Enter credentials above", weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text("Paste Account ID, Token, and Query ID, then click Save", size=12, color=Colors.TEXT_SECONDARY),
            ], spacing=2),
            padding=ft.padding.all(12),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            visible=False,
        )
        
        def toggle_setup(e):
            setup_content.visible = not setup_content.visible
            e.control.content.value = "▼ Hide setup guide" if setup_content.visible else "▶ How to get Flex Token & Query ID"
            self.page.update()
        
        setup_instructions = ft.Column([
            ft.TextButton(
                content=ft.Text("▶ How to get Flex Token & Query ID", color=Colors.TEXT_SECONDARY),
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
                
                ft.Row([
                    ft.Button(
                        content=ft.Text("Save", color=Colors.TEXT_PRIMARY),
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
        """Add log entry with text wrapping"""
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
