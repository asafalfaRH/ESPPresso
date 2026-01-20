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
        
        # Extract lot info
        self.acq_date = lot_data.get('acquisition_date', lot_data.get('date', ''))
        self.shares = float(lot_data.get('quantity', lot_data.get('shares', 0)))
        self.cost_basis = float(lot_data.get('fmv', lot_data.get('cost_basis', lot_data.get('market_price', 0))))
        self.price_paid = float(lot_data.get('purchase_price', lot_data.get('price_paid', self.cost_basis * 0.85)))
        
        # Calculate unrealized gain
        self.unrealized_gain = (current_price - self.cost_basis) * self.shares if current_price > 0 else 0
        
        self.checkbox = ft.Checkbox(
            value=False,
            active_color=Colors.RED,
            on_change=self._on_checkbox_change,
        )
        
        self.shares_to_sell = ft.TextField(
            value="0",
            width=70,
            height=35,
            text_align=ft.TextAlign.CENTER,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            text_style=ft.TextStyle(color=Colors.TEXT_PRIMARY, size=13),
            border_radius=6,
            on_change=self._on_shares_change,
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
        gain_color = Colors.SUCCESS if self.unrealized_gain >= 0 else Colors.ERROR
        gain_sign = "+" if self.unrealized_gain >= 0 else ""
        
        return ft.Row([
            self.checkbox,
            ft.Container(width=8),
            # Date
            ft.Container(
                content=ft.Text(
                    self.acq_date,
                    size=13,
                    color=Colors.TEXT_PRIMARY,
                    weight=ft.FontWeight.W_500,
                ),
                width=100,
            ),
            # Shares
            ft.Container(
                content=ft.Text(
                    f"{self.shares:.4f}",
                    size=13,
                    color=Colors.TEXT_PRIMARY,
                ),
                width=80,
            ),
            # Price paid
            ft.Container(
                content=ft.Column([
                    ft.Text(f"${self.price_paid:.2f}", size=12, color=Colors.TEXT_SECONDARY),
                    ft.Text("paid", size=9, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                width=70,
            ),
            # Cost basis (FMV)
            ft.Container(
                content=ft.Column([
                    ft.Text(f"${self.cost_basis:.2f}", size=13, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
                    ft.Text("basis", size=9, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                width=70,
            ),
            # Unrealized gain
            ft.Container(
                content=ft.Text(
                    f"{gain_sign}${abs(self.unrealized_gain):.2f}",
                    size=13,
                    color=gain_color,
                    weight=ft.FontWeight.W_500,
                ),
                width=80,
            ),
            ft.Container(expand=True),
            # Shares to sell
            ft.Column([
                ft.Text("Sell:", size=10, color=Colors.TEXT_TERTIARY),
                self.shares_to_sell,
            ], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
        ])
    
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
    
    def __init__(self, flet_page: ft.Page, log_callback: Optional[Callable] = None):
        self.flet_page = flet_page
        self.log_callback = log_callback
        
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
        self._load_sync_data()
        
        super().__init__(
            content=self._build_content(),
            expand=True,
            padding=Spacing.XL,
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
            
            # Update UI (safely)
            try:
                if hasattr(self, 'exchange_rate_display') and self.exchange_rate_display:
                    self.exchange_rate_display.value = f"$1 = ₪{self.exchange_rate:.2f}"
                    self.exchange_rate_display.update()
                if hasattr(self, 'exchange_rate_status_text') and self.exchange_rate_status_text:
                    self.exchange_rate_status_text.value = f"🏦 {self.exchange_rate_status}"
                    self.exchange_rate_status_text.update()
                
                self._recalculate()
            except Exception:
                pass  # Control not yet added to page
        
        thread = threading.Thread(target=fetch, daemon=True)
        thread.start()
    
    def _log(self, message: str, level: str = "info"):
        if self.log_callback:
            self.log_callback(message, level)
    
    def _build_content(self):
        return ft.Column([
            self._build_header(),
            ft.Container(height=Spacing.LG),
            ft.Row([
                # Left column: Tax settings + Lots
                ft.Column([
                    self._build_tax_settings_card(),
                    ft.Container(height=Spacing.MD),
                    self._build_lots_card(),
                ], expand=2),
                ft.Container(width=Spacing.LG),
                # Right column: Calculator
                ft.Column([
                    self._build_calculator_card(),
                ], expand=1),
            ], expand=True, vertical_alignment=ft.CrossAxisAlignment.START),
        ], expand=True)
    
    def _build_header(self):
        return ft.Row([
            ft.Column([
                ft.Text(
                    "💵 Sell Calculator",
                    size=24,
                    weight=ft.FontWeight.BOLD,
                    color=Colors.TEXT_PRIMARY,
                ),
                ft.Text(
                    "Calculate net proceeds with Israeli tax (Section 3(i))",
                    size=13,
                    color=Colors.TEXT_SECONDARY,
                ),
            ], spacing=4),
            ft.Container(expand=True),
            # Exchange rate display
            ft.Container(
                content=ft.Column([
                    self._create_exchange_rate_display(),
                    self._create_exchange_rate_status(),
                ], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.END),
            ),
        ])
    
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
        
        self.tax_buttons_row = ft.Row(
            [create_tax_button(b) for b in TAX_BRACKETS],
            spacing=12,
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
                
                # Update styles
                container.bgcolor = Colors.BG_ELEVATED if is_selected else Colors.BG_DARK
                container.border = ft.border.all(2, Colors.RED if is_selected else Colors.BORDER)
                label.color = Colors.RED if is_selected else Colors.TEXT_SECONDARY
                
                # Update each control
                container.update()
        except Exception:
            pass  # Controls might not be ready
    
    def _build_lots_card(self):
        """Build the lots selection card"""
        
        # Header row
        header = ft.Container(
            content=ft.Row([
                ft.Container(width=40),  # Checkbox space
                ft.Container(
                    content=ft.Text("DATE", size=10, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=100,
                ),
                ft.Container(
                    content=ft.Text("SHARES", size=10, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=80,
                ),
                ft.Container(
                    content=ft.Text("PAID", size=10, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=70,
                ),
                ft.Container(
                    content=ft.Text("BASIS", size=10, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=70,
                ),
                ft.Container(
                    content=ft.Text("GAIN", size=10, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=80,
                ),
                ft.Container(expand=True),
                ft.Container(
                    content=ft.Text("SELL QTY", size=10, color=Colors.TEXT_TERTIARY, weight=ft.FontWeight.W_600),
                    width=70,
                ),
            ]),
            padding=ft.padding.symmetric(horizontal=12, vertical=8),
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
        
        # Use ListView for scrollable lots
        self.lots_list = ft.ListView(
            controls=lot_controls,
            spacing=4,
            auto_scroll=False,
            expand=True,
        )
        
        # Summary row
        self.summary_row = ft.Row([
            ft.Container(
                content=ft.Column([
                    ft.Text("0", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Text("SELECTED", size=9, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                bgcolor=Colors.BG_DARK,
                padding=12,
                border_radius=8,
                expand=True,
            ),
            ft.Container(
                content=ft.Column([
                    ft.Text("0", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Text("SHARES", size=9, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                bgcolor=Colors.BG_DARK,
                padding=12,
                border_radius=8,
                expand=True,
            ),
            ft.Container(
                content=ft.Column([
                    ft.Text("$0.00", size=18, weight=ft.FontWeight.BOLD, color=Colors.SUCCESS),
                    ft.Text("VALUE", size=9, color=Colors.TEXT_TERTIARY),
                ], spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                bgcolor=Colors.BG_DARK,
                padding=12,
                border_radius=8,
                expand=True,
            ),
        ], spacing=12)
        
        # Count of lots for display
        lot_count = len(self.lots) if self.lots else 0
        
        return Card(
            title=f"📋 Your Holdings ({lot_count} lots)",
            subtitle="Select lots to sell - scroll to see all",
            content=ft.Column([
                header,
                ft.Container(
                    content=self.lots_list,
                    height=350,  # Taller to show more lots
                    bgcolor=Colors.BG_DARK,
                    border_radius=ft.border_radius.only(bottom_left=8, bottom_right=8),
                    padding=8,
                ),
                ft.Container(height=Spacing.MD),
                self.summary_row,
            ]),
            expand=True,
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
        
        # Create result rows
        self.result_gross = self._create_result_row("Gross Proceeds", "$0.00")
        self.result_cost_basis = self._create_result_row("Cost Basis", "$0.00")
        self.result_capital_gain = self._create_result_row("Capital Gain", "$0.00", Colors.SUCCESS)
        self.result_capital_tax = self._create_result_row("Capital Gains Tax (25%)", "-$0.00", Colors.ERROR)
        self.result_net_usd = self._create_result_row("💵 Net Proceeds", "$0.00", Colors.RED, bold=True, large=True)
        self.result_net_ils = self._create_result_row("🇮🇱 Net in ILS", "₪0.00", Colors.INFO, bold=True, large=True)
        
        # Tax summary
        self.summary_discount = self._create_summary_item("$0.00", "Discount Received", "(15% benefit)")
        self.summary_tax_paid = self._create_summary_item("$0.00", "Tax Already Paid", f"({int(self.selected_tax_rate*100)}% מס שולי)", Colors.ERROR)
        self.summary_tax_sale = self._create_summary_item("$0.00", "Tax on Sale", "(25% cap gains)", Colors.ERROR)
        self.summary_net_benefit = self._create_summary_item("$0.00", "Net Benefit", "(Your savings)", Colors.SUCCESS)
        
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
                        self.result_cost_basis,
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
                
                # Tax summary
                ft.Text("📊 Tax Summary", size=14, weight=ft.FontWeight.W_600, color=Colors.TEXT_PRIMARY),
                ft.Container(height=Spacing.SM),
                ft.Row([
                    self.summary_discount,
                    self.summary_tax_paid,
                ], spacing=8),
                ft.Container(height=8),
                ft.Row([
                    self.summary_tax_sale,
                    self.summary_net_benefit,
                ], spacing=8),
            ]),
        )
    
    def _create_result_row(self, label: str, value: str, color: str = Colors.TEXT_PRIMARY, bold: bool = False, large: bool = False):
        """Create a result row"""
        return ft.Container(
            content=ft.Row([
                ft.Text(label, size=13 if not large else 15, color=Colors.TEXT_SECONDARY if not large else color),
                ft.Container(expand=True),
                ft.Text(
                    value,
                    size=14 if not large else 20,
                    weight=ft.FontWeight.BOLD if bold else ft.FontWeight.W_500,
                    color=color,
                ),
            ]),
            padding=ft.padding.symmetric(vertical=8),
            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)) if not large else None,
        )
    
    def _create_summary_item(self, value: str, label: str, sublabel: str, color: str = Colors.TEXT_PRIMARY):
        """Create a summary item"""
        return ft.Container(
            content=ft.Column([
                ft.Text(value, size=16, weight=ft.FontWeight.BOLD, color=color),
                ft.Text(label, size=10, color=Colors.TEXT_TERTIARY),
                ft.Text(sublabel, size=9, color=Colors.TEXT_TERTIARY),
            ], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            bgcolor=Colors.BG_DARK,
            padding=12,
            border_radius=8,
            expand=True,
        )
    
    def update_ibm_price(self, price: float):
        """Update IBM price and recalculate"""
        self.ibm_price = price
        
        try:
            # Update price display
            if hasattr(self, 'ibm_price_text') and self.ibm_price_text:
                self.ibm_price_text.value = f"${price:.2f}" if price > 0 else "—"
                self.ibm_price_text.update()
            
            # Update lot unrealized gains
            for lot in self.lots:
                lot.current_price = price
                lot.unrealized_gain = (price - lot.cost_basis) * lot.shares if price > 0 else 0
                lot.content = lot._build_content()
                lot.update()
            
            self._recalculate()
        except Exception:
            pass  # Control not yet added to page
    
    def _recalculate(self):
        """Recalculate sale proceeds"""
        if not hasattr(self, 'result_gross'):
            return
        
        try:
            # Calculate totals
            total_shares = 0
            total_cost_basis = Decimal("0")
            total_discount = Decimal("0")
            selected_lots = 0
            
            for lot in self.lots:
                qty = Decimal(str(lot.get_sell_quantity()))
                if qty > 0:
                    selected_lots += 1
                    total_shares += float(qty)
                    cost_basis = Decimal(str(lot.cost_basis))
                    price_paid = Decimal(str(lot.price_paid))
                    
                    total_cost_basis += cost_basis * qty
                    total_discount += (cost_basis - price_paid) * qty
            
            # Calculate proceeds
            ibm_price = Decimal(str(self.ibm_price)) if self.ibm_price > 0 else Decimal("0")
            gross_proceeds = ibm_price * Decimal(str(total_shares))
            capital_gain = gross_proceeds - total_cost_basis
            capital_gain = max(capital_gain, Decimal("0"))  # Can't have negative cap gains for this calc
            
            capital_tax = capital_gain * Decimal(str(CAPITAL_GAINS_TAX))
            net_proceeds_usd = gross_proceeds - capital_tax
            
            # Tax already paid on discount
            tax_on_discount = total_discount * Decimal(str(self.selected_tax_rate))
            
            # Net benefit (what you actually gained from ESPP)
            net_benefit = total_discount - tax_on_discount - capital_tax
            
            # ILS conversion
            exchange_rate = Decimal(str(self.exchange_rate))
            net_proceeds_ils = net_proceeds_usd * exchange_rate
            
            # Update UI - Results
            self._update_result_row(self.result_gross, f"${gross_proceeds:.2f}")
            self._update_result_row(self.result_cost_basis, f"${total_cost_basis:.2f}")
            
            gain_sign = "+" if capital_gain >= 0 else ""
            self._update_result_row(self.result_capital_gain, f"{gain_sign}${capital_gain:.2f}")
            self._update_result_row(self.result_capital_tax, f"-${capital_tax:.2f}")
            self._update_result_row(self.result_net_usd, f"${net_proceeds_usd:.2f}")
            self._update_result_row(self.result_net_ils, f"₪{net_proceeds_ils:,.2f}")
            
            # Update summary
            self._update_summary_item(self.summary_discount, f"${total_discount:.2f}")
            self._update_summary_item(self.summary_tax_paid, f"${tax_on_discount:.2f}")
            self._update_summary_item(self.summary_tax_sale, f"${capital_tax:.2f}")
            self._update_summary_item(self.summary_net_benefit, f"${net_benefit:.2f}")
            
            # Update the tax rate label in summary_tax_paid
            self._update_summary_sublabel(self.summary_tax_paid, f"({int(self.selected_tax_rate*100)}% מס שולי)")
            
            # Update lot summary
            if hasattr(self, 'summary_row') and self.summary_row:
                self.summary_row.controls[0].content.controls[0].value = str(selected_lots)
                self.summary_row.controls[1].content.controls[0].value = f"{total_shares:.2f}" if total_shares != int(total_shares) else str(int(total_shares))
                self.summary_row.controls[2].content.controls[0].value = f"${gross_proceeds:.2f}"
                self.summary_row.update()
        except Exception:
            pass  # Control not yet added to page
    
    def _update_result_row(self, row: ft.Container, value: str):
        """Update a result row value"""
        try:
            row.content.controls[-1].value = value
            row.update()
        except Exception:
            pass
    
    def _update_summary_item(self, item: ft.Container, value: str):
        """Update a summary item value"""
        try:
            item.content.controls[0].value = value
            item.update()
        except Exception:
            pass
    
    def _update_summary_sublabel(self, item: ft.Container, sublabel: str):
        """Update a summary item sublabel (third line)"""
        try:
            item.content.controls[2].value = sublabel
            item.update()
        except Exception:
            pass
    
    def refresh_data(self):
        """Reload sync data and rebuild lots"""
        self._load_sync_data()
        # Would need to rebuild the lots UI here
        self._log("Refreshed lot data", "info")
