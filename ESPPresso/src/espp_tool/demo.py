"""
Demo Data Generator
===================

Generates realistic fake data for demonstration purposes.
This allows showcasing the tool without exposing real financial data.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import List
import random

from .models import ESPPPurchase, CalculatedLot, SyncResult


# Realistic IBM FMV prices over the past 2 years (approximations)
IBM_PRICE_HISTORY = {
    # 2023
    date(2023, 1, 31): Decimal("140.50"),
    date(2023, 3, 31): Decimal("128.75"),
    date(2023, 4, 30): Decimal("126.25"),
    date(2023, 6, 30): Decimal("133.80"),
    date(2023, 7, 31): Decimal("142.65"),
    date(2023, 9, 30): Decimal("144.90"),
    date(2023, 10, 31): Decimal("145.20"),
    date(2023, 12, 31): Decimal("163.55"),
    # 2024
    date(2024, 1, 31): Decimal("185.32"),
    date(2024, 3, 31): Decimal("191.45"),
    date(2024, 4, 30): Decimal("168.90"),
    date(2024, 6, 30): Decimal("172.15"),
    date(2024, 7, 31): Decimal("192.48"),
    date(2024, 9, 30): Decimal("220.75"),
    date(2024, 10, 31): Decimal("212.50"),
    date(2024, 12, 31): Decimal("225.80"),
    # 2025
    date(2025, 1, 31): Decimal("245.60"),
    date(2025, 3, 31): Decimal("255.75"),
    date(2025, 4, 30): Decimal("262.30"),
    date(2025, 6, 30): Decimal("275.45"),
    date(2025, 7, 31): Decimal("288.90"),
    date(2025, 9, 30): Decimal("295.15"),
    date(2025, 10, 31): Decimal("298.87"),
    date(2025, 12, 31): Decimal("305.50"),
    # 2026
    date(2026, 1, 31): Decimal("312.40"),
    date(2026, 3, 31): Decimal("318.75"),
}

# ESPP purchase amounts (typical payroll deductions leading to these share amounts)
TYPICAL_SHARE_AMOUNTS = [
    Decimal("2.5431"),
    Decimal("2.8765"),
    Decimal("3.2147"),
    Decimal("3.0892"),
    Decimal("2.9543"),
    Decimal("3.1876"),
    Decimal("2.7654"),
    Decimal("3.4521"),
    Decimal("2.6543"),
    Decimal("3.2931"),
    Decimal("2.8901"),
    Decimal("3.5678"),
    Decimal("2.4532"),
    Decimal("3.1234"),
    Decimal("2.9876"),
]

DISCOUNT_RATE = Decimal("0.15")  # 15% ESPP discount


def generate_demo_lots(num_lots: int = 12) -> List[CalculatedLot]:
    """
    Generate realistic demo lots with varied dates and prices.
    
    Args:
        num_lots: Number of lots to generate (default 12)
    
    Returns:
        List of CalculatedLot objects with realistic data
    """
    lots = []
    
    # Use sorted dates from our price history
    available_dates = sorted(IBM_PRICE_HISTORY.keys())
    
    # Select random dates, ensuring variety
    selected_dates = random.sample(
        available_dates, 
        min(num_lots, len(available_dates))
    )
    selected_dates.sort()
    
    for i, acq_date in enumerate(selected_dates):
        fmv = IBM_PRICE_HISTORY[acq_date]
        
        # Purchase price is FMV minus 15% discount
        purchase_price = (fmv * (1 - DISCOUNT_RATE)).quantize(
            Decimal("0.01")
        )
        
        # Get a varied share amount
        quantity = TYPICAL_SHARE_AMOUNTS[i % len(TYPICAL_SHARE_AMOUNTS)]
        
        # Add some randomness to quantity (±10%)
        variation = Decimal(str(random.uniform(0.9, 1.1)))
        quantity = (quantity * variation).quantize(Decimal("0.0001"))
        
        # Calculate derived values
        discount_amount = fmv - purchase_price
        discount_pct = (discount_amount / fmv * 100).quantize(Decimal("0.01"))
        cost_basis = (fmv * quantity).quantize(Decimal("0.000001"))
        
        lot = CalculatedLot(
            acquisition_date=acq_date,
            quantity=quantity,
            purchase_price=purchase_price,
            fmv=fmv,
            cost_basis=cost_basis,
            discount_amount=discount_amount,
            discount_percentage=discount_pct,
        )
        lots.append(lot)
    
    return lots


def generate_demo_purchases(lots: List[CalculatedLot]) -> List[ESPPPurchase]:
    """
    Generate ESPPPurchase records from CalculatedLot data.
    
    Args:
        lots: List of CalculatedLot objects
    
    Returns:
        List of ESPPPurchase objects
    """
    purchases = []
    
    for lot in lots:
        purchase = ESPPPurchase(
            acquisition_date=lot.acquisition_date,
            purchase_price=lot.purchase_price,
            quantity=lot.quantity,
            fmv_per_share=lot.fmv,
            status="Allocated",
        )
        purchases.append(purchase)
    
    return purchases


def generate_demo_sync_result(num_lots: int = 12) -> SyncResult:
    """
    Generate a complete demo SyncResult with realistic data.
    
    Args:
        num_lots: Number of lots to include (default 12)
    
    Returns:
        SyncResult ready for use in the application
    """
    # Generate lots first
    lots = generate_demo_lots(num_lots)
    
    # Generate purchases from lots
    purchases = generate_demo_purchases(lots)
    
    # Calculate total shares
    total_shares = sum(lot.quantity for lot in lots)
    
    # Create sync result
    result = SyncResult(
        sync_timestamp=datetime.now(),
        source_url="demo://esppresso/demo-data",
        total_shares=total_shares,
        purchases=purchases,
        calculated_lots=lots,
        warnings=["This is demo data for demonstration purposes only."],
    )
    
    return result


def get_demo_fmv_lookup(lots: List[CalculatedLot] = None) -> dict:
    """
    Get FMV lookup dictionary from demo lots or full price history.
    
    Args:
        lots: Optional list of lots to build lookup from
    
    Returns:
        Dictionary mapping date strings to FMV values
    """
    if lots:
        return {
            lot.acquisition_date.strftime("%Y-%m-%d"): float(lot.fmv)
            for lot in lots
        }
    else:
        return {
            d.strftime("%Y-%m-%d"): float(fmv)
            for d, fmv in IBM_PRICE_HISTORY.items()
        }


# Demo user profile (for display purposes)
DEMO_USER = {
    "name": "Demo User",
    "employee_id": "DEMO-12345",
    "company": "Demo Corporation",
}
