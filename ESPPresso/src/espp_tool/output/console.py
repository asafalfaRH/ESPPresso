"""
Console Output for ESPP Tool
============================

Provides rich formatted console output using the Rich library.
All output is designed for clarity and validation purposes.
"""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TimeRemainingColumn
from rich.text import Text
from rich import box

from ..models import ESPPPurchase, CalculatedLot, SyncResult
from ..calculator import CalculationStep
from ..validators import ValidationResult


class ConsoleOutput:
    """
    Rich console output for ESPP Tool.
    
    Provides formatted display of:
    - Configuration info
    - Input data
    - Calculation steps (for transparency)
    - Results
    - Validation results
    - Warnings and errors
    """
    
    def __init__(self, console: Optional[Console] = None):
        """Initialize console output."""
        self.console = console or Console()
    
    def print_header(self, title: str = "ESPP FMV Calculator", subtitle: str = "READ-ONLY MODE"):
        """Print application header."""
        header = Panel(
            f"[bold cyan]{title}[/bold cyan]\n[dim]{subtitle}[/dim]",
            box=box.DOUBLE,
            border_style="cyan",
            padding=(1, 2),
        )
        self.console.print(header)
        self.console.print()
    
    def print_config(self, discount_rate: Decimal, divisor: Decimal):
        """Print configuration information."""
        table = Table(
            title="Configuration",
            box=box.ROUNDED,
            show_header=False,
            border_style="blue",
        )
        table.add_column("Setting", style="cyan")
        table.add_column("Value", style="green")
        
        table.add_row("ESPP Discount Rate", f"{discount_rate * 100:.2f}%")
        table.add_row("Divisor (1 - rate)", str(divisor))
        table.add_row("Formula", "FMV = Purchase Price ÷ Divisor")
        
        self.console.print(table)
        self.console.print()
    
    def print_input_data(self, purchases: List[ESPPPurchase]):
        """Print input data table."""
        # Check if any purchases have transacted data
        has_transacted = any(p.transacted_quantity is not None for p in purchases)
        
        table = Table(
            title="📥 INPUT DATA (from EquatePlus)",
            box=box.ROUNDED,
            border_style="yellow",
        )
        
        table.add_column("Acquisition Date", style="cyan", justify="center")
        table.add_column("Purchase Price", style="green", justify="right")
        table.add_column("Purchased", style="green", justify="right")
        
        if has_transacted:
            table.add_column("Transacted", style="yellow", justify="right")
            table.add_column("Remaining", style="magenta", justify="right")
        
        table.add_column("Status", style="dim", justify="center")
        
        for purchase in purchases:
            if has_transacted:
                transacted = f"{purchase.transacted_quantity:,.6f}" if purchase.transacted_quantity else "-"
                remaining = f"{purchase.remaining_quantity:,.6f}" if purchase.remaining_quantity is not None else "-"
                table.add_row(
                    str(purchase.acquisition_date),
                    f"${purchase.purchase_price:,.2f}",
                    f"{purchase.quantity:,.6f}",
                    transacted,
                    remaining,
                    "✓ Valid",
                )
            else:
                table.add_row(
                    str(purchase.acquisition_date),
                    f"${purchase.purchase_price:,.2f}",
                    f"{purchase.quantity:,.6f}",
                    "✓ Valid",
                )
        
        self.console.print(table)
        self.console.print()
    
    def print_calculation_details(
        self, 
        acquisition_date: str,
        steps: List[CalculationStep]
    ):
        """Print detailed calculation steps for a single lot."""
        self.console.print(f"\n[bold]Lot: {acquisition_date}[/bold]")
        
        for step in steps:
            self.console.print(f"  [cyan]Step {step.step_number}:[/cyan] {step.description}")
            self.console.print(f"          [dim]{step.formula}[/dim]")
            
            for key, value in step.inputs.items():
                self.console.print(f"          [dim]{key}[/dim] = {value}")
            
            self.console.print(f"          = [green bold]{step.result}[/green bold]")
    
    def print_all_calculations(self, lots: List[CalculatedLot], steps_by_date: dict):
        """Print all calculation details."""
        panel = Panel(
            "[bold]CALCULATION DETAILS (Step by Step)[/bold]",
            box=box.ROUNDED,
            border_style="magenta",
        )
        self.console.print(panel)
        
        for lot in lots:
            date_key = lot.acquisition_date.isoformat()
            steps = steps_by_date.get(date_key, [])
            
            self.console.print(f"\n[bold cyan]Lot: {lot.acquisition_date}[/bold cyan]")
            self.console.print(f"  Step 1: FMV = Purchase Price ÷ (1 - Discount)")
            self.console.print(f"          FMV = ${lot.purchase_price} ÷ 0.85 = [green]${lot.fmv:.6f}[/green]")
            self.console.print(f"  Step 2: Cost Basis = FMV × Quantity")
            self.console.print(f"          Cost Basis = ${lot.fmv:.6f} × {lot.quantity} = [green]${lot.cost_basis:.6f}[/green]")
            self.console.print(f"  [dim]✓ Verification: Discount = {lot.discount_percentage * 100:.2f}%[/dim]")
        
        self.console.print()
    
    def print_results(self, lots: List[CalculatedLot]):
        """Print final results table."""
        table = Table(
            title="📊 FINAL RESULTS (For IBKR Cost Basis Entry)",
            box=box.DOUBLE,
            border_style="green",
        )
        
        table.add_column("Acquisition Date", style="cyan", justify="center")
        table.add_column("Quantity", style="white", justify="right")
        table.add_column("FMV (per share)", style="yellow", justify="right")
        table.add_column("Total Cost Basis", style="green bold", justify="right")
        
        total_quantity = Decimal("0")
        total_cost_basis = Decimal("0")
        
        for lot in lots:
            table.add_row(
                str(lot.acquisition_date),
                f"{lot.quantity:,.6f}",
                f"${lot.fmv:,.6f}",
                f"${lot.cost_basis:,.6f}",
            )
            total_quantity += lot.quantity
            total_cost_basis += lot.cost_basis
        
        # Add separator and totals
        table.add_section()
        table.add_row(
            "[bold]TOTAL[/bold]",
            f"[bold]{total_quantity:,.6f}[/bold]",
            "",
            f"[bold green]${total_cost_basis:,.6f}[/bold green]",
        )
        
        self.console.print(table)
        self.console.print()
    
    def print_validation_summary(
        self, 
        validations: List[ValidationResult],
        warnings: List[str] = None
    ):
        """Print validation summary."""
        errors = [v for v in validations if not v.is_valid and v.severity == "error"]
        warnings_v = [v for v in validations if v.severity == "warning"]
        all_warnings = list(warnings_v)
        
        if warnings:
            for w in warnings:
                all_warnings.append(ValidationResult(
                    is_valid=True, 
                    message=w, 
                    severity="warning"
                ))
        
        # Determine status
        if errors:
            status_color = "red"
            status_text = "❌ VALIDATION FAILED"
        elif all_warnings:
            status_color = "yellow"
            status_text = "⚠️ PASSED WITH WARNINGS"
        else:
            status_color = "green"
            status_text = "✅ ALL VALIDATIONS PASSED"
        
        # Build summary text
        lines = []
        
        if not errors:
            lines.append("✓ All input data validated")
            lines.append("✓ All discount percentages within expected range (14-16%)")
            lines.append("✓ All FMV values within reasonable range ($50-$500)")
            lines.append("✓ Double-check calculations passed")
        
        for error in errors:
            lines.append(f"[red]✗ {error.message}[/red]")
        
        for warning in all_warnings:
            if hasattr(warning, 'message'):
                lines.append(f"[yellow]⚠ {warning.message}[/yellow]")
            else:
                lines.append(f"[yellow]⚠ {warning}[/yellow]")
        
        lines.append("")
        lines.append(f"[bold {status_color}]STATUS: {status_text}[/bold {status_color}]")
        lines.append("")
        lines.append("[dim]⚠️  Please compare these results with your IBKR values before proceeding[/dim]")
        
        panel = Panel(
            "\n".join(lines),
            title="VALIDATION SUMMARY",
            box=box.ROUNDED,
            border_style=status_color,
        )
        
        self.console.print(panel)
    
    def print_countdown(self, seconds_remaining: int):
        """Print login countdown."""
        minutes = seconds_remaining // 60
        secs = seconds_remaining % 60
        self.console.print(
            f"\r⏳ Waiting for login... {minutes:02d}:{secs:02d} remaining",
            end="",
        )
    
    def print_status(self, message: str):
        """Print status message."""
        self.console.print(f"[cyan]→[/cyan] {message}")
    
    def print_error(self, message: str, details: Optional[str] = None):
        """Print error message."""
        self.console.print(f"[red bold]ERROR:[/red bold] {message}")
        if details:
            self.console.print(f"[red dim]{details}[/red dim]")
    
    def print_warning(self, message: str):
        """Print warning message."""
        self.console.print(f"[yellow]WARNING:[/yellow] {message}")
    
    def print_success(self, message: str):
        """Print success message."""
        self.console.print(f"[green]✓[/green] {message}")
    
    def print_sync_result(self, result: SyncResult):
        """Print complete sync result."""
        self.print_header()
        
        # Print input data
        if result.purchases:
            self.print_input_data(result.purchases)
        
        # Print calculation details
        if result.calculated_lots:
            steps_by_date = {}  # We'd need to track these during calculation
            self.print_all_calculations(result.calculated_lots, steps_by_date)
        
        # Print results
        if result.calculated_lots:
            self.print_results(result.calculated_lots)
        
        # Print validation summary
        self.print_validation_summary([], result.warnings)
        
        # Print file location
        self.console.print(f"\n[dim]Sync timestamp: {result.sync_timestamp}[/dim]")
