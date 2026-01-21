"""
Sell Calculator Screen
======================

Calculate net proceeds from selling ESPP shares with Israeli tax calculations.
Supports Section 3(i) tax treatment with מס שולי (marginal tax rate) for the
discount benefit and 25% capital gains tax on appreciation.
"""

import flet as ft
from typing import Callable, Optional, List, Dict
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, date
from pathlib import Path
import json
import threading

from ..theme import Colors, Spacing, Typography
from ..components import Card, PrimaryButton, SecondaryButton, StatusBadge


# Israeli marginal tax brackets for 2024
TAX_BRACKETS = [
    {"rate": 0.31, "label": "31%", "range": "₪187K - ₪260K"},
    {"rate": 0.35, "label": "35%", "range": "₪260K - ₪542K"},
    {"rate": 0.47, "label": "47%", "range": "₪542K - ₪698K"},
    {"rate": 0.50, "label": "50%", "range": "Above ₪698K"},
]

CAPITAL_GAINS_TAX = 0.25  # 25% capital gains tax in Israel


def fetch_exchange_rate() -> tuple[float | None, str]:
    """
    Fetch USD/ILS exchange rate from Bank of Israel.
    Returns (rate, status_message)
    """
    try:
        import requests
        
        # Bank of Israel API for exchange rates
        url = "https://www.boi.org.il/PublicApi/GetExchangeRates?asXml=false"
        headers = {'Accept': 'application/json'}
        
        response = requests.get(url, headers=headers, timeout=10)
        data = response.json()
        
        # Find USD rate
        for item in data.get('exchangeRates', []):
            if item.get('key') == 'USD':
                rate = float(item.get('currentExchangeRate', 0))
                last_update = item.get('lastUpdate', '')[:10]  # Date only
                if rate > 0:
                    return rate, f"Bank of Israel • {last_update}"
        
        return None, "USD rate not found"
    
    except Exception as e:
        # Fallback: try a simpler approach
        try:
            import requests
            url = "https://api.exchangerate-api.com/v4/latest/USD"
            response = requests.get(url, timeout=5)
            data = response.json()
            rate = data.get('rates', {}).get('ILS')
            if rate:
                return float(rate), "exchangerate-api.com"
        except:
            pass
        
        return None, f"Error: {str(e)[:30]}"


