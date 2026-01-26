#!/usr/bin/env python3
"""
ESPP Tool Command Line Interface
================================

Main entry point for the ESPP Tool. Provides commands for:
- sync: Extract data from EquatePlus (READ-ONLY)
- calculate: Calculate FMV from manual input
- report: Generate reports from saved data

All operations are READ-ONLY by default for safety.
"""

import argparse
import asyncio
import sys
from decimal import Decimal
from pathlib import Path
from datetime import datetime
from typing import List, Optional
import yaml

from rich.console import Console

from .models import ESPPPurchase, SyncResult
from .calculator import FMVCalculator
from .browser.equateplus import EquatePlusReader, sync_equateplus
from .browser.ibkr import IBKRReader, IBKRValidationResult
from .browser.ibkr_updater import IBKRUpdater, propose_update, build_fmv_lookup, TransferUpdate
from .output.console import ConsoleOutput
from .output.reports import ReportGenerator
from .exceptions import ESPPToolError, SafetyError, LoginTimeoutError


# Default configuration
DEFAULT_CONFIG = {
    "espp": {
        "discount_rate": 0.15,
        "stock_symbol": "IBM",
    },
    "equateplus": {
        "login_url": "https://www.na.equateplus.com/EquatePlusParticipant2/?login",
        "login_timeout": 300,
    },
    "browser": {
        "headless": False,
        "slow_mo": 100,
    },
    "output": {
        "data_dir": "data",
    },
}


def load_config(config_path: Optional[str] = None) -> dict:
    """Load configuration from file or use defaults."""
    config = DEFAULT_CONFIG.copy()
    
    if config_path:
        config_file = Path(config_path)
    else:
        # Try default locations
        for path in ["config/config.yaml", "config.yaml"]:
            if Path(path).exists():
                config_file = Path(path)
                break
        else:
            return config
    
    if config_file.exists():
        with open(config_file, 'r') as f:
            user_config = yaml.safe_load(f)
            if user_config:
                # Deep merge
                for key, value in user_config.items():
                    if isinstance(value, dict) and key in config:
                        config[key].update(value)
                    else:
                        config[key] = value
    
    return config


def cmd_sync(args, config: dict, console: ConsoleOutput) -> int:
    """Execute sync command - extract data from EquatePlus."""
    
    console.print_header(
        title="ESPP Tool - EquatePlus Sync",
        subtitle="READ-ONLY MODE"
    )
    
    # Print safety warning
    console.console.print(
        "[yellow]⚠️  READ-ONLY MODE: This tool will NEVER submit forms or make changes[/yellow]"
    )
    console.console.print(
        "[yellow]🔒 SAFETY: Transact/Transfer pages are blocked[/yellow]"
    )
    console.console.print()
    
    # Get configuration
    login_url = config["equateplus"]["login_url"]
    login_timeout = config["equateplus"]["login_timeout"]
    discount_rate = Decimal(str(config["espp"]["discount_rate"]))
    
    console.console.print(f"[cyan]Login URL:[/cyan] {login_url}")
    console.console.print(f"[cyan]Login timeout:[/cyan] {login_timeout} seconds")
    console.console.print(f"[cyan]Discount rate:[/cyan] {discount_rate * 100}%")
    console.console.print()
    
    # Define callbacks
    def on_countdown(remaining: int):
        console.print_countdown(remaining)
    
    def on_status(message: str):
        console.print_status(message)
    
    # Run async sync
    try:
        result = asyncio.run(
            sync_equateplus(
                login_url=login_url,
                login_timeout=login_timeout,
                discount_rate=discount_rate,
                on_countdown=on_countdown,
                on_status=on_status,
            )
        )
        
        # Clear countdown line
        console.console.print()
        
        # Print results
        console.print_sync_result(result)
        
        # Save reports
        report_gen = ReportGenerator(config["output"]["data_dir"])
        reports = report_gen.generate_all_reports(result)
        
        console.console.print("\n[bold]📁 Reports saved:[/bold]")
        for report_type, path in reports.items():
            console.console.print(f"  • {report_type}: {path}")
        
        return 0
        
    except LoginTimeoutError as e:
        console.print_error("Login timeout", str(e))
        return 1
    except SafetyError as e:
        console.print_error("SAFETY VIOLATION", str(e))
        return 2
    except ESPPToolError as e:
        console.print_error(str(e), e.details)
        return 1
    except Exception as e:
        console.print_error(f"Unexpected error: {str(e)}")
        return 1


