"""
Data Models for ESPP Tool
=========================

Defines the core data structures used throughout the application.
Uses Pydantic for validation and type safety.
"""

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, List
from pydantic import BaseModel, Field, field_validator, model_validator
import json


class ESPPPurchase(BaseModel):
    """
    Represents a single ESPP purchase from EquatePlus.
    
    This is the raw data extracted from the EquatePlus website,
    before any FMV calculations are applied.
    """
    
    acquisition_date: date = Field(
        ..., 
        description="Date when shares were purchased"
    )
    purchase_price: Decimal = Field(
        ..., 
        ge=0,  # Allow 0 for archived entries that need price lookup
        description="Discounted price per share (after ESPP discount)"
    )
    quantity: Decimal = Field(
        ..., 
        gt=0,
        description="Number of shares purchased"
    )
    contribution_amount: Optional[Decimal] = Field(
        default=None,
        description="Total contribution amount in dollars"
    )
    fmv_per_share: Optional[Decimal] = Field(
        default=None,
        description="FMV per share if extracted directly from EquatePlus"
    )
    status: str = Field(
        default="Allocated",
        description="Purchase status (e.g., 'Allocated')"
    )
    transacted_quantity: Optional[Decimal] = Field(
        default=None,
        description="Quantity that has been transacted/transferred (from Archive)"
    )
    remaining_quantity: Optional[Decimal] = Field(
        default=None,
        description="Quantity still held (quantity - transacted_quantity)"
    )
    contribution_amount: Optional[Decimal] = Field(
        default=None,
        description="Total contribution amount in dollars"
    )
    
    @field_validator('purchase_price', 'quantity', 'contribution_amount', 'fmv_per_share', mode='before')
    @classmethod
    def parse_decimal(cls, v):
        """Parse string values to Decimal, handling currency symbols."""
        if v is None:
            return None
        if isinstance(v, (int, float)):
            return Decimal(str(v))
        if isinstance(v, str):
            # Remove currency symbols and whitespace
            cleaned = v.replace('$', '').replace(',', '').strip()
            return Decimal(cleaned) if cleaned else None
        return v
    
    @field_validator('acquisition_date', mode='before')
    @classmethod
    def parse_date(cls, v):
        """Parse various date formats including Hebrew month names."""
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            # Try ISO format first
            try:
                return datetime.strptime(v, "%Y-%m-%d").date()
            except ValueError:
                pass
            
            # Try other common formats
            for fmt in ["%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d"]:
                try:
                    return datetime.strptime(v, fmt).date()
                except ValueError:
                    continue
            
            # Try Hebrew month parsing
            return cls._parse_hebrew_date(v)
        return v
    
    @staticmethod
    def _parse_hebrew_date(date_str: str) -> date:
        """Parse Hebrew date format like '1 2025 אוקט' or '31 2025 אוקט'."""
        hebrew_months = {
            'ינואר': 1, 'ינו': 1,
            'פברואר': 2, 'פברר': 2,
            'מרץ': 3, 'מרס': 3,
            'אפריל': 4, 'אפר': 4,
            'מאי': 5,
            'יוני': 6, 'יונ': 6,
            'יולי': 7, 'יול': 7,
            'אוגוסט': 8, 'אוגו': 8, 'אוג': 8,
            'ספטמבר': 9, 'ספטמ': 9, 'ספט': 9,
            'אוקטובר': 10, 'אוקט': 10, 'אוק': 10,
            'נובמבר': 11, 'נוב': 11,
            'דצמבר': 12, 'דצמ': 12, 'דצמבר': 12,
        }
        
        parts = date_str.split()
        day = None
        year = None
        month = None
        
        for part in parts:
            # Try to find day (1-31)
            if part.isdigit():
                num = int(part)
                if 1 <= num <= 31 and day is None:
                    day = num
                elif 2000 <= num <= 2100:
                    year = num
            else:
                # Try to match Hebrew month
                for heb_month, month_num in hebrew_months.items():
                    if heb_month in part:
                        month = month_num
                        break
        
        if day and month and year:
            return date(year, month, day)
        
        raise ValueError(f"Could not parse Hebrew date: {date_str}")
    
    def total_cost(self) -> Decimal:
        """Calculate total cost at discounted price."""
        return (self.purchase_price * self.quantity).quantize(
            Decimal('0.000001'), rounding=ROUND_HALF_UP
        )
    
    class Config:
        json_encoders = {
            Decimal: lambda v: str(v),
            date: lambda v: v.isoformat(),
        }


