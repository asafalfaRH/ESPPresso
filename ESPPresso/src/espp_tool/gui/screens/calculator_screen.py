"""
Calculator Screen
=================

IBKR Cost Basis Calculator with lot management
"""

import flet as ft
from typing import Callable, Optional, List
from decimal import Decimal
from datetime import datetime, date
from pathlib import Path

from ..theme import Colors, Spacing, Typography
from ..components import (
    Card, PrimaryButton, SecondaryButton,
    StyledTextField, StyledDropdown, StatusBadge
)


class LotRow(ft.Container):
    """Single lot input row"""
    
    def __init__(
        self,
        index: int,
        on_remove: Callable,
        on_change: Callable,
        available_dates: List[str] = None,
    ):
        self.index = index
        self.on_remove = on_remove
        self.on_change = on_change
        self.available_dates = available_dates or []
        
        self.date_field = StyledTextField(
            label="Acquisition Date",
            hint_text="YYYY-MM-DD",
            width=160,
            on_change=self._on_value_change,
        )
        
        self.qty_field = StyledTextField(
            label="Quantity",
            hint_text="0.0000",
            width=120,
            on_change=self._on_value_change,
        )
        
        self.fmv_display = ft.Text(
            "FMV: —",
            size=Typography.SIZE_SM,
            color=Colors.TEXT_SECONDARY,
        )
        
        self.cost_display = ft.Text(
            "Cost: —",
            size=Typography.SIZE_LG,
            weight=ft.FontWeight.BOLD,
            color=Colors.SUCCESS,
        )
        
        self.calculation_display = ft.Text(
            "",
            size=Typography.SIZE_XS,
            color=Colors.TEXT_TERTIARY,
        )
        
        super().__init__(
            content=ft.Row([
                # Lot number
                ft.Container(
                    content=ft.Text(
                        f"#{index + 1}",
                        size=Typography.SIZE_SM,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.RED,
                    ),
                    width=40,
                ),
                
                # Date input
                self.date_field,
                ft.Container(width=Spacing.SM),
                
                # Quantity input
                self.qty_field,
                ft.Container(width=Spacing.MD),
                
                # FMV + Cost display
                ft.Column([
                    self.fmv_display,
                    self.cost_display,
                    self.calculation_display,
                ], spacing=2, expand=True),
                
                # Remove button
                ft.IconButton(
                    icon=ft.icons.CLOSE,
                    icon_color=Colors.TEXT_TERTIARY,
                    tooltip="Remove lot",
                    on_click=lambda e: self.on_remove(self.index),
                ),
            ], alignment=ft.MainAxisAlignment.START),
            padding=Spacing.MD,
            bgcolor=Colors.BG_ELEVATED,
            border_radius=8,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    def _on_value_change(self, e):
        self.on_change()
    
    def get_data(self):
        """Get the lot data"""
        return {
            "date": self.date_field.value or "",
            "quantity": self.qty_field.value or "",
        }
    
    def set_result(self, fmv: float, cost: float, qty: float):
        """Set the calculated result"""
        self.fmv_display.value = f"FMV: ${fmv:,.2f}/share"
        self.cost_display.value = f"${cost:,.2f}"
        self.calculation_display.value = f"{qty:.4f} × ${fmv:,.2f}"
        self.update()
    
    def clear_result(self):
        """Clear the result display"""
        self.fmv_display.value = "FMV: —"
        self.cost_display.value = "Cost: —"
        self.calculation_display.value = ""
        self.update()


class CalculatorScreen(ft.Container):
    """IBKR Cost Basis Calculator screen"""
    
    def __init__(self, page: ft.Page, log_callback: Optional[Callable] = None):
        self.page = page
        self.log_callback = log_callback
        self.lots: List[LotRow] = []
        self.fmv_lookup = {}
        self.sync_data = None
        
        # Load sync data if available
        self._load_sync_data()
        
        super().__init__(
            content=self._build_content(),
            expand=True,
            padding=Spacing.XL,
        )
    
    def _load_sync_data(self):
        """Load the most recent sync data"""
        try:
            from ...models import SyncResult
            
            data_dir = Path("data")
            sync_files = list(data_dir.glob("sync_*.json"))
            
            if sync_files:
                latest = sorted(sync_files)[-1]
                self.sync_data = SyncResult.load_from_file(str(latest))
                
                # Build FMV lookup
                for lot in self.sync_data.calculated_lots:
                    self.fmv_lookup[lot.acquisition_date] = float(lot.fmv)
                
                self._log(f"Loaded {len(self.sync_data.calculated_lots)} lots from sync", "info")
        except Exception as ex:
            self._log(f"Could not load sync data: {ex}", "warning")
    
    def _build_content(self):
        # Account field
        self.account_field = StyledTextField(
            label="Account ID",
            hint_text="UXXXXXXXX",
            width=200,
        )
        
        # Try to load from config
        try:
            import yaml
            config_path = Path("config/ibkr_flex.yaml")
            if config_path.exists():
                with open(config_path) as f:
                    config = yaml.safe_load(f)
                    if config and config.get("account_id"):
                        self.account_field.value = config["account_id"]
        except:
            pass
        
        # Transfer date field
        self.date_field = StyledTextField(
            label="Transfer Date",
            hint_text="YYYY-MM-DD",
            width=200,
        )
        
        # Lots container
        self.lots_container = ft.Column(
            spacing=Spacing.SM,
        )
        
        # Add first lot
        self._add_lot()
        
        # Total display
        self.total_display = ft.Text(
            "$0.00",
            size=Typography.SIZE_HERO,
            weight=ft.FontWeight.BOLD,
            color=Colors.RED,
        )
        
        return ft.Column([
            # Header
            self._build_header(),
            ft.Container(height=Spacing.LG),
            
            # Main content
            ft.Row([
                # Left: Input form
                ft.Container(
                    content=self._build_input_card(),
                    expand=3,
                ),
                ft.Container(width=Spacing.LG),
                # Right: Result
                ft.Container(
                    content=self._build_result_card(),
                    expand=2,
                ),
            ], expand=True),
        ], expand=True)
    
    def _build_header(self):
        sync_status = "✓ Sync data loaded" if self.sync_data else "⚠ No sync data"
        sync_color = Colors.SUCCESS if self.sync_data else Colors.WARNING
        
        return ft.Row([
            ft.Column([
                ft.Text(
                    "💰 IBKR Cost Basis Calculator",
                    size=Typography.SIZE_XL,
                    weight=ft.FontWeight.BOLD,
                    color=Colors.TEXT_PRIMARY,
                ),
                ft.Text(
                    "Calculate FMV-based cost for position transfers",
                    size=Typography.SIZE_SM,
                    color=Colors.TEXT_SECONDARY,
                ),
            ], spacing=4),
            ft.Container(expand=True),
            ft.Row([
                ft.Text(
                    sync_status,
                    size=Typography.SIZE_SM,
                    color=sync_color,
                ),
                ft.Container(width=Spacing.SM),
                StatusBadge(
                    f"{len(self.fmv_lookup)} dates" if self.fmv_lookup else "No FMV data",
                    "success" if self.fmv_lookup else "warning"
                ),
            ]),
        ])
    
    def _build_input_card(self):
        return Card(
            title="Transfer Details",
            subtitle="Enter the lot information from IBKR",
            icon="📝",
            content=ft.Column([
                # Account and Date row
                ft.Row([
                    self.account_field,
                    ft.Container(width=Spacing.MD),
                    self.date_field,
                ]),
                
                ft.Container(height=Spacing.LG),
                ft.Divider(height=1, color=Colors.BORDER),
                ft.Container(height=Spacing.MD),
                
                # Lots header
                ft.Row([
                    ft.Text(
                        "📋 Lots",
                        size=Typography.SIZE_MD,
                        weight=ft.FontWeight.W_600,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Container(expand=True),
                    ft.TextButton(
                        "+ Add Lot",
                        style=ft.ButtonStyle(color=Colors.RED),
                        on_click=lambda e: self._add_lot(),
                    ),
                ]),
                
                ft.Container(height=Spacing.SM),
                
                # Lots list
                ft.Container(
                    content=self.lots_container,
                    expand=True,
                ),
                
                ft.Container(height=Spacing.LG),
                
                # Calculate button
                ft.Row([
                    PrimaryButton(
                        text="Calculate Cost Basis",
                        icon=ft.icons.CALCULATE,
                        on_click=self._calculate,
                        width=220,
                    ),
                ], alignment=ft.MainAxisAlignment.CENTER),
            ], expand=True),
            expand=True,
        )
    
    def _build_result_card(self):
        self.result_details = ft.Column(
            spacing=Spacing.SM,
        )
        
        return Card(
            title="Result",
            subtitle="Total cost basis",
            icon="💵",
            content=ft.Column([
                # Big total
                ft.Container(
                    content=ft.Column([
                        ft.Text(
                            "TOTAL COST",
                            size=Typography.SIZE_XS,
                            color=Colors.TEXT_TERTIARY,
                            weight=ft.FontWeight.W_600,
                        ),
                        self.total_display,
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=Spacing.XL,
                    alignment=ft.alignment.center,
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=12,
                ),
                
                ft.Container(height=Spacing.LG),
                
                # Details
                self.result_details,
                
                ft.Container(expand=True),
                
                # Action buttons
                ft.Row([
                    SecondaryButton(
                        text="📋 Copy All",
                        on_click=self._copy_all,
                    ),
                ], alignment=ft.MainAxisAlignment.CENTER),
            ], expand=True),
            expand=True,
        )
    
    def _add_lot(self):
        """Add a new lot row"""
        lot = LotRow(
            index=len(self.lots),
            on_remove=self._remove_lot,
            on_change=self._on_lot_change,
            available_dates=list(self.fmv_lookup.keys()),
        )
        self.lots.append(lot)
        self.lots_container.controls.append(lot)
        if hasattr(self, 'page') and self.page:
            self.update()
    
    def _remove_lot(self, index: int):
        """Remove a lot row"""
        if len(self.lots) > 1:
            lot = self.lots.pop(index)
            self.lots_container.controls.remove(lot)
            
            # Reindex remaining lots
            for i, lot in enumerate(self.lots):
                lot.index = i
            
            self.update()
    
    def _on_lot_change(self):
        """Called when lot data changes"""
        # Could auto-calculate here
        pass
    
    def _calculate(self, e=None):
        """Calculate cost basis for all lots"""
        if not self.sync_data:
            self._log("No sync data available. Run Sync first!", "error")
            return
        
        total_cost = Decimal("0")
        details = []
        
        for lot in self.lots:
            data = lot.get_data()
            
            if not data["date"] or not data["quantity"]:
                lot.clear_result()
                continue
            
            acq_date = data["date"]
            
            try:
                qty = Decimal(data["quantity"])
            except:
                lot.clear_result()
                continue
            
            # Find FMV for this date
            if acq_date in self.fmv_lookup:
                fmv = Decimal(str(self.fmv_lookup[acq_date]))
                cost = qty * fmv
                
                lot.set_result(float(fmv), float(cost), float(qty))
                total_cost += cost
                
                details.append({
                    "date": acq_date,
                    "qty": float(qty),
                    "fmv": float(fmv),
                    "cost": float(cost),
                })
                
                self._log(f"Lot {acq_date}: {qty} × ${fmv} = ${cost:.2f}", "success")
            else:
                lot.clear_result()
                self._log(f"No FMV found for {acq_date}", "warning")
        
        # Update total
        self.total_display.value = f"${total_cost:,.2f}"
        
        # Update details
        self.result_details.controls = [
            self._build_detail_row(d) for d in details
        ]
        
        self.update()
        self._log(f"Total cost basis: ${total_cost:,.2f}", "success")
    
    def _build_detail_row(self, detail: dict):
        return ft.Container(
            content=ft.Row([
                ft.Text(
                    detail["date"],
                    size=Typography.SIZE_SM,
                    color=Colors.TEXT_SECONDARY,
                    expand=True,
                ),
                ft.Text(
                    f"${detail['cost']:,.2f}",
                    size=Typography.SIZE_SM,
                    weight=ft.FontWeight.W_600,
                    color=Colors.TEXT_PRIMARY,
                ),
            ]),
            padding=ft.padding.symmetric(vertical=Spacing.SM),
            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
        )
    
    def _copy_all(self, e):
        """Copy all calculated values to clipboard"""
        try:
            import pyperclip
            
            lines = []
            for lot in self.lots:
                data = lot.get_data()
                if data["date"] and data["quantity"]:
                    acq_date = data["date"]
                    if acq_date in self.fmv_lookup:
                        qty = Decimal(data["quantity"])
                        fmv = Decimal(str(self.fmv_lookup[acq_date]))
                        cost = qty * fmv
                        lines.append(f"{acq_date}: ${cost:.2f}")
            
            if lines:
                pyperclip.copy("\n".join(lines))
                self._log("Copied to clipboard!", "success")
            else:
                self._log("Nothing to copy", "warning")
        except ImportError:
            self._log("pyperclip not installed", "error")
    
    def _log(self, message: str, type: str = "info"):
        if self.log_callback:
            self.log_callback(message, type)