def cmd_calculate(args, config: dict, console: ConsoleOutput) -> int:
    """Execute calculate command - calculate FMV from input."""
    
    console.print_header(
        title="ESPP FMV Calculator",
        subtitle="Manual Input Mode"
    )
    
    discount_rate = Decimal(str(config["espp"]["discount_rate"]))
    calculator = FMVCalculator(discount_rate=discount_rate)
    
    console.print_config(discount_rate, calculator.divisor)
    
    # Get input data
    purchases = []
    
    if args.input:
        # Load from CSV file
        purchases = load_purchases_from_csv(args.input)
    else:
        # Interactive input
        console.console.print("[cyan]Enter purchase data (empty line to finish):[/cyan]")
        console.console.print("[dim]Format: YYYY-MM-DD, price, quantity[/dim]")
        console.console.print()
        
        while True:
            try:
                line = input("> ").strip()
                if not line:
                    break
                
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 3:
                    purchase = ESPPPurchase(
                        acquisition_date=parts[0],
                        purchase_price=parts[1],
                        quantity=parts[2],
                    )
                    purchases.append(purchase)
                    console.print_success(f"Added: {purchase.acquisition_date}")
                else:
                    console.print_warning("Invalid format. Use: YYYY-MM-DD, price, quantity")
                    
            except KeyboardInterrupt:
                console.console.print("\n[yellow]Cancelled[/yellow]")
                return 0
            except Exception as e:
                console.print_warning(f"Error parsing input: {str(e)}")
    
    if not purchases:
        console.print_warning("No purchases entered")
        return 0
    
    # Print input data
    console.print_input_data(purchases)
    
    # Calculate
    try:
        lots, steps_by_date, validations = calculator.process_all(purchases)
        
        # Print calculations
        console.print_all_calculations(lots, steps_by_date)
        
        # Print results
        console.print_results(lots)
        
        # Print validation summary
        console.print_validation_summary(validations)
        
        # Save reports if requested
        if args.output or args.save:
            report_gen = ReportGenerator(config["output"]["data_dir"])
            
            result = SyncResult(
                source_url="manual_input",
                total_shares=sum(p.quantity for p in purchases),
                purchases=purchases,
                calculated_lots=lots,
            )
            
            reports = report_gen.generate_all_reports(result)
            
            console.console.print("\n[bold]📁 Reports saved:[/bold]")
            for report_type, path in reports.items():
                console.console.print(f"  • {report_type}: {path}")
        
        return 0
        
    except ESPPToolError as e:
        console.print_error(str(e), e.details)
        return 1


def cmd_report(args, config: dict, console: ConsoleOutput) -> int:
    """Execute report command - generate reports from saved data."""
    
    console.print_header(
        title="ESPP Report Generator",
        subtitle="Generate reports from saved data"
    )
    
    if not args.input:
        console.print_error("Input file required", "Use --input to specify JSON file")
        return 1
    
    try:
        # Load saved data
        result = SyncResult.load_from_file(args.input)
        
        # Print summary
        console.console.print(f"[cyan]Loaded data from:[/cyan] {args.input}")
        console.console.print(f"[cyan]Sync timestamp:[/cyan] {result.sync_timestamp}")
        console.console.print(f"[cyan]Total shares:[/cyan] {result.total_shares}")
        console.console.print(f"[cyan]Number of lots:[/cyan] {len(result.calculated_lots)}")
        console.console.print()
        
        # Generate reports
        report_gen = ReportGenerator(config["output"]["data_dir"])
        reports = report_gen.generate_all_reports(result)
        
        console.console.print("[bold]📁 Reports generated:[/bold]")
        for report_type, path in reports.items():
            console.console.print(f"  • {report_type}: {path}")
        
        return 0
        
    except Exception as e:
        console.print_error(f"Failed to load data: {str(e)}")
        return 1