class CalculatedLot(BaseModel):
    """
    Represents a calculated lot with FMV and cost basis.
    
    This is the result of applying FMV calculation to an ESPPPurchase.
    """
    
    acquisition_date: date = Field(
        ...,
        description="Date when shares were purchased"
    )
    quantity: Decimal = Field(
        ...,
        gt=0,
        description="Number of shares"
    )
    purchase_price: Decimal = Field(
        ...,
        gt=0,
        description="Original discounted price per share"
    )
    fmv: Decimal = Field(
        ...,
        gt=0,
        description="Fair Market Value per share (before discount)"
    )
    cost_basis: Decimal = Field(
        ...,
        gt=0,
        description="Total cost basis (FMV × Quantity)"
    )
    discount_amount: Decimal = Field(
        ...,
        description="Discount per share (FMV - Purchase Price)"
    )
    discount_percentage: Decimal = Field(
        ...,
        description="Calculated discount percentage (for verification)"
    )
    
    @model_validator(mode='after')
    def verify_calculations(self):
        """Double-check that all calculations are consistent."""
        # Verify cost basis
        expected_cost_basis = (self.fmv * self.quantity).quantize(
            Decimal('0.000001'), rounding=ROUND_HALF_UP
        )
        if abs(self.cost_basis - expected_cost_basis) > Decimal('0.01'):
            raise ValueError(
                f"Cost basis mismatch: {self.cost_basis} != {expected_cost_basis}"
            )
        
        # Verify discount amount
        expected_discount = (self.fmv - self.purchase_price).quantize(
            Decimal('0.000001'), rounding=ROUND_HALF_UP
        )
        if abs(self.discount_amount - expected_discount) > Decimal('0.01'):
            raise ValueError(
                f"Discount amount mismatch: {self.discount_amount} != {expected_discount}"
            )
        
        return self
    
    def to_ibkr_entry(self) -> dict:
        """Format for IBKR cost basis entry."""
        return {
            "acquisition_date": self.acquisition_date.isoformat(),
            "quantity": float(self.quantity),
            "total_cost": float(self.cost_basis),
            "currency": "USD",
        }
    
    class Config:
        json_encoders = {
            Decimal: lambda v: str(v),
            date: lambda v: v.isoformat(),
        }


class SyncResult(BaseModel):
    """
    Result of a sync operation from EquatePlus.
    
    Contains both raw extracted data and calculated results.
    """
    
    sync_timestamp: datetime = Field(
        default_factory=datetime.now,
        description="When the sync was performed"
    )
    source_url: str = Field(
        ...,
        description="URL data was extracted from"
    )
    total_shares: Decimal = Field(
        ...,
        description="Total shares available"
    )
    purchases: List[ESPPPurchase] = Field(
        default_factory=list,
        description="Raw purchase data from EquatePlus"
    )
    calculated_lots: List[CalculatedLot] = Field(
        default_factory=list,
        description="Calculated lots with FMV"
    )
    warnings: List[str] = Field(
        default_factory=list,
        description="Any warnings generated during sync"
    )
    
    def total_cost_basis(self) -> Decimal:
        """Calculate total cost basis across all lots."""
        return sum(lot.cost_basis for lot in self.calculated_lots)
    
    def total_quantity(self) -> Decimal:
        """Calculate total quantity across all lots."""
        return sum(lot.quantity for lot in self.calculated_lots)
    
    def save_to_file(self, filepath: str) -> None:
        """Save sync result to JSON file."""
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(
                self.model_dump(mode='json'),
                f,
                indent=2,
                ensure_ascii=False,
                default=str
            )
    
    @classmethod
    def load_from_file(cls, filepath: str) -> 'SyncResult':
        """Load sync result from JSON file."""
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return cls.model_validate(data)
    
    class Config:
        json_encoders = {
            Decimal: lambda v: str(v),
            date: lambda v: v.isoformat(),
            datetime: lambda v: v.isoformat(),
        }
