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
        price = ticker.fast_info.get("lastPrice")
        if price and price > 0:
            return float(price), "Live"
        # Fallback to history if fast_info fails
        hist = ticker.history(period="1d")
        if not hist.empty:
            return float(hist["Close"].iloc[-1]), "Live"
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

        # When True, auto-expand the Setup Guide on next Settings screen build
        self._auto_expand_setup_guide = False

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
        self.ibkr_validation = (
            {}
        )  # date_str -> {'status': 'ok'|'wrong'|'missing', 'ibkr_cost': float, 'correct_cost': float}
        self.ibkr_validation_summary = (
            None  # {'total': int, 'ok': int, 'wrong': int, 'missing': int}
        )
        self.ibkr_lots_validated = (
            []
        )  # List of IBKR lots with validation info (source of truth for display)

        self.expanded_lot_dates = set()  # Dates currently expanded in parent-child view

        # Log level setting: 0=DEBUG, 1=INFO, 2=WARNING, 3=ERROR
        # Default to INFO (hides DEBUG messages)
        self.log_level = 1
        self.log_level_names = ["DEBUG", "INFO", "WARNING", "ERROR"]

        # Update lock to prevent race conditions during UI updates
        self._update_lock = False

        # Load saved data
        self._load_calc2_data()
        self._load_ibkr_settings()

    def _safe_update(self):
        """
        Safely update the page, handling Flet's internal race conditions.

        This wraps page.update() in a try/except to handle the
        'dictionary changed size during iteration' error that can occur
        when lifecycle events fire during UI updates.
        """
        if self._update_lock:
            return  # Skip if already updating

        try:
            self._update_lock = True
            if self.page:
                self.page.update()  # Call the actual Flet update
        except RuntimeError as e:
            # Handle Flet's internal race condition gracefully
            if "dictionary changed size during iteration" in str(e):
                # This is a known Flet bug - ignore and retry on next update
                pass
            else:
                raise
        finally:
            self._update_lock = False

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
        if (
            self.sync_data
            and self.sync_data.calculated_lots
            and self._is_ibkr_configured()
        ):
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
                        self._log(
                            "✓ IBKR configured! Click 'Start Sync' to begin", "success"
                        )

                # Update sell screen if it exists
                if self.sell_screen and price:
                    self.sell_screen.update_ibm_price(price)

                # Refresh sync screen if visible
                if self.current_screen_index == 0 and self.page and self.content_area:
                    self.content_area.content = ft.Column(
                        [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO
                    )
                    self._safe_update()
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
                self.content_area.content = ft.Column(
                    [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO
                )
                self._safe_update()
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
            input_filter=ft.InputFilter(
                allow=True, regex_string=r"[0-9\.]", replacement_string=""
            ),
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
                    self.content_area.content = ft.Column(
                        [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO
                    )
                    self._safe_update()
            except ValueError:
                pass

        def on_cancel(e):
            self.page.close(dialog)

        dialog = ft.AlertDialog(
            title=ft.Text("Enter IBM Price Manually", size=16),
            content=ft.Column(
                [
                    ft.Text(
                        "Enter the current IBM stock price:",
                        size=13,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    price_field,
                ],
                tight=True,
                spacing=12,
            ),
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
                        date_key = (
                            lot.acquisition_date.strftime("%Y-%m-%d")
                            if hasattr(lot.acquisition_date, "strftime")
                            else str(lot.acquisition_date)
                        )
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

        self._log(
            f"✓ Loaded {len(self.sync_data.calculated_lots)} demo lots", "success"
        )
        self._log("🎭 DEMO MODE ACTIVE - Data is fake!", "warning")

        # Update page title
        self.page.title = "🎭 DEMO MODE - ESPPresso ☕"

        # Refresh the sync screen
        self.content_area.content = ft.Column(
            [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO
        )

        # Reset the sell screen so it reloads with demo data
        self.sell_screen = None

        self._safe_update()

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
            self._log(
                f"✓ Loaded {len(self.sync_data.calculated_lots)} real lots", "success"
            )
        else:
            self._log("No sync data found - sync from EquatePlus to load", "info")

        # Refresh the sync screen
        self.content_area.content = ft.Column(
            [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO
        )

        # Reset the sell screen
        self.sell_screen = None

        self._safe_update()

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

        return ft.Column(
            [
                # Main content row - aligned to top
                ft.Row(
                    [
                        # Left: Navigation rail
                        ft.Container(
                            content=ft.Column(
                                [
                                    # Logo section
                                    ft.Container(
                                        content=ft.Row(
                                            [
                                                ft.Text("☕", size=28),
                                                ft.Container(width=8),
                                                ft.Column(
                                                    [
                                                        ft.Text(
                                                            "ESPPresso",
                                                            size=18,
                                                            weight=ft.FontWeight.BOLD,
                                                            color=Colors.TEXT_PRIMARY,
                                                        ),
                                                        ft.Text(
                                                            "ESPP Tool & Espresso",
                                                            size=11,
                                                            color=Colors.TEXT_TERTIARY,
                                                        ),
                                                    ],
                                                    spacing=0,
                                                ),
                                            ]
                                        ),
                                        padding=Spacing.LG,
                                        border=ft.border.only(
                                            bottom=ft.BorderSide(1, Colors.BORDER)
                                        ),
                                    ),
                                    # Nav items
                                    ft.Container(
                                        content=self.nav_column,
                                        padding=Spacing.MD,
                                        expand=True,
                                    ),
                                    # Version
                                    ft.Container(
                                        content=ft.Text(
                                            "v1.2.0",
                                            size=11,
                                            color=Colors.TEXT_TERTIARY,
                                        ),
                                        padding=Spacing.MD,
                                    ),
                                ],
                                spacing=0,
                                expand=True,
                            ),
                            width=220,
                            bgcolor=Colors.BG_SURFACE,
                            border=ft.border.only(
                                right=ft.BorderSide(1, Colors.BORDER)
                            ),
                        ),
                        # Center: Content area
                        self.content_area,
                        # Right: Log viewer - full height, top aligned
                        ft.Container(
                            content=ft.Column(
                                [
                                    # Header row
                                    ft.Container(
                                        content=ft.Row(
                                            [
                                                ft.Text(
                                                    "📜 Activity Log",
                                                    size=12,
                                                    weight=ft.FontWeight.W_600,
                                                    color=Colors.TEXT_SECONDARY,
                                                ),
                                                ft.Container(expand=True),
                                                ft.TextButton(
                                                    "Clear", on_click=self._clear_logs
                                                ),
                                            ]
                                        ),
                                        padding=ft.padding.only(bottom=4),
                                    ),
                                    # Log content - takes all remaining space
                                    ft.Container(
                                        content=self.log_column,
                                        expand=True,
                                        padding=8,
                                    ),
                                ],
                                spacing=0,
                                expand=True,
                            ),
                            width=520,
                            padding=8,
                            bgcolor=Colors.BG_DARK,  # Entire panel is dark/black
                            border=ft.border.only(left=ft.BorderSide(1, Colors.BORDER)),
                        ),
                    ],
                    expand=True,
                    spacing=0,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                # Footer
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Text(
                                "🔴 For Red Hat Users",
                                size=11,
                                color=Colors.TEXT_TERTIARY,
                            ),
                            ft.Container(expand=True),
                            ft.Column(
                                [
                                    ft.Text(
                                        "Build & Design by Asaf Alfandary",
                                        size=11,
                                        color=Colors.TEXT_TERTIARY,
                                        italic=True,
                                    ),
                                    ft.Row(
                                        [
                                            ft.Text(
                                                "Contribute: ",
                                                size=9,
                                                color=Colors.TEXT_SECONDARY,
                                            ),
                                            ft.TextButton(
                                                content=ft.Text(
                                                    "gitlab.cee.redhat.com/aalfanda/ESPPresso",
                                                    size=9,
                                                    color=Colors.TEXT_SECONDARY,
                                                ),
                                                url="https://gitlab.cee.redhat.com/aalfanda/ESPPresso",
                                                style=ft.ButtonStyle(padding=0),
                                            ),
                                        ],
                                        spacing=0,
                                    ),
                                ],
                                spacing=2,
                                horizontal_alignment=ft.CrossAxisAlignment.END,
                            ),
                        ]
                    ),
                    padding=ft.padding.symmetric(
                        horizontal=Spacing.LG, vertical=Spacing.SM
                    ),
                    bgcolor=Colors.BG_SURFACE,
                    border=ft.border.only(top=ft.BorderSide(1, Colors.BORDER)),
                ),
            ],
            spacing=0,
            expand=True,
        )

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
            content=ft.Row(
                [
                    ft.Text(icon, size=20),
                    ft.Container(width=8),
                    ft.Column(
                        [
                            ft.Text(
                                title,
                                size=15,
                                weight=(
                                    ft.FontWeight.W_600
                                    if is_selected
                                    else ft.FontWeight.NORMAL
                                ),
                                color=(
                                    Colors.TEXT_PRIMARY
                                    if is_selected
                                    else Colors.TEXT_SECONDARY
                                ),
                            ),
                            ft.Text(subtitle, size=11, color=Colors.TEXT_TERTIARY),
                        ],
                        spacing=0,
                        expand=True,
                    ),
                    ft.Container(
                        width=4,
                        height=36,
                        bgcolor=Colors.RED if is_selected else "transparent",
                        border_radius=2,
                    ),
                ]
            ),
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
        self.content_area.content = ft.Column(
            [screen_content], scroll=ft.ScrollMode.AUTO
        )

        screen_names = ["Sync", "Calculator", "Sell", "Settings"]
        self._log(f"Switched to {screen_names[index]}", "info")

        self._safe_update()

    def _navigate_to_setup_guide(self):
        """Navigate to Settings and auto-expand the Setup Guide."""
        self._auto_expand_setup_guide = True
        self.current_screen_index = 3
        self.nav_column.controls = self._build_nav_items()
        screen_content = self._build_settings_screen()
        self.content_area.content = ft.Column(
            [screen_content], scroll=ft.ScrollMode.AUTO
        )
        self._safe_update()

    # =========================================================================
    # SYNC SCREEN
    # =========================================================================

    def _calculate_earnings(self, year=None):
        """Calculate all earnings metrics from calculated_lots, optionally filtered by year."""
        result = {
            "purchases": 0, "total_shares": 0.0, "total_paid": 0.0,
            "total_fmv": 0.0, "market_value": 0.0, "total_gain": 0.0,
            "discount_benefit": 0.0, "capital_gain": 0.0,
            "ytd_gain": 0.0, "est_tax": 0.0, "return_pct": 0.0,
            "has_data": False,
        }
        if not self.sync_data or not self.sync_data.calculated_lots:
            return result

        lots = self.sync_data.calculated_lots
        if year is not None:
            lots = [l for l in lots if hasattr(l.acquisition_date, "year") and l.acquisition_date.year == year]

        if not lots:
            return result

        result["has_data"] = True
        result["purchases"] = len(lots)

        for lot in lots:
            qty = float(lot.quantity)
            fmv = float(lot.fmv)
            purchase_price = float(lot.purchase_price)
            discount_amt = float(lot.discount_amount)

            result["total_shares"] += qty
            result["total_paid"] += purchase_price * qty
            result["total_fmv"] += fmv * qty
            result["discount_benefit"] += discount_amt * qty

        current_price = self._get_current_ibm_price()
        if current_price and result["total_shares"] > 0:
            result["market_value"] = result["total_shares"] * current_price

        result["total_gain"] = result["market_value"] - result["total_paid"]
        result["capital_gain"] = result["market_value"] - result["total_fmv"]

        if result["total_paid"] > 0:
            result["return_pct"] = (result["total_gain"] / result["total_paid"]) * 100

        cap_gains_rate = 0.25
        if result["capital_gain"] > 0:
            result["est_tax"] = result["capital_gain"] * cap_gains_rate

        # YTD (always current year, regardless of filter)
        from datetime import datetime as dt
        current_year = dt.now().year
        ytd_lots = [l for l in self.sync_data.calculated_lots if hasattr(l.acquisition_date, "year") and l.acquisition_date.year == current_year]
        if ytd_lots and current_price:
            ytd_shares = sum(float(l.quantity) for l in ytd_lots)
            ytd_paid = sum(float(l.purchase_price) * float(l.quantity) for l in ytd_lots)
            ytd_market = ytd_shares * current_price
            result["ytd_gain"] = ytd_market - ytd_paid

        return result

    def _build_earnings_summary(self):
        """Build earnings summary with year selector and 2 rows of stat cards."""
        if not hasattr(self, "earnings_year_filter"):
            self.earnings_year_filter = None

        available_years = set()
        if self.sync_data and self.sync_data.calculated_lots:
            for lot in self.sync_data.calculated_lots:
                if hasattr(lot.acquisition_date, "year"):
                    available_years.add(lot.acquisition_date.year)
        year_options = sorted(available_years, reverse=True)

        e = self._calculate_earnings(year=self.earnings_year_filter)

        def fmt_dollar(v):
            if abs(v) >= 1000:
                return f"${v:,.0f}"
            return f"${v:,.2f}"

        def fmt_gain(v):
            sign = "+" if v >= 0 else ""
            if abs(v) >= 1000:
                return f"{sign}${v:,.0f}"
            return f"{sign}${v:,.2f}"

        gain_color = Colors.SUCCESS if e["total_gain"] >= 0 else Colors.RED
        cap_color = Colors.SUCCESS if e["capital_gain"] >= 0 else Colors.RED
        ytd_color = Colors.SUCCESS if e["ytd_gain"] >= 0 else Colors.RED
        return_str = f"+{e['return_pct']:.1f}%" if e["return_pct"] >= 0 else f"{e['return_pct']:.1f}%"

        def on_year_change(ev):
            val = ev.control.value
            self.earnings_year_filter = None if val == "all" else int(val)
            self.content_area.content = ft.Column(
                [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO
            )
            self._safe_update()

        dropdown_items = [ft.dropdown.Option(key="all", text="All Time")]
        for y in year_options:
            dropdown_items.append(ft.dropdown.Option(key=str(y), text=str(y)))

        year_selector = ft.Dropdown(
            options=dropdown_items,
            value="all" if self.earnings_year_filter is None else str(self.earnings_year_filter),
            width=120,
            height=36,
            text_size=12,
            content_padding=ft.padding.symmetric(horizontal=8, vertical=4),
            border_color=Colors.BORDER,
            bgcolor=Colors.BG_SURFACE,
            color=Colors.TEXT_PRIMARY,
        )
        year_selector.on_select = on_year_change

        filter_label = "All Time" if self.earnings_year_filter is None else str(self.earnings_year_filter)

        # Last sync info
        last_sync = "Never"
        if self.sync_data:
            ts = getattr(self.sync_data, "sync_timestamp", None)
            if ts:
                if hasattr(ts, "strftime"):
                    last_sync = ts.strftime("%Y-%m-%d %H:%M")
                elif isinstance(ts, str):
                    last_sync = ts[:16].replace("T", " ")
                else:
                    last_sync = str(ts)[:16]
            else:
                last_sync = datetime.now().strftime("%Y-%m-%d %H:%M")

        total_purchases_all = len(self.sync_data.calculated_lots) if self.sync_data else 0

        if not e["has_data"]:
            return ft.Column([
                ft.Row([
                    ft.Text("📊 Earnings", size=14, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Container(expand=True),
                    year_selector,
                ]),
                ft.Container(height=Spacing.SM),
                ft.Text("No data available for selected period", size=12, color=Colors.TEXT_TERTIARY),
                ft.Container(height=Spacing.SM),
                ft.Text(f"📋 {total_purchases_all} purchases  •  🕐 Last sync: {last_sync}", size=10, color=Colors.TEXT_TERTIARY),
            ])

        row1 = ft.Row(
            [
                self._stat_card(f"{e['total_shares']:.2f}", "Total Shares", "📈", Colors.SUCCESS),
                self._stat_card(fmt_dollar(e["total_paid"]), "Total Paid", "💸", Colors.WARNING),
                self._stat_card(fmt_dollar(e["market_value"]), "Market Value", "💰", Colors.INFO),
                self._stat_card_colored(
                    fmt_gain(e["total_gain"]),
                    f"Total Gain ({return_str})",
                    "🚀",
                    gain_color,
                ),
            ],
            spacing=10,
            wrap=True,
        )

        row2 = ft.Row(
            [
                self._stat_card(
                    fmt_dollar(e["discount_benefit"]),
                    "Discount Benefit",
                    "🏷️",
                    Colors.WARNING,
                ),
                self._stat_card_colored(
                    fmt_gain(e["capital_gain"]),
                    "Capital Gain",
                    "📊",
                    cap_color,
                ),
                self._stat_card_colored(
                    fmt_gain(e["ytd_gain"]),
                    "YTD Earnings",
                    "📅",
                    ytd_color,
                ),
                self._stat_card(
                    fmt_dollar(e["est_tax"]) if e["est_tax"] > 0 else "—",
                    "Est. Tax (25%)",
                    "🏛️",
                    Colors.RED,
                ),
            ],
            spacing=10,
            wrap=True,
        )

        return ft.Column([
            ft.Row([
                ft.Text("📊 Earnings", size=14, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Container(expand=True),
                year_selector,
            ]),
            ft.Container(height=Spacing.SM),
            row1,
            ft.Container(height=Spacing.SM),
            row2,
            ft.Container(height=Spacing.SM),
            ft.Text(
                f"📋 {e['purchases']} purchases ({filter_label})  •  🕐 Last sync: {last_sync}  •  Discount taxed at payroll  •  Capital gains taxed at 25%",
                size=10,
                color=Colors.TEXT_TERTIARY,
            ),
        ])

    def _build_sync_screen(self):
        """Build the sync screen"""

        # Demo mode indicator
        mode_badge = ft.Container(
            content=ft.Text(
                "READ-ONLY",
                size=11,
                color=Colors.TEXT_PRIMARY,
                weight=ft.FontWeight.W_600,
            ),
            bgcolor=Colors.SUCCESS,
            padding=ft.padding.symmetric(horizontal=8, vertical=4),
            border_radius=4,
        )

        if self.demo_mode:
            mode_badge = ft.Container(
                content=ft.Row(
                    [
                        ft.Text("🎭", size=14),
                        ft.Text(
                            "DEMO MODE",
                            size=11,
                            color=Colors.TEXT_PRIMARY,
                            weight=ft.FontWeight.W_600,
                        ),
                    ],
                    spacing=4,
                ),
                bgcolor=Colors.WARNING,
                padding=ft.padding.symmetric(horizontal=8, vertical=4),
                border_radius=4,
            )

        # Build Purchase History section explicitly before returning
        purchase_history = self._build_sync_results_card()
        print(
            f"[DEBUG] _build_sync_screen: Purchase History type = {type(purchase_history)}"
        )

        return ft.Column(
            [
                # Header with IBM price
                ft.Row(
                    [
                        ft.Column(
                            [
                                ft.Text(
                                    "📊 Sync from EquatePlus",
                                    size=24,
                                    weight=ft.FontWeight.BOLD,
                                    color=Colors.TEXT_PRIMARY,
                                ),
                                ft.Text(
                                    "Extract your ESPP purchase history",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                            ],
                            spacing=4,
                        ),
                        ft.Container(expand=True),
                        # IBM Price display
                        self._build_ibm_price_widget(),
                        ft.Container(width=12),
                        mode_badge,
                    ]
                ),
                ft.Container(height=Spacing.LG),
                # Earnings summary with year selector
                self._build_earnings_summary(),
                ft.Container(height=Spacing.LG),
                # Sync Control on top
                self._build_sync_control_card(),
                ft.Container(height=Spacing.LG),
                # Purchase History below
                purchase_history,
            ],
            spacing=0,
        )  # No expand=True - let content flow naturally in scrollable area

    def _build_ibm_price_widget(self):
        """Build IBM price display with refresh and manual input"""
        current_price = self._get_current_ibm_price()
        price_text = f"${current_price:.2f}" if current_price else "—"
        status_color = (
            Colors.SUCCESS
            if self.ibm_price_status == "Live"
            else (
                Colors.WARNING
                if self.ibm_price_status == "Manual"
                else Colors.TEXT_TERTIARY
            )
        )

        return ft.Container(
            content=ft.Row(
                [
                    ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Text(
                                        "IBM",
                                        size=11,
                                        color=Colors.TEXT_TERTIARY,
                                        weight=ft.FontWeight.W_600,
                                    ),
                                    ft.Text("●", size=8, color=status_color),
                                ],
                                spacing=4,
                            ),
                            ft.Text(
                                price_text,
                                size=18,
                                weight=ft.FontWeight.BOLD,
                                color=Colors.TEXT_PRIMARY,
                            ),
                        ],
                        spacing=0,
                        horizontal_alignment=ft.CrossAxisAlignment.END,
                    ),
                    ft.Container(width=8),
                    ft.Column(
                        [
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
                        ],
                        spacing=0,
                    ),
                ],
                spacing=0,
            ),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            padding=ft.padding.symmetric(horizontal=12, vertical=6),
            border=ft.border.all(1, Colors.BORDER),
        )

    def _stat_card_colored(self, value: str, label: str, icon: str, value_color: str):
        """Create a statistics card with custom value color"""
        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(icon, size=24),
                            ft.Container(expand=True),
                            ft.Text("●", color=value_color, size=8),
                        ]
                    ),
                    ft.Container(height=6),
                    ft.Text(
                        value, size=22, weight=ft.FontWeight.BOLD, color=value_color
                    ),
                    ft.Text(label, size=11, color=Colors.TEXT_SECONDARY),
                ],
                spacing=2,
            ),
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
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(icon, size=24),
                            ft.Container(expand=True),
                            ft.Text("●", color=color, size=8),
                        ]
                    ),
                    ft.Container(height=6),
                    ft.Text(
                        value,
                        size=22,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(label, size=11, color=Colors.TEXT_SECONDARY),
                ],
                spacing=2,
            ),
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
            content=ft.Column(
                [
                    ft.Text(
                        "⚠️ IBKR Setup Required Before First Sync",
                        size=13,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.ERROR,
                    ),
                    ft.Container(height=4),
                    ft.Text(
                        "You must first configure the IBKR Flex API in your IBKR portal. "
                        "This is crucial - without it, ESPPresso cannot extract your data.",
                        size=11,
                        color=Colors.WARNING,
                    ),
                    ft.Container(height=8),
                    ft.Row(
                        [
                            ft.Text("1️⃣", size=14),
                            ft.Text(
                                "Set up a Flex Query in your IBKR portal first "
                                "(follow the Setup Guide in Settings)",
                                size=11,
                                color=Colors.TEXT_SECONDARY,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            ft.Text("2️⃣", size=14),
                            ft.Text(
                                "Go to Settings and enter your Account ID, Flex Token, and Query ID",
                                size=11,
                                color=Colors.TEXT_SECONDARY,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            ft.Text("3️⃣", size=14),
                            ft.Text(
                                "(Optional) Add IBKR and EquatePlus username and password",
                                size=11,
                                color=Colors.TEXT_TERTIARY,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            ft.Text("4️⃣", size=14),
                            ft.Text(
                                "Come back here and click Start Sync",
                                size=11,
                                color=Colors.TEXT_SECONDARY,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Container(height=4),
                    ft.Text(
                        "Go to Settings now to see the full Setup Guide with screenshots.",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                        italic=True,
                    ),
                ],
                spacing=6,
            ),
            padding=Spacing.MD,
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            border=ft.border.all(1, Colors.ERROR),
            visible=not self.sync_data and not self.demo_mode and not ibkr_configured,
        )

        # Build step-by-step instructions (show when IBKR is configured)
        steps_instructions = ft.Container(
            content=ft.Column(
                [
                    ft.Text(
                        "📍 STEP 1: Sync Your Data",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.RED,
                    ),
                    ft.Container(height=8),
                    ft.Text(
                        "This is the first step to calculate your cost basis.",
                        size=11,
                        color=Colors.TEXT_PRIMARY,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Container(height=8),
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "✅ Prerequisites (from Settings):",
                                    size=11,
                                    color=Colors.WARNING,
                                    weight=ft.FontWeight.BOLD,
                                ),
                                ft.Text(
                                    "  - IBKR Account ID",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                                ft.Text(
                                    "  - IBKR Flex Token",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                                ft.Text(
                                    "  - IBKR Query ID",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                                ft.Text(
                                    "  - IBKR Username & Password (optional)",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                                ft.Container(height=4),
                                ft.TextButton(
                                    content=ft.Text(
                                        "If sync fails or shows incorrect data - "
                                        "Open Setup Guide in Settings >>",
                                        size=10,
                                        color=Colors.WARNING,
                                        italic=True,
                                    ),
                                    on_click=lambda e: self._navigate_to_setup_guide(),
                                    style=ft.ButtonStyle(padding=0),
                                ),
                            ],
                            spacing=4,
                        ),
                        padding=ft.padding.all(8),
                        bgcolor="#3d2e1a",
                        border_radius=6,
                    ),
                    ft.Container(height=8),
                    ft.Text(
                        "What happens when you click 'Start Sync':",
                        size=11,
                        color=Colors.TEXT_PRIMARY,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Container(height=6),
                    ft.Row(
                        [
                            ft.Text("🌐", size=13),
                            ft.Column(
                                [
                                    ft.Text(
                                        "Browser Opens: EquatePlus Login",
                                        size=11,
                                        color=Colors.TEXT_SECONDARY,
                                        weight=ft.FontWeight.BOLD,
                                    ),
                                    ft.Text(
                                        "A browser window will open to the EquatePlus login page",
                                        size=10,
                                        color=Colors.TEXT_TERTIARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            ft.Text("🔐", size=13),
                            ft.Column(
                                [
                                    ft.Text(
                                        "You Login: Enter credentials + 2FA",
                                        size=11,
                                        color=Colors.TEXT_SECONDARY,
                                        weight=ft.FontWeight.BOLD,
                                    ),
                                    ft.Text(
                                        "Complete login with your username, password, and 2FA code",
                                        size=10,
                                        color=Colors.TEXT_TERTIARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            ft.Text("📥", size=13),
                            ft.Column(
                                [
                                    ft.Text(
                                        "Data Extraction: Reading your ESPP purchases",
                                        size=11,
                                        color=Colors.TEXT_SECONDARY,
                                        weight=ft.FontWeight.BOLD,
                                    ),
                                    ft.Text(
                                        "Extract all allocation dates, quantities, and FMV values",
                                        size=10,
                                        color=Colors.TEXT_TERTIARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            ft.Text("🔗", size=13),
                            ft.Column(
                                [
                                    ft.Text(
                                        "Auto-Matching: IBKR transfers to EquatePlus",
                                        size=11,
                                        color=Colors.TEXT_SECONDARY,
                                        weight=ft.FontWeight.BOLD,
                                    ),
                                    ft.Text(
                                        "Fetch IBKR transfers and match to allocation dates",
                                        size=10,
                                        color=Colors.TEXT_TERTIARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Container(height=6),
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "✅ Result: Purchase History Table Below",
                                    size=11,
                                    color=Colors.SUCCESS,
                                    weight=ft.FontWeight.BOLD,
                                ),
                                ft.Text(
                                    "  • Year tabs to organize transfers",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                                ft.Text(
                                    "  • Matched acquisition dates for each lot",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                                ft.Text(
                                    "  • Calculated FMV-based cost basis",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                                ft.Text(
                                    "  • Dropdowns to adjust dates if needed",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                            ],
                            spacing=4,
                        ),
                        padding=ft.padding.all(10),
                        bgcolor="#1a3d2e",  # Dark green with opacity
                        border_radius=6,
                    ),
                    ft.Container(height=6),
                    ft.Row(
                        [
                            ft.Text("🔒", size=13),
                            ft.Text(
                                "Safe: Read-only access (no changes to accounts)",
                                size=10,
                                color=Colors.TEXT_TERTIARY,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            ft.Text("⏱️", size=13),
                            ft.Text(
                                "Timeout: 5 minutes to complete 2FA",
                                size=10,
                                color=Colors.TEXT_TERTIARY,
                            ),
                        ],
                        spacing=8,
                    ),
                ],
                spacing=6,
            ),
            padding=Spacing.MD,
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            visible=not self.demo_mode
            and ibkr_configured,  # Always show when IBKR configured (removed sync_data check)
        )

        # Quick link buttons for IBKR and EquatePlus
        async def open_ibkr_portal(e):
            self._log("🌐 Opening IBKR Client Portal...", "info")
            self._log(
                "💡 Note: Use 'Start Sync' button for auto-fill login with Playwright",
                "info",
            )
            # Open URL - async handler allows awaiting
            await self.page.launch_url("https://portal.interactivebrokers.com")

        async def open_equateplus_portal(e):
            self._log("🌐 Opening EquatePlus Portal...", "info")
            # Open URL - async handler allows awaiting
            await self.page.launch_url(
                "https://www.na.equateplus.com/EquatePlusParticipant2/?login"
            )

        ibkr_button = ft.ElevatedButton(
            content=ft.Row(
                [
                    ft.Text("🏦", size=14),
                    ft.Text("IBKR", size=11, color=Colors.TEXT_PRIMARY),
                ],
                spacing=4,
                tight=True,
            ),
            tooltip="Quick Link: Open IBKR Client Portal\n(Opens in new tab - manual login)",
            on_click=open_ibkr_portal,
            bgcolor=Colors.BG_ELEVATED,
            style=ft.ButtonStyle(padding=8),
        )

        equateplus_button = ft.ElevatedButton(
            content=ft.Row(
                [
                    ft.Text("🏢", size=14),
                    ft.Text("EquatePlus", size=11, color=Colors.TEXT_PRIMARY),
                ],
                spacing=4,
                tight=True,
            ),
            tooltip="Quick Link: Open EquatePlus Portal",
            on_click=open_equateplus_portal,
            bgcolor=Colors.BG_ELEVATED,
            style=ft.ButtonStyle(padding=8),
        )

        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("🔄", size=24),
                            ft.Container(width=8),
                            ft.Column(
                                [
                                    ft.Text(
                                        "Sync Control",
                                        size=18,
                                        weight=ft.FontWeight.BOLD,
                                        color=Colors.TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        "Connect to EquatePlus",
                                        size=13,
                                        color=Colors.TEXT_SECONDARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                            ft.Container(expand=True),
                            # Quick links in top right corner
                            ft.Column(
                                [
                                    ft.Row(
                                        [
                                            ft.Text(
                                                "Quick Links:",
                                                size=10,
                                                color=Colors.TEXT_TERTIARY,
                                            ),
                                        ]
                                    ),
                                    ft.Row(
                                        [
                                            ibkr_button,
                                            equateplus_button,
                                        ],
                                        spacing=4,
                                    ),
                                ],
                                horizontal_alignment=ft.CrossAxisAlignment.END,
                                spacing=2,
                            ),
                        ]
                    ),
                    ft.Container(height=Spacing.LG),
                    # Status area
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(status_text, size=15, color=status_color),
                            ],
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        padding=Spacing.MD,
                    ),
                    # First-time setup guide (when IBKR not configured)
                    first_time_guide,
                    # Step-by-step instructions (when IBKR configured)
                    steps_instructions,
                    # Demo mode info
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Row(
                                    [
                                        ft.Text("🎭", size=14),
                                        ft.Text(
                                            "Demo Mode: Using fake data",
                                            size=11,
                                            color=Colors.WARNING,
                                        ),
                                    ],
                                    spacing=8,
                                ),
                                ft.Row(
                                    [
                                        ft.Text("📊", size=14),
                                        ft.Text(
                                            "All calculations work normally",
                                            size=11,
                                            color=Colors.TEXT_SECONDARY,
                                        ),
                                    ],
                                    spacing=8,
                                ),
                                ft.Row(
                                    [
                                        ft.Text("🔐", size=14),
                                        ft.Text(
                                            "Safe for presentations",
                                            size=11,
                                            color=Colors.TEXT_SECONDARY,
                                        ),
                                    ],
                                    spacing=8,
                                ),
                            ],
                            spacing=8,
                        ),
                        padding=Spacing.MD,
                        bgcolor=Colors.BG_ELEVATED,
                        border_radius=8,
                        border=ft.border.all(1, Colors.WARNING),
                        visible=self.demo_mode,
                    ),
                    ft.Container(height=Spacing.LG),
                    # Buttons
                    ft.Row(
                        [
                            ft.Button(
                                content=ft.Text(
                                    "🔄 Start Sync", color=Colors.TEXT_PRIMARY
                                ),
                                bgcolor=Colors.RED,
                                style=ft.ButtonStyle(
                                    padding=ft.padding.symmetric(
                                        horizontal=24, vertical=12
                                    ),
                                    shape=ft.RoundedRectangleBorder(radius=8),
                                ),
                                on_click=self._on_sync_click,
                                disabled=self.demo_mode,  # Disable sync in demo mode
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                    ft.Container(height=Spacing.SM),
                    ft.Row(
                        [
                            demo_button,
                        ],
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )

    def _build_sync_results_card(self):
        """Build the sync results card with pagination - shows IBKR lots when available"""

        # Use IBKR lots as source of truth if available, otherwise fall back to EquatePlus
        if hasattr(self, "ibkr_lots_validated") and self.ibkr_lots_validated:
            children = [
                self._build_portfolio_summary_card(),
                ft.Container(height=Spacing.MD),
                self._build_ibkr_lots_table(),
            ]
            if self.sync_data and self.sync_data.calculated_lots:
                children.append(ft.Container(height=Spacing.MD))
                children.append(self._build_equateplus_purchases_table())
            return ft.Column(children)
        elif self.sync_data and self.sync_data.calculated_lots:
            return self._build_equateplus_purchases_table()
        else:
            return ft.Container()

    def _build_portfolio_summary_card(self):
        """Build portfolio summary card showing CURRENT holdings (not historical)"""

        # Use current holdings from OpenPositions (what you actually hold now)
        # Fall back to validated lots if holdings are missing or zero
        if (
            hasattr(self, "ibkr_current_holdings")
            and self.ibkr_current_holdings
            and self.ibkr_current_holdings.get("shares", 0) > 0
        ):
            total_shares = self.ibkr_current_holdings["shares"]
            total_ibkr_cost = self.ibkr_current_holdings["cost_basis"]
        else:
            total_shares = sum(lot["quantity"] for lot in self.ibkr_lots_validated)
            total_ibkr_cost = sum(lot.get("ibkr_cost", 0) or 0 for lot in self.ibkr_lots_validated)

        # Get current IBM price
        current_price = (
            self._get_current_ibm_price() or 297.54
        )  # Fallback to recent price

        # Calculate market value and returns
        market_value = total_shares * current_price
        unrealized_gain = market_value - total_ibkr_cost
        return_pct = (
            (unrealized_gain / total_ibkr_cost * 100) if total_ibkr_cost > 0 else 0
        )

        # Determine colors based on gain/loss
        gain_color = Colors.SUCCESS if unrealized_gain >= 0 else Colors.ERROR
        gain_sign = "+" if unrealized_gain >= 0 else ""

        # Build summary stats
        def stat_box(label, value, color=Colors.TEXT_PRIMARY, sublabel=None):
            return ft.Container(
                content=ft.Column(
                    [
                        ft.Text(label, size=12, color=Colors.TEXT_SECONDARY),
                        ft.Text(value, size=18, weight=ft.FontWeight.BOLD, color=color),
                        (
                            ft.Text(sublabel, size=10, color=Colors.TEXT_TERTIARY)
                            if sublabel
                            else ft.Container()
                        ),
                    ],
                    spacing=2,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                padding=Spacing.MD,
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                expand=True,
            )

        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("📊", size=20),
                            ft.Text(
                                "Portfolio Summary",
                                size=16,
                                weight=ft.FontWeight.BOLD,
                                color=Colors.TEXT_PRIMARY,
                            ),
                            ft.Container(expand=True),
                            ft.Text(
                                f"IBM @ ${current_price:.2f}",
                                size=12,
                                color=Colors.TEXT_SECONDARY,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Container(height=Spacing.MD),
                    # Stats row
                    ft.Row(
                        [
                            stat_box("Total Shares", f"{total_shares:.4f}"),
                            stat_box("Cost Basis (IBKR)", f"${total_ibkr_cost:,.2f}"),
                            stat_box(
                                "Market Value",
                                f"${market_value:,.2f}",
                                Colors.TEXT_PRIMARY,
                            ),
                            stat_box(
                                "Unrealized Gain/Loss",
                                f"{gain_sign}${abs(unrealized_gain):,.2f}",
                                gain_color,
                                f"{gain_sign}{abs(return_pct):.1f}%",
                            ),
                        ],
                        spacing=Spacing.SM,
                    ),
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )

    def _build_equateplus_lots_table(self):
        """Build table showing EquatePlus lots (fallback when no IBKR data)"""
        total_lots = len(self.sync_data.calculated_lots)
        page_size = 10
        total_pages = (total_lots + page_size - 1) // page_size

        # Initialize pagination state if not exists
        if not hasattr(self, "history_page"):
            self.history_page = 0

        # Calculate current page items
        start_idx = self.history_page * page_size
        end_idx = min(start_idx + page_size, total_lots)
        current_lots = self.sync_data.calculated_lots[start_idx:end_idx]

        # Build results table
        rows = []
        for lot in current_lots:
            date_str = (
                lot.acquisition_date.strftime("%Y-%m-%d")
                if hasattr(lot.acquisition_date, "strftime")
                else str(lot.acquisition_date)
            )
            qty = float(lot.quantity)
            fmv = float(lot.fmv)
            total_fmv = qty * fmv

            rows.append(
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Text(
                                date_str, size=11, color=Colors.TEXT_PRIMARY, width=90
                            ),
                            ft.Text(
                                f"{qty:.4f}",
                                size=11,
                                color=Colors.TEXT_SECONDARY,
                                width=70,
                            ),
                            ft.Text(
                                f"${fmv:.2f}",
                                size=11,
                                color=Colors.TEXT_SECONDARY,
                                width=70,
                            ),
                            ft.Text(
                                f"${total_fmv:.2f}",
                                size=11,
                                color=Colors.SUCCESS,
                                width=90,
                            ),
                        ]
                    ),
                    padding=ft.padding.symmetric(vertical=6, horizontal=10),
                    border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
                )
            )

        # Pagination controls
        def on_prev(e):
            if self.history_page > 0:
                self.history_page -= 1
                self.content_area.content = ft.Column(
                    [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True
                )
                self._safe_update()

        def on_next(e):
            if self.history_page < total_pages - 1:
                self.history_page += 1
                self.content_area.content = ft.Column(
                    [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True
                )
                self._safe_update()

        pagination = ft.Row(
            [
                ft.TextButton(
                    "◀ Prev", disabled=self.history_page == 0, on_click=on_prev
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
            ],
            alignment=ft.MainAxisAlignment.CENTER,
        )

        header = ft.Container(
            content=ft.Row(
                [
                    ft.Text("Date", size=10, color=Colors.TEXT_TERTIARY, width=90),
                    ft.Text("Qty", size=10, color=Colors.TEXT_TERTIARY, width=70),
                    ft.Text("FMV/Shr", size=10, color=Colors.TEXT_TERTIARY, width=70),
                    ft.Text("Total FMV", size=10, color=Colors.TEXT_TERTIARY, width=90),
                ]
            ),
            padding=ft.padding.symmetric(vertical=8, horizontal=10),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=ft.border_radius.only(top_left=8, top_right=8),
        )

        return ft.Container(
            content=ft.Column(
                [
                    ft.Text(
                        "EquatePlus Lots (IBKR not configured)",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Container(height=Spacing.XS),
                    header,
                    ft.Column(rows, spacing=0),
                    ft.Container(height=Spacing.SM),
                    pagination,
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.MD,
            border=ft.border.all(1, Colors.BORDER),
        )

    def _build_equateplus_purchases_table(self):
        """Build comprehensive table showing all EquatePlus ESPP purchases with full details."""
        if not self.sync_data or not self.sync_data.calculated_lots:
            return ft.Container()

        lots = self.sync_data.calculated_lots

        purchase_lookup = {}
        if self.sync_data.purchases:
            for p in self.sync_data.purchases:
                key = p.acquisition_date.isoformat() if hasattr(p.acquisition_date, "isoformat") else str(p.acquisition_date)
                if key not in purchase_lookup:
                    purchase_lookup[key] = []
                purchase_lookup[key].append(p)

        total_lots = len(lots)
        page_size = 10
        total_pages = max(1, (total_lots + page_size - 1) // page_size)

        if not hasattr(self, "eq_purchases_page"):
            self.eq_purchases_page = 0

        start_idx = self.eq_purchases_page * page_size
        end_idx = min(start_idx + page_size, total_lots)
        current_lots = lots[start_idx:end_idx]

        total_shares = sum(float(l.quantity) for l in lots)
        total_cost_basis = sum(float(l.cost_basis) for l in lots)

        banner = ft.Container(
            content=ft.Row(
                [
                    ft.Text("📊", size=16),
                    ft.Text(
                        f"{total_lots} purchases",
                        size=12,
                        color=Colors.INFO,
                    ),
                    ft.Text(
                        f"• {total_shares:.4f} shares",
                        size=12,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        f"• Total FMV Cost Basis: ${total_cost_basis:,.2f}",
                        size=12,
                        color=Colors.SUCCESS,
                        weight=ft.FontWeight.BOLD,
                    ),
                ],
                spacing=8,
            ),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            padding=ft.padding.all(12),
            border=ft.border.all(1, Colors.BORDER),
        )

        rows = []
        for lot in current_lots:
            date_str = lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, "strftime") else str(lot.acquisition_date)
            qty = float(lot.quantity)
            purchase_price = float(lot.purchase_price)
            fmv = float(lot.fmv)
            cost_basis = float(lot.cost_basis)
            discount_amt = float(lot.discount_amount)
            discount_pct = float(lot.discount_percentage)

            status = "—"
            transacted = "—"
            remaining = "—"
            is_archived = False

            matches = purchase_lookup.get(date_str, [])
            if matches:
                best = None
                for m in matches:
                    if abs(float(m.quantity) - qty) < 0.001:
                        best = m
                        break
                if not best:
                    best = matches[0]
                status = best.status or "—"
                is_archived = status.lower() == "archived"
                if best.transacted_quantity is not None:
                    transacted = f"{float(best.transacted_quantity):.4f}"
                if best.remaining_quantity is not None:
                    remaining = f"{float(best.remaining_quantity):.4f}"

            status_color = Colors.TEXT_TERTIARY if is_archived else Colors.SUCCESS
            bg = Colors.BG_DARK if is_archived else Colors.BG_SURFACE

            rows.append(
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Text(date_str, size=10, color=Colors.TEXT_PRIMARY, width=75),
                            ft.Text(f"{qty:.4f}", size=10, color=Colors.TEXT_SECONDARY, width=52),
                            ft.Text(f"${purchase_price:.2f}", size=10, color=Colors.TEXT_SECONDARY, width=58),
                            ft.Text(f"${fmv:.2f}", size=10, color=Colors.TEXT_SECONDARY, width=55),
                            ft.Text(f"${cost_basis:.2f}", size=10, color=Colors.SUCCESS, width=65),
                            ft.Text(f"${discount_amt:.2f}", size=10, color=Colors.WARNING, width=52),
                            ft.Text(f"{discount_pct:.1f}%", size=10, color=Colors.WARNING, width=40),
                            ft.Text(status, size=10, color=status_color, width=55),
                            ft.Text(transacted, size=10, color=Colors.TEXT_TERTIARY, width=52),
                            ft.Text(remaining, size=10, color=Colors.TEXT_TERTIARY, width=52),
                        ]
                    ),
                    padding=ft.padding.symmetric(vertical=5, horizontal=10),
                    border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
                    bgcolor=bg,
                )
            )

        def on_prev(e):
            if self.eq_purchases_page > 0:
                self.eq_purchases_page -= 1
                self.content_area.content = ft.Column(
                    [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True
                )
                self._safe_update()

        def on_next(e):
            if self.eq_purchases_page < total_pages - 1:
                self.eq_purchases_page += 1
                self.content_area.content = ft.Column(
                    [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True
                )
                self._safe_update()

        pagination = ft.Row(
            [
                ft.TextButton("◀ Prev", disabled=self.eq_purchases_page == 0, on_click=on_prev),
                ft.Text(f"Page {self.eq_purchases_page + 1} of {total_pages}", size=12, color=Colors.TEXT_SECONDARY),
                ft.TextButton("Next ▶", disabled=self.eq_purchases_page >= total_pages - 1, on_click=on_next),
            ],
            alignment=ft.MainAxisAlignment.CENTER,
        )

        header = ft.Container(
            content=ft.Row(
                [
                    ft.Text("Date", size=9, color=Colors.TEXT_TERTIARY, width=75),
                    ft.Text("Qty", size=9, color=Colors.TEXT_TERTIARY, width=52),
                    ft.Text("Price", size=9, color=Colors.TEXT_TERTIARY, width=58),
                    ft.Text("FMV/Shr", size=9, color=Colors.TEXT_TERTIARY, width=55),
                    ft.Text("Cost Basis", size=9, color=Colors.TEXT_TERTIARY, width=65),
                    ft.Text("Discount", size=9, color=Colors.TEXT_TERTIARY, width=52),
                    ft.Text("Disc %", size=9, color=Colors.TEXT_TERTIARY, width=40),
                    ft.Text("Status", size=9, color=Colors.TEXT_TERTIARY, width=55),
                    ft.Text("Transact", size=9, color=Colors.TEXT_TERTIARY, width=52),
                    ft.Text("Remain", size=9, color=Colors.TEXT_TERTIARY, width=52),
                ]
            ),
            padding=ft.padding.symmetric(vertical=8, horizontal=10),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=ft.border_radius.only(top_left=8, top_right=8),
        )

        return ft.Container(
            content=ft.Column(
                [
                    banner,
                    ft.Container(height=Spacing.SM),
                    ft.Text(
                        "EquatePlus ESPP Purchases (Computershare)",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Container(height=Spacing.XS),
                    header,
                    ft.Column(rows, spacing=0),
                    ft.Container(height=Spacing.SM),
                    pagination,
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.MD,
            border=ft.border.all(1, Colors.BORDER),
        )

    def _build_groups_from_validated(self):
        """Build transfer groups from ibkr_lots_validated, keyed by transfer_date."""
        lots_by_transfer = {}
        for lot in self.ibkr_lots_validated:
            tk = lot.get("transfer_date_str", lot["date_str"])
            if tk not in lots_by_transfer:
                lots_by_transfer[tk] = []
            lots_by_transfer[tk].append({
                "quantity": lot["quantity"],
                "acquisition_date": lot["date"],
                "acquisition_date_str": lot["date_str"],
                "fmv": lot["fmv"],
                "expected_cost": lot["correct_cost"],
                "status": "matched" if lot["status"] in ["ok", "wrong"] else lot["status"],
                "ibkr_cost": lot["ibkr_cost"],
                "delta": lot["delta"],
                "validation_status": lot["status"],
            })
        groups = []
        for tk in sorted(lots_by_transfer.keys(), reverse=True):
            lots = lots_by_transfer[tk]
            from datetime import datetime as _dt
            try:
                t_date = _dt.strptime(tk, "%Y-%m-%d").date()
            except (ValueError, TypeError):
                t_date = lots[0]["acquisition_date"]
            groups.append({
                "transfer_date": t_date,
                "transfer_date_str": tk,
                "total_qty": sum(l["quantity"] for l in lots),
                "lots": lots,
                "total_expected_cost": sum(l["expected_cost"] for l in lots),
                "matched_count": sum(1 for l in lots if l["status"] == "matched"),
                "unmatched_count": sum(1 for l in lots if l["status"] != "matched"),
            })
        return groups

    def _build_lot_status_widget(self, lot):
        """Build the status widget for a single lot row."""
        status = lot["status"]
        ibkr_cost = lot["ibkr_cost"]
        correct_cost = lot["correct_cost"]
        delta = lot["delta"]
        matched = lot["matched"]

        if status == "ok":
            w = ft.Text("✅ OK", size=10, color=Colors.SUCCESS, width=100)
            w.tooltip = "IBKR cost basis matches FMV - no action needed"
            return w
        elif status == "wrong":
            delta_str = f"+${delta:.2f}" if delta > 0 else f"-${abs(delta):.2f}"
            delta_color = Colors.ERROR if delta > 0 else Colors.WARNING
            correct_value = f"{correct_cost:.2f}"

            def make_copy_handler(value):
                async def do_copy():
                    await self.page.clipboard.set(value)
                    self._log(f"📋 Copied ${value} to clipboard", "success")

                def handler(e):
                    self.page.run_task(do_copy)

                return handler

            w = ft.Row(
                [
                    ft.Text("❌", size=10),
                    ft.Text(
                        delta_str,
                        size=9,
                        color=delta_color,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.TextButton(
                        content=ft.Text("📋", size=9),
                        on_click=make_copy_handler(correct_value),
                        style=ft.ButtonStyle(padding=2),
                    ),
                ],
                spacing=2,
                width=100,
            )
            w.tooltip = f"Wrong cost basis!\nIBKR: ${ibkr_cost:.2f}\nCorrect: ${correct_cost:.2f}\nDelta: {delta_str}\nClick 📋 to copy correct value"
            return w
        elif status == "dividend":
            w = ft.Text("💰 Dividend", size=10, color=Colors.TEXT_TERTIARY, width=100)
            w.tooltip = "Dividend reinvestment (< 1 share)\nIBKR FMV is correct - no action needed"
            return w
        elif status == "old_espp":
            w = ft.Text("📦 Old ESPP", size=10, color=Colors.WARNING, width=100)
            w.tooltip = "Old ESPP lot (≥ 1 share, no EquatePlus data)\nLikely from before EquatePlus records\nVerify FMV manually if needed"
            return w
        else:
            w = ft.Text("— N/A", size=10, color=Colors.TEXT_TERTIARY, width=100)
            w.tooltip = "No EquatePlus FMV for this date\n(Likely non-ESPP: direct purchase, DRIP, or older lot)"
            return w

    def _build_lot_row(self, lot, indent=False):
        """Build a single lot row container."""
        date_str = lot["date_str"]
        qty = lot["quantity"]
        ibkr_cost = lot["ibkr_cost"]
        fmv = lot["fmv"]
        correct_cost = lot["correct_cost"]
        matched = lot["matched"]

        fmv_text = f"${fmv:.2f}" if fmv else "—"
        correct_text = f"${correct_cost:.2f}" if correct_cost else "—"
        fmv_color = Colors.TEXT_SECONDARY if matched else Colors.TEXT_TERTIARY
        status_widget = self._build_lot_status_widget(lot)

        left_pad = 30 if indent else 10
        bg = Colors.BG_DARK if indent else (Colors.BG_SURFACE if matched else Colors.BG_DARK)
        border_left = ft.BorderSide(2, Colors.BORDER_LIGHT) if indent else None
        text_size = 10 if indent else 11

        return ft.Container(
            content=ft.Row(
                [
                    ft.Text(date_str, size=text_size, color=Colors.TEXT_TERTIARY if indent else Colors.TEXT_PRIMARY, width=85),
                    ft.Text(f"{qty:.4f}", size=text_size, color=Colors.TEXT_SECONDARY, width=55),
                    ft.Text(f"${ibkr_cost:.2f}", size=text_size, color=Colors.TEXT_SECONDARY, width=75),
                    ft.Text(fmv_text, size=text_size, color=fmv_color, width=65),
                    ft.Text(correct_text, size=text_size, color=Colors.SUCCESS if matched else Colors.TEXT_TERTIARY, width=75),
                    status_widget,
                ]
            ),
            padding=ft.padding.only(top=4, bottom=4, right=10, left=left_pad),
            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER), left=border_left),
            bgcolor=bg,
        )

    def _build_group_parent_row(self, group):
        """Build a parent row for a date group with aggregated values."""
        date_str = group["transfer_date_str"]
        lots = group["lots"]
        total_qty = group["total_qty"]
        total_ibkr_cost = sum(l.get("ibkr_cost", 0) or 0 for l in lots)
        total_correct = group["total_expected_cost"]
        is_expanded = date_str in self.expanded_lot_dates

        fmv_values = [l["fmv"] for l in lots if l.get("fmv")]
        fmv_text = f"${fmv_values[0]:.2f}" if fmv_values and len(set(f"{v:.2f}" for v in fmv_values)) == 1 else "mixed"

        any_wrong = any(l.get("validation_status") == "wrong" for l in lots)
        all_ok = all(l.get("validation_status") == "ok" for l in lots)
        group_delta = sum(
            l.get("delta", 0) or 0 for l in lots
            if isinstance(l.get("delta"), (int, float))
        )

        if all_ok:
            status_widget = ft.Text("✅ OK", size=10, color=Colors.SUCCESS, width=100)
        elif any_wrong:
            delta_str = f"+${group_delta:.2f}" if group_delta > 0 else f"-${abs(group_delta):.2f}"
            delta_color = Colors.ERROR if group_delta > 0 else Colors.WARNING
            status_widget = ft.Row(
                [
                    ft.Text("❌", size=10),
                    ft.Text(delta_str, size=9, color=delta_color, weight=ft.FontWeight.BOLD),
                ],
                spacing=2,
                width=100,
            )
        else:
            status_widget = ft.Text("—", size=10, color=Colors.TEXT_TERTIARY, width=100)

        has_matched = any(l.get("status") == "matched" or l.get("validation_status") in ("ok", "wrong") for l in lots)
        correct_text = f"${total_correct:.2f}" if total_correct else "—"
        fmv_color = Colors.TEXT_SECONDARY if has_matched else Colors.TEXT_TERTIARY

        chevron = "▼" if is_expanded else "▶"

        def on_toggle(e, ds=date_str):
            if ds in self.expanded_lot_dates:
                self.expanded_lot_dates.discard(ds)
            else:
                self.expanded_lot_dates.add(ds)
            self.content_area.content = ft.Column(
                [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True
            )
            self._safe_update()

        return ft.Container(
            content=ft.Row(
                [
                    ft.Row(
                        [
                            ft.Text(chevron, size=9, color=Colors.TEXT_TERTIARY),
                            ft.Text(date_str, size=11, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
                        ],
                        spacing=4,
                        width=85,
                    ),
                    ft.Text(f"{total_qty:.4f}", size=11, color=Colors.TEXT_SECONDARY, weight=ft.FontWeight.BOLD, width=55),
                    ft.Text(f"${total_ibkr_cost:.2f}", size=11, color=Colors.TEXT_SECONDARY, weight=ft.FontWeight.BOLD, width=75),
                    ft.Text(fmv_text, size=11, color=fmv_color, width=65),
                    ft.Text(correct_text, size=11, color=Colors.SUCCESS if has_matched else Colors.TEXT_TERTIARY, weight=ft.FontWeight.BOLD, width=75),
                    status_widget,
                ]
            ),
            padding=ft.padding.symmetric(vertical=6, horizontal=10),
            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
            bgcolor=Colors.BG_ELEVATED,
            on_click=on_toggle,
            ink=True,
        )

    def _build_ibkr_lots_table(self):
        """Build table showing IBKR lots with validation status and deltas (price-based matching)"""
        if not hasattr(self, "ibkr_lots_validated") or not self.ibkr_lots_validated:
            return ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "📊 No IBKR data available",
                            size=14,
                            color=Colors.TEXT_SECONDARY,
                        ),
                        ft.Text(
                            "Click 'Start Sync' to fetch data from IBKR",
                            size=12,
                            color=Colors.TEXT_TERTIARY,
                        ),
                    ]
                ),
                bgcolor=Colors.BG_SURFACE,
                border_radius=12,
                padding=Spacing.LG,
            )

        if not hasattr(self, "expanded_lot_dates"):
            self.expanded_lot_dates = set()

        groups = getattr(self, "ibkr_transfer_groups", [])
        if not groups:
            groups = self._build_groups_from_validated()

        total_groups = len(groups)
        page_size = 10
        total_pages = max(1, (total_groups + page_size - 1) // page_size)

        if not hasattr(self, "history_page"):
            self.history_page = 0

        start_idx = self.history_page * page_size
        end_idx = min(start_idx + page_size, total_groups)
        current_groups = groups[start_idx:end_idx]

        rows = []
        for group in current_groups:
            child_lots = group["lots"]
            date_str = group["transfer_date_str"]
            is_orphan = group.get("is_orphan", False)

            if is_orphan and len(child_lots) == 1:
                single = self.ibkr_lots_validated
                match = [l for l in single if l.get("transfer_date_str", l["date_str"]) == date_str
                         and l["date_str"] == date_str]
                if match:
                    rows.append(self._build_lot_row(match[0]))
                else:
                    lot_data = child_lots[0]
                    fallback = {
                        "date_str": lot_data.get("acquisition_date_str", date_str),
                        "quantity": lot_data["quantity"],
                        "ibkr_cost": lot_data.get("ibkr_cost", lot_data.get("expected_cost", 0) or 0),
                        "ibkr_cost_per_share": lot_data.get("ibkr_cost_per_share", 0),
                        "fmv": lot_data.get("fmv"),
                        "correct_cost": lot_data.get("expected_cost", 0),
                        "delta": lot_data.get("delta", 0),
                        "status": lot_data.get("validation_status", "ok"),
                        "matched": lot_data.get("status") == "matched",
                    }
                    rows.append(self._build_lot_row(fallback))
            else:
                rows.append(self._build_group_parent_row(group))
                if date_str in self.expanded_lot_dates:
                    matched_lots = [
                        l for l in self.ibkr_lots_validated
                        if l.get("transfer_date_str", l["date_str"]) == date_str
                    ]
                    for lot in matched_lots:
                        rows.append(self._build_lot_row(lot, indent=True))

        # Pagination controls
        def on_prev(e):
            if self.history_page > 0:
                self.history_page -= 1
                self.content_area.content = ft.Column(
                    [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True
                )
                self._safe_update()

        def on_next(e):
            if self.history_page < total_pages - 1:
                self.history_page += 1
                self.content_area.content = ft.Column(
                    [self._build_sync_screen()], scroll=ft.ScrollMode.AUTO, expand=True
                )
                self._safe_update()

        pagination = ft.Row(
            [
                ft.TextButton(
                    "◀ Prev", disabled=self.history_page == 0, on_click=on_prev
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
            ],
            alignment=ft.MainAxisAlignment.CENTER,
        )

        # Summary banner
        ok_count = sum(1 for lot in self.ibkr_lots_validated if lot["status"] == "ok")
        wrong_count = sum(
            1 for lot in self.ibkr_lots_validated if lot["status"] == "wrong"
        )
        dividend_count = sum(
            1 for lot in self.ibkr_lots_validated if lot["status"] == "dividend"
        )
        old_espp_count = sum(
            1 for lot in self.ibkr_lots_validated if lot["status"] == "old_espp"
        )
        total_delta = sum(
            lot["delta"]
            for lot in self.ibkr_lots_validated
            if lot["delta"] is not None and isinstance(lot["delta"], (int, float))
        )

        # CSV download handler for all lots
        def on_csv_download(e):
            self._download_all_lots_csv()

        if wrong_count > 0:
            delta_str = (
                f"+${total_delta:.2f}"
                if total_delta > 0
                else f"-${abs(total_delta):.2f}"
            )
            banner = ft.Container(
                content=ft.Row(
                    [
                        ft.Text("❌", size=16),
                        ft.Text(
                            f"IBKR Validation: {wrong_count} lots need correction",
                            size=12,
                            color=Colors.ERROR,
                        ),
                        ft.Text(
                            f"• Total Delta: {delta_str}",
                            size=12,
                            color=Colors.ERROR,
                            weight=ft.FontWeight.BOLD,
                        ),
                        (
                            ft.Text(f"• {ok_count} OK", size=12, color=Colors.SUCCESS)
                            if ok_count > 0
                            else ft.Container()
                        ),
                        ft.Container(expand=True),
                        ft.TextButton(
                            content=ft.Row(
                                [ft.Text("📥", size=12), ft.Text("CSV", size=10)],
                                spacing=2,
                            ),
                            on_click=on_csv_download,
                            tooltip="Download all lots as CSV",
                        ),
                    ],
                    spacing=8,
                ),
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                padding=ft.padding.all(12),
                border=ft.border.all(1, Colors.ERROR),
            )
        elif ok_count > 0:
            banner = ft.Container(
                content=ft.Row(
                    [
                        ft.Text("✅", size=16),
                        ft.Text(
                            f"IBKR Validation: All {ok_count} matched lots have correct cost basis!",
                            size=12,
                            color=Colors.SUCCESS,
                        ),
                        (
                            ft.Text(
                                f"• {dividend_count} dividends",
                                size=12,
                                color=Colors.TEXT_TERTIARY,
                            )
                            if dividend_count > 0
                            else ft.Container()
                        ),
                        (
                            ft.Text(
                                f"• {old_espp_count} old ESPP",
                                size=12,
                                color=Colors.WARNING,
                            )
                            if old_espp_count > 0
                            else ft.Container()
                        ),
                        ft.Container(expand=True),
                        ft.TextButton(
                            content=ft.Row(
                                [ft.Text("📥", size=12), ft.Text("CSV", size=10)],
                                spacing=2,
                            ),
                            on_click=on_csv_download,
                            tooltip="Download all lots as CSV",
                        ),
                    ],
                    spacing=8,
                ),
                bgcolor=Colors.BG_ELEVATED,
                border_radius=8,
                padding=ft.padding.all(12),
                border=ft.border.all(1, Colors.SUCCESS),
            )
        else:
            banner = ft.Container()

        # Table header for IBKR lots
        header = ft.Container(
            content=ft.Row(
                [
                    ft.Text("Transfer / Acq Date", size=10, color=Colors.TEXT_TERTIARY, width=85),
                    ft.Text("Qty", size=10, color=Colors.TEXT_TERTIARY, width=55),
                    ft.Text("IBKR Cost", size=10, color=Colors.TEXT_TERTIARY, width=75),
                    ft.Text("FMV/Shr", size=10, color=Colors.TEXT_TERTIARY, width=65),
                    ft.Text("Correct", size=10, color=Colors.TEXT_TERTIARY, width=75),
                    ft.Text("Status", size=10, color=Colors.TEXT_TERTIARY, width=100),
                ]
            ),
            padding=ft.padding.symmetric(vertical=8, horizontal=10),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=ft.border_radius.only(top_left=8, top_right=8),
        )

        return ft.Container(
            content=ft.Column(
                [
                    banner,
                    (
                        ft.Container(height=Spacing.SM)
                        if banner.content
                        else ft.Container()
                    ),
                    ft.Text(
                        "IBKR Cost Basis Validation (Historical Lots)",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Container(height=Spacing.XS),
                    header,
                    ft.Column(rows, spacing=0),
                    ft.Container(height=Spacing.SM),
                    pagination,
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.MD,
            border=ft.border.all(1, Colors.BORDER),
        )

    def _download_all_lots_csv(self):
        """Download all IBKR lots as CSV for cost basis reference"""
        import csv
        from pathlib import Path
        from datetime import datetime

        if not hasattr(self, "ibkr_lots_validated") or not self.ibkr_lots_validated:
            self._log("⚠️ No IBKR lots to export", "warning")
            return

        try:
            # Detect environment and find best download location
            output_dir = None
            display_path = None

            # 1. Try WSL Windows Downloads folder
            if Path("/mnt/c").exists():
                users_path = Path("/mnt/c/Users")
                if users_path.exists():
                    for user_dir in users_path.iterdir():
                        if user_dir.is_dir() and user_dir.name not in [
                            "Public",
                            "Default",
                            "Default User",
                            "All Users",
                        ]:
                            windows_downloads = user_dir / "Downloads"
                            if windows_downloads.exists():
                                output_dir = windows_downloads
                                display_path = f"C:\\Users\\{user_dir.name}\\Downloads"
                                break

            # 2. Try Linux ~/Downloads folder
            if output_dir is None:
                linux_downloads = Path.home() / "Downloads"
                if linux_downloads.exists():
                    output_dir = linux_downloads
                    display_path = str(linux_downloads)

            # 3. Fallback to local data folder
            if output_dir is None:
                output_dir = Path("data")
                output_dir.mkdir(exist_ok=True)
                display_path = str(output_dir.absolute())

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"ibkr_lots_{timestamp}.csv"
            filepath = output_dir / filename

            # Write CSV file
            with open(filepath, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)

                # Write header
                writer.writerow(
                    [
                        "Transfer Date",
                        "Acquisition Date",
                        "Quantity",
                        "IBKR Cost",
                        "IBKR Cost/Share",
                        "FMV/Share",
                        "Correct Cost",
                        "Delta",
                        "Status",
                        "Match Type",
                    ]
                )

                # Write each lot
                for lot in self.ibkr_lots_validated:
                    writer.writerow(
                        [
                            lot.get("transfer_date_str", lot["date_str"]),
                            lot["date_str"],
                            f"{lot['quantity']:.4f}",
                            f"{lot['ibkr_cost']:.2f}",
                            f"{lot['ibkr_cost_per_share']:.2f}",
                            f"{lot['fmv']:.2f}" if lot["fmv"] else "",
                            f"{lot['correct_cost']:.2f}" if lot["correct_cost"] else "",
                            f"{lot['delta']:.2f}" if lot["delta"] else "",
                            lot["status"],
                            lot.get("match_type", ""),
                        ]
                    )

            # Log to activity log
            full_path = f"{display_path}/{filename}"
            self._log(
                f"✅ Exported {len(self.ibkr_lots_validated)} lots to {full_path}",
                "success",
            )

            # Determine environment type for display
            if "/mnt/c" in str(output_dir):
                env_type = "WSL (Windows)"
                # Convert to Windows path for display
                windows_path = f"{display_path}\\{filename}"
            else:
                env_type = "Linux"
                windows_path = full_path

            # Show popup dialog
            def close_dialog(e):
                dialog.open = False
                self._safe_update()

            dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text("✅ CSV Exported Successfully!", color=Colors.SUCCESS),
                content=ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(
                                f"Environment: {env_type}",
                                size=12,
                                color=Colors.TEXT_SECONDARY,
                            ),
                            ft.Container(height=8),
                            ft.Text(
                                "File saved to:", size=12, color=Colors.TEXT_SECONDARY
                            ),
                            ft.Container(
                                content=ft.Text(
                                    windows_path,
                                    size=11,
                                    color=Colors.TEXT_PRIMARY,
                                    selectable=True,
                                ),
                                bgcolor=Colors.BG_ELEVATED,
                                padding=ft.padding.all(10),
                                border_radius=6,
                            ),
                            ft.Container(height=8),
                            ft.Text(
                                f"Total lots exported: {len(self.ibkr_lots_validated)}",
                                size=12,
                                color=Colors.TEXT_TERTIARY,
                            ),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                    width=450,
                ),
                actions=[
                    ft.TextButton("OK", on_click=close_dialog),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
            self.page.overlay.append(dialog)
            dialog.open = True
            self._safe_update()

        except Exception as ex:
            self._log(f"❌ Failed to export CSV: {ex}", "error")
            import traceback

            traceback.print_exc()

            # Show error dialog
            def close_error_dialog(e):
                error_dialog.open = False
                self._safe_update()

            error_dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text("❌ Export Failed", color=Colors.ERROR),
                content=ft.Text(f"Error: {ex}", size=12, color=Colors.TEXT_SECONDARY),
                actions=[
                    ft.TextButton("OK", on_click=close_error_dialog),
                ],
            )
            self.page.overlay.append(error_dialog)
            error_dialog.open = True
            self._safe_update()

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
        self._safe_update()

        def update_ui():
            """Force UI update from main thread"""
            try:
                self._safe_update()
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
                    if (
                        not login_detected
                        and remaining % 10 == 0
                        and remaining != last_countdown
                    ):
                        last_countdown = remaining
                        self._log(
                            f"⏳ Waiting for login... ({remaining}s remaining)", "info"
                        )
                        update_ui()

                def on_status(message: str):
                    nonlocal login_detected
                    msg_lower = message.lower()

                    if (
                        "login successful" in msg_lower
                        or "extracting data" in msg_lower
                    ):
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
                    date_key = (
                        lot.acquisition_date.strftime("%Y-%m-%d")
                        if hasattr(lot.acquisition_date, "strftime")
                        else str(lot.acquisition_date)
                    )
                    self.fmv_lookup[date_key] = float(lot.fmv)

                # Calculate total value
                total_value = sum(
                    float(lot.cost_basis) for lot in result.calculated_lots
                )

                self._log("═" * 40, "success")
                self._log(f"✅ SYNC COMPLETE!", "success")
                self._log(
                    f"📋 Found {len(result.calculated_lots)} ESPP purchases", "success"
                )
                self._log(f"📊 Total shares: {result.total_shares:.4f}", "success")
                self._log(f"💰 Total cost basis: ${total_value:,.2f}", "success")
                self._log("═" * 40, "success")

                # CRITICAL: Rebuild the sync screen with the new data
                new_screen = self._build_sync_screen()
                self.content_area.content = ft.Column(
                    [new_screen], scroll=ft.ScrollMode.AUTO
                )

                # Re-enable button
                sync_button.disabled = False
                sync_button.content = ft.Text(
                    "🔄 Start Sync", color=Colors.TEXT_PRIMARY
                )

                # Force full page update
                self._safe_update()

                # Run IBKR validation if configured
                if self._is_ibkr_configured():
                    self._log("", "info")
                    self._log("═" * 40, "info")
                    self._log("🔄 STEP 2: Matching IBKR Transfers", "info")
                    self._log("═" * 40, "info")
                    self._log("📡 Fetching transfers from IBKR Flex API...", "info")
                    self._log(
                        "🔗 Will match each transfer to EquatePlus acquisition date",
                        "info",
                    )
                    update_ui()
                    self._run_ibkr_validation()
                else:
                    self._log("", "info")
                    self._log("═" * 40, "warning")
                    self._log("⚠️ IBKR Not Configured", "warning")
                    self._log("═" * 40, "warning")
                    self._log("💡 Go to Settings to configure IBKR Flex API", "info")
                    self._log(
                        "📋 This will auto-match transfers to acquisition dates", "info"
                    )

            except Exception as ex:
                import traceback

                self._log(f"❌ Sync failed: {str(ex)}", "error")
                self._log(
                    "💡 Tip: Make sure browser is open and you logged in", "warning"
                )
                traceback.print_exc()

                # Re-enable button on error
                sync_button.disabled = False
                sync_button.content = ft.Text(
                    "🔄 Start Sync", color=Colors.TEXT_PRIMARY
                )
                self._safe_update()

        # Run in background thread
        thread = threading.Thread(target=run_sync, daemon=True)
        thread.start()

    # =========================================================================
    # CALCULATOR SCREEN
    # =========================================================================

    def _build_calculator_screen(self):
        """Build the calculator screen"""
        has_data = bool(self.fmv_lookup)

        return ft.Column(
            [
                # Header
                ft.Row(
                    [
                        ft.Column(
                            [
                                ft.Text(
                                    "💰 IBKR Cost Basis Calculator",
                                    size=24,
                                    weight=ft.FontWeight.BOLD,
                                    color=Colors.TEXT_PRIMARY,
                                ),
                                ft.Text(
                                    "Calculate FMV-based cost for position transfers",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                            ],
                            spacing=4,
                        ),
                        ft.Container(expand=True),
                        ft.Container(
                            content=ft.Text(
                                (
                                    f"{len(self.fmv_lookup)} dates"
                                    if has_data
                                    else "No FMV data"
                                ),
                                size=11,
                                color=Colors.TEXT_PRIMARY,
                                weight=ft.FontWeight.W_600,
                            ),
                            bgcolor=Colors.SUCCESS if has_data else Colors.WARNING,
                            padding=ft.padding.symmetric(horizontal=8, vertical=4),
                            border_radius=4,
                        ),
                    ]
                ),
                ft.Container(height=Spacing.LG),
                # Main content
                ft.Row(
                    [
                        # Input card
                        self._build_calc_input_card(),
                        ft.Container(width=Spacing.LG),
                        # Result card
                        self._build_calc_result_card(),
                    ],
                    expand=True,
                ),
            ],
            expand=True,
        )

    def _build_calc_input_card(self):
        """Build calculator input card"""
        # Available dates dropdown
        date_options = [
            ft.dropdown.Option(d) for d in sorted(self.fmv_lookup.keys(), reverse=True)
        ]

        self.calc_date_dropdown = ft.Dropdown(
            label="Acquisition Date",
            options=(
                date_options
                if date_options
                else [ft.dropdown.Option("No dates available")]
            ),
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
        self.calc_cost_display = ft.Text(
            "$0.00", size=32, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS
        )

        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("📝", size=24),
                            ft.Container(width=8),
                            ft.Column(
                                [
                                    ft.Text(
                                        "Lot Details",
                                        size=18,
                                        weight=ft.FontWeight.BOLD,
                                        color=Colors.TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        "Enter acquisition info from IBKR",
                                        size=13,
                                        color=Colors.TEXT_SECONDARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ]
                    ),
                    ft.Container(height=Spacing.LG),
                    # Date and quantity
                    ft.Row(
                        [
                            self.calc_date_dropdown,
                            ft.Container(width=Spacing.MD),
                            self.calc_qty_field,
                        ]
                    ),
                    ft.Container(height=Spacing.LG),
                    ft.Divider(height=1, color=Colors.BORDER),
                    ft.Container(height=Spacing.LG),
                    # Result preview
                    ft.Container(
                        content=ft.Column(
                            [
                                self.calc_fmv_display,
                                ft.Container(height=8),
                                self.calc_cost_display,
                                ft.Container(height=4),
                                ft.Text(
                                    "Total Cost Basis",
                                    size=12,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                            ],
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        padding=Spacing.LG,
                        bgcolor=Colors.BG_ELEVATED,
                        border_radius=8,
                    ),
                    ft.Container(height=Spacing.LG),
                    # Copy button
                    ft.Row(
                        [
                            ft.Button(
                                content=ft.Text(
                                    "📋 Copy to Clipboard", color=Colors.TEXT_PRIMARY
                                ),
                                bgcolor=Colors.RED,
                                style=ft.ButtonStyle(
                                    padding=ft.padding.symmetric(
                                        horizontal=24, vertical=12
                                    ),
                                    shape=ft.RoundedRectangleBorder(radius=8),
                                ),
                                on_click=self._on_copy_click,
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                ],
                expand=True,
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            expand=True,
        )

    def _build_calc_result_card(self):
        """Build calculator result card"""
        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("📋", size=24),
                            ft.Container(width=8),
                            ft.Column(
                                [
                                    ft.Text(
                                        "Instructions",
                                        size=18,
                                        weight=ft.FontWeight.BOLD,
                                        color=Colors.TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        "How to enter in IBKR",
                                        size=13,
                                        color=Colors.TEXT_SECONDARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ]
                    ),
                    ft.Container(height=Spacing.LG),
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "1. Login to IBKR Client Portal",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                                ft.Container(height=4),
                                ft.Text(
                                    "2. Go to Performance & Reports → Tax Documents → Cost Basis",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                                ft.Container(height=4),
                                ft.Text(
                                    "3. Select your account and click Continue",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                                ft.Container(height=4),
                                ft.Text(
                                    "4. Click 'Position Transfer' tab",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                                ft.Container(height=4),
                                ft.Text(
                                    "5. Select the transfer date",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                                ft.Container(height=4),
                                ft.Text(
                                    "6. Enter the Total Cost value for each lot",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                                ft.Container(height=4),
                                ft.Text(
                                    "7. Click Save",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                            ],
                            spacing=4,
                        ),
                        padding=Spacing.MD,
                        bgcolor=Colors.BG_ELEVATED,
                        border_radius=8,
                    ),
                    ft.Container(expand=True),
                    ft.Container(
                        content=ft.Row(
                            [
                                ft.Text("💡", size=16),
                                ft.Container(width=8),
                                ft.Text(
                                    "Use 'Copy to Clipboard' then paste (Ctrl+V) in IBKR",
                                    size=12,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                            ]
                        ),
                        padding=Spacing.MD,
                        bgcolor=Colors.BG_DARK,
                        border_radius=8,
                    ),
                ],
                expand=True,
            ),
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

        self._safe_update()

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
                with open(data_file, "r") as f:
                    data = json.load(f)
                    self.calc2_completed_dates = data.get("completed_dates", [])
        except Exception:
            self.calc2_completed_dates = []

    def _save_calc2_data(self):
        """Save Calculator2 data to persistent storage"""
        import json

        try:
            data_file = Path("data/calc2_completed.json")
            data_file.parent.mkdir(parents=True, exist_ok=True)
            with open(data_file, "w") as f:
                json.dump({"completed_dates": self.calc2_completed_dates}, f, indent=2)
        except Exception as ex:
            self._log(f"Failed to save data: {ex}", "error")

    def _load_ibkr_settings(self):
        """Load IBKR and EquatePlus settings from persistent storage"""
        import json

        try:
            if self.settings_file.exists():
                with open(self.settings_file, "r") as f:
                    data = json.load(f)
                    self.ibkr_account_id = data.get("account_id", "")
                    self.ibkr_flex_token = data.get("flex_token", "")
                    self.ibkr_query_id = data.get("query_id", "")
                    self.ibkr_username = data.get("username", "")
                    self.ibkr_password = data.get("password", "")
                    # EquatePlus credentials
                    self.equateplus_username = data.get("equateplus_username", "")
                    self.equateplus_password = data.get("equateplus_password", "")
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
            with open(self.settings_file, "w") as f:
                json.dump(
                    {
                        "account_id": self.ibkr_account_id,
                        "flex_token": self.ibkr_flex_token,
                        "query_id": self.ibkr_query_id,
                        "username": self.ibkr_username,
                        "password": self.ibkr_password,
                        "equateplus_username": self.equateplus_username,
                        "equateplus_password": self.equateplus_password,
                    },
                    f,
                    indent=2,
                )
            return True
        except Exception as ex:
            self._log(f"Failed to save settings: {ex}", "error")
            return False

    def _is_ibkr_configured(self) -> bool:
        """Check if IBKR Flex API is fully configured"""
        return bool(
            self.ibkr_account_id and self.ibkr_flex_token and self.ibkr_query_id
        )

    async def _validate_ibkr_async(self):
        """
        Validate IBKR cost basis against EquatePlus data using Flex API.

        PRICE-BASED MATCHING ALGORITHM (from Guy's improvements):
        Instead of matching by date or quantity, we match by PURCHASE PRICE.
        This handles:
        1. Date mismatches (EQ shows 1st of month, IBKR shows end of prev month)
        2. Partial transfers (same ESPP purchase split into multiple IBKR lots)
        3. Late transfers (remainder shares transferred months later)
        4. Dividends (no matching purchase price - use IBKR FMV directly)

        Method: Calculate expected purchase price from IBKR FMV, find matching EQ purchase
        Formula: Expected_Price = IBKR_FMV × 0.85 (15% discount)
        """
        from decimal import Decimal
        from datetime import datetime
        from ..ibkr_flex import IBKRFlexClient
        import xml.etree.ElementTree as ET

        self.ibkr_validation = {}
        self.ibkr_validation_summary = None
        self.ibkr_transfer_groups = []  # Keep for UI backward compatibility
        self.ibkr_lots_validated = []  # New: flat list of validated lots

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
            self._log(
                "⏳ Waiting for IBKR to generate report (this can take up to 60 sec)...",
                "info",
            )
            xml_content = await client.get_report(self.ibkr_query_id)

            if not xml_content:
                self._log(
                    "⚠️ Could not fetch IBKR data - check your Flex API settings",
                    "warning",
                )
                for warning in client.warnings:
                    self._log(f"   {warning}", "warning")
                return

            self._log(f"📥 Received {len(xml_content)} bytes from IBKR", "info")

            # Save raw XML for debugging
            try:
                from pathlib import Path

                debug_path = Path("data/ibkr_flex_response.xml")
                debug_path.parent.mkdir(exist_ok=True)
                with open(debug_path, "w") as f:
                    f.write(xml_content)
                self._log(f"   💾 Raw XML saved to: {debug_path}", "info")
            except Exception as save_ex:
                self._log(f"   Could not save XML: {save_ex}", "warning")

            # Parse sell-trade Lot elements (FIFO breakdowns with acquisition dates)
            ibkr_lots = client.parse_lots(xml_content, symbol="IBM")
            self._log(
                f"   Found {len(ibkr_lots)} IBM lots in Flex report (historical)",
                "info",
            )

            # Parse ONLY current open positions (what you actually hold now)
            ibkr_open_positions = client.parse_open_positions(xml_content, symbol="IBM")
            current_shares = sum(pos.quantity for pos in ibkr_open_positions)
            current_cost = sum(pos.cost_basis for pos in ibkr_open_positions)
            self._log(
                f"   Current holdings: {current_shares:.4f} shares, ${current_cost:.2f} cost basis",
                "info",
            )

            # Store current holdings for Portfolio Summary
            self.ibkr_current_holdings = {
                "shares": float(current_shares),
                "cost_basis": float(current_cost),
                "positions": ibkr_open_positions,
            }

            # Parse transfers with their sub-lots and enrich with acquisition dates
            from ..ibkr_flex import enrich_transfers_with_sell_lots

            ibkr_transfers = client.parse_transfers_with_lots(
                xml_content, symbol="IBM", direction="IN"
            )
            self._log(f"   Found {len(ibkr_transfers)} IBM incoming transfers", "info")

            orphan_lots = enrich_transfers_with_sell_lots(ibkr_transfers, ibkr_lots)
            self._log(
                f"   Enriched transfers ({sum(len(t.lots) for t in ibkr_transfers)} sub-lots), "
                f"{len(orphan_lots)} orphan lots",
                "info",
            )

            # Show debug warnings from parser
            for warning in client.warnings:
                if warning.startswith("DEBUG:"):
                    self._log(
                        f"   {warning}", "debug"
                    )
                else:
                    self._log(f"   ⚠️ {warning}", "warning")

            # ============================================================
            # PRICE-BASED MATCHING ALGORITHM
            # ============================================================
            eq_by_price = {}
            eq_all_purchases = []

            for lot in self.sync_data.calculated_lots:
                acq_date = lot.acquisition_date
                purchase_price = Decimal(str(lot.purchase_price))

                lot_info = {
                    "price": purchase_price.quantize(Decimal("0.01")),
                    "fmv": Decimal(str(lot.fmv)),
                    "quantity": Decimal(str(lot.quantity)),
                    "date": acq_date,
                }
                eq_all_purchases.append(lot_info)

                price_bucket = int(purchase_price)
                if price_bucket not in eq_by_price:
                    eq_by_price[price_bucket] = []
                eq_by_price[price_bucket].append(lot_info)

            self._log(
                f"   Built price-based lookup with {len(eq_all_purchases)} EQ purchases across {len(eq_by_price)} price buckets",
                "info",
            )

            def find_eq_by_price(expected_price, tolerance=Decimal("2.0")):
                """Find EQ purchase that matches the expected price within tolerance"""
                matches = []
                price_bucket = int(expected_price)
                for bucket in [price_bucket - 1, price_bucket, price_bucket + 1]:
                    for eq in eq_by_price.get(bucket, []):
                        diff = abs(eq["price"] - expected_price)
                        if diff < tolerance:
                            matches.append((eq, diff))

                if matches:
                    matches.sort(key=lambda x: x[1])
                    return matches[0][0], matches[0][1]
                return None, None

            total_eq_shares = sum(
                Decimal(str(lot.quantity)) for lot in self.sync_data.calculated_lots
            )
            total_eq_fmv_cost = sum(
                Decimal(str(lot.quantity)) * Decimal(str(lot.fmv))
                for lot in self.sync_data.calculated_lots
            )

            # ============================================================
            # VALIDATE LOTS AND BUILD TRANSFER-GROUPED DATA
            # ============================================================
            self.ibkr_lots_validated = []
            total_ibkr_shares = Decimal("0")
            total_ibkr_cost = Decimal("0")
            total_correct_cost = Decimal("0")
            total_delta = Decimal("0")
            matched_count = 0
            unmatched_count = 0

            def _validate_lot(lot_qty, lot_cost_basis, lot_cost_per_share, acq_date, transfer_date_val):
                """Validate a single lot against EquatePlus and return a validated-lot dict."""
                nonlocal total_ibkr_shares, total_ibkr_cost, total_correct_cost, total_delta
                nonlocal matched_count, unmatched_count

                qty = Decimal(str(lot_qty))
                cost_basis = Decimal(str(lot_cost_basis))
                cps = Decimal(str(lot_cost_per_share))

                total_ibkr_shares += qty
                total_ibkr_cost += cost_basis

                date_str = (
                    acq_date.strftime("%Y-%m-%d")
                    if hasattr(acq_date, "strftime")
                    else str(acq_date)
                )
                transfer_date_str = (
                    transfer_date_val.strftime("%Y-%m-%d")
                    if hasattr(transfer_date_val, "strftime")
                    else str(transfer_date_val)
                )

                matched_eq_direct, diff_direct = find_eq_by_price(
                    cps, tolerance=Decimal("2.0")
                )
                expected_if_fmv = cps * Decimal("0.85")
                matched_eq_fmv, diff_fmv = find_eq_by_price(
                    expected_if_fmv, tolerance=Decimal("2.0")
                )

                matched_eq = None
                if matched_eq_direct and matched_eq_fmv:
                    matched_eq = matched_eq_direct if diff_direct <= diff_fmv else matched_eq_fmv
                elif matched_eq_direct:
                    matched_eq = matched_eq_direct
                elif matched_eq_fmv:
                    matched_eq = matched_eq_fmv

                if matched_eq:
                    eq_fmv = matched_eq["fmv"]
                    correct_cost = qty * eq_fmv
                    delta = float(cost_basis) - float(correct_cost)
                    total_correct_cost += correct_cost
                    total_delta += Decimal(str(delta))
                    matched_count += 1

                    status = "ok" if abs(delta) < 3.0 else "wrong"

                    eq_date_str = (
                        matched_eq["date"].strftime("%Y-%m-%d")
                        if hasattr(matched_eq["date"], "strftime")
                        else str(matched_eq["date"])
                    )
                    if eq_date_str != date_str:
                        self._log(
                            f"   📦 {date_str}: Matched to EQ {eq_date_str} by price (IBKR ${cps:.2f} ~ EQ ${matched_eq['price']:.2f})",
                            "info",
                        )

                    return {
                        "date": acq_date,
                        "date_str": date_str,
                        "transfer_date": transfer_date_val,
                        "transfer_date_str": transfer_date_str,
                        "quantity": float(qty),
                        "ibkr_cost": float(cost_basis),
                        "ibkr_cost_per_share": float(cps),
                        "fmv": float(eq_fmv),
                        "correct_cost": float(correct_cost),
                        "delta": delta,
                        "status": status,
                        "matched": True,
                        "match_type": "espp",
                        "matched_eq_date": eq_date_str,
                    }
                else:
                    unmatched_count += 1
                    correct_cost = cost_basis
                    delta = 0.0
                    is_dividend = float(qty) < 1.0

                    if is_dividend:
                        status = "dividend"
                        match_type = "dividend"
                        self._log(
                            f"   💰 {date_str}: Dividend ({float(qty):.4f} shares) - IBKR cost ${cps:.2f}",
                            "info",
                        )
                    else:
                        status = "old_espp"
                        match_type = "old_espp"
                        self._log(
                            f"   📦 {date_str}: Old ESPP ({float(qty):.4f} shares, no EQ data) - IBKR cost ${cps:.2f}",
                            "info",
                        )

                    return {
                        "date": acq_date,
                        "date_str": date_str,
                        "transfer_date": transfer_date_val,
                        "transfer_date_str": transfer_date_str,
                        "quantity": float(qty),
                        "ibkr_cost": float(cost_basis),
                        "ibkr_cost_per_share": float(cps),
                        "fmv": float(cps),
                        "correct_cost": float(correct_cost),
                        "delta": delta,
                        "status": status,
                        "matched": False,
                        "match_type": match_type,
                    }

            # Validate lots from enriched transfers (primary source)
            for transfer in ibkr_transfers:
                for tl in transfer.lots:
                    acq = tl.acquisition_date or transfer.transfer_date
                    cost_basis = tl.cost_basis if tl.cost_basis is not None else Decimal("0")
                    cps = tl.cost_per_share if tl.cost_per_share is not None else (
                        cost_basis / tl.quantity if tl.quantity > 0 else Decimal("0")
                    )
                    validated = _validate_lot(
                        tl.quantity, cost_basis, cps, acq, transfer.transfer_date
                    )
                    self.ibkr_lots_validated.append(validated)

            # Validate orphan lots (sell lots not matched to any transfer)
            for ol in orphan_lots:
                validated = _validate_lot(
                    ol.quantity, ol.cost_basis, ol.cost_per_share,
                    ol.acquisition_date, ol.acquisition_date,
                )
                self.ibkr_lots_validated.append(validated)

            self.ibkr_lots_validated.sort(key=lambda x: x["date"], reverse=True)

            # ============================================================
            # BUILD ibkr_transfer_groups KEYED BY TRANSFER DATE
            # ============================================================
            transfer_group_map = {}
            orphan_validated = []

            for lot in self.ibkr_lots_validated:
                t_str = lot["transfer_date_str"]
                d_str = lot["date_str"]
                if t_str == d_str and not any(
                    t.transfer_date.strftime("%Y-%m-%d") == t_str for t in ibkr_transfers
                ):
                    orphan_validated.append(lot)
                else:
                    if t_str not in transfer_group_map:
                        transfer_group_map[t_str] = []
                    transfer_group_map[t_str].append(lot)

            for t_str in sorted(transfer_group_map.keys(), reverse=True):
                lots = transfer_group_map[t_str]
                child_lots = []
                for lot in lots:
                    child_lots.append(
                        {
                            "quantity": lot["quantity"],
                            "acquisition_date": lot["date"],
                            "acquisition_date_str": lot["date_str"],
                            "fmv": lot["fmv"],
                            "expected_cost": lot["correct_cost"],
                            "status": (
                                "matched"
                                if lot["status"] in ["ok", "wrong"]
                                else lot["status"]
                            ),
                            "ibkr_cost": lot["ibkr_cost"],
                            "delta": lot["delta"],
                            "validation_status": lot["status"],
                        }
                    )

                transfer_date = lots[0]["transfer_date"]
                matched_in_group = sum(1 for l in child_lots if l["status"] == "matched")
                unmatched_in_group = sum(1 for l in child_lots if l["status"] != "matched")

                self.ibkr_transfer_groups.append(
                    {
                        "transfer_date": transfer_date,
                        "transfer_date_str": t_str,
                        "total_qty": sum(l["quantity"] for l in child_lots),
                        "lots": child_lots,
                        "total_expected_cost": sum(l["expected_cost"] for l in child_lots),
                        "matched_count": matched_in_group,
                        "unmatched_count": unmatched_in_group,
                    }
                )

            # Add orphan lots as individual groups (dividends, old ESPP, etc.)
            for lot in orphan_validated:
                child = {
                    "quantity": lot["quantity"],
                    "acquisition_date": lot["date"],
                    "acquisition_date_str": lot["date_str"],
                    "fmv": lot["fmv"],
                    "expected_cost": lot["correct_cost"],
                    "status": (
                        "matched"
                        if lot["status"] in ["ok", "wrong"]
                        else lot["status"]
                    ),
                    "ibkr_cost": lot["ibkr_cost"],
                    "delta": lot["delta"],
                    "validation_status": lot["status"],
                }
                self.ibkr_transfer_groups.append(
                    {
                        "transfer_date": lot["date"],
                        "transfer_date_str": lot["date_str"],
                        "total_qty": lot["quantity"],
                        "lots": [child],
                        "total_expected_cost": lot["correct_cost"],
                        "matched_count": 1 if child["status"] == "matched" else 0,
                        "unmatched_count": 0 if child["status"] == "matched" else 1,
                        "is_orphan": True,
                    }
                )

            # ============================================================
            # LOG SUMMARY
            # ============================================================
            self._log(
                f"📊 IBKR: {total_ibkr_shares:.4f} shares, ${total_ibkr_cost:.2f} total cost basis",
                "info",
            )
            self._log(
                f"📊 EquatePlus: {total_eq_shares:.5f} shares, ${total_eq_fmv_cost:.2f} expected FMV cost",
                "info",
            )
            self._log(f"📊 Matched {matched_count} IBKR lots to EquatePlus FMV", "info")

            # Count statuses
            ok_count = sum(
                1 for lot in self.ibkr_lots_validated if lot["status"] == "ok"
            )
            wrong_count = sum(
                1 for lot in self.ibkr_lots_validated if lot["status"] == "wrong"
            )
            dividend_count = sum(
                1 for lot in self.ibkr_lots_validated if lot["status"] == "dividend"
            )
            old_espp_count = sum(
                1 for lot in self.ibkr_lots_validated if lot["status"] == "old_espp"
            )

            if dividend_count > 0:
                self._log(
                    f"💰 {dividend_count} lots identified as dividends (< 1 share, IBKR FMV correct)",
                    "info",
                )
            if old_espp_count > 0:
                self._log(
                    f"📦 {old_espp_count} lots identified as old ESPP (≥ 1 share, no EQ data - verify FMV manually)",
                    "warning",
                )

            self._log("", "info")
            if wrong_count > 0:
                self._log(f"❌ COST BASIS ISSUES FOUND in {wrong_count} lots!", "error")
                self._log(f"   Total delta: ${float(total_delta):.2f}", "error")
                if total_delta > 0:
                    self._log(
                        f"   ⚠️ IBKR cost is ${float(total_delta):.2f} HIGHER than FMV - you're OVERPAYING taxes!",
                        "warning",
                    )
                else:
                    self._log(
                        f"   ⚠️ IBKR cost is ${abs(float(total_delta)):.2f} LOWER than FMV - potential tax issue",
                        "warning",
                    )
            elif ok_count > 0:
                self._log(
                    f"✅ All {ok_count} matched lots have correct cost basis!",
                    "success",
                )

            # Populate ibkr_validation dict for backward compatibility with existing UI
            self.ibkr_validation = {}
            for lot in self.ibkr_lots_validated:
                if lot["matched"]:
                    self.ibkr_validation[lot["date_str"]] = {
                        "status": lot["status"],
                        "ibkr_cost": lot["ibkr_cost"],
                        "correct_cost": lot["correct_cost"],
                        "quantity": lot["quantity"],
                        "fmv": lot["fmv"],
                        "delta": lot["delta"],
                    }

            # Store summary (compatible with both old and new UI)
            cost_diff = float(total_eq_fmv_cost) - float(total_ibkr_cost)
            cost_diff_pct = (
                (cost_diff / float(total_eq_fmv_cost) * 100)
                if total_eq_fmv_cost > 0
                else 0
            )

            self.ibkr_validation_summary = {
                "total": len(ibkr_lots),  # Total IBKR lots
                "total_transfers": len(
                    self.ibkr_transfer_groups
                ),  # For UI compatibility
                "total_lots": matched_count + unmatched_count,
                "ok": ok_count,
                "wrong": wrong_count,
                "dividend": dividend_count,
                "old_espp": old_espp_count,
                "missing": 0,
                "matched": matched_count,
                "unmatched": unmatched_count,
                "needs_entry": 0,
                "ibkr_total_shares": float(total_ibkr_shares),
                "ibkr_total_cost": float(total_ibkr_cost),
                "eq_total_shares": float(total_eq_shares),
                "eq_total_fmv_cost": float(total_eq_fmv_cost),
                "total_expected_cost": float(
                    total_correct_cost
                ),  # For UI compatibility
                "cost_difference": cost_diff,
                "cost_difference_pct": cost_diff_pct,
                "total_delta": float(total_delta),
                "matched_lots": matched_count,
                "unmatched_lots": unmatched_count,
            }

            if wrong_count > 0:
                self._log(
                    f"📋 {wrong_count} lots have WRONG cost basis - click to see delta and copy correct FMV",
                    "warning",
                )
            elif ok_count > 0:
                self._log(f"✅ All {ok_count} lots have correct cost basis!", "success")

            # Final success message
            self._log("", "info")
            self._log("═" * 50, "success")
            self._log("🎉 SYNC COMPLETE - ALL DATA RETRIEVED!", "success")
            self._log("═" * 50, "success")
            self._log("", "info")
            self._log("✅ EquatePlus data: Synced successfully", "success")
            self._log("✅ IBKR data: Validated against EquatePlus", "success")

            # Show current holdings info
            if hasattr(self, "ibkr_current_holdings") and self.ibkr_current_holdings:
                curr_shares = self.ibkr_current_holdings["shares"]
                curr_cost = self.ibkr_current_holdings["cost_basis"]
                self._log(
                    f"📊 Current IBKR holdings: {curr_shares:.4f} shares (${curr_cost:.2f} cost basis)",
                    "info",
                )
                if curr_shares < 0.01:
                    self._log(
                        "   (You've sold all your shares - showing historical validation)",
                        "info",
                    )

            if wrong_count == 0 and ok_count > 0:
                self._log("", "info")
                self._log(
                    "🛡️ YOU ARE SAFE! All cost basis values are correct! =)", "success"
                )
                self._log(
                    "   No action needed - your IBKR cost basis matches FMV.", "info"
                )
            elif wrong_count > 0:
                self._log("", "info")
                self._log(
                    f"⚠️ ACTION NEEDED: {wrong_count} lots need cost basis correction",
                    "warning",
                )
                self._log("   Click on lots marked ❌ to copy correct values", "info")
            self._log("", "info")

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
            self._log(
                "💡 Tip: Go to Settings to save credentials for auto-login", "info"
            )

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
                for lot in group["lots"]:
                    # Find matching IBKR lot by quantity
                    for ibkr_lot in ibkr_lots:
                        if abs(lot["quantity"] - float(ibkr_lot.quantity)) < 0.01:
                            lot["ibkr_actual_cost"] = float(ibkr_lot.total_cost)
                            lot["ibkr_actual_acq_date"] = (
                                ibkr_lot.acquisition_date.strftime("%Y-%m-%d")
                            )

                            # Check if matches expected
                            if lot["expected_cost"]:
                                delta = lot["ibkr_actual_cost"] - lot["expected_cost"]
                                lot["cost_delta"] = delta
                                if abs(delta) < 1.0:
                                    lot["verification_status"] = "ok"
                                    matched_count += 1
                                else:
                                    lot["verification_status"] = "wrong"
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
                self._log(
                    f"   • {wrong_count} lots need cost basis update ⚠️", "warning"
                )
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
        self.ibkr_lots_validated = []  # Also build for new data structure

        # Group lots by simulated transfer dates (every 2-3 lots = 1 transfer)
        transfer_date = datetime.now().date() - timedelta(
            days=180
        )  # Start 6 months ago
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
                    {"qty": qty1, "lot": lot},
                    {"qty": qty2, "lot": lot},
                ]
            else:
                sub_lots = [{"qty": float(lot.quantity), "lot": lot}]

            for sub_lot_data in sub_lots:
                qty = sub_lot_data["qty"]
                eq_lot = sub_lot_data["lot"]
                acq_date_str = (
                    eq_lot.acquisition_date.strftime("%Y-%m-%d")
                    if hasattr(eq_lot.acquisition_date, "strftime")
                    else str(eq_lot.acquisition_date)
                )
                fmv = float(eq_lot.fmv)
                expected_cost = qty * fmv

                # 80% matched, 20% unmatched for demo
                if random.random() < 0.8:
                    status = "matched"
                    matched_count += 1
                    total_expected_cost += expected_cost
                else:
                    status = "unmatched"
                    acq_date_str = "Unknown"
                    fmv = None
                    expected_cost = None
                    unmatched_count += 1

                lot_data = {
                    "quantity": qty,
                    "acquisition_date": (
                        eq_lot.acquisition_date if status == "matched" else None
                    ),
                    "acquisition_date_str": acq_date_str,
                    "fmv": fmv,
                    "expected_cost": expected_cost,
                    "status": status,
                    "validation_status": (
                        "ok" if status == "matched" else "dividend"
                    ),  # For UI compatibility
                }
                current_transfer_lots.append(lot_data)
                current_transfer_qty += qty

                # Also add to flat validated list (for new data structure)
                demo_ibkr_cost = (
                    expected_cost if expected_cost else qty * 200.0
                )
                self.ibkr_lots_validated.append(
                    {
                        "date": eq_lot.acquisition_date,
                        "date_str": (
                            acq_date_str
                            if acq_date_str != "Unknown"
                            else transfer_date.strftime("%Y-%m-%d")
                        ),
                        "transfer_date": transfer_date,
                        "transfer_date_str": transfer_date.strftime("%Y-%m-%d"),
                        "quantity": qty,
                        "ibkr_cost": demo_ibkr_cost,
                        "ibkr_cost_per_share": demo_ibkr_cost / qty if qty > 0 else 0,
                        "fmv": fmv if fmv else 200.0,
                        "correct_cost": (
                            expected_cost if expected_cost else demo_ibkr_cost
                        ),
                        "delta": 0.0 if status == "matched" else 0.0,
                        "status": "ok" if status == "matched" else "dividend",
                        "matched": status == "matched",
                        "match_type": "espp" if status == "matched" else "dividend",
                    }
                )

            # Every 2-3 lots, create a new transfer group
            if (i + 1) % 2 == 0 or i == len(self.sync_data.calculated_lots) - 1:
                if current_transfer_lots:
                    # Create transfer group
                    transfer_date_str = transfer_date.strftime("%Y-%m-%d")
                    group_expected_cost = sum(
                        l.get("expected_cost", 0) or 0 for l in current_transfer_lots
                    )

                    self.ibkr_transfer_groups.append(
                        {
                            "transfer_date": transfer_date,
                            "transfer_date_str": transfer_date_str,
                            "total_qty": current_transfer_qty,
                            "lots": current_transfer_lots,
                            "total_expected_cost": group_expected_cost,
                            "matched_count": sum(
                                1
                                for l in current_transfer_lots
                                if l["status"] == "matched"
                            ),
                            "unmatched_count": sum(
                                1
                                for l in current_transfer_lots
                                if l["status"] == "unmatched"
                            ),
                        }
                    )

                    # Reset for next transfer
                    current_transfer_lots = []
                    current_transfer_qty = 0.0
                    transfer_date += timedelta(
                        days=random.randint(25, 35)
                    )  # Next transfer in ~1 month

        # Reverse for display (newest first)
        self.ibkr_transfer_groups.reverse()

        # Store summary (compatible with both old and new UI)
        total_transfers = len(self.ibkr_transfer_groups)
        total_lots = matched_count + unmatched_count

        self.ibkr_validation_summary = {
            "total": total_lots,
            "total_transfers": total_transfers,
            "total_lots": total_lots,
            "ok": matched_count,  # In demo, all matched are OK
            "wrong": 0,
            "dividend": unmatched_count,  # Unmatched treated as dividend for demo
            "old_espp": 0,  # Demo doesn't have old ESPP lots
            "missing": 0,
            "matched": matched_count,
            "unmatched": unmatched_count,
            "needs_entry": 0,
            "total_expected_cost": total_expected_cost,
            "ibkr_total_shares": sum(g["total_qty"] for g in self.ibkr_transfer_groups),
            "ibkr_total_cost": total_expected_cost,
            "eq_total_shares": sum(
                float(lot.quantity) for lot in self.sync_data.calculated_lots
            ),
            "eq_total_fmv_cost": sum(
                float(lot.quantity) * float(lot.fmv)
                for lot in self.sync_data.calculated_lots
            ),
            "cost_difference": 0.0,
            "cost_difference_pct": 0.0,
            "total_delta": 0.0,
            "matched_lots": matched_count,
            "unmatched_lots": unmatched_count,
        }

        # Set current holdings so Portfolio Summary has data in demo mode
        demo_total_shares = sum(lot["quantity"] for lot in self.ibkr_lots_validated)
        demo_total_cost = sum(lot.get("ibkr_cost", 0) or 0 for lot in self.ibkr_lots_validated)
        self.ibkr_current_holdings = {
            "shares": demo_total_shares,
            "cost_basis": demo_total_cost,
            "positions": [],
        }

        # Log results
        self._log(
            f"🎭 Demo IBKR Validation: {total_transfers} transfers, {matched_count} lots matched, {unmatched_count} dividends",
            "warning",
        )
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

        transfer_date_str = transfer_group["transfer_date_str"]
        lots = transfer_group["lots"]

        # Filter only matched lots (with valid acquisition dates and FMV)
        matched_lots = [
            lot for lot in lots if lot["status"] == "matched" and lot["fmv"] is not None
        ]

        if not matched_lots:
            self._log(
                f"⚠️ No matched lots to export for transfer {transfer_date_str}",
                "warning",
            )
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
                        if user_dir.is_dir() and user_dir.name not in [
                            "Public",
                            "Default",
                            "Default User",
                            "All Users",
                        ]:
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
            with open(filepath, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)

                # Write header - IBKR compatible format
                writer.writerow(
                    [
                        "Symbol",
                        "Quantity",
                        "Acquisition Date",
                        "Cost Basis",
                        "FMV Per Share",
                        "Transfer Date",
                        "Lot",
                    ]
                )

                # Write each lot
                for i, lot in enumerate(matched_lots):
                    lot_letter = chr(65 + i)  # A, B, C...
                    qty = lot["quantity"]
                    acq_date = lot["acquisition_date_str"]
                    fmv = lot["fmv"]
                    cost_basis = lot["expected_cost"]

                    # Format acquisition date as YYYYMMDD for IBKR
                    acq_date_formatted = acq_date.replace("-", "")

                    writer.writerow(
                        [
                            "IBM",
                            f"{qty:.5f}",
                            acq_date_formatted,
                            f"{cost_basis:.2f}",
                            f"{fmv:.2f}",
                            transfer_date_str.replace("-", ""),
                            f"Lot {lot_letter}",
                        ]
                    )

            # Log success with clear location info
            self._log(f"", "info")
            self._log(
                f"═══════════════════════════════════════════════════════", "success"
            )
            self._log(f"📥 CSV DOWNLOADED SUCCESSFULLY", "success")
            self._log(
                f"═══════════════════════════════════════════════════════", "success"
            )
            self._log(f"📄 File: {filename}", "info")
            self._log(f"📁 Location: {display_path}", "info")

            # Determine environment type for display
            if location_type == "wsl":
                env_type = "WSL (Windows)"
                full_path = f"{display_path}\\{filename}"
                self._log(f"💡 Open Windows File Explorer → Downloads folder", "info")
            elif location_type == "linux":
                env_type = "Linux"
                full_path = f"{display_path}/{filename}"
                self._log(f"💡 Open your file manager → Downloads folder", "info")
            else:
                env_type = "Local"
                full_path = f"{display_path}/{filename}"
                self._log(f"💡 File saved in application data folder", "info")

            self._log(
                f"📊 Contains {len(matched_lots)} lots for transfer {transfer_date_str}",
                "info",
            )
            self._log(
                f"═══════════════════════════════════════════════════════", "success"
            )

            # Show popup dialog
            def close_dialog(e):
                dialog.open = False
                self._safe_update()

            dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text("✅ CSV Exported Successfully!", color=Colors.SUCCESS),
                content=ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(
                                f"Environment: {env_type}",
                                size=12,
                                color=Colors.TEXT_SECONDARY,
                            ),
                            ft.Container(height=8),
                            ft.Text(
                                "File saved to:", size=12, color=Colors.TEXT_SECONDARY
                            ),
                            ft.Container(
                                content=ft.Text(
                                    full_path,
                                    size=11,
                                    color=Colors.TEXT_PRIMARY,
                                    selectable=True,
                                ),
                                bgcolor=Colors.BG_ELEVATED,
                                padding=ft.padding.all(10),
                                border_radius=6,
                            ),
                            ft.Container(height=8),
                            ft.Text(
                                f"Transfer date: {transfer_date_str}",
                                size=12,
                                color=Colors.TEXT_TERTIARY,
                            ),
                            ft.Text(
                                f"Total lots exported: {len(matched_lots)}",
                                size=12,
                                color=Colors.TEXT_TERTIARY,
                            ),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                    width=450,
                ),
                actions=[
                    ft.TextButton("OK", on_click=close_dialog),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
            self.page.overlay.append(dialog)
            dialog.open = True
            self._safe_update()

        except Exception as e:
            self._log(f"❌ Failed to generate CSV: {str(e)}", "error")
            import traceback

            traceback.print_exc()

            # Show error dialog
            def close_error_dialog(e):
                error_dialog.open = False
                self._safe_update()

            error_dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text("❌ Export Failed", color=Colors.ERROR),
                content=ft.Text(f"Error: {e}", size=12, color=Colors.TEXT_SECONDARY),
                actions=[
                    ft.TextButton("OK", on_click=close_error_dialog),
                ],
            )
            self.page.overlay.append(error_dialog)
            error_dialog.open = True
            self._safe_update()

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
                transfer_count = (
                    len(self.ibkr_transfer_groups)
                    if hasattr(self, "ibkr_transfer_groups")
                    else 0
                )
                self._log(
                    f"🔄 Rebuilding UI with {transfer_count} transfer groups...", "info"
                )

                new_screen = self._build_sync_screen()
                self.content_area.content = ft.Column(
                    [new_screen], scroll=ft.ScrollMode.AUTO
                )
                self._safe_update()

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
            acq_dates = sorted(
                set(
                    (
                        lot.acquisition_date.strftime("%Y-%m-%d")
                        if hasattr(lot.acquisition_date, "strftime")
                        else str(lot.acquisition_date)
                    )
                    for lot in self.sync_data.calculated_lots
                ),
                reverse=True,
            )

        # Build instructions
        instructions = ft.Container(
            content=ft.Column(
                [
                    ft.Text(
                        "Instructions",
                        size=16,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Container(height=8),
                    self._calc2_step("Step 1:", "Log in to IBKR Portal"),
                    self._calc2_step(
                        "Step 2:", "Go to Performance & Reports > Tax Documents"
                    ),
                    self._calc2_step("Step 3:", "Click 'Cost Basis' tab"),
                    self._calc2_step("Step 4:", "Click 'Position Transfer' section"),
                    self._calc2_step(
                        "Step 5:", "Select your account from the dropdown"
                    ),
                    self._calc2_step(
                        "Step 6:",
                        "Fill in the Transfer Date from IBKR below",
                        is_new=True,
                    ),
                    ft.Container(
                        content=ft.Text(
                            "Example format: Jan 15, 2025 or Dec 04, 2025",
                            size=12,
                            color=Colors.TEXT_TERTIARY,
                            italic=True,
                        ),
                        padding=ft.padding.only(left=20, top=5),
                    ),
                ]
            ),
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
            value=getattr(self, "calc2_account_number", ""),
            on_change=self._on_calc2_account_change,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            width=150,
        )

        transfer_date_card = ft.Container(
            content=ft.Column(
                [
                    ft.Text(
                        "Step 7: Enter Transfer Date & Account",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.SUCCESS,
                    ),
                    ft.Container(height=8),
                    ft.Row(
                        [
                            self.calc2_date_input,
                            self.calc2_account_input,
                        ],
                        spacing=10,
                    ),
                    ft.Container(height=10),
                    ft.ElevatedButton(
                        content=ft.Text("Save Transfer Date"),
                        bgcolor=Colors.RED,
                        color="white",
                        on_click=self._on_calc2_save_date,
                    ),
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            padding=15,
            border_radius=8,
            border=ft.border.all(2, Colors.RED),
        )

        # Lots entry section
        self.calc2_lots_column = ft.Column([], spacing=10)
        self._rebuild_calc2_lots(acq_dates)

        lots_card = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(
                                "Step 8: Add Lots",
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=Colors.SUCCESS,
                            ),
                            ft.Container(expand=True),
                            ft.Text(
                                f"Transfer: {self.calc2_transfer_date or 'Not set'}",
                                size=12,
                                color=Colors.TEXT_TERTIARY,
                            ),
                        ]
                    ),
                    ft.Container(height=10),
                    self.calc2_lots_column,
                    ft.Container(height=10),
                    ft.OutlinedButton(
                        content=ft.Text("+ Add Another Lot"),
                        on_click=lambda e: self._add_calc2_lot(acq_dates),
                    ),
                    ft.Container(height=15),
                    ft.Row(
                        [
                            ft.Container(expand=True),
                            ft.ElevatedButton(
                                content=ft.Text("Mark as Done"),
                                bgcolor=Colors.SUCCESS,
                                color="white",
                                on_click=self._on_calc2_mark_done,
                            ),
                        ]
                    ),
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            padding=15,
            border_radius=8,
            border=ft.border.all(2, Colors.SUCCESS),
        )

        # Completed dates list (clickable)
        completed_items = []
        for idx, item in enumerate(self.calc2_completed_dates):
            account_str = item.get("account", "")
            item_idx = idx  # Capture for closure

            def on_click(e, i=item_idx):
                self._show_completed_details(i)

            completed_items.append(
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Text("▶", size=12, color=Colors.TEXT_TERTIARY),
                            ft.Text(
                                item.get("date", ""),
                                size=13,
                                weight=ft.FontWeight.W_500,
                                color=Colors.TEXT_PRIMARY,
                            ),
                            ft.Text(
                                f"({account_str})" if account_str else "",
                                size=11,
                                color=Colors.TEXT_TERTIARY,
                            ),
                            ft.Text(
                                f"{item.get('lots_count', 0)} lots",
                                size=12,
                                color=Colors.TEXT_TERTIARY,
                            ),
                            ft.Container(expand=True),
                            ft.Text("✓ Done", size=12, color=Colors.SUCCESS),
                        ]
                    ),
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
                ft.Text(
                    "No completed dates yet",
                    size=12,
                    color=Colors.TEXT_TERTIARY,
                    italic=True,
                )
            )

        completed_card = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(
                                "Completed Transfer Dates",
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=Colors.TEXT_PRIMARY,
                            ),
                            ft.Container(expand=True),
                            ft.Container(
                                content=ft.Text(
                                    f"{len(self.calc2_completed_dates)} completed",
                                    size=12,
                                    color=Colors.SUCCESS,
                                ),
                                bgcolor=Colors.BG_DARK,
                                padding=ft.padding.symmetric(horizontal=10, vertical=4),
                                border_radius=12,
                            ),
                        ]
                    ),
                    ft.Text(
                        "Click on a date to view details, edit, or delete",
                        size=12,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=10),
                    ft.Column(completed_items, spacing=8),
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            padding=15,
            border_radius=8,
            border=ft.border.all(1, Colors.BORDER),
        )

        # Main layout
        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(
                            "Calculator - IBKR Cost Basis",
                            size=24,
                            weight=ft.FontWeight.BOLD,
                            color=Colors.TEXT_PRIMARY,
                        ),
                    ]
                ),
                ft.Text(
                    "Track transfer dates and calculate cost basis for IBKR",
                    size=13,
                    color=Colors.TEXT_SECONDARY,
                ),
                ft.Container(height=15),
                instructions,
                ft.Container(height=15),
                transfer_date_card,
                ft.Container(height=15),
                lots_card,
                ft.Container(height=15),
                completed_card,
            ],
            scroll=ft.ScrollMode.AUTO,
        )

    def _calc2_step(self, number: str, text: str, is_new: bool = False):
        """Create a step item"""
        return ft.Container(
            content=ft.Row(
                [
                    ft.Text(
                        number,
                        size=13,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.SUCCESS if is_new else Colors.RED,
                    ),
                    ft.Container(width=8),
                    ft.Text(text, size=13, color=Colors.TEXT_PRIMARY),
                    ft.Container(
                        content=ft.Text("NEW", size=10, color="white"),
                        bgcolor=Colors.SUCCESS,
                        padding=ft.padding.symmetric(horizontal=6, vertical=2),
                        border_radius=3,
                        visible=is_new,
                    ),
                ]
            ),
            padding=ft.padding.symmetric(vertical=6, horizontal=12),
            bgcolor=Colors.BG_DARK if is_new else Colors.BG_ELEVATED,
            border_radius=4,
            border=ft.border.only(
                left=ft.BorderSide(3, Colors.SUCCESS if is_new else Colors.RED)
            ),
        )

    def _rebuild_calc2_lots(self, acq_dates: list):
        """Rebuild the lots column"""
        self.calc2_lots_column.controls.clear()

        if not self.calc2_lots:
            # Add one empty lot by default
            self.calc2_lots.append(
                {"acq_date": "", "quantity": "", "fmv": 0, "total": 0}
            )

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
        fmv = self.fmv_lookup.get(lot.get("acq_date", ""), 0)
        # Safe float conversion with error handling
        try:
            quantity = float(lot.get("quantity", 0) or 0)
        except (ValueError, TypeError):
            quantity = 0
        total = fmv * quantity

        # Copy button
        def on_copy(e, idx=index):
            self._copy_calc2_lot(idx)

        # Date change handler
        def on_date_change(e, idx=index):
            self.calc2_lots[idx]["acq_date"] = e.control.value
            self._refresh_calc2_lots(acq_dates)

        # Quantity change handler (on_blur to avoid losing focus on each keystroke)
        def on_qty_blur(e, idx=index):
            self.calc2_lots[idx]["quantity"] = e.control.value
            self._refresh_calc2_lots(acq_dates)

        return ft.Container(
            content=ft.Row(
                [
                    # Copy button
                    ft.TextButton(
                        "Copy",
                        tooltip="Copy total cost to clipboard",
                        on_click=on_copy,
                        style=ft.ButtonStyle(bgcolor=Colors.BG_DARK),
                    ),
                    # Acquisition Date dropdown
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "Acquisition Date",
                                    size=10,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                                ft.Dropdown(
                                    value=lot.get("acq_date", ""),
                                    options=options,
                                    on_select=on_date_change,
                                    width=150,
                                    text_size=12,
                                    content_padding=8,
                                ),
                            ],
                            spacing=2,
                        ),
                    ),
                    # Quantity input
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "Quantity", size=10, color=Colors.TEXT_TERTIARY
                                ),
                                ft.TextField(
                                    value=str(lot.get("quantity", "")),
                                    on_blur=on_qty_blur,
                                    on_submit=on_qty_blur,  # Also trigger on Enter
                                    width=100,
                                    text_size=12,
                                    content_padding=8,
                                    hint_text="0.0000",
                                ),
                            ],
                            spacing=2,
                        ),
                    ),
                    # FMV (auto-filled)
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "FMV/Share", size=10, color=Colors.TEXT_TERTIARY
                                ),
                                ft.Container(
                                    content=ft.Text(
                                        f"${fmv:.2f}" if fmv else "-",
                                        size=12,
                                        color=Colors.TEXT_SECONDARY,
                                    ),
                                    bgcolor=Colors.BG_DARK,
                                    padding=8,
                                    border_radius=4,
                                    width=90,
                                ),
                            ],
                            spacing=2,
                        ),
                    ),
                    # Total Cost (calculated)
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "Total Cost", size=10, color=Colors.TEXT_TERTIARY
                                ),
                                ft.Container(
                                    content=ft.Text(
                                        f"${total:.2f}" if total else "-",
                                        size=12,
                                        weight=ft.FontWeight.BOLD,
                                        color=Colors.SUCCESS,
                                    ),
                                    bgcolor=Colors.BG_DARK,
                                    padding=8,
                                    border_radius=4,
                                    width=100,
                                ),
                            ],
                            spacing=2,
                        ),
                    ),
                ],
                spacing=10,
            ),
            bgcolor=Colors.BG_ELEVATED,
            padding=12,
            border_radius=8,
        )

    def _refresh_calc2_lots(self, acq_dates: list):
        """Refresh lots display"""
        self._rebuild_calc2_lots(acq_dates)
        if self.page:
            self._safe_update()

    def _add_calc2_lot(self, acq_dates: list):
        """Add a new lot entry"""
        self.calc2_lots.append({"acq_date": "", "quantity": "", "fmv": 0, "total": 0})
        self._rebuild_calc2_lots(acq_dates)
        if self.page:
            self._safe_update()

    def _copy_calc2_lot(self, index: int):
        """Copy lot total cost to clipboard"""
        try:
            import pyperclip

            lot = self.calc2_lots[index]
            fmv = self.fmv_lookup.get(lot.get("acq_date", ""), 0)
            quantity = float(lot.get("quantity", 0) or 0)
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
            self.calc2_lots = [{"acq_date": "", "quantity": "", "fmv": 0, "total": 0}]
            # Refresh screen
            self.content_area.content = ft.Column(
                [self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO
            )
            self._safe_update()
        else:
            self._log("Please enter a transfer date", "warning")

    def _on_calc2_mark_done(self, e):
        """Mark current transfer date as done"""
        if not self.calc2_transfer_date:
            self._log("Please enter a transfer date first", "warning")
            return

        # Count valid lots
        valid_lots = sum(
            1 for lot in self.calc2_lots if lot.get("acq_date") and lot.get("quantity")
        )

        if valid_lots == 0:
            self._log("Please add at least one lot", "warning")
            return

        # Collect valid lots with their details
        saved_lots = []
        for lot in self.calc2_lots:
            if lot.get("acq_date") and lot.get("quantity"):
                fmv = self.fmv_lookup.get(lot.get("acq_date", ""), 0)
                try:
                    qty = float(lot.get("quantity", 0) or 0)
                except (ValueError, TypeError):
                    qty = 0
                saved_lots.append(
                    {
                        "acq_date": lot.get("acq_date"),
                        "quantity": lot.get("quantity"),
                        "fmv": fmv,
                        "total": fmv * qty,
                    }
                )

        # Add to completed list with full lot details
        self.calc2_completed_dates.append(
            {
                "date": self.calc2_transfer_date,
                "account": self.calc2_account_number,
                "lots_count": valid_lots,
                "lots": saved_lots,  # Store actual lot details
                "completed_at": datetime.now().isoformat(),
            }
        )

        # Save to file
        self._save_calc2_data()

        self._log(
            f"Marked as done: {self.calc2_transfer_date} ({valid_lots} lots)", "success"
        )

        # Reset for next date (keep account number for convenience)
        self.calc2_transfer_date = ""
        self.calc2_lots = []

        # Refresh screen
        self.content_area.content = ft.Column(
            [self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO
        )
        self._safe_update()

    def _show_completed_details(self, index: int):
        """Show details dialog for a completed transfer date"""
        if index < 0 or index >= len(self.calc2_completed_dates):
            return

        item = self.calc2_completed_dates[index]
        lots = item.get("lots", [])

        # Build lot detail rows
        lot_rows = []
        total_cost = 0
        for i, lot in enumerate(lots):
            try:
                qty = float(lot.get("quantity", 0) or 0)
            except (ValueError, TypeError):
                qty = 0
            fmv = lot.get("fmv", 0)
            lot_total = lot.get("total", fmv * qty)
            total_cost += lot_total

            lot_rows.append(
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Text(
                                f"Lot {i+1}",
                                size=12,
                                weight=ft.FontWeight.W_500,
                                color=Colors.TEXT_PRIMARY,
                                width=50,
                            ),
                            ft.Text(
                                lot.get("acq_date", "-"),
                                size=12,
                                color=Colors.TEXT_SECONDARY,
                                width=100,
                            ),
                            ft.Text(
                                f"Qty: {lot.get('quantity', '-')}",
                                size=12,
                                color=Colors.TEXT_SECONDARY,
                                width=80,
                            ),
                            ft.Text(
                                f"FMV: ${fmv:.2f}",
                                size=12,
                                color=Colors.TEXT_SECONDARY,
                                width=90,
                            ),
                            ft.Text(
                                f"Total: ${lot_total:.2f}",
                                size=12,
                                weight=ft.FontWeight.W_500,
                                color=Colors.SUCCESS,
                            ),
                        ]
                    ),
                    bgcolor=Colors.BG_DARK,
                    padding=10,
                    border_radius=4,
                )
            )

        if not lot_rows:
            lot_rows.append(
                ft.Text(
                    "No lot details available",
                    size=12,
                    color=Colors.TEXT_TERTIARY,
                    italic=True,
                )
            )

        def close_dialog(e):
            dialog.open = False
            self._safe_update()

        def on_edit(e):
            dialog.open = False
            self._safe_update()
            self._edit_completed_date(index)

        def on_delete(e):
            dialog.open = False
            self._safe_update()
            self._delete_completed_date(index)

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(
                f"Transfer Date: {item.get('date', 'Unknown')}",
                weight=ft.FontWeight.BOLD,
            ),
            content=ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text(
                                    "Account:", size=13, color=Colors.TEXT_TERTIARY
                                ),
                                ft.Text(
                                    item.get("account", "-"),
                                    size=13,
                                    color=Colors.TEXT_PRIMARY,
                                ),
                            ]
                        ),
                        ft.Row(
                            [
                                ft.Text(
                                    "Completed:", size=13, color=Colors.TEXT_TERTIARY
                                ),
                                ft.Text(
                                    (
                                        item.get("completed_at", "-")[:16]
                                        if item.get("completed_at")
                                        else "-"
                                    ),
                                    size=13,
                                    color=Colors.TEXT_PRIMARY,
                                ),
                            ]
                        ),
                        ft.Container(height=10),
                        ft.Text(
                            "Lot Details:",
                            size=14,
                            weight=ft.FontWeight.W_500,
                            color=Colors.TEXT_PRIMARY,
                        ),
                        ft.Container(height=5),
                        ft.Column(lot_rows, spacing=5),
                        ft.Container(height=10),
                        ft.Container(
                            content=ft.Row(
                                [
                                    ft.Text(
                                        "Total Cost Basis:",
                                        size=14,
                                        weight=ft.FontWeight.W_500,
                                        color=Colors.TEXT_PRIMARY,
                                    ),
                                    ft.Container(expand=True),
                                    ft.Text(
                                        f"${total_cost:.2f}",
                                        size=16,
                                        weight=ft.FontWeight.BOLD,
                                        color=Colors.SUCCESS,
                                    ),
                                ]
                            ),
                            bgcolor=Colors.BG_DARK,
                            padding=12,
                            border_radius=6,
                        ),
                    ],
                    spacing=5,
                ),
                width=450,
            ),
            actions=[
                ft.TextButton(
                    "Edit", on_click=on_edit, style=ft.ButtonStyle(color=Colors.RED)
                ),
                ft.TextButton(
                    "Delete", on_click=on_delete, style=ft.ButtonStyle(color="#FF6B6B")
                ),
                ft.TextButton("Close", on_click=close_dialog),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )

        self.page.overlay.append(dialog)
        dialog.open = True
        self._safe_update()

    def _edit_completed_date(self, index: int):
        """Load completed date back into the editor for modification"""
        if index < 0 or index >= len(self.calc2_completed_dates):
            return

        item = self.calc2_completed_dates[index]

        # Load data into current editor
        self.calc2_transfer_date = item.get("date", "")
        self.calc2_account_number = item.get("account", "")
        self.calc2_lots = []

        for lot in item.get("lots", []):
            self.calc2_lots.append(
                {
                    "acq_date": lot.get("acq_date", ""),
                    "quantity": lot.get("quantity", ""),
                    "fmv": lot.get("fmv", 0),
                    "total": lot.get("total", 0),
                }
            )

        if not self.calc2_lots:
            self.calc2_lots.append(
                {"acq_date": "", "quantity": "", "fmv": 0, "total": 0}
            )

        # Remove from completed list (will be re-added when marked done again)
        del self.calc2_completed_dates[index]
        self._save_calc2_data()

        self._log(
            f"Editing: {item.get('date', '')} - make changes and click 'Mark as Done'",
            "info",
        )

        # Refresh screen
        self.content_area.content = ft.Column(
            [self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO
        )
        self._safe_update()

    def _delete_completed_date(self, index: int):
        """Delete a completed transfer date"""
        if index < 0 or index >= len(self.calc2_completed_dates):
            return

        item = self.calc2_completed_dates[index]
        date_str = item.get("date", "Unknown")

        # Confirm deletion
        def on_confirm(e):
            confirm_dialog.open = False
            self._safe_update()

            # Delete the item
            del self.calc2_completed_dates[index]
            self._save_calc2_data()

            self._log(f"Deleted: {date_str}", "warning")

            # Refresh screen
            self.content_area.content = ft.Column(
                [self._build_calculator2_screen()], scroll=ft.ScrollMode.AUTO
            )
            self._safe_update()

        def on_cancel(e):
            confirm_dialog.open = False
            self._safe_update()

        confirm_dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Confirm Delete", weight=ft.FontWeight.BOLD, color="#FF6B6B"),
            content=ft.Text(
                f"Are you sure you want to delete '{date_str}'?\n\nThis action cannot be undone."
            ),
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
        self._safe_update()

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
        return ft.Column(
            [
                # Header
                ft.Row(
                    [
                        ft.Column(
                            [
                                ft.Text(
                                    "⚙️ Settings",
                                    size=24,
                                    weight=ft.FontWeight.BOLD,
                                    color=Colors.TEXT_PRIMARY,
                                ),
                                ft.Text(
                                    "Configure your API credentials and preferences",
                                    size=13,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                            ],
                            spacing=4,
                        ),
                    ]
                ),
                ft.Container(height=Spacing.LG),
                # Settings cards
                ft.Row(
                    [
                        # Left column
                        ft.Container(
                            content=ft.Column(
                                [
                                    self._build_ibkr_settings_card(),
                                    ft.Container(height=Spacing.MD),
                                    self._build_log_level_card(),
                                    ft.Container(height=Spacing.MD),
                                    self._build_about_card(),
                                ]
                            ),
                            expand=True,
                        ),
                        ft.Container(width=Spacing.LG),
                        # Right column
                        ft.Container(
                            content=ft.Column(
                                [
                                    self._build_status_card(),
                                ]
                            ),
                            expand=True,
                        ),
                    ],
                    expand=True,
                ),
            ],
            expand=True,
        )

    def _build_log_level_card(self):
        """Build log level settings card"""

        def on_log_level_change(e):
            level_map = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3}
            self.log_level = level_map.get(e.control.value, 1)
            self._log(f"Log level changed to {e.control.value}", "info")

        log_level_dropdown = ft.Dropdown(
            value=self.log_level_names[self.log_level],
            options=[
                ft.dropdown.Option(
                    "DEBUG", "DEBUG - Show all messages including debug"
                ),
                ft.dropdown.Option("INFO", "INFO - Normal operation (default)"),
                ft.dropdown.Option("WARNING", "WARNING - Only warnings and errors"),
                ft.dropdown.Option("ERROR", "ERROR - Only errors"),
            ],
            width=350,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
        )
        # Set on_change after creation (Flet 0.80+ compatibility)
        log_level_dropdown.on_change = on_log_level_change

        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("📋", size=20),
                            ft.Text(
                                "Activity Log Settings",
                                size=16,
                                weight=ft.FontWeight.BOLD,
                                color=Colors.TEXT_PRIMARY,
                            ),
                        ],
                        spacing=8,
                    ),
                    ft.Container(height=Spacing.MD),
                    ft.Text("Log Level", size=12, color=Colors.TEXT_SECONDARY),
                    ft.Container(height=4),
                    log_level_dropdown,
                    ft.Container(height=8),
                    ft.Text(
                        "Controls how much detail is shown in the Activity Log.\n"
                        "• DEBUG: Shows all messages including technical details\n"
                        "• INFO: Normal operation messages (recommended)\n"
                        "• WARNING: Only important warnings and errors\n"
                        "• ERROR: Only critical errors",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )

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
                    self._log(
                        "✓ IBKR Flex API fully configured - will validate on next sync",
                        "success",
                    )
                if self.ibkr_username and self.ibkr_password:
                    self._log(
                        "✓ IBKR login credentials saved - browser verification will auto-login",
                        "success",
                    )
                else:
                    self._log(
                        "ℹ️ No IBKR login credentials - browser verification will require manual login",
                        "info",
                    )
                if self.equateplus_username and self.equateplus_password:
                    self._log(
                        "✓ EquatePlus login credentials saved - sync will auto-login",
                        "success",
                    )
                else:
                    self._log(
                        "ℹ️ No EquatePlus credentials - sync will require manual login",
                        "info",
                    )
            else:
                self._log("Failed to save settings", "error")

        # Setup instructions - collapsible section with FULL details
        setup_content = ft.Container(
            content=ft.Column(
                [
                    # CRUCIAL warning banner
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "⚠️ IMPORTANT - READ BEFORE YOU START",
                                    size=13,
                                    weight=ft.FontWeight.BOLD,
                                    color=Colors.ERROR,
                                ),
                                ft.Text(
                                    "This IBKR Flex Query setup is crucial. If any section or field "
                                    "is missing, ESPPresso will NOT be able to extract your data "
                                    "correctly. Follow every step below exactly as described.",
                                    size=11,
                                    color=Colors.WARNING,
                                ),
                            ],
                            spacing=4,
                        ),
                        padding=ft.padding.all(10),
                        bgcolor="#3d1a1a",
                        border_radius=6,
                        border=ft.border.all(1, Colors.ERROR),
                    ),
                    ft.Container(height=8),
                    ft.Container(
                        content=ft.Text(
                            "📋 Complete Setup Guide",
                            size=14,
                            weight=ft.FontWeight.BOLD,
                            color=Colors.RED,
                        ),
                        padding=ft.padding.only(bottom=12),
                    ),
                    # STEP 1
                    ft.Text(
                        "STEP 1: Login to IBKR Client Portal",
                        size=13,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "1. Open your browser and go to: portal.interactivebrokers.com",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "2. Login with your IBKR username and password",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "3. Complete 2FA authentication",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Container(height=12),
                    # STEP 2
                    ft.Text(
                        "STEP 2: Navigate to Flex Queries",
                        size=13,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "1. On the top menu, hover over 'Performance & Reports'",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "2. Click on 'Flex Queries' in the dropdown menu",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "   (You will see the Flex Query page with existing queries)",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=12),
                    # STEP 3
                    ft.Text(
                        "STEP 3: Create a New Flex Query",
                        size=13,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "1. Click the '+ Create' button (top right corner)",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "2. Select 'Activity Flex Query'",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Container(height=8),
                    ft.Text(
                        "Query Settings:",
                        size=11,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "  - Query Name: 'IBM ESPP Cost Basis' (or any name you prefer)",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "  - Date Format: yyyyMMdd", size=11, color=Colors.TEXT_TERTIARY
                    ),
                    ft.Text(
                        "  - Date Period: Last 365 Calendar Days (or longer)",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "  - Include: Closed/Open Positions",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=10),
                    # SECTIONS WARNING
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "CRITICAL: Sections to Enable",
                                    size=12,
                                    weight=ft.FontWeight.BOLD,
                                    color=Colors.ERROR,
                                ),
                                ft.Text(
                                    "You MUST enable ALL sections listed below. Scroll down to "
                                    "the 'Sections' area and click each section name to expand it. "
                                    "For each section, enable the Options at the top, then check "
                                    "every Field listed below.",
                                    size=11,
                                    color=Colors.WARNING,
                                ),
                            ],
                            spacing=4,
                        ),
                        padding=ft.padding.all(8),
                        bgcolor="#3d2e1a",
                        border_radius=6,
                        border=ft.border.all(1, Colors.WARNING),
                    ),
                    ft.Container(height=10),
                    # TRANSFERS SECTION
                    ft.Text(
                        "📦 TRANSFERS",
                        size=11,
                        color=Colors.RED,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        "  Options (buttons at top): Transfer [ON]  Lot [ON]",
                        size=10,
                        color=Colors.SUCCESS,
                    ),
                    ft.Text(
                        "  Fields (checkboxes): Symbol, Date, Date/Time, Quantity,",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "    Transfer Price, Position Amount, Description, ISIN,",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "    Direction, Delivering Broker",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=6),
                    # TRADES SECTION
                    ft.Text(
                        "📊 TRADES (CRITICAL for cost basis!)",
                        size=11,
                        color=Colors.RED,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        "  Options (buttons at top): Execution [ON]  Closed Lots [ON]  Wash Sales [ON]",
                        size=10,
                        color=Colors.SUCCESS,
                    ),
                    ft.Text(
                        "  Fields (checkboxes): Cost Basis, Symbol, Trade Date, Quantity,",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "    Realized P/L, Orig Trade Price, Buy/Sell, Open Date Time",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=6),
                    # OPEN POSITIONS SECTION
                    ft.Text(
                        "📈 OPEN POSITIONS",
                        size=11,
                        color=Colors.RED,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        "  Options (buttons at top): Summary [ON]  Lot [ON]",
                        size=10,
                        color=Colors.SUCCESS,
                    ),
                    ft.Text(
                        "  Fields (checkboxes): Symbol, ISIN, Quantity, Cost Basis Price,",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "    Cost Basis Money, Open Date Time",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=6),
                    # CORPORATE ACTIONS SECTION
                    ft.Text(
                        "🏢 CORPORATE ACTIONS (for dividends)",
                        size=11,
                        color=Colors.RED,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        "  Options (buttons at top): Detail [ON]  Closed Lots [ON]",
                        size=10,
                        color=Colors.SUCCESS,
                    ),
                    ft.Text(
                        "  Fields (checkboxes): Symbol, Date/Time, Action Description,",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "    Value, Quantity, Cost Basis, Realized P/L",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=6),
                    # PERFORMANCE SUMMARY SECTION
                    ft.Text(
                        "📊 REALIZED AND UNREALIZED PERFORMANCE SUMMARY (optional)",
                        size=11,
                        color=Colors.TEXT_PRIMARY,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        "  Fields (checkboxes): Asset Class, Symbol, Total Realized and Unrealized P/L",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=10),
                    # REMAINING QUERY SETTINGS
                    ft.Text(
                        "3. Under 'Symbols': Leave blank or enter 'IBM' to filter",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "4. Under 'Date Period': Set to 'Last 365 Calendar Days' or longer",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "5. Under 'Delivery Configuration':",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text("     - Format: XML", size=11, color=Colors.TEXT_TERTIARY),
                    ft.Text(
                        "     - Include Header: Yes",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "     - Include Trailer: Yes",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=8),
                    ft.Text(
                        "6. Click 'Save' at the bottom",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "7. IMPORTANT: Note the Query ID (the number shown at the top of",
                        size=11,
                        color=Colors.WARNING,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        "   the query details page, e.g. 1375978). You will need it below.",
                        size=11,
                        color=Colors.WARNING,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Container(height=12),
                    # STEP 4
                    ft.Text(
                        "STEP 4: Enable Flex Web Service & Generate Token",
                        size=13,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "1. On the Flex Queries page, look for the gear icon in the top right",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "2. Click 'Configure Flex Web Service'",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "3. Make sure the 'Flex Web Service Status' checkbox is CHECKED",
                        size=11,
                        color=Colors.WARNING,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        "4. Click the 'Generate New Token' button (or use existing token if valid)",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "5. ⚠️ CRITICAL: Copy the token immediately!",
                        size=11,
                        color=Colors.ERROR,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        "   (The token is shown ONLY ONCE and cannot be recovered)",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "6. Save the token somewhere safe (you will paste it below)",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "   Note: Tokens have an expiration date. If your token expires,",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "   generate a new one and update it in Settings.",
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=12),
                    # STEP 5
                    ft.Text(
                        "STEP 5: Get Your Account ID",
                        size=13,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "1. Look at the top right of the IBKR Client Portal page",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "2. You will see your account ID (format: UXXXXXXXX)",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "3. Copy this Account ID", size=11, color=Colors.TEXT_SECONDARY
                    ),
                    ft.Container(height=12),
                    # STEP 6
                    ft.Text(
                        "STEP 6: Fill in the Form Above",
                        size=13,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "1. Account ID: Paste your UXXXXXXXX account number",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "2. Flex Token: Paste the token from Step 4",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "3. Query ID: Enter the Query ID number from Step 3",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "4. IBKR Username (optional): For auto-login during browser verification",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "5. IBKR Password (optional): For auto-login during browser verification",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Text(
                        "6. Click the 'Save Settings' button",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Container(height=12),
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(
                                    "✅ You're Done!",
                                    size=12,
                                    weight=ft.FontWeight.BOLD,
                                    color=Colors.SUCCESS,
                                ),
                                ft.Text(
                                    "Return to the Sync tab and click 'Start Sync' to begin.",
                                    size=11,
                                    color=Colors.TEXT_SECONDARY,
                                ),
                            ],
                            spacing=4,
                        ),
                        padding=ft.padding.all(10),
                        bgcolor="#1a3d2e",
                        border_radius=6,
                    ),
                ],
                spacing=4,
                scroll=ft.ScrollMode.AUTO,
            ),
            padding=ft.padding.all(12),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            visible=True,
        )

        self._auto_expand_setup_guide = False

        def toggle_setup(e):
            setup_content.visible = not setup_content.visible
            e.control.content.value = (
                "▼ Hide Full Setup Guide"
                if setup_content.visible
                else "▶ Show Full Setup Guide"
            )
            self._safe_update()

        setup_instructions = ft.Column(
            [
                ft.TextButton(
                    content=ft.Text(
                        "▼ Hide Full Setup Guide",
                        color=Colors.RED,
                        weight=ft.FontWeight.BOLD,
                    ),
                    on_click=toggle_setup,
                ),
                setup_content,
            ]
        )

        # Configuration status
        is_configured = self._is_ibkr_configured()
        status_text = (
            "✓ Configured - will validate on sync"
            if is_configured
            else "⚠️ Not configured - fill in all fields"
        )
        status_color = Colors.SUCCESS if is_configured else Colors.WARNING

        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("🏦", size=24),
                            ft.Container(width=8),
                            ft.Column(
                                [
                                    ft.Text(
                                        "IBKR Flex API Configuration",
                                        size=18,
                                        weight=ft.FontWeight.BOLD,
                                        color=Colors.TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        "Auto-validate cost basis after sync",
                                        size=13,
                                        color=Colors.TEXT_SECONDARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ]
                    ),
                    ft.Container(height=Spacing.SM),
                    ft.Text(status_text, size=12, color=status_color),
                    ft.Container(height=Spacing.LG),
                    # STEP 1: Setup Guide (open by default)
                    ft.Text(
                        "STEP 1: Follow the IBKR Setup Guide",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.RED,
                    ),
                    ft.Text(
                        "You must configure a Flex Query in your IBKR portal before using ESPPresso. "
                        "Follow every step below.",
                        size=11,
                        color=Colors.WARNING,
                    ),
                    ft.Container(height=Spacing.SM),
                    setup_instructions,
                    ft.Container(height=Spacing.LG),
                    ft.Divider(height=1, color=Colors.BORDER),
                    ft.Container(height=Spacing.LG),
                    # STEP 2: Credentials form
                    ft.Text(
                        "STEP 2: Enter Your Credentials",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.RED,
                    ),
                    ft.Text(
                        "Paste the Account ID, Flex Token, and Query ID you obtained in Step 1.",
                        size=11,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Container(height=Spacing.SM),
                    self.account_id_field,
                    ft.Container(height=Spacing.SM),
                    self.flex_token_field,
                    ft.Container(height=Spacing.SM),
                    self.query_id_field,
                    ft.Container(height=Spacing.LG),
                    ft.Divider(height=1, color=Colors.BORDER),
                    ft.Container(height=Spacing.MD),
                    # Browser auto-login section
                    ft.Text(
                        "Browser Auto-Login (Optional)",
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "Credentials stored locally for automatic login during browser verification",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=Spacing.SM),
                    self.ibkr_username_field,
                    ft.Container(height=Spacing.SM),
                    self.ibkr_password_field,
                    ft.Container(height=Spacing.LG),
                    ft.Divider(height=1, color=Colors.BORDER),
                    ft.Container(height=Spacing.MD),
                    # EquatePlus auto-login section
                    ft.Row(
                        [
                            ft.Text("📊", size=18),
                            ft.Container(width=8),
                            ft.Text(
                                "EquatePlus Auto-Login",
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=Colors.TEXT_PRIMARY,
                            ),
                        ]
                    ),
                    ft.Text(
                        "Credentials for automatic login during sync",
                        size=11,
                        color=Colors.TEXT_TERTIARY,
                    ),
                    ft.Container(height=Spacing.SM),
                    self.equateplus_username_field,
                    ft.Container(height=Spacing.SM),
                    self.equateplus_password_field,
                    ft.Container(height=Spacing.SM),
                    ft.Container(
                        content=ft.Row(
                            [
                                ft.Text("🔒", size=12),
                                ft.Text(
                                    "Credentials stored locally on your computer only - never sent to any server",
                                    size=11,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                            ],
                            spacing=4,
                        ),
                        bgcolor=Colors.BG_ELEVATED,
                        padding=8,
                        border_radius=6,
                    ),
                    ft.Container(height=Spacing.LG),
                    ft.Row(
                        [
                            ft.Button(
                                content=ft.Text(
                                    "Save All Settings", color=Colors.TEXT_PRIMARY
                                ),
                                bgcolor=Colors.RED,
                                on_click=on_save_click,
                            ),
                        ]
                    ),
                ]
            ),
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
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("🔍", size=24),
                            ft.Container(width=8),
                            ft.Column(
                                [
                                    ft.Text(
                                        "Status",
                                        size=18,
                                        weight=ft.FontWeight.BOLD,
                                        color=Colors.TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        "System health check",
                                        size=13,
                                        color=Colors.TEXT_SECONDARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ]
                    ),
                    ft.Container(height=Spacing.LG),
                    self._status_row(
                        "Sync Data",
                        "✓ Available" if has_sync else "✗ Not found",
                        has_sync,
                    ),
                    self._status_row(
                        "FMV Lookup",
                        f"✓ {len(self.fmv_lookup)} dates" if has_fmv else "✗ Empty",
                        has_fmv,
                    ),
                    self._status_row("Browser", "✓ Playwright ready", True),
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )

    def _status_row(self, label: str, status: str, is_ok: bool):
        """Create a status row"""
        return ft.Container(
            content=ft.Row(
                [
                    ft.Text(label, size=13, color=Colors.TEXT_SECONDARY, expand=True),
                    ft.Text(
                        status, size=13, color=Colors.SUCCESS if is_ok else Colors.ERROR
                    ),
                ]
            ),
            padding=ft.padding.symmetric(vertical=Spacing.SM),
            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
        )

    def _build_about_card(self):
        """Build about card"""
        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("☕", size=32),
                            ft.Container(width=12),
                            ft.Column(
                                [
                                    ft.Text(
                                        "ESPPresso",
                                        size=18,
                                        weight=ft.FontWeight.BOLD,
                                        color=Colors.TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        "Version 1.1.1",
                                        size=13,
                                        color=Colors.TEXT_SECONDARY,
                                    ),
                                ],
                                spacing=2,
                            ),
                        ]
                    ),
                    ft.Container(height=Spacing.MD),
                    ft.Divider(height=1, color=Colors.BORDER),
                    ft.Container(height=Spacing.MD),
                    ft.Text(
                        "Calculate accurate FMV-based cost basis for IBM ESPP shares transferred to Interactive Brokers.",
                        size=13,
                        color=Colors.TEXT_SECONDARY,
                    ),
                ]
            ),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
        )

    # =========================================================================
    # LOGGING
    # =========================================================================

    def _log(self, message: str, type: str = "info"):
        """Add log entry with text wrapping and auto-scroll to bottom

        Log levels:
        - debug (0): Detailed debugging info, hidden by default
        - info (1): General information
        - success (1): Success messages (same level as info)
        - warning (2): Warnings
        - error (3): Errors
        """
        # Guard: ensure log_column is initialized
        if not self.log_column:
            return

        # Log level mapping: type -> minimum level to display
        type_levels = {
            "debug": 0,  # Only shown when log_level is DEBUG (0)
            "info": 1,  # Shown for INFO and below
            "success": 1,  # Shown for INFO and below
            "warning": 2,  # Shown for WARNING and below
            "error": 3,  # Always shown
        }

        # Check if this message should be displayed based on current log level
        message_level = type_levels.get(type, 1)  # Default to info level
        if message_level < self.log_level:
            return  # Skip this message (log level too low)

        colors = {
            "success": Colors.SUCCESS,
            "warning": Colors.WARNING,
            "error": Colors.ERROR,
            "info": Colors.TEXT_SECONDARY,
            "debug": Colors.TEXT_TERTIARY,  # Dimmer color for debug
        }

        timestamp = datetime.now().strftime("%H:%M:%S")

        # Add level prefix for debug messages
        prefix = "[DEBUG] " if type == "debug" else ""

        # Single line entry with wrapping enabled
        entry = ft.Text(
            f"[{timestamp}] {prefix}{message}",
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
            uvicorn.run(asgi_app, host="0.0.0.0", port=port, log_level="warning")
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