def cmd_ibkr_validate(args, config: dict, console: ConsoleOutput) -> int:
    """Execute IBKR validation command - compare IBKR cost basis with EquatePlus."""
    from datetime import datetime
    
    console.print_header(
        title="IBKR Cost Basis Validation",
        subtitle="READ-ONLY MODE - No changes will be made"
    )
    
    # Print safety warning
    console.console.print(
        "[yellow]⚠️  READ-ONLY MODE: This tool will ONLY read data from IBKR[/yellow]"
    )
    console.console.print(
        "[yellow]🔒 SAFETY: No modifications will be made to your IBKR account[/yellow]"
    )
    console.console.print()
    
    # Load EquatePlus data
    if not args.input:
        # Try to find most recent sync file
        data_dir = Path(config["output"]["data_dir"])
        sync_files = list(data_dir.glob("sync_*.json"))
        if sync_files:
            args.input = str(sorted(sync_files)[-1])
            console.console.print(f"[cyan]Using most recent sync file:[/cyan] {args.input}")
        else:
            console.print_error("No sync data found", "Run 'espp sync' first or use --input")
            return 1
    
    try:
        # Load saved EquatePlus data
        result = SyncResult.load_from_file(args.input)
        console.console.print(f"[cyan]Loaded EquatePlus data:[/cyan] {len(result.calculated_lots)} lots")
        console.console.print()
        
        # Parse transfer date if provided
        transfer_date = None
        if args.date:
            try:
                # Try various date formats
                for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%b %d, %Y", "%B %d, %Y"]:
                    try:
                        transfer_date = datetime.strptime(args.date, fmt).date()
                        break
                    except:
                        continue
                if transfer_date:
                    console.console.print(f"[cyan]Transfer date:[/cyan] {transfer_date}")
            except:
                console.print_warning(f"Could not parse date: {args.date}")
        
        console.console.print()
        
        # Get account ID if provided
        account_id = getattr(args, 'account', None)
        
        # Load saved IBKR credentials from settings file
        ibkr_username = ""
        ibkr_password = ""
        settings_file = Path(config["output"]["data_dir"]) / "ibkr_settings.json"
        if settings_file.exists():
            try:
                import json
                with open(settings_file) as f:
                    ibkr_settings = json.load(f)
                    ibkr_username = ibkr_settings.get("username", "")
                    ibkr_password = ibkr_settings.get("password", "")
                    if not account_id:
                        account_id = ibkr_settings.get("account_id", "")
                    if ibkr_username and ibkr_password:
                        console.console.print(f"[green]✓ Loaded IBKR credentials from settings[/green]")
            except Exception as e:
                console.print_warning(f"Could not load IBKR settings: {e}")
        
        if account_id:
            console.console.print(f"[cyan]Account ID:[/cyan] {account_id}")
        
        # Check if keep-open mode
        keep_open = getattr(args, 'keep_open', False)
        
        # Run validation
        async def run_validation():
            async with IBKRReader(
                login_timeout=config.get("ibkr", {}).get("login_timeout", 300),
                headless=config.get("browser", {}).get("headless", False),
                slow_mo=config.get("browser", {}).get("slow_mo", 100),
                username=ibkr_username,
                password=ibkr_password,
                keep_open=keep_open,
            ) as reader:
                return await reader.run_validation(
                    calculated_lots=result.calculated_lots,
                    target_transfer_date=transfer_date,
                    account_id=account_id,
                )
        
        validation_result = asyncio.run(run_validation())
        
        # Print results
        console.console.print()
        console.console.print(validation_result.summary())
        
        # Print detailed matches if verbose
        if args.verbose and validation_result.matches:
            console.console.print("\n[bold]✓ Matched Lots:[/bold]")
            for m in validation_result.matches:
                console.console.print(
                    f"  {m['date']}: {m['ep_qty']} shares @ ${m['ep_cost']:.2f}"
                )
        
        # Save validation report
        if args.save:
            report_path = Path(config["output"]["data_dir"]) / f"ibkr_validation_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            with open(report_path, 'w') as f:
                f.write(validation_result.summary())
            console.console.print(f"\n[bold]📁 Report saved:[/bold] {report_path}")
        
        return 0 if validation_result.is_valid else 1
        
    except LoginTimeoutError as e:
        console.print_error("Login timeout", str(e))
        return 1
    except SafetyError as e:
        console.print_error("SAFETY VIOLATION", str(e))
        return 2
    except ESPPToolError as e:
        console.print_error(str(e), e.details)
        return 1
    except Exception as e:
        console.print_error(f"Unexpected error: {str(e)}")
        import traceback
        traceback.print_exc()
        return 1


