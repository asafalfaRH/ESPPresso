"""
FMV Calculator for ESPP Tool
============================

Core calculation engine for Fair Market Value and cost basis.
All calculations use Decimal for financial precision.
"""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Tuple, Optional
from dataclasses import dataclass

from .models import ESPPPurchase, CalculatedLot
from .validators import ESPPValidator, ValidationResult
from .exceptions import CalculationError, ValidationError


@dataclass
class CalculationStep:
    """Represents a single step in the calculation for transparency."""
    step_number: int
    description: str
    formula: str
    inputs: dict
    result: Decimal
    

class FMVCalculator:
    """
    Calculates Fair Market Value (FMV) and cost basis for ESPP purchases.
    
    The FMV is the stock price WITHOUT the ESPP discount.
    Formula: FMV = Discounted_Price / (1 - Discount_Rate)
    
    For a 15% discount: FMV = Discounted_Price / 0.85
    
    The cost basis for tax purposes is: FMV × Quantity
    """
    
    def __init__(
        self, 
        discount_rate: Decimal = Decimal("0.15"),
        precision: int = 10
    ):
        """
        Initialize calculator with discount rate.
        
        Args:
            discount_rate: ESPP discount rate (default 15% = 0.15)
            precision: Decimal precision for internal calculations
        """
        self.discount_rate = Decimal(str(discount_rate))
        self.divisor = Decimal("1") - self.discount_rate
        self.precision = precision
        self.validator = ESPPValidator(self.discount_rate)
        
        # Verify divisor is valid
        if self.divisor <= 0:
            raise CalculationError(
                "Invalid discount rate",
                calculation="divisor = 1 - discount_rate",
                inputs={"discount_rate": str(discount_rate)},
                result=str(self.divisor)
            )
    
    def calculate_fmv(self, discounted_price: Decimal) -> Tuple[Decimal, List[CalculationStep]]:
        """
        Calculate FMV from discounted price.
        
        Args:
            discounted_price: Price paid after ESPP discount
            
        Returns:
            Tuple of (FMV, calculation steps for transparency)
        """
        steps = []
        
        # Step 1: Calculate FMV
        fmv = (discounted_price / self.divisor).quantize(
            Decimal(10) ** -self.precision,
            rounding=ROUND_HALF_UP
        )
        
        steps.append(CalculationStep(
            step_number=1,
            description="Calculate FMV (Fair Market Value)",
            formula=f"FMV = Purchase Price ÷ (1 - Discount Rate)",
            inputs={
                "purchase_price": str(discounted_price),
                "discount_rate": f"{self.discount_rate * 100}%",
                "divisor": str(self.divisor),
            },
            result=fmv
        ))
        
        return fmv, steps
    
    def calculate_cost_basis(
        self, 
        fmv: Decimal, 
        quantity: Decimal
    ) -> Tuple[Decimal, CalculationStep]:
        """
        Calculate cost basis from FMV and quantity.
        
        Args:
            fmv: Fair Market Value per share
            quantity: Number of shares
            
        Returns:
            Tuple of (cost_basis, calculation step)
        """
        cost_basis = (fmv * quantity).quantize(
            Decimal(10) ** -self.precision,
            rounding=ROUND_HALF_UP
        )
        
        step = CalculationStep(
            step_number=2,
            description="Calculate Cost Basis",
            formula="Cost Basis = FMV × Quantity",
            inputs={
                "fmv": str(fmv),
                "quantity": str(quantity),
            },
            result=cost_basis
        )
        
        return cost_basis, step
    
    def calculate_discount(
        self, 
        fmv: Decimal, 
        purchase_price: Decimal
    ) -> Tuple[Decimal, Decimal, CalculationStep]:
        """
        Calculate discount amount and percentage.
        
        Args:
            fmv: Fair Market Value per share
            purchase_price: Discounted price paid
            
        Returns:
            Tuple of (discount_amount, discount_percentage, calculation step)
        """
        discount_amount = (fmv - purchase_price).quantize(
            Decimal(10) ** -self.precision,
            rounding=ROUND_HALF_UP
        )
        
        discount_percentage = (discount_amount / fmv).quantize(
            Decimal("0.0001"),
            rounding=ROUND_HALF_UP
        )
        
        step = CalculationStep(
            step_number=3,
            description="Verify Discount (should be ~15%)",
            formula="Discount % = (FMV - Purchase Price) ÷ FMV",
            inputs={
                "fmv": str(fmv),
                "purchase_price": str(purchase_price),
                "discount_amount": str(discount_amount),
            },
            result=discount_percentage
        )
        
        return discount_amount, discount_percentage, step
    
    def process_purchase(
        self, 
        purchase: ESPPPurchase,
        validate: bool = True
    ) -> Tuple[Optional[CalculatedLot], List[CalculationStep], List[ValidationResult]]:
        """
        Process a single purchase and calculate all values.
        
        Args:
            purchase: The ESPP purchase to process
            validate: Whether to run validation checks
            
        Returns:
            Tuple of (calculated_lot, calculation_steps, validation_results)
            calculated_lot may be None if purchase price is 0 (archived entry)
        """
        all_steps = []
        validation_results = []
        
        # Check if this is an archived entry with no price
        # (archived table doesn't show prices, just quantities)
        if purchase.purchase_price <= 0:
            validation_results.append(ValidationResult(
                field="purchase_price",
                is_valid=False,
                message=f"Archived entry {purchase.acquisition_date}: price unavailable (qty={purchase.quantity})",
                severity="warning"
            ))
            return None, all_steps, validation_results
        
        # Validate input if requested
        if validate:
            validation_results = self.validator.validate_purchase(purchase)
            has_errors = any(
                not r.is_valid and r.severity == "error" 
                for r in validation_results
            )
            if has_errors:
                raise ValidationError(
                    "Input validation failed",
                    details="\n".join(r.message for r in validation_results if not r.is_valid)
                )
        
        # Check if FMV is already provided by EquatePlus
        if purchase.fmv_per_share and purchase.fmv_per_share > 0:
            # Use the FMV directly from EquatePlus!
            fmv = purchase.fmv_per_share
            all_steps.append(CalculationStep(
                step_number=1,
                description="FMV from EquatePlus (direct)",
                formula="FMV = Provided by EquatePlus",
                inputs={"equateplus_fmv": str(fmv)},
                result=fmv
            ))
        else:
            # Calculate FMV from price
            fmv, fmv_steps = self.calculate_fmv(purchase.purchase_price)
            all_steps.extend(fmv_steps)
        
        # Step 2: Calculate cost basis
        cost_basis, cost_step = self.calculate_cost_basis(fmv, purchase.quantity)
        all_steps.append(cost_step)
        
        # Step 3: Calculate and verify discount
        discount_amount, discount_pct, discount_step = self.calculate_discount(
            fmv, purchase.purchase_price
        )
        all_steps.append(discount_step)
        
        # Create calculated lot
        lot = CalculatedLot(
            acquisition_date=purchase.acquisition_date,
            quantity=purchase.quantity,
            purchase_price=purchase.purchase_price,
            fmv=fmv,
            cost_basis=cost_basis,
            discount_amount=discount_amount,
            discount_percentage=discount_pct
        )
        
        # Validate calculated lot
        if validate:
            lot_validation = self.validator.validate_calculated_lot(lot, purchase)
            validation_results.extend(lot_validation)
        
        return lot, all_steps, validation_results
    
    def process_all(
        self, 
        purchases: List[ESPPPurchase],
        validate: bool = True
    ) -> Tuple[List[CalculatedLot], dict, List[ValidationResult]]:
        """
        Process multiple purchases.
        
        Args:
            purchases: List of ESPP purchases to process
            validate: Whether to run validation checks
            
        Returns:
            Tuple of (calculated_lots, all_steps_by_date, all_validation_results)
        """
        all_lots = []
        all_steps = {}
        all_validations = []
        
        # First, validate all inputs together
        if validate:
            is_valid, batch_validations = self.validator.validate_all(purchases)
            all_validations.extend(batch_validations)
            
            if not is_valid:
                errors = [v for v in batch_validations if not v.is_valid and v.severity == "error"]
                raise ValidationError(
                    f"Batch validation failed with {len(errors)} error(s)",
                    details="\n".join(e.message for e in errors)
                )
        
        # Process each purchase
        for purchase in purchases:
            lot, steps, validations = self.process_purchase(purchase, validate=False)
            if lot is not None:  # Skip archived entries with no price
                all_lots.append(lot)
                all_steps[purchase.acquisition_date.isoformat()] = steps
            all_validations.extend(validations)
        
        return all_lots, all_steps, all_validations
    
    def format_step(self, step: CalculationStep) -> str:
        """Format a calculation step for display."""
        lines = [
            f"  Step {step.step_number}: {step.description}",
            f"          {step.formula}",
        ]
        
        for key, value in step.inputs.items():
            lines.append(f"          {key} = {value}")
        
        lines.append(f"          = {step.result}")
        
        return "\n".join(lines)
    
    def get_summary(self, lots: List[CalculatedLot]) -> dict:
        """
        Get summary statistics for a list of calculated lots.
        
        Args:
            lots: List of calculated lots
            
        Returns:
            Dictionary with summary statistics
        """
        if not lots:
            return {
                "total_quantity": Decimal("0"),
                "total_cost_basis": Decimal("0"),
                "average_fmv": Decimal("0"),
                "lot_count": 0,
            }
        
        total_quantity = sum(lot.quantity for lot in lots)
        total_cost_basis = sum(lot.cost_basis for lot in lots)
        weighted_fmv = total_cost_basis / total_quantity if total_quantity > 0 else Decimal("0")
        
        return {
            "total_quantity": total_quantity,
            "total_cost_basis": total_cost_basis,
            "average_fmv": weighted_fmv.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            "lot_count": len(lots),
            "earliest_date": min(lot.acquisition_date for lot in lots),
            "latest_date": max(lot.acquisition_date for lot in lots),
        }
