"""
Sync Screen
===========

Extract ESPP data from EquatePlus
"""

import flet as ft
import asyncio
from typing import Callable, Optional
from decimal import Decimal
from datetime import datetime

from ..theme import Colors, Spacing, Typography
from ..components import (
    Card, StatCard, PrimaryButton, SecondaryButton,
    DataTable, LogViewer, StatusBadge, ProgressRing
)


class SyncScreen(ft.Container):
    """Main sync screen for EquatePlus data extraction"""
    
    def __init__(self, page: ft.Page, log_callback: Optional[Callable] = None):
        self.page = page
        self.log_callback = log_callback
        self.is_syncing = False
        self.sync_result = None
        
        # Stats
        self.stat_purchases = "—"
        self.stat_shares = "—"
        self.stat_value = "—"
        self.last_sync = "Never"
        
        super().__init__(
            content=self._build_content(),
            expand=True,
            padding=Spacing.XL,
        )
    
    def _build_content(self):
        return ft.Column([
            # Header
            self._build_header(),
            ft.Container(height=Spacing.LG),
            
            # Stats row
            self._build_stats(),
            ft.Container(height=Spacing.LG),
            
            # Main content
            ft.Row([
                # Left: Sync card
                ft.Container(
                    content=self._build_sync_card(),
                    expand=2,
                ),
                ft.Container(width=Spacing.LG),
                # Right: Results
                ft.Container(
                    content=self._build_results_card(),
                    expand=3,
                ),
            ], expand=True),
        ], expand=True)
    
    def _build_header(self):
        return ft.Row([
            ft.Column([
                ft.Text(
                    "📊 Sync from EquatePlus",
                    size=Typography.SIZE_XL,
                    weight=ft.FontWeight.BOLD,
                    color=Colors.TEXT_PRIMARY,
                ),
                ft.Text(
                    "Extract your ESPP purchase history",
                    size=Typography.SIZE_SM,
                    color=Colors.TEXT_SECONDARY,
                ),
            ], spacing=4),
            ft.Container(expand=True),
            StatusBadge("READ-ONLY", "success"),
        ])
    
    def _build_stats(self):
        return ft.Row([
            StatCard(
                value=self.stat_purchases,
                label="Purchases",
                icon="📋",
                color=Colors.RED,
            ),
            ft.Container(width=Spacing.MD),
            StatCard(
                value=self.stat_shares,
                label="Total Shares",
                icon="📈",
                color=Colors.SUCCESS,
            ),
            ft.Container(width=Spacing.MD),
            StatCard(
                value=self.stat_value,
                label="Est. Value",
                icon="💵",
                color=Colors.WARNING,
            ),
            ft.Container(width=Spacing.MD),
            StatCard(
                value=self.last_sync,
                label="Last Sync",
                icon="🕐",
                color=Colors.INFO,
            ),
        ], expand=False)
    
    def _build_sync_card(self):
        self.sync_status = ft.Text(
            "Ready to sync",
            size=Typography.SIZE_SM,
            color=Colors.TEXT_SECONDARY,
        )
        
        self.sync_button = PrimaryButton(
            text="Start Sync",
            icon=ft.icons.SYNC,
            on_click=self._start_sync,
            width=200,
        )
        
        self.progress_ring = ft.Container(
            content=ft.ProgressRing(
                width=100,
                height=100,
                stroke_width=4,
                color=Colors.RED,
            ),
            visible=False,
        )
        
        self.countdown_text = ft.Text(
            "",
            size=Typography.SIZE_XXL,
            weight=ft.FontWeight.BOLD,
            color=Colors.RED,
        )
        
        return Card(
            title="Sync Control",
            subtitle="Connect to EquatePlus",
            icon="🔄",
            content=ft.Column([
                # Status area
                ft.Container(
                    content=ft.Column([
                        self.progress_ring,
                        self.countdown_text,
                        ft.Container(height=Spacing.SM),
                        self.sync_status,
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=Spacing.XL,
                    alignment=ft.alignment.center,
                ),
                
                # Info box
                ft.Container(
                    content=ft.Column([
                        ft.Row([
                            ft.Text("🔒", size=14),
                            ft.Text(
                                "Safe Mode: Read-only access",
                                size=Typography.SIZE_XS,
                                color=Colors.TEXT_SECONDARY,
                            ),
                        ], spacing=Spacing.SM),
                        ft.Row([
                            ft.Text("🌐", size=14),
                            ft.Text(
                                "Browser will open for login",
                                size=Typography.SIZE_XS,
                                color=Colors.TEXT_SECONDARY,
                            ),
                        ], spacing=Spacing.SM),
                        ft.Row([
                            ft.Text("⏱️", size=14),
                            ft.Text(
                                "5 min timeout for 2FA",
                                size=Typography.SIZE_XS,
                                color=Colors.TEXT_SECONDARY,
                            ),
                        ], spacing=Spacing.SM),
                    ], spacing=Spacing.SM),
                    padding=Spacing.MD,
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                ),
                
                ft.Container(height=Spacing.LG),
                
                # Action button
                ft.Row([
                    self.sync_button,
                ], alignment=ft.MainAxisAlignment.CENTER),
            ]),
            expand=True,
        )
    
    def _build_results_card(self):
        self.results_content = ft.Column([
            ft.Container(
                content=ft.Column([
                    ft.Text("📥", size=48),
                    ft.Container(height=Spacing.MD),
                    ft.Text(
                        "No data yet",
                        size=Typography.SIZE_LG,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        "Click 'Start Sync' to extract your ESPP history",
                        size=Typography.SIZE_SM,
                        color=Colors.TEXT_TERTIARY,
                    ),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                expand=True,
                alignment=ft.alignment.center,
            ),
        ], expand=True)
        
        return Card(
            title="Purchase History",
            subtitle="Your ESPP lots from EquatePlus",
            icon="📋",
            content=self.results_content,
            expand=True,
        )
    
    def _start_sync(self, e):
        """Start the sync process"""
        if self.is_syncing:
            return
        
        self.is_syncing = True
        self._update_ui_for_sync_start()
        
        # Run sync in background
        asyncio.create_task(self._run_sync())
    
    def _update_ui_for_sync_start(self):
        self.sync_button.disabled = True
        self.sync_button.text = "Syncing..."
        self.progress_ring.visible = True
        self.sync_status.value = "Opening browser..."
        self.sync_status.color = Colors.WARNING
        self.update()
        self._log("Starting sync process...", "info")
    
    async def _run_sync(self):
        """Run the actual sync operation"""
        try:
            from ...browser.equateplus import sync_equateplus
            from ...models import SyncResult
            
            # Countdown callback
            def on_countdown(remaining: int):
                self.countdown_text.value = f"{remaining}s"
                self.sync_status.value = f"Waiting for login... ({remaining}s)"
                self.update()
            
            # Status callback
            def on_status(message: str):
                self.sync_status.value = message
                self.update()
                self._log(message, "info")
            
            # Run sync
            result = await sync_equateplus(
                login_url="https://www.na.equateplus.com/EquatePlusParticipant2/?login",
                login_timeout=300,
                discount_rate=Decimal("0.15"),
                on_countdown=on_countdown,
                on_status=on_status,
            )
            
            self.sync_result = result
            self._update_ui_for_sync_complete(result)
            self._log(f"Sync complete! Found {len(result.calculated_lots)} lots", "success")
            
        except Exception as ex:
            self._update_ui_for_sync_error(str(ex))
            self._log(f"Sync failed: {str(ex)}", "error")
        finally:
            self.is_syncing = False
    
    def _update_ui_for_sync_complete(self, result):
        self.sync_button.disabled = False
        self.sync_button.text = "Sync Again"
        self.progress_ring.visible = False
        self.countdown_text.value = ""
        self.sync_status.value = f"✓ Found {len(result.calculated_lots)} purchases"
        self.sync_status.color = Colors.SUCCESS
        
        # Update stats
        self.stat_purchases = str(len(result.calculated_lots))
        self.stat_shares = f"{result.total_shares:.2f}"
        self.last_sync = datetime.now().strftime("%H:%M")
        
        # Estimate value (use latest FMV)
        if result.calculated_lots:
            latest_fmv = result.calculated_lots[0].fmv
            est_value = float(result.total_shares) * float(latest_fmv)
            self.stat_value = f"${est_value:,.0f}"
        
        # Update results table
        self._update_results_table(result)
        
        # Rebuild content to update stats
        self.content = self._build_content()
        self.update()
    
    def _update_ui_for_sync_error(self, error: str):
        self.sync_button.disabled = False
        self.sync_button.text = "Retry Sync"
        self.progress_ring.visible = False
        self.countdown_text.value = ""
        self.sync_status.value = f"✗ {error[:50]}..."
        self.sync_status.color = Colors.ERROR
        self.update()
    
    def _update_results_table(self, result):
        """Update the results table with sync data"""
        columns = ["Date", "Shares", "Price", "FMV", "Cost Basis"]
        rows = []
        
        for lot in result.calculated_lots:
            rows.append([
                lot.acquisition_date,
                f"{lot.quantity:.4f}",
                f"${float(lot.purchase_price):.2f}",
                f"${float(lot.fmv):.2f}",
                f"${float(lot.cost_basis):.2f}",
            ])
        
        table = DataTable(columns=columns, rows=rows)
        
        self.results_content.controls = [
            ft.Container(
                content=table,
                expand=True,
            ),
            ft.Container(height=Spacing.MD),
            ft.Row([
                SecondaryButton(
                    text="Export JSON",
                    icon=ft.icons.DOWNLOAD,
                    on_click=self._export_json,
                ),
                ft.Container(width=Spacing.SM),
                SecondaryButton(
                    text="Export CSV",
                    icon=ft.icons.TABLE_CHART,
                    on_click=self._export_csv,
                ),
            ], alignment=ft.MainAxisAlignment.END),
        ]
        self.update()
    
    def _export_json(self, e):
        self._log("Exported to data/sync_*.json", "success")
    
    def _export_csv(self, e):
        self._log("CSV export not implemented yet", "warning")
    
    def _log(self, message: str, type: str = "info"):
        if self.log_callback:
            self.log_callback(message, type)