def cmd_ibkr_update(args, config: dict, console: ConsoleOutput) -> int:
    """Execute IBKR update command - calculate FMV cost basis and optionally update via browser."""
    from datetime import datetime
    from decimal import Decimal
    
    # Check if browser mode
    browser_mode = getattr(args, 'browser', False)
    
    if browser_mode:
        console.print_header(
            title="IBKR Cost Basis Updater",
            subtitle="📋 CLIPBOARD GUIDED MODE"
        )
        console.console.print()
    else:
        console.print_header(
            title="IBKR Cost Basis Calculator",
            subtitle="Calculate FMV for Position Transfer"
        )
        console.console.print()
    
    # Get account ID - required
    account_id = getattr(args, 'account', None)
    if not account_id:
        # Try from config
        try:
            import yaml
            flex_config_path = Path("config/ibkr_flex.yaml")
            if flex_config_path.exists():
                with open(flex_config_path) as f:
                    flex_config = yaml.safe_load(f)
                    account_id = flex_config.get('account_id')
        except:
            pass
    
    if not account_id:
        console.print_error("Account ID required", "Use --account or set in config/ibkr_flex.yaml")
        return 1
    
    console.console.print(f"[cyan]Account:[/cyan] {account_id}")
    
    # Parse transfer date
    if not args.date:
        console.print_error("Transfer date required", "Use --date YYYY-MM-DD")
        return 1
    
    try:
        transfer_date = datetime.strptime(args.date, "%Y-%m-%d").date()
    except:
        console.print_error("Invalid date format", "Use YYYY-MM-DD format")
        return 1
    
    console.console.print(f"[cyan]Transfer Date:[/cyan] {transfer_date}")
    console.console.print()
    
    # Load EquatePlus data
    if not args.input:
        data_dir = Path(config["output"]["data_dir"])
        sync_files = list(data_dir.glob("sync_*.json"))
        if sync_files:
            args.input = str(sorted(sync_files)[-1])
            console.console.print(f"[cyan]Using most recent sync file:[/cyan] {args.input}")
        else:
            console.print_error("No sync data found", "Run 'espp sync' first or use --input")
            return 1
    
    try:
        result = SyncResult.load_from_file(args.input)
        console.console.print(f"[cyan]Loaded EquatePlus data:[/cyan] {len(result.calculated_lots)} lots")
    except Exception as e:
        console.print_error(f"Failed to load data: {str(e)}")
        return 1
    
    # Get lot details from user or stdin
    console.console.print()
    console.console.print("[bold]📋 Enter the lot details from IBKR for this transfer:[/bold]")
    console.console.print("[dim]Format: YYYY-MM-DD, quantity (one lot per line, empty line to finish)[/dim]")
    console.console.print()
    
    ibkr_lots = []
    
    if args.lots:
        # Parse from command line
        for lot_str in args.lots.split(';'):
            parts = [p.strip() for p in lot_str.split(',')]
            if len(parts) >= 2:
                try:
                    acq_date = datetime.strptime(parts[0], "%Y-%m-%d").date()
                    qty = Decimal(parts[1])
                    current_cost = Decimal(parts[2]) if len(parts) > 2 else Decimal('0')
                    ibkr_lots.append({
                        'acquisition_date': acq_date,
                        'quantity': qty,
                        'current_cost': current_cost,
                    })
                except Exception as e:
                    console.print_warning(f"Could not parse lot: {lot_str} - {e}")
    else:
        # Interactive input or stdin
        import sys
        import select
        
        # Check if there's data on stdin (piped input)
        if not sys.stdin.isatty():
            # Read from stdin (piped input)
            for line in sys.stdin:
                line = line.strip()
                if not line:
                    continue
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 2:
                    try:
                        acq_date = datetime.strptime(parts[0], "%Y-%m-%d").date()
                        qty = Decimal(parts[1])
                        current_cost = Decimal(parts[2]) if len(parts) > 2 else Decimal('0')
                        ibkr_lots.append({
                            'acquisition_date': acq_date,
                            'quantity': qty,
                            'current_cost': current_cost,
                        })
                        console.print_success(f"Added: {acq_date}, {qty} shares")
                    except Exception as e:
                        console.print_warning(f"Could not parse: {line} - {e}")
        else:
            # Interactive input
            while True:
                try:
                    line = input("> ").strip()
                    if not line:
                        break
                    
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 2:
                        acq_date = datetime.strptime(parts[0], "%Y-%m-%d").date()
                        qty = Decimal(parts[1])
                        current_cost = Decimal(parts[2]) if len(parts) > 2 else Decimal('0')
                        ibkr_lots.append({
                            'acquisition_date': acq_date,
                            'quantity': qty,
                            'current_cost': current_cost,
                        })
                        console.print_success(f"Added: {acq_date}, {qty} shares")
                    else:
                        console.print_warning("Format: YYYY-MM-DD, quantity [, current_cost]")
                except KeyboardInterrupt:
                    console.console.print("\n[yellow]Cancelled[/yellow]")
                    return 0
                except Exception as e:
                    console.print_warning(f"Error: {e}")
    
    if not ibkr_lots:
        console.print_warning("No lots entered")
        return 0
    
    # Build the proposal
    console.console.print()
    console.console.print("[bold]🔍 Calculating FMV-based costs...[/bold]")
    
    try:
        update = propose_update(
            account_id=account_id,
            transfer_date=transfer_date,
            ibkr_lots=ibkr_lots,
            calculated_lots=result.calculated_lots,
        )
    except ValueError as e:
        console.print_error("Calculation failed", str(e))
        return 1
    
    # Display the calculated values
    console.console.print()
    console.console.print("[bold]" + "=" * 70 + "[/bold]")
    console.console.print("[bold]📋 COST BASIS CALCULATION[/bold]")
    console.console.print("[bold]" + "=" * 70 + "[/bold]")
    console.console.print()
    console.console.print(f"[cyan]Account:[/cyan]       {account_id}")
    console.console.print(f"[cyan]Transfer Date:[/cyan] {transfer_date}")
    console.console.print()
    console.console.print("[bold]📋 Lot Details:[/bold]")
    console.console.print("-" * 70)
    
    for lot in update.lots:
        console.console.print(f"   [cyan]Acquisition Date:[/cyan] {lot.acquisition_date}")
        console.console.print(f"   [cyan]FMV per share:[/cyan]    ${lot.fmv_per_share:,.2f}")
        console.console.print(f"   [cyan]Quantity:[/cyan]         {lot.quantity}")
        console.console.print(f"   [cyan]Calculation:[/cyan]      {lot.quantity} × ${lot.fmv_per_share:,.2f} = [bold green]${lot.new_cost:,.6f}[/bold green]")
        console.console.print(f"   [cyan]Total Cost:[/cyan]       [bold green]${lot.new_cost:,.6f}[/bold green]")
        console.console.print("-" * 70)
    
    console.console.print()
    console.console.print(f"[bold]TOTAL: ${update.total_new_cost:,.2f}[/bold]")
    console.console.print()
    console.console.print("[bold]" + "=" * 70 + "[/bold]")
    
    # If browser mode, run clipboard-guided mode (more reliable than automation)
    if browser_mode:
        console.console.print()
        console.console.print("[bold cyan]" + "=" * 70 + "[/bold cyan]")
        console.console.print("[bold cyan]📋 CLIPBOARD GUIDED MODE[/bold cyan]")
        console.console.print("[bold cyan]" + "=" * 70 + "[/bold cyan]")
        console.console.print()
        console.console.print("[yellow]This mode copies values to your clipboard one at a time.[/yellow]")
        console.console.print("[yellow]You navigate IBKR manually and paste (Ctrl+V) each value.[/yellow]")
        console.console.print()
        
        # Try to import pyperclip for clipboard
        try:
            import pyperclip
            has_clipboard = True
        except ImportError:
            console.console.print("[yellow]⚠️ pyperclip not installed. Install with: pip install pyperclip[/yellow]")
            console.console.print("[yellow]   Values will be shown for manual copy instead.[/yellow]")
            has_clipboard = False
        
        console.console.print()
        console.console.print("[bold]📝 INSTRUCTIONS:[/bold]")
        console.console.print("   1. Open IBKR Client Portal in your browser")
        console.console.print("   2. Navigate to: Performance & Reports → Tax Documents → Cost Basis")
        console.console.print("   3. Select your account and click Continue")
        console.console.print("   4. Click 'Position Transfer' tab")
        console.console.print(f"   5. Select transfer date: [bold]{transfer_date}[/bold]")
        console.console.print()
        console.console.print("[bold yellow]When you're on the Position Transfer page with the lots visible:[/bold yellow]")
        console.console.print()
        
        # Re-enable stdin for interactive input
        import sys
        import os
        if not sys.stdin.isatty():
            # Reopen stdin from tty for interactive mode
            try:
                sys.stdin = open('/dev/tty', 'r')
            except:
                pass
        
        try:
            input("Press Enter to start...")
        except (KeyboardInterrupt, EOFError):
            console.console.print("\n[yellow]Cancelled[/yellow]")
            return 0
        
        # Guide user through each lot
        for i, lot in enumerate(update.lots, 1):
            console.console.print()
            console.console.print("[bold]" + "=" * 70 + "[/bold]")
            console.console.print(f"[bold cyan]LOT {i}/{len(update.lots)}[/bold cyan]")
            console.console.print("[bold]" + "=" * 70 + "[/bold]")
            console.console.print(f"   [cyan]Acquisition Date:[/cyan] {lot.acquisition_date}")
            console.console.print(f"   [cyan]Quantity:[/cyan]         {lot.quantity}")
            console.console.print(f"   [cyan]FMV per share:[/cyan]    ${lot.fmv_per_share:,.2f}")
            console.console.print(f"   [cyan]Calculation:[/cyan]      {lot.quantity} × ${lot.fmv_per_share:,.2f}")
            console.console.print()
            
            # The value to enter
            cost_value = f"{lot.new_cost:.2f}"
            
            console.console.print(f"   [bold green]>>> TOTAL COST: ${cost_value}[/bold green]")
            console.console.print()
            
            if has_clipboard:
                pyperclip.copy(cost_value)
                console.console.print(f"   [green]✓ Copied to clipboard![/green]")
                console.console.print()
                console.console.print(f"   Find the row with date [bold]{lot.acquisition_date}[/bold]")
                console.console.print(f"   Click the Total Cost field and press [bold]Ctrl+V[/bold] to paste")
            else:
                console.console.print(f"   Copy this value: [bold]{cost_value}[/bold]")
                console.console.print(f"   Paste into the Total Cost field for [bold]{lot.acquisition_date}[/bold]")
            
            console.console.print()
            
            if i < len(update.lots):
                try:
                    input("Press Enter for next lot...")
                except (KeyboardInterrupt, EOFError):
                    console.console.print("\n[yellow]Cancelled[/yellow]")
                    return 0
            else:
                console.console.print("[bold green]✅ All lots done![/bold green]")
                console.console.print()
                console.console.print("[bold yellow]Don't forget to click SAVE in IBKR![/bold yellow]")
        
        console.console.print()
        console.console.print("[bold]" + "=" * 70 + "[/bold]")
        console.console.print(f"[bold]TOTAL COST BASIS: ${update.total_new_cost:,.2f}[/bold]")
        console.console.print("[bold]" + "=" * 70 + "[/bold]")
    
    else:
        # Manual mode - show instructions
        console.console.print()
        console.console.print("[yellow]📝 Navigate to IBKR to enter these values:[/yellow]")
        console.console.print("   Performance & Reports → Tax Documents → Cost Basis → Position Transfer")
        console.console.print(f"   Select: [bold]{transfer_date}[/bold]")
        console.console.print()
        console.console.print("[dim]💡 Tip: Use --browser flag to auto-fill via browser automation[/dim]")
    
    return 0


