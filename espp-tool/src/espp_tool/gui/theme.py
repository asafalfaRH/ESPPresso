"""
Red Hat Theme Configuration
===========================

Professional Red Hat color palette and styling
"""

import flet as ft

# ============================================================================
# RED HAT COLOR PALETTE
# ============================================================================

class Colors:
    """Red Hat official color palette"""
    
    # Primary colors
    RED = "#EE0000"           # Red Hat Red
    RED_DARK = "#A30000"      # Darker red for hover/active
    RED_LIGHT = "#FF4D4D"     # Lighter red for accents
    
    # Backgrounds (Dark theme)
    BG_DARK = "#0F0F0F"       # Main background
    BG_SURFACE = "#1A1A1A"    # Card/surface background
    BG_ELEVATED = "#242424"   # Elevated elements
    BG_HOVER = "#2D2D2D"      # Hover state
    
    # Text
    TEXT_PRIMARY = "#FFFFFF"
    TEXT_SECONDARY = "#A3A3A3"
    TEXT_TERTIARY = "#666666"
    TEXT_DISABLED = "#444444"
    
    # Semantic colors
    SUCCESS = "#3E8635"       # Green
    SUCCESS_LIGHT = "#5BA94D"
    WARNING = "#F0AB00"       # Amber
    WARNING_LIGHT = "#FFCC00"
    ERROR = "#C9190B"         # Red error
    INFO = "#06C"             # Blue info
    
    # Borders
    BORDER = "#333333"
    BORDER_LIGHT = "#404040"
    
    # Gradients (for backgrounds)
    GRADIENT_START = "#1A0000"
    GRADIENT_END = "#0F0F0F"


class Spacing:
    """Consistent spacing values"""
    XS = 4
    SM = 8
    MD = 16
    LG = 24
    XL = 32
    XXL = 48


class Typography:
    """Font configuration"""
    FONT_FAMILY = "Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    FONT_MONO = "JetBrains Mono, Consolas, Monaco, monospace"
    
    # Sizes
    SIZE_XS = 11
    SIZE_SM = 13
    SIZE_MD = 15
    SIZE_LG = 18
    SIZE_XL = 24
    SIZE_XXL = 32
    SIZE_HERO = 42


# ============================================================================
# COMPONENT STYLES
# ============================================================================

def get_card_style():
    """Standard card styling"""
    return {
        "bgcolor": Colors.BG_SURFACE,
        "border_radius": 12,
        "padding": Spacing.LG,
        "border": ft.border.all(1, Colors.BORDER),
    }


def get_button_style(variant: str = "primary"):
    """Button styling variants"""
    if variant == "primary":
        return ft.ButtonStyle(
            bgcolor={
                ft.ControlState.DEFAULT: Colors.RED,
                ft.ControlState.HOVERED: Colors.RED_DARK,
                ft.ControlState.PRESSED: Colors.RED_DARK,
            },
            color=Colors.TEXT_PRIMARY,
            padding=ft.padding.symmetric(horizontal=24, vertical=12),
            shape=ft.RoundedRectangleBorder(radius=8),
            elevation=0,
        )
    elif variant == "secondary":
        return ft.ButtonStyle(
            bgcolor={
                ft.ControlState.DEFAULT: "transparent",
                ft.ControlState.HOVERED: Colors.BG_HOVER,
            },
            color=Colors.TEXT_PRIMARY,
            padding=ft.padding.symmetric(horizontal=24, vertical=12),
            shape=ft.RoundedRectangleBorder(radius=8),
            side=ft.BorderSide(1, Colors.BORDER_LIGHT),
        )
    elif variant == "ghost":
        return ft.ButtonStyle(
            bgcolor="transparent",
            color=Colors.TEXT_SECONDARY,
            padding=ft.padding.symmetric(horizontal=16, vertical=8),
        )
    return None


def get_input_style():
    """Text field styling"""
    return {
        "bgcolor": Colors.BG_ELEVATED,
        "border_color": Colors.BORDER,
        "focused_border_color": Colors.RED,
        "cursor_color": Colors.RED,
        "text_style": ft.TextStyle(color=Colors.TEXT_PRIMARY),
        "label_style": ft.TextStyle(color=Colors.TEXT_SECONDARY),
        "border_radius": 8,
    }


def create_theme():
    """Create the complete Flet theme"""
    return ft.Theme(
        color_scheme_seed=Colors.RED,
        color_scheme=ft.ColorScheme(
            primary=Colors.RED,
            on_primary=Colors.TEXT_PRIMARY,
            secondary=Colors.RED_LIGHT,
            surface=Colors.BG_SURFACE,
            error=Colors.ERROR,
        ),
        scrollbar_theme=ft.ScrollbarTheme(
            thumb_color=Colors.BORDER_LIGHT,
            track_color=Colors.BG_SURFACE,
            radius=4,
            thickness=8,
        ),
    )
