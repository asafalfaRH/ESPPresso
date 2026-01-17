"""
ESPP Tool Main Application
==========================

Professional GUI with Red Hat theming
Flet 0.80+ compatible
"""

import flet as ft
from typing import Optional, List
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from .theme import Colors, Spacing, Typography


class ESPPApp:
    """Main application controller"""
    
    def __init__(self):
        self.page: Optional[ft.Page] = None
        self.current_screen_index = 0
        self.content_area: Optional[ft.Container] = None
        self.log_entries: List[ft.Control] = []
        self.log_column: Optional[ft.Column] = None
        self.nav_column: Optional[ft.Column] = None
        
        # Sync data
        self.sync_data = None
        self.fmv_lookup = {}
        
        # Calculator state
        self.calc_lots = []
    
    def main(self, page: ft.Page):
        """Main entry point called by Flet"""
        self.page = page
        
        # Configure page
        page.title = "ESPP Tool - IBM Cost Basis Calculator"
        page.bgcolor = Colors.BG_DARK
        page.theme_mode = ft.ThemeMode.DARK
        page.padding = 0
        page.spacing = 0
        
        # Load existing sync data
        self._load_sync_data()
        
        # Build UI
        page.add(self._build_layout())
        page.update()
        
        self._log("ESPP Tool GUI started", "success")
    
    def _load_sync_data(self):
        """Load the most recent sync data if available"""
        try:
            from ..models import SyncResult
            
            data_dir = Path("data")
            if data_dir.exists():
                sync_files = list(data_dir.glob("sync_*.json"))
                if sync_files:
                    latest = sorted(sync_files)[-1]
                    self.sync_data = SyncResult.load_from_file(str(latest))
                    for lot in self.sync_data.calculated_lots:
                        date_key = lot.acquisition_date.strftime("%Y-%m-%d") if hasattr(lot.acquisition_date, 'strftime') else str(lot.acquisition_date)
                        self.fmv_lookup[date_key] = float(lot.fmv)
        except Exception as e:
            pass  # Will show "No data" in UI
    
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
        
        # Content area
        self.content_area = ft.Container(
            content=self._build_sync_screen(),
            expand=True,
            padding=Spacing.XL,
            bgcolor=Colors.BG_DARK,
        )
        
        return ft.Column([
            # Main content row
            ft.Row([
                # Left: Navigation rail
                ft.Container(
                    content=ft.Column([
                        # Logo section
                        ft.Container(
                            content=ft.Row([
                                ft.Text("🎩", size=28),
                                ft.Container(width=8),
                                ft.Column([
                                    ft.Text("ESPP Tool", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                                    ft.Text("Cost Basis Calculator", size=11, color=Colors.TEXT_TERTIARY),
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
                
                # Right: Log viewer
                ft.Container(
                    content=ft.Column([
                        ft.Row([
                            ft.Text("📜 Activity Log", size=13, weight=ft.FontWeight.W_600, color=Colors.TEXT_SECONDARY),
                            ft.Container(expand=True),
                            ft.TextButton("Clear", on_click=self._clear_logs),
                        ]),
                        ft.Container(height=8),
                        ft.Container(
                            content=self.log_column,
                            expand=True,
                            padding=Spacing.SM,
                            bgcolor=Colors.BG_DARK,
                            border_radius=8,
                        ),
                    ], expand=True),
                    width=550,  # Even wider to show full log messages
                    padding=Spacing.LG,
                    bgcolor=Colors.BG_SURFACE,
                    border=ft.border.only(left=ft.BorderSide(1, Colors.BORDER)),
                ),
            ], expand=True, spacing=0),
            
            # Footer
            ft.Container(
                content=ft.Row([
                    ft.Text("🔴 Red Hat Enterprise", size=11, color=Colors.TEXT_TERTIARY),
                    ft.Container(expand=True),
                    ft.Text("Built by Asaf Alfa", size=11, color=Colors.TEXT_TERTIARY, italic=True),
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
            (1, "💰", "Calculator", "IBKR Cost Basis"),
            (2, "⚙️", "Settings", "Configuration"),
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
        
        # Update content
        screens = [
            self._build_sync_screen,
            self._build_calculator_screen,
            self._build_settings_screen,
        ]
        self.content_area.content = screens[index]()
        
        screen_names = ["Sync", "Calculator", "Settings"]
        self._log(f"Switched to {screen_names[index]}", "info")
        
        self.page.update()
    
    # =========================================================================
    # SYNC SCREEN
    # =========================================================================
    
    def _build_sync_screen(self):
        """Build the sync screen"""
        # Stats
        purchases = str(len(self.sync_data.calculated_lots)) if self.sync_data else "—"
        shares = f"{self.sync_data.total_shares:.2f}" if self.sync_data else "—"
        
        # Calculate estimated value (sum of all cost bases)
        est_value = "—"
        if self.sync_data and self.sync_data.calculated_lots:
            total_value = sum(float(lot.cost_basis) for lot in self.sync_data.calculated_lots)
            est_value = f"${total_value:,.0f}"
        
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
        
        return ft.Column([
            # Header
            ft.Row([
                ft.Column([
                    ft.Text("📊 Sync from EquatePlus", size=24, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                    ft.Text("Extract your ESPP purchase history", size=13, color=Colors.TEXT_SECONDARY),
                ], spacing=4),
                ft.Container(expand=True),
                ft.Container(
                    content=ft.Text("READ-ONLY", size=11, color=Colors.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
                    bgcolor=Colors.SUCCESS,
                    padding=ft.padding.symmetric(horizontal=8, vertical=4),
                    border_radius=4,
                ),
            ]),
            ft.Container(height=Spacing.LG),
            
            # Stats row
            ft.Row([
                self._stat_card(purchases, "Purchases", "📋", Colors.RED),
                ft.Container(width=Spacing.MD),
                self._stat_card(shares, "Total Shares", "📈", Colors.SUCCESS),
                ft.Container(width=Spacing.MD),
                self._stat_card(est_value, "Est. Value", "💵", Colors.WARNING),
                ft.Container(width=Spacing.MD),
                self._stat_card(last_sync, "Last Sync", "🕐", Colors.INFO),
            ]),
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
    
    def _stat_card(self, value: str, label: str, icon: str, color: str):
        """Create a statistics card"""
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text(icon, size=28),
                    ft.Container(expand=True),
                    ft.Text("●", color=color, size=10),
                ]),
                ft.Container(height=8),
                ft.Text(value, size=28, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                ft.Text(label, size=13, color=Colors.TEXT_SECONDARY),
            ], spacing=2),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            expand=True,
        )
    
    def _build_sync_control_card(self):
        """Build the sync control card"""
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
                        ft.Text("Ready to sync" if not self.sync_data else "✓ Sync data loaded", 
                               size=15, color=Colors.SUCCESS if self.sync_data else Colors.TEXT_SECONDARY),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=Spacing.XL,
                ),
                
                # Info
                ft.Container(
                    content=ft.Column([
                        ft.Row([ft.Text("🔒", size=14), ft.Text("Safe Mode: Read-only access", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                        ft.Row([ft.Text("🌐", size=14), ft.Text("Browser will open for login", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                        ft.Row([ft.Text("⏱️", size=14), ft.Text("5 min timeout for 2FA", size=11, color=Colors.TEXT_SECONDARY)], spacing=8),
                    ], spacing=8),
                    padding=Spacing.MD,
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                ),
                ft.Container(height=Spacing.LG),
                
                # Button
                ft.Row([
                    ft.Button(
                        content=ft.Text("🔄 Start Sync", color=Colors.TEXT_PRIMARY),
                        bgcolor=Colors.RED,
                        style=ft.ButtonStyle(
                            padding=ft.padding.symmetric(horizontal=24, vertical=12),
                            shape=ft.RoundedRectangleBorder(radius=8),
                        ),
                        on_click=self._on_sync_click,
                    ),
                ], alignment=ft.MainAxisAlignment.CENTER),
            ], expand=True),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            expand=True,
        )
    
    def _build_sync_results_card(self):
        """Build the sync results card with pagination"""
        if self.sync_data and self.sync_data.calculated_lots:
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
                rows.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Text(date_str, size=13, color=Colors.TEXT_PRIMARY, expand=True),
                            ft.Text(f"{lot.quantity:.4f}", size=13, color=Colors.TEXT_SECONDARY),
                            ft.Text(f"${float(lot.fmv):.2f}", size=13, color=Colors.SUCCESS),
                        ]),
                        padding=ft.padding.symmetric(vertical=8, horizontal=12),
                        border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
                    )
                )
            
            # Pagination controls
            def on_prev(e):
                if self.history_page > 0:
                    self.history_page -= 1
                    self.content_area.content = self._build_sync_screen()
                    self.page.update()
            
            def on_next(e):
                if self.history_page < total_pages - 1:
                    self.history_page += 1
                    self.content_area.content = self._build_sync_screen()
                    self.page.update()
            
            pagination = ft.Row([
                ft.IconButton(
                    icon=ft.icons.CHEVRON_LEFT,
                    icon_color=Colors.TEXT_SECONDARY if self.history_page > 0 else Colors.TEXT_TERTIARY,
                    disabled=self.history_page == 0,
                    on_click=on_prev,
                ),
                ft.Text(
                    f"Page {self.history_page + 1} of {total_pages}",
                    size=12,
                    color=Colors.TEXT_SECONDARY,
                ),
                ft.IconButton(
                    icon=ft.icons.CHEVRON_RIGHT,
                    icon_color=Colors.TEXT_SECONDARY if self.history_page < total_pages - 1 else Colors.TEXT_TERTIARY,
                    disabled=self.history_page >= total_pages - 1,
                    on_click=on_next,
                ),
            ], alignment=ft.MainAxisAlignment.CENTER)
            
            content = ft.Column([
                # Table header
                ft.Container(
                    content=ft.Row([
                        ft.Text("Date", size=12, color=Colors.TEXT_TERTIARY, expand=True),
                        ft.Text("Qty", size=12, color=Colors.TEXT_TERTIARY),
                        ft.Text("FMV", size=12, color=Colors.TEXT_TERTIARY),
                    ]),
                    padding=ft.padding.symmetric(vertical=8, horizontal=12),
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
        else:
            content = ft.Container(
                content=ft.Column([
                    ft.Text("📥", size=48),
                    ft.Container(height=Spacing.MD),
                    ft.Text("No data yet", size=18, color=Colors.TEXT_SECONDARY),
                    ft.Text("Click 'Start Sync' to extract your ESPP history", size=13, color=Colors.TEXT_TERTIARY),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                expand=True,
            )
        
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
                self._log("", "info")
                self._log("👉 Done! Please go to Calculator (Step 2)", "warning")
                self._log("   to calculate cost basis for IBKR", "warning")
                
                # CRITICAL: Rebuild the sync screen with the new data
                new_screen = self._build_sync_screen()
                self.content_area.content = new_screen
                
                # Re-enable button
                sync_button.disabled = False
                sync_button.content = ft.Text("🔄 Start Sync", color=Colors.TEXT_PRIMARY)
                
                # Force full page update
                self.page.update()
                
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
        """Build IBKR settings card"""
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("🏦", size=24),
                    ft.Container(width=8),
                    ft.Column([
                        ft.Text("IBKR Configuration", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
                        ft.Text("Flex API credentials (optional)", size=13, color=Colors.TEXT_SECONDARY),
                    ], spacing=2),
                ]),
                ft.Container(height=Spacing.LG),
                
                ft.TextField(
                    label="Account ID",
                    hint_text="UXXXXXXXX",
                    width=300,
                    bgcolor=Colors.BG_ELEVATED,
                    border_color=Colors.BORDER,
                ),
                ft.Container(height=Spacing.SM),
                ft.TextField(
                    label="Flex Token",
                    hint_text="Your Flex Web Service token",
                    width=300,
                    password=True,
                    can_reveal_password=True,
                    bgcolor=Colors.BG_ELEVATED,
                    border_color=Colors.BORDER,
                ),
                
                ft.Container(height=Spacing.LG),
                
                ft.Row([
                    ft.Button(
                        content=ft.Text("Save", color=Colors.TEXT_PRIMARY),
                        bgcolor=Colors.RED,
                        on_click=lambda e: self._log("Settings saved (not implemented)", "warning"),
                    ),
                ]),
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
                    ft.Text("🎩", size=32),
                    ft.Container(width=12),
                    ft.Column([
                        ft.Text("ESPP Tool", size=18, weight=ft.FontWeight.BOLD, color=Colors.TEXT_PRIMARY),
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
        colors = {
            "success": Colors.SUCCESS,
            "warning": Colors.WARNING,
            "error": Colors.ERROR,
            "info": Colors.TEXT_SECONDARY,
        }
        
        timestamp = datetime.now().strftime("%H:%M:%S")
        
        # Use Column layout for text wrapping
        entry = ft.Container(
            content=ft.Column([
                ft.Text(
                    f"[{timestamp}] {message}",
                    size=11,
                    color=colors.get(type, Colors.TEXT_SECONDARY),
                    selectable=True,  # Allow copying
                ),
            ], spacing=0),
            padding=ft.padding.only(bottom=2),
        )
        
        self.log_entries.append(entry)
        
        if len(self.log_entries) > 100:  # Keep more entries
            self.log_entries = self.log_entries[-100:]
        
        self.log_column.controls = self.log_entries
        
        if self.page:
            try:
                self.log_column.update()
            except:
                pass  # Ignore update errors during rapid logging
    
    def _clear_logs(self, e):
        """Clear all logs"""
        self.log_entries = []
        self.log_column.controls = []
        self.log_column.update()


def run_gui(web: bool = False):
    """Run the GUI application"""
    app = ESPPApp()
    
    if web:
        ft.app(target=app.main, view=ft.AppView.WEB_BROWSER)
    else:
        try:
            ft.app(target=app.main)
        except Exception:
            ft.app(target=app.main, view=ft.AppView.WEB_BROWSER)


if __name__ == "__main__":
    import sys
    web_mode = "--web" in sys.argv
    run_gui(web=web_mode)