def cmd_setup(args, config: dict, console: ConsoleOutput) -> int:
    """Show setup guide and check installation."""
    from pathlib import Path
    import shutil
    
    console.print_header(
        title="ESPP Tool Setup",
        subtitle="Installation Check & Guide"
    )
    console.console.print()
    
    # Check 1: Python packages
    console.console.print("[bold]📦 Checking dependencies...[/bold]")
    
    packages_ok = True
    required_packages = [
        ("playwright", "Browser automation"),
        ("rich", "Console output"),
        ("pydantic", "Data validation"),
        ("yaml", "Configuration"),
    ]
    
    for pkg, desc in required_packages:
        try:
            __import__(pkg)
            console.console.print(f"   [green]✓[/green] {pkg} - {desc}")
        except ImportError:
            console.console.print(f"   [red]✗[/red] {pkg} - {desc} [red](MISSING)[/red]")
            packages_ok = False
    
    # Check clipboard
    try:
        import pyperclip
        console.console.print(f"   [green]✓[/green] pyperclip - Clipboard support")
    except ImportError:
        console.console.print(f"   [yellow]○[/yellow] pyperclip - Clipboard support [yellow](optional)[/yellow]")
    
    console.console.print()
    
    # Check 2: Playwright browsers
    console.console.print("[bold]🌐 Checking browser...[/bold]")
    
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            browser.close()
        console.console.print("   [green]✓[/green] Chromium browser installed")
        browser_ok = True
    except Exception as e:
        console.console.print(f"   [red]✗[/red] Chromium not found")
        console.console.print(f"      Run: [cyan]playwright install chromium[/cyan]")
        browser_ok = False
    
    console.console.print()
    
    # Check 3: Data directory
    console.console.print("[bold]📁 Checking data directory...[/bold]")
    
    data_dir = Path(config["output"]["data_dir"])
    if data_dir.exists():
        sync_files = list(data_dir.glob("sync_*.json"))
        console.console.print(f"   [green]✓[/green] Data directory exists: {data_dir}")
        if sync_files:
            latest = sorted(sync_files)[-1]
            console.console.print(f"   [green]✓[/green] Found {len(sync_files)} sync file(s)")
            console.console.print(f"      Latest: {latest.name}")
            data_ok = True
        else:
            console.console.print(f"   [yellow]○[/yellow] No sync data yet")
            console.console.print(f"      Run: [cyan]espp sync[/cyan]")
            data_ok = False
    else:
        console.console.print(f"   [yellow]○[/yellow] Data directory will be created on first sync")
        data_ok = False
    
    console.console.print()
    
    # Summary
    console.console.print("[bold]" + "=" * 60 + "[/bold]")
    
    if packages_ok and browser_ok:
        console.console.print("[bold green]✅ Installation OK![/bold green]")
    else:
        console.console.print("[bold red]❌ Some issues found - see above[/bold red]")
    
    console.console.print("[bold]" + "=" * 60 + "[/bold]")
    console.console.print()
    
    # Show quick start guide
    console.console.print("[bold cyan]📋 QUICK START GUIDE[/bold cyan]")
    console.console.print()
    
    console.console.print("[bold]Step 1: Sync from EquatePlus (one-time)[/bold]")
    console.console.print("   [cyan]espp sync[/cyan]")
    console.console.print("   → Browser opens, you login, tool extracts your purchase history")
    console.console.print()
    
    console.console.print("[bold]Step 2: Update IBKR cost basis (per transfer)[/bold]")
    console.console.print("   [cyan]espp ibkr-update --date YYYY-MM-DD --account YOUR_ACCOUNT[/cyan]")
    console.console.print("   → Enter lot details, tool calculates correct FMV")
    console.console.print()
    
    console.console.print("[bold]Example:[/bold]")
    console.console.print("   [dim]$ espp ibkr-update --date 2025-01-15 --account UXXXXXXXX[/dim]")
    console.console.print("   [dim]> 2024-07-01, 2.5000[/dim]")
    console.console.print("   [dim]> 2024-07-31, 3.7500[/dim]")
    console.console.print("   [dim]>[/dim]")
    console.console.print("   [dim]→ Shows: Total Cost $463.75 for lot 1, $720.94 for lot 2[/dim]")
    console.console.print()
    
    console.console.print("[bold]Step 3: Enter in IBKR[/bold]")
    console.console.print("   Navigate to: Performance & Reports → Tax Documents → Cost Basis")
    console.console.print("   Select: Position Transfer → Your transfer date")
    console.console.print("   Enter the Total Cost values shown by the tool")
    console.console.print()
    
    console.console.print("[dim]For clipboard-assisted entry: espp ibkr-update ... --browser[/dim]")
    console.console.print()
    
    return 0 if (packages_ok and browser_ok) else 1


