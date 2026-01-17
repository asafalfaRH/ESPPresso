"""
Input Validators for ESPP Tool
==============================

Provides comprehensive validation for all input data,
ensuring data integrity before calculations.
"""

from datetime import date
from decimal import Decimal
from typing import List, Tuple, Optional
from dataclasses import dataclass

from .exceptions import ValidationError
from .models import ESPPPurchase, CalculatedLot


@dataclass
class ValidationResult:
    """Result of a validation check."""
    is_valid: bool
    message: str
    severity: str = "error"  # "error", "warning", "info"
    field: Optional[str] = None
    value: Optional[str] = None


class ESPPValidator:
    """
    Validates ESPP data for correctness and consistency.
    
    Performs multiple levels of validation:
    1. Field-level validation (types, ranges)
    2. Business logic validation (discount rates, reasonable values)
    3. Cross-field validation (consistency checks)
    """
    
    # IBM stock price reasonable range (for sanity checks)
    MIN_STOCK_PRICE = Decimal("50.00")
    MAX_STOCK_PRICE = Decimal("500.00")
    
    # Expected discount rate range
    MIN_DISCOUNT_RATE = Decimal("0.14")  # 14%
    MAX_DISCOUNT_RATE = Decimal("0.16")  # 16%
    
    # Date range for valid purchases
    MIN_DATE = date(2010, 1, 1)  # IBM ESPP inception
    MAX_DATE = date.today()
    
    def __init__(self, discount_rate: Decimal = Decimal("0.15")):
        """
        Initialize validator with expected discount rate.
        
        Args:
            discount_rate: Expected ESPP discount rate (default 15%)
        """
        self.discount_rate = discount_rate
        self.expected_divisor = Decimal("1") - discount_rate
    
    def validate_purchase(self, purchase: ESPPPurchase) -> List[ValidationResult]:
        """
        Validate a single ESPP purchase.
        
        Args:
            purchase: The purchase to validate
            
        Returns:
            List of validation results (errors and warnings)
        """
        results = []
        
        # Validate acquisition date
        results.extend(self._validate_date(purchase.acquisition_date))
        
        # Validate purchase price
        results.extend(self._validate_price(purchase.purchase_price))
        
        # Validate quantity
        results.extend(self._validate_quantity(purchase.quantity))
        
        # Validate contribution amount if present
        if purchase.contribution_amount:
            results.extend(
                self._validate_contribution(
                    purchase.contribution_amount,
                    purchase.purchase_price,
                    purchase.quantity
                )
            )
        
        return results
    
    def validate_calculated_lot(
        self, 
        lot: CalculatedLot,
        original_purchase: Optional[ESPPPurchase] = None
    ) -> List[ValidationResult]:
        """
        Validate a calculated lot.
        
        Args:
            lot: The calculated lot to validate
            original_purchase: Original purchase for cross-validation
            
        Returns:
            List of validation results
        """
        results = []
        
        # Validate FMV is reasonable
        results.extend(self._validate_fmv(lot.fmv))
        
        # Validate discount percentage
        results.extend(self._validate_discount_percentage(lot.discount_percentage))
        
        # Validate cost basis calculation
        results.extend(
            self._validate_cost_basis(lot.fmv, lot.quantity, lot.cost_basis)
        )
        
        # Cross-validate with original if provided
        if original_purchase:
            results.extend(
                self._cross_validate(lot, original_purchase)
            )
        
        return results
    
    def validate_all(
        self, 
        purchases: List[ESPPPurchase]
    ) -> Tuple[bool, List[ValidationResult]]:
        """
        Validate a list of purchases.
        
        Args:
            purchases: List of purchases to validate
            
        Returns:
            Tuple of (all_valid, list of results)
        """
        all_results = []
        
        for i, purchase in enumerate(purchases):
            results = self.validate_purchase(purchase)
            for result in results:
                result.message = f"Purchase {i+1} ({purchase.acquisition_date}): {result.message}"
            all_results.extend(results)
        
        # Check for duplicates
        all_results.extend(self._check_duplicates(purchases))
        
        has_errors = any(r.severity == "error" and not r.is_valid for r in all_results)
        return not has_errors, all_results
    
    def _validate_date(self, acquisition_date: date) -> List[ValidationResult]:
        """Validate acquisition date."""
        results = []
        
        if acquisition_date < self.MIN_DATE:
            results.append(ValidationResult(
                is_valid=False,
                message=f"Date {acquisition_date} is before minimum expected date {self.MIN_DATE}",
                severity="error",
                field="acquisition_date",
                value=str(acquisition_date)
            ))
        
        if acquisition_date > self.MAX_DATE:
            results.append(ValidationResult(
                is_valid=False,
                message=f"Date {acquisition_date} is in the future",
                severity="error",
                field="acquisition_date",
                value=str(acquisition_date)
            ))
        
        return results
    
    def _validate_price(self, price: Decimal) -> List[ValidationResult]:
        """Validate purchase price."""
        results = []
        
        if price <= 0:
            results.append(ValidationResult(
                is_valid=False,
                message=f"Purchase price must be positive, got {price}",
                severity="error",
                field="purchase_price",
                value=str(price)
            ))
        
        # Calculate what FMV would be
        estimated_fmv = price / self.expected_divisor
        
        if estimated_fmv < self.MIN_STOCK_PRICE:
            results.append(ValidationResult(
                is_valid=True,
                message=f"Estimated FMV ${estimated_fmv:.2f} is below typical IBM range (${self.MIN_STOCK_PRICE}-${self.MAX_STOCK_PRICE})",
                severity="warning",
                field="purchase_price",
                value=str(price)
            ))
        
        if estimated_fmv > self.MAX_STOCK_PRICE:
            results.append(ValidationResult(
                is_valid=True,
                message=f"Estimated FMV ${estimated_fmv:.2f} is above typical IBM range (${self.MIN_STOCK_PRICE}-${self.MAX_STOCK_PRICE})",
                severity="warning",
                field="purchase_price",
                value=str(price)
            ))
        
        return results
    
    def _validate_quantity(self, quantity: Decimal) -> List[ValidationResult]:
        """Validate share quantity."""
        results = []
        
        if quantity <= 0:
            results.append(ValidationResult(
                is_valid=False,
                message=f"Quantity must be positive, got {quantity}",
                severity="error",
                field="quantity",
                value=str(quantity)
            ))
        
        if quantity > Decimal("1000"):
            results.append(ValidationResult(
                is_valid=True,
                message=f"Quantity {quantity} is unusually high for a single ESPP purchase",
                severity="warning",
                field="quantity",
                value=str(quantity)
            ))
        
        return results
    
    def _validate_contribution(
        self, 
        contribution: Decimal,
        price: Decimal,
        quantity: Decimal
    ) -> List[ValidationResult]:
        """Validate contribution amount matches price × quantity."""
        results = []
        
        expected = price * quantity
        tolerance = Decimal("0.01")
        
        if abs(contribution - expected) > tolerance:
            results.append(ValidationResult(
                is_valid=True,
                message=f"Contribution ${contribution} doesn't match price × quantity = ${expected:.2f}",
                severity="warning",
                field="contribution_amount",
                value=str(contribution)
            ))
        
        return results
    
    def _validate_fmv(self, fmv: Decimal) -> List[ValidationResult]:
        """Validate FMV is in reasonable range."""
        results = []
        
        if fmv < self.MIN_STOCK_PRICE:
            results.append(ValidationResult(
                is_valid=True,
                message=f"FMV ${fmv:.2f} is below typical IBM range",
                severity="warning",
                field="fmv",
                value=str(fmv)
            ))
        
        if fmv > self.MAX_STOCK_PRICE:
            results.append(ValidationResult(
                is_valid=True,
                message=f"FMV ${fmv:.2f} is above typical IBM range",
                severity="warning",
                field="fmv",
                value=str(fmv)
            ))
        
        return results
    
    def _validate_discount_percentage(self, discount_pct: Decimal) -> List[ValidationResult]:
        """Validate discount percentage is as expected."""
        results = []
        
        if discount_pct < self.MIN_DISCOUNT_RATE:
            results.append(ValidationResult(
                is_valid=True,
                message=f"Discount {discount_pct*100:.2f}% is below expected range ({self.MIN_DISCOUNT_RATE*100:.0f}%-{self.MAX_DISCOUNT_RATE*100:.0f}%)",
                severity="warning",
                field="discount_percentage",
                value=str(discount_pct)
            ))
        
        if discount_pct > self.MAX_DISCOUNT_RATE:
            results.append(ValidationResult(
                is_valid=True,
                message=f"Discount {discount_pct*100:.2f}% is above expected range ({self.MIN_DISCOUNT_RATE*100:.0f}%-{self.MAX_DISCOUNT_RATE*100:.0f}%)",
                severity="warning",
                field="discount_percentage",
                value=str(discount_pct)
            ))
        
        return results
    
    def _validate_cost_basis(
        self, 
        fmv: Decimal, 
        quantity: Decimal, 
        cost_basis: Decimal
    ) -> List[ValidationResult]:
        """Validate cost basis = FMV × quantity."""
        results = []
        
        expected = fmv * quantity
        tolerance = Decimal("0.01")
        
        if abs(cost_basis - expected) > tolerance:
            results.append(ValidationResult(
                is_valid=False,
                message=f"Cost basis ${cost_basis} doesn't match FMV × quantity = ${expected:.6f}",
                severity="error",
                field="cost_basis",
                value=str(cost_basis)
            ))
        
        return results
    
    def _cross_validate(
        self, 
        lot: CalculatedLot, 
        purchase: ESPPPurchase
    ) -> List[ValidationResult]:
        """Cross-validate calculated lot against original purchase."""
        results = []
        
        if lot.acquisition_date != purchase.acquisition_date:
            results.append(ValidationResult(
                is_valid=False,
                message=f"Date mismatch: lot has {lot.acquisition_date}, purchase has {purchase.acquisition_date}",
                severity="error",
                field="acquisition_date"
            ))
        
        if lot.quantity != purchase.quantity:
            results.append(ValidationResult(
                is_valid=False,
                message=f"Quantity mismatch: lot has {lot.quantity}, purchase has {purchase.quantity}",
                severity="error",
                field="quantity"
            ))
        
        if lot.purchase_price != purchase.purchase_price:
            results.append(ValidationResult(
                is_valid=False,
                message=f"Price mismatch: lot has {lot.purchase_price}, purchase has {purchase.purchase_price}",
                severity="error",
                field="purchase_price"
            ))
        
        return results
    
    def _check_duplicates(self, purchases: List[ESPPPurchase]) -> List[ValidationResult]:
        """Check for duplicate purchases."""
        results = []
        seen = set()
        
        for purchase in purchases:
            key = (purchase.acquisition_date, float(purchase.quantity))
            if key in seen:
                results.append(ValidationResult(
                    is_valid=True,
                    message=f"Possible duplicate: {purchase.acquisition_date} with {purchase.quantity} shares",
                    severity="warning",
                    field="acquisition_date"
                ))
            seen.add(key)
        
        return results