class LotCheckbox(ft.Container):
    """A selectable lot row for the sale calculator"""
    
    def __init__(
        self,
        lot_data: Dict,
        on_change: Callable,
        current_price: float = 0,
    ):
        self.lot_data = lot_data
        self.on_change_callback = on_change
        self.current_price = current_price
        
        # Extract lot info - convert date object to string
        acq_date_raw = lot_data.get('acquisition_date', lot_data.get('date', ''))
        if hasattr(acq_date_raw, 'strftime'):
            self.acq_date = acq_date_raw.strftime("%Y-%m-%d")
        elif acq_date_raw:
            self.acq_date = str(acq_date_raw)
        else:
            self.acq_date = ''
        self.shares = float(lot_data.get('quantity', lot_data.get('shares', 0)))
        self.cost_basis = float(lot_data.get('fmv', lot_data.get('cost_basis', lot_data.get('market_price', 0))))
        self.price_paid = float(lot_data.get('purchase_price', lot_data.get('price_paid', self.cost_basis * 0.85)))
        
        # Calculate gain per share and total unrealized gain
        self.gain_per_share = (current_price - self.cost_basis) if current_price > 0 else 0
        self.unrealized_gain = self.gain_per_share * self.shares
        
        self.checkbox = ft.Checkbox(
            value=False,
            active_color=Colors.RED,
            on_change=self._on_checkbox_change,
        )
        
        self.shares_to_sell = ft.TextField(
            value="0",
            width=60,
            height=30,
            text_align=ft.TextAlign.CENTER,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            text_style=ft.TextStyle(color=Colors.TEXT_PRIMARY, size=11),
            border_radius=6,
            on_blur=self._on_shares_change,  # Use on_blur instead of on_change for performance
            on_submit=self._on_shares_change,  # Also trigger on Enter key
            disabled=True,
        )
        
        super().__init__(
            content=self._build_content(),
            bgcolor=Colors.BG_SURFACE,
            border_radius=8,
            padding=ft.padding.symmetric(horizontal=12, vertical=8),
            border=ft.border.all(1, Colors.BORDER),
            on_hover=self._on_hover,
        )
    
    def _build_content(self):
        # Calculate per-share gain (for display consistency with PAID and BASIS)
        if self.current_price > 0:
            self.gain_per_share = self.current_price - self.cost_basis
            self.unrealized_gain = self.gain_per_share * self.shares  # Total gain (used in calculations)
        else:
            self.gain_per_share = 0
            self.unrealized_gain = 0
        
        gain_color = Colors.SUCCESS if self.gain_per_share >= 0 else Colors.ERROR
        gain_sign = "+" if self.gain_per_share >= 0 else ""
        
        # Responsive row with flexible widths
        return ft.Row([
            self.checkbox,
            ft.Container(width=4),
            # Date - hide on very small screens by using smaller width
            ft.Container(
                content=ft.Text(
                    self.acq_date,
                    size=11,
                    color=Colors.TEXT_PRIMARY,
                    weight=ft.FontWeight.W_500,
                ),
                width=85,
            ),
            # Shares
            ft.Container(
                content=ft.Text(
                    f"{self.shares:.2f}",
                    size=11,
                    color=Colors.TEXT_PRIMARY,
                ),
                width=60,
            ),
            # Price paid (per share)
            ft.Container(
                content=ft.Column([
                    ft.Text(f"${self.price_paid:.2f}", size=11, color=Colors.TEXT_SECONDARY),
                    ft.Text("paid", size=8, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                width=55,
            ),
            # Cost basis FMV (per share)
            ft.Container(
                content=ft.Column([
                    ft.Text(f"${self.cost_basis:.2f}", size=11, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
                    ft.Text("FMV", size=8, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                width=55,
            ),
            # Gain per share
            ft.Container(
                content=ft.Column([
                    ft.Text(
                        f"{gain_sign}${abs(self.gain_per_share):.2f}",
                        size=11,
                        color=gain_color,
                        weight=ft.FontWeight.W_500,
                    ),
                    ft.Text("gain", size=8, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                width=55,
            ),
            ft.Container(expand=True),
            # Shares to sell - make input smaller
            ft.Column([
                ft.Text("Sell:", size=9, color=Colors.TEXT_TERTIARY),
                self.shares_to_sell,
            ], spacing=1, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
        ], spacing=4)
    
    def _on_checkbox_change(self, e):
        if self.checkbox.value:
            self.shares_to_sell.value = str(int(self.shares)) if self.shares == int(self.shares) else f"{self.shares:.4f}"
            self.shares_to_sell.disabled = False
        else:
            self.shares_to_sell.value = "0"
            self.shares_to_sell.disabled = True
        
        self.shares_to_sell.update()
        self.on_change_callback()
    
    def _on_shares_change(self, e):
        self.on_change_callback()
    
    def _on_hover(self, e):
        self.bgcolor = Colors.BG_HOVER if e.data == "true" else Colors.BG_SURFACE
        self.update()
    
    def get_sell_quantity(self) -> float:
        """Get the number of shares to sell from this lot"""
        if not self.checkbox.value:
            return 0
        try:
            qty = float(self.shares_to_sell.value or 0)
            return min(qty, self.shares)  # Can't sell more than owned
        except:
            return 0


class SellScreen(ft.Container):
    """Sale Calculator screen with Israeli tax calculations"""
    
    def __init__(
        self, 
        flet_page: ft.Page, 
        log_callback: Optional[Callable] = None,
        demo_mode: bool = False,
        demo_sync_data = None,
    ):
        self.flet_page = flet_page
        self.log_callback = log_callback
        self.demo_mode = demo_mode
        self.demo_sync_data = demo_sync_data
        
        # State
        self.lots: List[LotCheckbox] = []
        self.sync_data = None
        self.ibm_price: float = 0
        self.exchange_rate: float = 3.65  # Default USD/ILS
        self.exchange_rate_status: str = "Not loaded"
        self.selected_tax_rate: float = 0.47  # Default 47%
        
        # Settings file
        self.settings_file = Path("data/sell_settings.json")
        
        # Load settings and sync data
        self._load_settings()
        
        # Use provided sync data if available, otherwise load from file
        if self.demo_sync_data:
            self.sync_data = self.demo_sync_data
            if self.demo_mode:
                self._log(f"Using demo data: {len(self.sync_data.calculated_lots)} lots", "info")
            else:
                self._log(f"Loaded {len(self.sync_data.calculated_lots)} lots from app", "info")
        else:
            self._load_sync_data()
        
        # Build content
        content = self._build_content()
        
        super().__init__(
            content=content,
            padding=Spacing.LG,
            bgcolor=Colors.BG_DARK,
        )
        
        # Fetch exchange rate in background
        self._fetch_exchange_rate_async()
    
    def _load_settings(self):
        """Load saved settings"""
        try:
            if self.settings_file.exists():
                with open(self.settings_file, 'r') as f:
                    settings = json.load(f)
                    self.selected_tax_rate = settings.get('marginal_tax_rate', 0.47)
        except Exception as e:
            self._log(f"Could not load settings: {e}", "warning")
    
    def _save_settings(self):
        """Save settings to file"""
        try:
            self.settings_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.settings_file, 'w') as f:
                json.dump({'marginal_tax_rate': self.selected_tax_rate}, f)
        except Exception as e:
            self._log(f"Could not save settings: {e}", "warning")
    
    def _load_sync_data(self):
        """Load the most recent sync data"""
        try:
            from ...models import SyncResult
            
            data_dir = Path("data")
            # Look for equateplus_sync_*.json files (the actual file naming pattern)
            sync_files = list(data_dir.glob("equateplus_sync_*.json"))
            
            if sync_files:
                latest = sorted(sync_files)[-1]
                self.sync_data = SyncResult.load_from_file(str(latest))
                self._log(f"Loaded {len(self.sync_data.calculated_lots)} lots from sync", "info")
        except Exception as ex:
            self._log(f"Could not load sync data: {ex}", "warning")
    
    def _fetch_exchange_rate_async(self):
        """Fetch exchange rate in background"""
        def fetch():
            rate, status = fetch_exchange_rate()
            if rate:
                self.exchange_rate = rate
                self.exchange_rate_status = status
            else:
                self.exchange_rate_status = status
            
            # Update UI (safely) - batch updates
            try:
                if hasattr(self, 'exchange_rate_display') and self.exchange_rate_display:
                    self.exchange_rate_display.value = f"$1 = ₪{self.exchange_rate:.2f}"
                if hasattr(self, 'exchange_rate_status_text') and self.exchange_rate_status_text:
                    self.exchange_rate_status_text.value = f"🏦 {self.exchange_rate_status}"
                
                # Recalculate will do the page update
                self._recalculate()
            except Exception:
                pass  # Control not yet added to page
        
        thread = threading.Thread(target=fetch, daemon=True)
        thread.start()
    
    def _log(self, message: str, level: str = "info"):
        if self.log_callback:
            self.log_callback(message, level)
    
    def _build_content(self):
        """Build responsive content that adapts to screen size"""
        
        # Use ResponsiveRow for adaptive layout
        # On small screens: stack vertically (col=12)
        # On medium screens: side by side (col=8 + col=4)
        # On large screens: side by side with more space (col=8 + col=4)
        
        main_content = ft.ResponsiveRow([
            # Left column: Tax settings + Lots
            ft.Container(
                content=ft.Column([
                    self._build_tax_settings_card(),
                    ft.Container(height=Spacing.MD),
                    self._build_lots_card(),
                ], spacing=0),
                col={"xs": 12, "sm": 12, "md": 7, "lg": 8, "xl": 8},
            ),
            # Right column: Calculator
            ft.Container(
                content=ft.Column([
                    self._build_calculator_card(),
                ], spacing=0),
                col={"xs": 12, "sm": 12, "md": 5, "lg": 4, "xl": 4},
                padding=ft.padding.only(top=Spacing.MD) if self._is_small_screen() else None,
            ),
        ], spacing=Spacing.LG, vertical_alignment=ft.CrossAxisAlignment.START)
        
        # Return content WITHOUT scroll - parent Container handles layout
        # The page-level scroll in app.py will handle scrolling
        return ft.Column([
            self._build_header(),
            ft.Container(height=Spacing.MD),
            main_content,
        ], spacing=0)
    
    def _is_small_screen(self) -> bool:
        """Check if running on a small screen"""
        try:
            if self.flet_page and self.flet_page.width:
                return self.flet_page.width < 900
        except:
            pass
        return False
    
    def _build_header(self):
        # Demo mode indicator
        demo_badge = None
        if self.demo_mode:
            demo_badge = ft.Container(
                content=ft.Row([
                    ft.Text("🎭", size=12),
                    ft.Text("DEMO", size=10, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
                ], spacing=4),
                bgcolor=Colors.WARNING,
                padding=ft.padding.symmetric(horizontal=8, vertical=4),
                border_radius=4,
            )
        
        # Use ResponsiveRow for header that wraps on small screens
        return ft.ResponsiveRow([
            ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Text(
                            "💵 Sell Calculator",
                            size=24,
                            weight=ft.FontWeight.BOLD,
                            color=Colors.TEXT_PRIMARY,
                        ),
                        demo_badge if demo_badge else ft.Container(),
                    ], spacing=12),
                    ft.Text(
                        "Calculate net proceeds with Israeli tax (Section 3(i))",
                        size=13,
                        color=Colors.TEXT_SECONDARY,
                    ),
                ], spacing=4),
                col={"xs": 12, "sm": 8, "md": 8},
            ),
            ft.Container(
                content=ft.Column([
                    self._create_exchange_rate_display(),
                    self._create_exchange_rate_status(),
                ], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.END),
                col={"xs": 12, "sm": 4, "md": 4},
            ),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER)
    
    def _create_exchange_rate_display(self):
        self.exchange_rate_display = ft.Text(
            f"$1 = ₪{self.exchange_rate:.2f}",
            size=16,
            weight=ft.FontWeight.BOLD,
            color=Colors.INFO,
        )
        return self.exchange_rate_display
    
    def _create_exchange_rate_status(self):
        self.exchange_rate_status_text = ft.Text(
            f"🏦 {self.exchange_rate_status}",
            size=11,
            color=Colors.TEXT_TERTIARY,
        )
        return ft.Row([
            self.exchange_rate_status_text,
            ft.Container(width=8),
            ft.TextButton(
                content=ft.Text("🔄", size=12),
                tooltip="Refresh rate",
                on_click=lambda e: self._fetch_exchange_rate_async(),
                style=ft.ButtonStyle(padding=4),
            ),
        ], spacing=0)
    
    def _build_tax_settings_card(self):
        """Build the tax rate selector card"""
        
        # Store references to buttons and their text controls for updates
        self.tax_buttons = {}
        
        def create_tax_button(bracket):
            is_selected = bracket['rate'] == self.selected_tax_rate
            rate = bracket['rate']
            
            # Create text controls with references
            label_text = ft.Text(
                bracket['label'],
                size=20,
                weight=ft.FontWeight.BOLD,
                color=Colors.RED if is_selected else Colors.TEXT_SECONDARY,
            )
            
            container = ft.Container(
                content=ft.Column([
                    label_text,
                    ft.Text(
                        bracket['range'],
                        size=10,
                        color=Colors.TEXT_TERTIARY,
                    ),
                ], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.padding.symmetric(horizontal=16, vertical=12),
                bgcolor=Colors.BG_ELEVATED if is_selected else Colors.BG_DARK,
                border=ft.border.all(2, Colors.RED if is_selected else Colors.BORDER),
                border_radius=8,
                on_click=lambda e, r=rate: self._select_tax_rate(r),
                data=rate,  # Store rate in data for easy lookup
            )
            
            # Store reference
            self.tax_buttons[rate] = {
                'container': container,
                'label': label_text,
            }
            
            return container
        
        # Use wrap=True so buttons wrap on smaller screens
        self.tax_buttons_row = ft.Row(
            [create_tax_button(b) for b in TAX_BRACKETS],
            spacing=12,
            wrap=True,  # Allows buttons to wrap to next line on small screens
            run_spacing=12,  # Spacing between wrapped rows
        )
        
        return Card(
            title="⚙️ מס שולי - Marginal Tax Rate",
            subtitle="Select your income tax bracket",
            content=ft.Column([
                self.tax_buttons_row,
                ft.Container(height=Spacing.SM),
                ft.Container(
                    content=ft.Row([
                        ft.Text("💡", size=14),
                        ft.Container(width=8),
                        ft.Text(
                            "Section 3(i): The 15% discount was taxed at your marginal rate. "
                            "Only gains above market price at purchase are taxed at 25% capital gains.",
                            size=11,
                            color=Colors.TEXT_TERTIARY,
                            expand=True,
                        ),
                    ]),
                    bgcolor=Colors.BG_DARK,
                    border_radius=8,
                    padding=12,
                    border=ft.border.only(left=ft.BorderSide(3, Colors.WARNING)),
                ),
            ]),
        )
    
    def _select_tax_rate(self, rate: float):
        """Handle tax rate selection"""
        if rate == self.selected_tax_rate:
            return  # Already selected
        
        self.selected_tax_rate = rate
        self._save_settings()
        self._update_tax_button_styles()
        self._recalculate()
    
    def _update_tax_button_styles(self):
        """Update tax button styles to reflect current selection"""
        try:
            for btn_rate, btn_refs in self.tax_buttons.items():
                is_selected = btn_rate == self.selected_tax_rate
                container = btn_refs['container']
                label = btn_refs['label']
                
                # Update styles (no individual update calls)
                container.bgcolor = Colors.BG_ELEVATED if is_selected else Colors.BG_DARK
                container.border = ft.border.all(2, Colors.RED if is_selected else Colors.BORDER)
                label.color = Colors.RED if is_selected else Colors.TEXT_SECONDARY
            
            # Single page update
            if self.flet_page:
                self.flet_page.update()
        except Exception:
            pass  # Controls might not be ready
    
    def _build_lots_card(self):
        """Build the lots selection card"""
        
        # Header row - responsive with smaller widths
        header = ft.Container(
            content=ft.Row([
                ft.Container(width=34),  # Checkbox space
                ft.Container(
                    content=ft.Text("DATE", size=9, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=85,
                ),
                ft.Container(
                    content=ft.Text("SHARES", size=9, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=60,
                ),
                ft.Container(
                    content=ft.Text("PAID", size=9, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=55,
                ),
                ft.Container(
                    content=ft.Text("FMV", size=9, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=55,
                ),
                ft.Container(
                    content=ft.Text("GAIN", size=9, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=55,
                ),
                ft.Container(expand=True),
                ft.Container(
                    content=ft.Text("SELL", size=9, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=70,
                ),
            ], spacing=4),
            padding=ft.padding.symmetric(horizontal=12, vertical=6),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=ft.border_radius.only(top_left=8, top_right=8),
        )
        
        # Build lot rows from sync data
        self.lots = []
        lot_controls = []
        
        if self.sync_data and self.sync_data.calculated_lots:
            for lot in self.sync_data.calculated_lots:
                lot_checkbox = LotCheckbox(
                    lot_data={
                        'acquisition_date': lot.acquisition_date,
                        'quantity': float(lot.quantity),
                        'fmv': float(lot.fmv),
                        'purchase_price': float(lot.fmv) * 0.85,  # Approximate
                    },
                    on_change=self._recalculate,
                    current_price=self.ibm_price,
                )
                self.lots.append(lot_checkbox)
                lot_controls.append(lot_checkbox)
        else:
            lot_controls.append(
                ft.Container(
                    content=ft.Column([
                        ft.Text("📭 No lots available", size=14, color=Colors.TEXT_SECONDARY),
                        ft.Text("Sync from EquatePlus first to load your holdings", size=12, color=Colors.TEXT_TERTIARY),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=8),
                    padding=40,
                )
            )
        
        # Store lot controls
        self.lot_controls = lot_controls
        
        # Summary row - use ResponsiveRow instead of Row with wrap
        self.summary_row = ft.ResponsiveRow([
            ft.Container(
                content=ft.Column([
                    ft.Text("0", size=16, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Text("SELECTED", size=8, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                bgcolor=Colors.BG_DARK,
                padding=8,
                border_radius=8,
                col=4,  # 1/3 of row
            ),
            ft.Container(
                content=ft.Column([
                    ft.Text("0", size=16, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Text("SHARES", size=8, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                bgcolor=Colors.BG_DARK,
                padding=8,
                border_radius=8,
                col=4,  # 1/3 of row
            ),
            ft.Container(
                content=ft.Column([
                    ft.Text("$0.00", size=16, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS),
                    ft.Text("VALUE", size=8, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                bgcolor=Colors.BG_DARK,
                padding=8,
                border_radius=8,
                col=4,  # 1/3 of row
            ),
        ], spacing=8, run_spacing=8)
        
        # Count of lots for display
        lot_count = len(self.lots) if self.lots else 0
        
        # Lots column with scrolling - fixed height to show ~8 lots
        lots_column = ft.Column(
            controls=self.lot_controls,
            spacing=4,
            scroll=ft.ScrollMode.AUTO,  # Enable scrolling
            height=320,  # Fixed height (~8 lots visible)
        )
        
        # Wrapper with background color
        lots_wrapper = ft.Container(
            content=lots_column,
            bgcolor=Colors.BG_DARK,
            border_radius=ft.border_radius.only(bottom_left=8, bottom_right=8),
            padding=8,
        )
        
        # Card with everything inside
        return Card(
            title=f"📋 Your Holdings ({lot_count} lots)",
            subtitle="Select lots to sell",
            content=ft.Column([
                header,
                lots_wrapper,
                ft.Container(height=8),
                self.summary_row,
            ], spacing=0),
        )
    
    def _build_calculator_card(self):
        """Build the calculator results card"""
        
        # IBM Price display
        self.ibm_price_text = ft.Text(
            f"${self.ibm_price:.2f}" if self.ibm_price > 0 else "—",
            size=28,
            weight=ft.FontWeight.BOLD,
            color=Colors.RED,
        )
        
        # Create result rows - Sale calculation
        self.result_gross = self._create_result_row("Gross Proceeds", "$0.00")
        self.result_purchase_cost = self._create_result_row("Your Purchase Cost", "$0.00", Colors.TEXT_SECONDARY)
        self.result_fmv_basis = self._create_result_row("FMV at Purchase", "$0.00", Colors.TEXT_TERTIARY)
        self.result_capital_gain = self._create_result_row("Capital Gain (above FMV)", "$0.00", Colors.SUCCESS)
        self.result_capital_tax = self._create_result_row("Capital Gains Tax (25%)", "-$0.00", Colors.ERROR)
        self.result_net_usd = self._create_result_row("💵 Net Proceeds", "$0.00", Colors.RED, bold=True, large=True)
        self.result_net_ils = self._create_result_row("🇮🇱 Net in ILS", "₪0.00", Colors.INFO, bold=True, large=True)
        
        # Investment profit summary
        self.summary_discount = self._create_summary_item("$0.00", "Discount Received", "(15% benefit)")
        self.summary_tax_paid = self._create_summary_item("$0.00", "Tax on Discount", f"({int(self.selected_tax_rate*100)}% מס שולי)", Colors.ERROR)
        self.summary_tax_sale = self._create_summary_item("$0.00", "Tax on Sale", "(25% fixed)", Colors.ERROR)
        self.summary_total_profit = self._create_summary_item("$0.00", "Total Profit", "(After all taxes)", Colors.SUCCESS)
        
        return Card(
            title="💰 Sale Calculator",
            content=ft.Column([
                # IBM Price
                ft.Container(
                    content=ft.Row([
                        ft.Text("Current IBM Price", size=13, color=Colors.TEXT_SECONDARY),
                        ft.Container(expand=True),
                        self.ibm_price_text,
                    ]),
                    bgcolor=Colors.BG_DARK,
                    padding=16,
                    border_radius=8,
                ),
                ft.Container(height=Spacing.MD),
                
                # Results
                ft.Container(
                    content=ft.Column([
                        self.result_gross,
                        self.result_purchase_cost,
                        self.result_fmv_basis,
                        self.result_capital_gain,
                        self.result_capital_tax,
                        ft.Divider(height=1, color=Colors.RED),
                        self.result_net_usd,
                    ], spacing=0),
                    bgcolor=Colors.BG_DARK,
                    padding=16,
                    border_radius=8,
                ),
                
                ft.Container(height=Spacing.SM),
                
                # ILS result
                ft.Container(
                    content=self.result_net_ils,
                    bgcolor="rgba(74, 158, 255, 0.1)",
                    border=ft.border.all(1, Colors.INFO),
                    padding=16,
                    border_radius=8,
                ),
                
                ft.Container(height=Spacing.LG),
                
                # Investment Profit Summary
                ft.Text("📊 Investment Profit", size=13, weight=ft.FontWeight.W_600, color=Colors.TEXT_PRIMARY),
                ft.Container(height=Spacing.SM),
                ft.ResponsiveRow([
                    ft.Container(content=self.summary_discount, col={"xs": 6, "sm": 6, "md": 6}),
                    ft.Container(content=self.summary_tax_paid, col={"xs": 6, "sm": 6, "md": 6}),
                ], spacing=6, run_spacing=6),
                ft.Container(height=6),
                ft.ResponsiveRow([
                    ft.Container(content=self.summary_tax_sale, col={"xs": 6, "sm": 6, "md": 6}),
                    ft.Container(content=self.summary_total_profit, col={"xs": 6, "sm": 6, "md": 6}),
                ], spacing=6, run_spacing=6),
            ]),
        )
    
    def _create_result_row(self, label: str, value: str, color: str = Colors.TEXT_PRIMARY, bold: bool = False, large: bool = False):
        """Create a result row - responsive sizing"""
        return ft.Container(
            content=ft.Row([
                ft.Text(label, size=11 if not large else 13, color=Colors.TEXT_SECONDARY if not large else color),
                ft.Container(expand=True),
                ft.Text(
                    value,
                    size=12 if not large else 18,
                    weight=ft.FontWeight.BOLD if bold else ft.FontWeight.W_500,
                    color=color,
                ),
            ]),
            padding=ft.padding.symmetric(vertical=6),
            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)) if not large else None,
        )
    
    def _create_summary_item(self, value: str, label: str, sublabel: str, color: str = Colors.TEXT_PRIMARY):
        """Create a summary item - responsive sizing"""
        return ft.Container(
            content=ft.Column([
                ft.Text(value, size=14, weight=ft.FontWeight.BOLD, color=color),
                ft.Text(label, size=9, color=Colors.TEXT_TERTIARY),
                ft.Text(sublabel, size=8, color=Colors.TEXT_TERTIARY),
            ], spacing=1, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            bgcolor=Colors.BG_DARK,
            padding=10,
            border_radius=8,
            expand=True,  # Expand within ResponsiveRow container
        )
    
    def update_ibm_price(self, price: float):
        """Update IBM price and recalculate"""
        self.ibm_price = price
        
        try:
            # Update price display
            if hasattr(self, 'ibm_price_text') and self.ibm_price_text:
                self.ibm_price_text.value = f"${price:.2f}" if price > 0 else "—"
            
            # Update lot unrealized gains (batch - no individual updates)
            for lot in self.lots:
                lot.current_price = price
                # unrealized_gain will be recalculated in _build_content
                lot.content = lot._build_content()
            
            # Single page update after all changes
            self._recalculate()  # This calls page.update()
        except Exception:
            pass  # Control not yet added to page
    
    def _recalculate(self):
        """Recalculate sale proceeds - optimized for performance"""
        if not hasattr(self, 'result_gross'):
            return
        
        try:
            # Calculate totals using simple floats for speed
            total_shares = 0.0
            total_cost_basis = 0.0
            total_price_paid = 0.0
            selected_lots = 0
            
            for lot in self.lots:
                qty = lot.get_sell_quantity()
                if qty > 0:
                    selected_lots += 1
                    total_shares += qty
                    total_cost_basis += lot.cost_basis * qty
                    total_price_paid += lot.price_paid * qty
            
            # The discount is the difference between FMV (cost_basis) and what you paid
            total_discount = total_cost_basis - total_price_paid
            
            # Calculate proceeds
            ibm_price = self.ibm_price if self.ibm_price > 0 else 0.0
            gross_proceeds = ibm_price * total_shares
            
            # Capital gain is the appreciation above FMV (cost basis)
            # This is taxed at 25% (fixed rate in Israel)
            capital_gain = gross_proceeds - total_cost_basis
            capital_gain = max(capital_gain, 0.0)  # Can't have negative cap gains
            
            # Capital gains tax (25% - FIXED by Israeli law, regardless of marginal rate)
            capital_tax = capital_gain * CAPITAL_GAINS_TAX
            
            # Net proceeds = gross - capital gains tax (what you receive at sale)
            net_proceeds_usd = gross_proceeds - capital_tax
            
            # Tax on discount (at your marginal rate - already deducted from salary)
            tax_on_discount = total_discount * self.selected_tax_rate
            
            # TOTAL PROFIT from your investment:
            # = Net Proceeds - What You Paid - Tax on Discount (from salary)
            # This is your real profit after ALL taxes
            total_profit = net_proceeds_usd - total_price_paid - tax_on_discount
            
            # ILS conversion
            net_proceeds_ils = net_proceeds_usd * self.exchange_rate
            total_profit_ils = total_profit * self.exchange_rate
            
            # Batch update all UI values (no individual .update() calls)
            self._set_result_value(self.result_gross, f"${gross_proceeds:,.2f}")
            self._set_result_value(self.result_purchase_cost, f"${total_price_paid:,.2f}")
            self._set_result_value(self.result_fmv_basis, f"${total_cost_basis:,.2f}")
            
            gain_sign = "+" if capital_gain >= 0 else ""
            self._set_result_value(self.result_capital_gain, f"{gain_sign}${capital_gain:,.2f}")
            self._set_result_value(self.result_capital_tax, f"-${capital_tax:,.2f}")
            self._set_result_value(self.result_net_usd, f"${net_proceeds_usd:,.2f}")
            self._set_result_value(self.result_net_ils, f"₪{net_proceeds_ils:,.2f}")
            
            # Update investment profit summary
            self._set_summary_value(self.summary_discount, f"${total_discount:,.2f}")
            self._set_summary_value(self.summary_tax_paid, f"${tax_on_discount:,.2f}")
            self._set_summary_sublabel(self.summary_tax_paid, f"({int(self.selected_tax_rate*100)}% מס שולי)")
            self._set_summary_value(self.summary_tax_sale, f"${capital_tax:,.2f}")
            self._set_summary_value(self.summary_total_profit, f"${total_profit:,.2f}")
            
            # Update lot summary row
            if hasattr(self, 'summary_row') and self.summary_row:
                self.summary_row.controls[0].content.controls[0].value = str(selected_lots)
                shares_str = f"{total_shares:.2f}" if total_shares != int(total_shares) else str(int(total_shares))
                self.summary_row.controls[1].content.controls[0].value = shares_str
                self.summary_row.controls[2].content.controls[0].value = f"${gross_proceeds:,.2f}"
            
            # Single page update for all changes - much faster!
            if self.flet_page:
                self.flet_page.update()
                
        except Exception as e:
            pass  # Control not yet added to page
    
    def _set_result_value(self, row: ft.Container, value: str):
        """Set a result row value (no update call)"""
        try:
            row.content.controls[-1].value = value
        except Exception:
            pass
    
    def _set_summary_value(self, item: ft.Container, value: str):
        """Set a summary item value (no update call)"""
        try:
            item.content.controls[0].value = value
        except Exception:
            pass
    
    def _set_summary_sublabel(self, item: ft.Container, sublabel: str):
        """Set a summary item sublabel (no update call)"""
        try:
            item.content.controls[2].value = sublabel
        except Exception:
            pass
    
    def refresh_data(self):
        """Reload sync data and rebuild lots"""
        self._load_sync_data()
        # Would need to rebuild the lots UI here
        self._log("Refreshed lot data", "info")