def load_purchases_from_csv(filepath: str) -> List[ESPPPurchase]:
    """Load purchases from CSV file."""
    import csv
    
    purchases = []
    with open(filepath, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            # Try to find the right columns
            date_val = row.get('acquisition_date') or row.get('date') or row.get('Acquisition Date')
            price_val = row.get('purchase_price') or row.get('price') or row.get('Purchase Price')
            qty_val = row.get('quantity') or row.get('shares') or row.get('Quantity')
            
            if date_val and price_val and qty_val:
                purchases.append(ESPPPurchase(
                    acquisition_date=date_val,
                    purchase_price=price_val,
                    quantity=qty_val,
                ))
    
    return purchases


def cmd_gui(args, config: dict, console: ConsoleOutput) -> int:
    """Launch the GUI application."""
    web_mode = getattr(args, 'web', False)
    demo_mode = getattr(args, 'demo', False)
    
    if demo_mode:
        console.console.print("[yellow]🎭 Starting in DEMO MODE - using fake data[/yellow]")
    
    if web_mode:
        console.console.print("[cyan]Launching ESPP Tool GUI in browser...[/cyan]")
    else:
        console.console.print("[cyan]Launching ESPP Tool GUI...[/cyan]")
    
    try:
        from .gui import run_gui
        run_gui(web=web_mode, demo=demo_mode)
        return 0
    except ImportError as e:
        console.print_error(
            "GUI dependencies not installed",
            "Run: pip install flet"
        )
        return 1
    except Exception as e:
        console.print_error(f"Failed to launch GUI: {str(e)}")
        return 1


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="ESPP Tool - IBM ESPP Stock Management",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  espp gui                            # Launch graphical interface
  espp setup                          # Check installation & show guide
  espp sync                           # Sync from EquatePlus (opens browser)
  espp ibkr-update --date 2025-11-13  # Calculate cost basis for IBKR
  espp calculate                      # Manual FMV calculation

For more information, see README.md
        """
    )
    
    parser.add_argument(
        "--config", "-c",
        help="Path to config file (default: config/config.yaml)",
        default=None,
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable verbose output",
    )
    
    subparsers = parser.add_subparsers(dest="command", help="Command to run")
    
    # GUI command
    gui_parser = subparsers.add_parser(
        "gui",
        help="Launch the graphical interface",
    )
    gui_parser.add_argument(
        "--web", "-w",
        action="store_true",
        help="Run as web app in browser instead of desktop",
    )
    gui_parser.add_argument(
        "--demo", "-d",
        action="store_true",
        help="Start in demo mode with fake data (for presentations)",
    )
    
    # Setup command
    setup_parser = subparsers.add_parser(
        "setup",
        help="Check installation and show setup guide",
    )
    
    # Sync command
    sync_parser = subparsers.add_parser(
        "sync",
        help="Sync data from EquatePlus (READ-ONLY)",
    )
    sync_parser.add_argument(
        "--readonly",
        action="store_true",
        default=True,
        help="Run in read-only mode (default)",
    )
    
    # Calculate command
    calc_parser = subparsers.add_parser(
        "calculate",
        help="Calculate FMV from input data",
    )
    calc_parser.add_argument(
        "--input", "-i",
        help="Input CSV file with purchase data",
    )
    calc_parser.add_argument(
        "--output", "-o",
        help="Output directory for reports",
    )
    calc_parser.add_argument(
        "--save", "-s",
        action="store_true",
        help="Save reports to data directory",
    )
    
    # Report command
    report_parser = subparsers.add_parser(
        "report",
        help="Generate reports from saved data",
    )
    report_parser.add_argument(
        "--input", "-i",
        required=True,
        help="Input JSON file from previous sync",
    )
    
    # IBKR Validation command
    ibkr_parser = subparsers.add_parser(
        "ibkr-validate",
        help="Validate IBKR cost basis against EquatePlus (READ-ONLY)",
    )
    ibkr_parser.add_argument(
        "--input", "-i",
        help="Input JSON file from previous EquatePlus sync",
    )
    ibkr_parser.add_argument(
        "--date", "-d",
        help="Transfer date to validate (e.g., '2025-12-04' or 'Dec 04, 2025')",
    )
    ibkr_parser.add_argument(
        "--account", "-a",
        help="IBKR account ID to select (e.g., 'UXXXXXXXX')",
    )
    ibkr_parser.add_argument(
        "--save", "-s",
        action="store_true",
        help="Save validation report to data directory",
    )
    ibkr_parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Show detailed match information",
    )
    ibkr_parser.add_argument(
        "--keep-open", "-k",
        action="store_true",
        help="Keep browser open after navigation for manual debugging",
    )
    
    # IBKR Update command
    ibkr_update_parser = subparsers.add_parser(
        "ibkr-update",
        help="Calculate/update IBKR cost basis with FMV values",
    )
    ibkr_update_parser.add_argument(
        "--input", "-i",
        help="Input JSON file from previous EquatePlus sync",
    )
    ibkr_update_parser.add_argument(
        "--date", "-d",
        required=True,
        help="Transfer date to update (YYYY-MM-DD)",
    )
    ibkr_update_parser.add_argument(
        "--account", "-a",
        help="IBKR account ID (e.g., 'UXXXXXXXX')",
    )
    ibkr_update_parser.add_argument(
        "--lots", "-l",
        help="Lot details: 'YYYY-MM-DD,qty;YYYY-MM-DD,qty' (semicolon separated)",
    )
    ibkr_update_parser.add_argument(
        "--browser", "-b",
        action="store_true",
        help="Open browser to auto-fill IBKR (requires 2FA login)",
    )
    
    args = parser.parse_args()
    
    # Load configuration
    config = load_config(args.config)
    
    # Initialize console output
    console = ConsoleOutput()
    
    # Execute command
    if args.command == "gui":
        return cmd_gui(args, config, console)
    elif args.command == "setup":
        return cmd_setup(args, config, console)
    elif args.command == "sync":
        return cmd_sync(args, config, console)
    elif args.command == "calculate":
        return cmd_calculate(args, config, console)
    elif args.command == "report":
        return cmd_report(args, config, console)
    elif args.command == "ibkr-validate":
        return cmd_ibkr_validate(args, config, console)
    elif args.command == "ibkr-update":
        return cmd_ibkr_update(args, config, console)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
