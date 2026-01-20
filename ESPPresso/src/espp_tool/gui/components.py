"""
Reusable UI Components
======================

Professional components with Red Hat styling
"""

import flet as ft
from typing import Callable, Optional, List, Any
from .theme import Colors, Spacing, Typography, get_button_style, get_card_style


# ============================================================================
# NAVIGATION
# ============================================================================

class NavRail(ft.Container):
    """Left navigation rail with Red Hat styling"""
    
    def __init__(
        self,
        on_navigate: Callable[[int], None],
        selected_index: int = 0,
    ):
        self.on_navigate = on_navigate
        self.selected_index = selected_index
        
        super().__init__(
            content=self._build_content(),
            bgcolor=Colors.BG_SURFACE,
            width=220,
            padding=0,
            border=ft.border.only(right=ft.BorderSide(1, Colors.BORDER)),
        )
    
    def _build_content(self):
        nav_items = [
            ("📊", "Sync", "Extract from EquatePlus"),
            ("💰", "Calculator", "IBKR Cost Basis"),
            ("💵", "Sell", "Sale Calculator"),
            ("⚙️", "Settings", "Configuration"),
        ]
        
        items = []
        for i, (icon, title, subtitle) in enumerate(nav_items):
            items.append(self._nav_item(i, icon, title, subtitle))
        
        return ft.Column(
            controls=[
                # Logo section
                ft.Container(
                    content=ft.Column([
                        ft.Row([
                            ft.Container(
                                content=ft.Text("🎩", size=28),
                                padding=ft.padding.only(right=8),
                            ),
                            ft.Column([
                                ft.Text(
                                    "ESPP Tool",
                                    size=Typography.SIZE_LG,
                                    weight=ft.FontWeight.BOLD,
                                    color=Colors.TEXT_PRIMARY,
                                ),
                                ft.Text(
                                    "Cost Basis Calculator",
                                    size=Typography.SIZE_XS,
                                    color=Colors.TEXT_TERTIARY,
                                ),
                            ], spacing=0),
                        ], alignment=ft.MainAxisAlignment.START),
                    ]),
                    padding=Spacing.LG,
                    border=ft.border.only(bottom=ft.BorderSide(1, Colors.BORDER)),
                ),
                
                # Navigation items
                ft.Container(
                    content=ft.Column(
                        controls=items,
                        spacing=4,
                    ),
                    padding=Spacing.MD,
                    expand=True,
                ),
                
                # Footer
                ft.Container(
                    content=ft.Column([
                        ft.Divider(height=1, color=Colors.BORDER),
                        ft.Container(height=Spacing.SM),
                        ft.Text(
                            "v1.0.0",
                            size=Typography.SIZE_XS,
                            color=Colors.TEXT_TERTIARY,
                        ),
                    ]),
                    padding=Spacing.MD,
                ),
            ],
            spacing=0,
            expand=True,
        )
    
    def _nav_item(self, index: int, icon: str, title: str, subtitle: str):
        is_selected = index == self.selected_index
        
        return ft.Container(
            content=ft.Row([
                ft.Text(icon, size=20),
                ft.Container(width=Spacing.SM),
                ft.Column([
                    ft.Text(
                        title,
                        size=Typography.SIZE_MD,
                        weight=ft.FontWeight.W_600 if is_selected else ft.FontWeight.NORMAL,
                        color=Colors.TEXT_PRIMARY if is_selected else Colors.TEXT_SECONDARY,
                    ),
                    ft.Text(
                        subtitle,
                        size=Typography.SIZE_XS,
                        color=Colors.TEXT_TERTIARY,
                    ),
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
            on_click=lambda e, i=index: self._on_click(i),
            on_hover=lambda e: self._on_hover(e),
            ink=True,
        )
    
    def _on_click(self, index: int):
        self.selected_index = index
        self.content = self._build_content()
        self.update()
        self.on_navigate(index)
    
    def _on_hover(self, e):
        if not e.data == "true":
            return
        e.control.bgcolor = Colors.BG_HOVER
        e.control.update()


# ============================================================================
# CARDS
# ============================================================================

class Card(ft.Container):
    """Styled card container"""
    
    def __init__(
        self,
        content: ft.Control,
        title: Optional[str] = None,
        subtitle: Optional[str] = None,
        icon: Optional[str] = None,
        **kwargs
    ):
        card_content = []
        
        # Header
        if title:
            header_row = []
            if icon:
                header_row.append(ft.Text(icon, size=24))
                header_row.append(ft.Container(width=Spacing.SM))
            
            header_row.append(
                ft.Column([
                    ft.Text(
                        title,
                        size=Typography.SIZE_LG,
                        weight=ft.FontWeight.BOLD,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        subtitle or "",
                        size=Typography.SIZE_SM,
                        color=Colors.TEXT_SECONDARY,
                    ) if subtitle else ft.Container(),
                ], spacing=2, expand=True)
            )
            
            card_content.append(
                ft.Row(header_row, alignment=ft.MainAxisAlignment.START)
            )
            card_content.append(ft.Container(height=Spacing.MD))
        
        card_content.append(content)
        
        super().__init__(
            content=ft.Column(card_content, spacing=0),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            **kwargs
        )


class StatCard(ft.Container):
    """Statistics card with large number"""
    
    def __init__(
        self,
        value: str,
        label: str,
        icon: str,
        color: str = Colors.RED,
    ):
        super().__init__(
            content=ft.Column([
                ft.Row([
                    ft.Text(icon, size=28),
                    ft.Container(expand=True),
                    ft.Container(
                        content=ft.Text(
                            "●",
                            color=color,
                            size=10,
                        ),
                    ),
                ]),
                ft.Container(height=Spacing.SM),
                ft.Text(
                    value,
                    size=Typography.SIZE_XXL,
                    weight=ft.FontWeight.BOLD,
                    color=Colors.TEXT_PRIMARY,
                ),
                ft.Text(
                    label,
                    size=Typography.SIZE_SM,
                    color=Colors.TEXT_SECONDARY,
                ),
            ], spacing=2),
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            padding=Spacing.LG,
            border=ft.border.all(1, Colors.BORDER),
            expand=True,
        )


# ============================================================================
# BUTTONS
# ============================================================================

class PrimaryButton(ft.ElevatedButton):
    """Red Hat styled primary button"""
    
    def __init__(self, text: str, icon: Optional[str] = None, **kwargs):
        super().__init__(
            text=text,
            icon=icon,
            style=get_button_style("primary"),
            **kwargs
        )


class SecondaryButton(ft.ElevatedButton):
    """Outlined secondary button"""
    
    def __init__(self, text: str, icon: Optional[str] = None, **kwargs):
        super().__init__(
            text=text,
            icon=icon,
            style=get_button_style("secondary"),
            **kwargs
        )


class IconBtn(ft.IconButton):
    """Styled icon button"""
    
    def __init__(self, icon: str, tooltip: str, **kwargs):
        super().__init__(
            icon=icon,
            tooltip=tooltip,
            icon_color=Colors.TEXT_SECONDARY,
            hover_color=Colors.BG_HOVER,
            **kwargs
        )


# ============================================================================
# INPUTS
# ============================================================================

class StyledTextField(ft.TextField):
    """Red Hat styled text field"""
    
    def __init__(self, label: str, **kwargs):
        super().__init__(
            label=label,
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            cursor_color=Colors.RED,
            text_style=ft.TextStyle(color=Colors.TEXT_PRIMARY),
            label_style=ft.TextStyle(color=Colors.TEXT_SECONDARY),
            border_radius=8,
            **kwargs
        )


class StyledDropdown(ft.Dropdown):
    """Red Hat styled dropdown"""
    
    def __init__(self, label: str, options: List[str], **kwargs):
        super().__init__(
            label=label,
            options=[ft.dropdown.Option(opt) for opt in options],
            bgcolor=Colors.BG_ELEVATED,
            border_color=Colors.BORDER,
            focused_border_color=Colors.RED,
            text_style=ft.TextStyle(color=Colors.TEXT_PRIMARY),
            label_style=ft.TextStyle(color=Colors.TEXT_SECONDARY),
            border_radius=8,
            **kwargs
        )


# ============================================================================
# DATA DISPLAY
# ============================================================================

class DataTable(ft.Container):
    """Styled data table"""
    
    def __init__(
        self,
        columns: List[str],
        rows: List[List[Any]],
        on_row_click: Optional[Callable] = None,
    ):
        # Build header
        header_cells = [
            ft.Container(
                content=ft.Text(
                    col,
                    size=Typography.SIZE_SM,
                    weight=ft.FontWeight.W_600,
                    color=Colors.TEXT_SECONDARY,
                ),
                padding=ft.padding.symmetric(horizontal=Spacing.MD, vertical=Spacing.SM),
                expand=True,
            )
            for col in columns
        ]
        
        header = ft.Container(
            content=ft.Row(header_cells),
            bgcolor=Colors.BG_ELEVATED,
            border_radius=ft.border_radius.only(top_left=8, top_right=8),
        )
        
        # Build rows
        row_controls = []
        for i, row_data in enumerate(rows):
            cells = [
                ft.Container(
                    content=ft.Text(
                        str(cell),
                        size=Typography.SIZE_SM,
                        color=Colors.TEXT_PRIMARY,
                    ),
                    padding=ft.padding.symmetric(horizontal=Spacing.MD, vertical=Spacing.MD),
                    expand=True,
                )
                for cell in row_data
            ]
            
            row_controls.append(
                ft.Container(
                    content=ft.Row(cells),
                    bgcolor=Colors.BG_SURFACE if i % 2 == 0 else Colors.BG_DARK,
                    on_click=lambda e, idx=i: on_row_click(idx) if on_row_click else None,
                    on_hover=lambda e: self._on_row_hover(e),
                )
            )
        
        super().__init__(
            content=ft.Column(
                [header] + row_controls,
                spacing=0,
            ),
            border=ft.border.all(1, Colors.BORDER),
            border_radius=8,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
        )
    
    def _on_row_hover(self, e):
        if e.data == "true":
            e.control.bgcolor = Colors.BG_HOVER
        else:
            e.control.bgcolor = None
        e.control.update()


# ============================================================================
# FEEDBACK
# ============================================================================

class ProgressRing(ft.Container):
    """Styled progress indicator"""
    
    def __init__(self, size: int = 48):
        super().__init__(
            content=ft.ProgressRing(
                width=size,
                height=size,
                stroke_width=3,
                color=Colors.RED,
            ),
        )


class StatusBadge(ft.Container):
    """Status indicator badge"""
    
    def __init__(self, text: str, status: str = "default"):
        colors = {
            "success": (Colors.SUCCESS, Colors.SUCCESS_LIGHT),
            "warning": (Colors.WARNING, Colors.WARNING_LIGHT),
            "error": (Colors.ERROR, Colors.RED_LIGHT),
            "info": (Colors.INFO, Colors.INFO),
            "default": (Colors.BORDER_LIGHT, Colors.TEXT_SECONDARY),
        }
        
        bg, fg = colors.get(status, colors["default"])
        
        super().__init__(
            content=ft.Text(
                text,
                size=Typography.SIZE_XS,
                color=Colors.TEXT_PRIMARY,
                weight=ft.FontWeight.W_600,
            ),
            bgcolor=bg,
            padding=ft.padding.symmetric(horizontal=Spacing.SM, vertical=4),
            border_radius=4,
        )


class Toast(ft.SnackBar):
    """Toast notification"""
    
    def __init__(self, message: str, type: str = "info"):
        colors = {
            "success": Colors.SUCCESS,
            "warning": Colors.WARNING,
            "error": Colors.ERROR,
            "info": Colors.INFO,
        }
        
        icons = {
            "success": "✓",
            "warning": "⚠",
            "error": "✗",
            "info": "ℹ",
        }
        
        super().__init__(
            content=ft.Row([
                ft.Text(icons.get(type, "ℹ"), size=16),
                ft.Container(width=Spacing.SM),
                ft.Text(message, color=Colors.TEXT_PRIMARY),
            ]),
            bgcolor=colors.get(type, Colors.INFO),
            duration=3000,
        )


# ============================================================================
# LOG VIEWER
# ============================================================================

class LogViewer(ft.Container):
    """Activity log display"""
    
    def __init__(self, max_lines: int = 100):
        self.max_lines = max_lines
        self.logs = []
        
        self.log_column = ft.Column(
            spacing=2,
            scroll=ft.ScrollMode.AUTO,
            auto_scroll=True,
        )
        
        super().__init__(
            content=ft.Column([
                ft.Row([
                    ft.Text(
                        "📜 Activity Log",
                        size=Typography.SIZE_SM,
                        weight=ft.FontWeight.W_600,
                        color=Colors.TEXT_SECONDARY,
                    ),
                    ft.Container(expand=True),
                    ft.TextButton(
                        "Clear",
                        style=ft.ButtonStyle(
                            color=Colors.TEXT_TERTIARY,
                        ),
                        on_click=self.clear,
                    ),
                ]),
                ft.Container(
                    content=self.log_column,
                    expand=True,
                    padding=Spacing.SM,
                    bgcolor=Colors.BG_DARK,
                    border_radius=8,
                ),
            ]),
            expand=True,
            padding=Spacing.MD,
            bgcolor=Colors.BG_SURFACE,
            border_radius=12,
            border=ft.border.all(1, Colors.BORDER),
        )
    
    def add_log(self, message: str, type: str = "info"):
        from datetime import datetime
        
        colors = {
            "success": Colors.SUCCESS,
            "warning": Colors.WARNING,
            "error": Colors.ERROR,
            "info": Colors.TEXT_SECONDARY,
        }
        
        timestamp = datetime.now().strftime("%H:%M:%S")
        
        log_entry = ft.Row([
            ft.Text(
                f"[{timestamp}]",
                size=Typography.SIZE_XS,
                color=Colors.TEXT_TERTIARY,
                font_family=Typography.FONT_MONO,
            ),
            ft.Container(width=4),
            ft.Text(
                message,
                size=Typography.SIZE_XS,
                color=colors.get(type, Colors.TEXT_SECONDARY),
                expand=True,
            ),
        ])
        
        self.logs.append(log_entry)
        
        # Trim if too many
        if len(self.logs) > self.max_lines:
            self.logs = self.logs[-self.max_lines:]
        
        self.log_column.controls = self.logs
        self.update()
    
    def clear(self, e=None):
        self.logs = []
        self.log_column.controls = []
        self.update()


# ============================================================================
# FOOTER
# ============================================================================

class Footer(ft.Container):
    """App footer with branding"""
    
    def __init__(self, author: str = "Asaf Alfa"):
        super().__init__(
            content=ft.Row([
                ft.Text(
                    "🔴 Red Hat Enterprise",
                    size=Typography.SIZE_XS,
                    color=Colors.TEXT_TERTIARY,
                ),
                ft.Container(expand=True),
                ft.Text(
                    f"Built by {author}",
                    size=Typography.SIZE_XS,
                    color=Colors.TEXT_TERTIARY,
                    italic=True,
                ),
            ]),
            padding=ft.padding.symmetric(horizontal=Spacing.LG, vertical=Spacing.SM),
            bgcolor=Colors.BG_SURFACE,
            border=ft.border.only(top=ft.BorderSide(1, Colors.BORDER)),
        )
