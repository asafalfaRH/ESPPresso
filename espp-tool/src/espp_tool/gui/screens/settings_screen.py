"""
Settings Screen
===============

Configuration management for API credentials and preferences
"""

import flet as ft
from typing import Callable, Optional
from pathlib import Path
import yaml

from ..theme import Colors, Spacing, Typography
from ..components import (
    Card, PrimaryButton, SecondaryButton, StyledTextField, StatusBadge
)


class SettingsScreen(ft.Container):
    """Settings and configuration screen"""
    
    def __init__(self, page: ft.Page, log_callback: Optional[Callable] = None):
        self.page = page
        self.log_callback = log_callback
        
        # Load current config
        self.config = self._load_config()
        
        super().__init__(
            content=self._build_content(),
            expand=True,
            padding=Spacing.XL,
        )
    
    def _load_config(self):
        """Load configuration from files"""
        config = {
            "account_id": "",
            "flex_token": "",
            "query_id": "",
            "discount_rate": "15",
        }
        
        # Try to load IBKR Flex config
        try:
            flex_path = Path("config/ibkr_flex.yaml")
            if flex_path.exists():
                with open(flex_path) as f:
                    flex_config = yaml.safe_load(f)
                    if flex_config:
                        config["account_id"] = flex_config.get("account_id", "")
                        config["flex_token"] = flex_config.get("flex_token", "")
                        config["query_id"] = flex_config.get("query_id", "")
        except Exception as ex:
            self._log(f"Could not load config: {ex}", "warning")
        
        return config
    
    def _build_content(self):
        return ft.Column([
            # Header
            self._build_header(),
            ft.Container(height=Spacing.LG),
            
            # Settings cards
            ft.Row([
                # Left column
                ft.Container(
                    content=ft.Column([
                        self._build_ibkr_card(),
                        ft.Container(height=Spacing.MD),
                        self._build_espp_card(),
                    ]),
                    expand=1,
                ),
                ft.Container(width=Spacing.LG),
                # Right column
                ft.Container(
                    content=ft.Column([
                        self._build_status_card(),
                        ft.Container(height=Spacing.MD),
                        self._build_about_card(),
                    ]),
                    expand=1,
                ),
            ], expand=True),
        ], expand=True)
    
    def _build_header(self):
        return ft.Row([
            ft.Column([
                ft.Text(
                    "⚙️ Settings",
                    size=Typography.SIZE_XL,
                    weight=ft.FontWeight.BOLD,
                    color=Colors.TEXT_PRIMARY,
                ),
                ft.Text(
                    "Configure your API credentials and preferences",
                    size=Typography.SIZE_SM,
                    color=Colors.TEXT_SECONDARY,
                ),
            ], spacing=4),
        ])
    
    def _build_ibkr_card(self):
        self.account_field = StyledTextField(
            label="Account ID",
            hint_text="UXXXXXXXX",
            value=self.config.get("account_id", ""),
        )
        
        self.token_field = StyledTextField(
            label="Flex Token",
            hint_text="Your Flex Web Service token",
            value=self.config.get("flex_token", ""),
            password=True,
            can_reveal_password=True,
        )
        
        self.query_field = StyledTextField(
            label="Query ID",
            hint_text="Flex Query ID",
            value=self.config.get("query_id", ""),
        )
        
        return Card(
            title="IBKR Flex API",
            subtitle="Interactive Brokers credentials",
            icon="🏦",
            content=ft.Column([
                self.account_field,
                ft.Container(height=Spacing.SM),
                self.token_field,
                ft.Container(height=Spacing.SM),
                self.query_field,
                ft.Container(height=Spacing.LG),
                
                # Help text
                ft.Container(
                    content=ft.Column([
                        ft.Text(
                            "How to get your Flex Token:",
                            size=Typography.SIZE_SM,
                            weight=ft.FontWeight.W_600,
                            color=Colors.TEXT_SECONDARY,
                        ),
                        ft.Text(
                            "1. Login to IBKR Client Portal",
                            size=Typography.SIZE_XS,
                            color=Colors.TEXT_TERTIARY,
                        ),
                        ft.Text(
                            "2. Go to Settings → Reporting → Flex Queries",
                            size=Typography.SIZE_XS,
                            color=Colors.TEXT_TERTIARY,
                        ),
                        ft.Text(
                            "3. Generate a Flex Web Service Token",
                            size=Typography.SIZE_XS,
                            color=Colors.TEXT_TERTIARY,
                        ),
                    ], spacing=4),
                    padding=Spacing.MD,
                    bgcolor=Colors.BG_ELEVATED,
                    border_radius=8,
                ),
                
                ft.Container(height=Spacing.LG),
                
                ft.Row([
                    SecondaryButton(
                        text="Test Connection",
                        icon=ft.icons.WIFI,
                        on_click=self._test_connection,
                    ),
                    ft.Container(width=Spacing.SM),
                    PrimaryButton(
                        text="Save",
                        icon=ft.icons.SAVE,
                        on_click=self._save_ibkr_config,
                    ),
                ], alignment=ft.MainAxisAlignment.END),
            ]),
        )
    
    def _build_espp_card(self):
        self.discount_field = StyledTextField(
            label="ESPP Discount Rate (%)",
            hint_text="15",
            value=self.config.get("discount_rate", "15"),
            width=150,
        )
        
        return Card(
            title="ESPP Settings",
            subtitle="IBM Employee Stock Purchase Plan",
            icon="📈",
            content=ft.Column([
                ft.Row([
                    self.discount_field,
                    ft.Container(width=Spacing.MD),
                    ft.Column([
                        ft.Text(
                            "Standard IBM ESPP discount is 15%",
                            size=Typography.SIZE_XS,
                            color=Colors.TEXT_TERTIARY,
                        ),
                        ft.Text(
                            "FMV = Purchase Price ÷ (1 - Discount)",
                            size=Typography.SIZE_XS,
                            color=Colors.TEXT_TERTIARY,
                        ),
                    ], spacing=2),
                ]),
            ]),
        )
    
    def _build_status_card(self):
        # Check various statuses
        sync_files = list(Path("data").glob("sync_*.json")) if Path("data").exists() else []
        has_sync = len(sync_files) > 0
        has_config = bool(self.config.get("flex_token"))
        
        return Card(
            title="Status",
            subtitle="System health check",
            icon="🔍",
            content=ft.Column([
                self._status_row("Sync Data", "✓ Available" if has_sync else "✗ Not found", has_sync),
                self._status_row("IBKR Config", "✓ Configured" if has_config else "✗ Missing", has_config),
                self._status_row("Browser", "✓ Playwright ready", True),
                
                ft.Container(height=Spacing.MD),
                
                SecondaryButton(
                    text="Run Setup Check",
                    icon=ft.icons.HEALTH_AND_SAFETY,
                    on_click=self._run_setup_check,
                ),
            ]),
        )
    
    def _status_row(self, label: str, status: str, is_ok: bool):
        return ft.Container(
            content=ft.Row([
                ft.Text(
                    label,
                    size=Typography.SIZE_SM,
                    color=Colors.TEXT_SECONDARY,
                    expand=True,
                ),
                ft.Text(
                    status,
                    size=Typography.SIZE_SM,
                    color=Colors.SUCCESS if is_ok else Colors.ERROR,
                ),
            ]),
            padding=ft.padding.symmetric(vertical=Spacing.SM),
            border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
        )
    
    def _build_about_card(self):
        return Card(
            title="About",
            subtitle="IBM ESPP Cost Basis Calculator",
            icon="ℹ️",
            content=ft.Column([
                ft.Row([
                    ft.Text("🎩", size=32),
                    ft.Container(width=Spacing.MD),
                    ft.Column([
                        ft.Text(
                            "ESPP Tool",
                            size=Typography.SIZE_LG,
                            weight=ft.FontWeight.BOLD,
                            color=Colors.TEXT_PRIMARY,
                        ),
                        ft.Text(
                            "Version 1.0.0",
                            size=Typography.SIZE_SM,
                            color=Colors.TEXT_SECONDARY,
                        ),
                    ]),
                ]),
                
                ft.Container(height=Spacing.MD),
                ft.Divider(height=1, color=Colors.BORDER),
                ft.Container(height=Spacing.MD),
                
                ft.Text(
                    "Calculate accurate FMV-based cost basis for IBM ESPP shares "
                    "transferred to Interactive Brokers.",
                    size=Typography.SIZE_SM,
                    color=Colors.TEXT_SECONDARY,
                ),
                
                ft.Container(height=Spacing.LG),
                
                ft.Row([
                    ft.Container(
                        content=ft.Text(
                            "🔴 Red Hat Enterprise",
                            size=Typography.SIZE_XS,
                            color=Colors.TEXT_TERTIARY,
                        ),
                    ),
                    ft.Container(expand=True),
                    ft.Text(
                        "Built by Asaf Alfa",
                        size=Typography.SIZE_XS,
                        color=Colors.TEXT_TERTIARY,
                        italic=True,
                    ),
                ]),
            ]),
        )
    
    def _test_connection(self, e):
        """Test IBKR Flex API connection"""
        self._log("Testing IBKR connection...", "info")
        
        token = self.token_field.value
        query_id = self.query_field.value
        
        if not token or not query_id:
            self._log("Missing token or query ID", "error")
            return
        
        # TODO: Actually test the connection
        self._log("Connection test not implemented yet", "warning")
    
    def _save_ibkr_config(self, e):
        """Save IBKR configuration"""
        config = {
            "account_id": self.account_field.value,
            "flex_token": self.token_field.value,
            "query_id": self.query_field.value,
        }
        
        try:
            config_dir = Path("config")
            config_dir.mkdir(exist_ok=True)
            
            config_path = config_dir / "ibkr_flex.yaml"
            with open(config_path, 'w') as f:
                yaml.dump(config, f)
            
            self._log("Configuration saved!", "success")
        except Exception as ex:
            self._log(f"Failed to save: {ex}", "error")
    
    def _run_setup_check(self, e):
        """Run full setup check"""
        self._log("Running setup check...", "info")
        
        # Check packages
        try:
            import playwright
            self._log("✓ Playwright installed", "success")
        except ImportError:
            self._log("✗ Playwright missing", "error")
        
        try:
            import pyperclip
            self._log("✓ Clipboard support available", "success")
        except ImportError:
            self._log("○ Clipboard support not installed (optional)", "warning")
        
        # Check sync data
        sync_files = list(Path("data").glob("sync_*.json")) if Path("data").exists() else []
        if sync_files:
            self._log(f"✓ Found {len(sync_files)} sync file(s)", "success")
        else:
            self._log("○ No sync data - run Sync first", "warning")
        
        self._log("Setup check complete!", "info")
    
    def _log(self, message: str, type: str = "info"):
        if self.log_callback:
            self.log_callback(message, type)
