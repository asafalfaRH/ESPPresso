"""
Tests for FMV Calculator
========================

Tests the core calculation logic to ensure accuracy.
"""

import pytest
from decimal import Decimal
from datetime import date

from src.espp_tool.models import ESPPPurchase, CalculatedLot
from src.espp_tool.calculator import FMVCalculator
from src.espp_tool.exceptions import ValidationError, CalculationError


class TestFMVCalculator:
    """Test FMV calculation logic."""
    
    @pytest.fixture
    def calculator(self):
        """Create calculator with 15% discount."""
        return FMVCalculator(discount_rate=Decimal("0.15"))
    
    def test_fmv_calculation_basic(self, calculator):
        """Test basic FMV calculation."""
        discounted_price = Decimal("240.87")
        fmv, steps = calculator.calculate_fmv(discounted_price)
        
        # Expected: 240.87 / 0.85 = 283.376470588...
        expected_fmv = Decimal("283.3764705882352941176470588")
        
        # Allow small tolerance for decimal precision
        assert abs(fmv - expected_fmv) < Decimal("0.0001")
    
    def test_cost_basis_calculation(self, calculator):
        """Test cost basis calculation."""
        fmv = Decimal("283.376471")
        quantity = Decimal("0.1023")
        
        cost_basis, step = calculator.calculate_cost_basis(fmv, quantity)
        
        # Expected: 283.376471 * 0.1023 = 28.989...
        expected = fmv * quantity
        assert abs(cost_basis - expected) < Decimal("0.0001")
    
    def test_discount_verification(self, calculator):
        """Test that discount percentage is verified correctly."""
        fmv = Decimal("283.38")
        purchase_price = Decimal("240.87")
        
        discount_amount, discount_pct, step = calculator.calculate_discount(fmv, purchase_price)
        
        # Discount should be approximately 15%
        assert Decimal("0.14") < discount_pct < Decimal("0.16")
    
    def test_process_purchase_oct1_2025(self, calculator):
        """Test processing Oct 1, 2025 purchase (from user's real data)."""
        purchase = ESPPPurchase(
            acquisition_date=date(2025, 10, 1),
            purchase_price=Decimal("240.87"),
            quantity=Decimal("0.1023"),
        )
        
        lot, steps, validations = calculator.process_purchase(purchase)
        
        # Verify against user's expected values
        # User entered in IBKR: $28.988751
        assert abs(lot.cost_basis - Decimal("28.989")) < Decimal("0.01")
        assert lot.acquisition_date == date(2025, 10, 1)
        assert lot.quantity == Decimal("0.1023")
    
    def test_process_purchase_oct31_2025(self, calculator):
        """Test processing Oct 31, 2025 purchase (from user's real data)."""
        purchase = ESPPPurchase(
            acquisition_date=date(2025, 10, 31),
            purchase_price=Decimal("261.44"),
            quantity=Decimal("5.8977"),
        )
        
        lot, steps, validations = calculator.process_purchase(purchase)
        
        # Verify against user's expected values
        # User entered in IBKR: $1813.955589
        assert abs(lot.cost_basis - Decimal("1814.27")) < Decimal("0.5")
        assert lot.acquisition_date == date(2025, 10, 31)
        assert lot.quantity == Decimal("5.8977")
    
    def test_process_multiple_purchases(self, calculator):
        """Test processing multiple purchases."""
        purchases = [
            ESPPPurchase(
                acquisition_date=date(2025, 10, 1),
                purchase_price=Decimal("240.87"),
                quantity=Decimal("6.32241"),
            ),
            ESPPPurchase(
                acquisition_date=date(2025, 10, 31),
                purchase_price=Decimal("261.44"),
                quantity=Decimal("6.2861"),
            ),
        ]
        
        lots, steps_by_date, validations = calculator.process_all(purchases)
        
        assert len(lots) == 2
        assert lots[0].acquisition_date == date(2025, 10, 1)
        assert lots[1].acquisition_date == date(2025, 10, 31)
    
    def test_summary_statistics(self, calculator):
        """Test summary calculation."""
        lots = [
            CalculatedLot(
                acquisition_date=date(2025, 10, 1),
                quantity=Decimal("6.32241"),
                purchase_price=Decimal("240.87"),
                fmv=Decimal("283.38"),
                cost_basis=Decimal("1791.76"),
                discount_amount=Decimal("42.51"),
                discount_percentage=Decimal("0.15"),
            ),
            CalculatedLot(
                acquisition_date=date(2025, 10, 31),
                quantity=Decimal("6.2861"),
                purchase_price=Decimal("261.44"),
                fmv=Decimal("307.58"),
                cost_basis=Decimal("1933.53"),
                discount_amount=Decimal("46.14"),
                discount_percentage=Decimal("0.15"),
            ),
        ]
        
        summary = calculator.get_summary(lots)
        
        assert summary["lot_count"] == 2
        assert summary["total_quantity"] == Decimal("12.60851")
        assert abs(summary["total_cost_basis"] - Decimal("3725.29")) < Decimal("0.01")
    
    def test_invalid_discount_rate(self):
        """Test that invalid discount rate raises error."""
        with pytest.raises(CalculationError):
            FMVCalculator(discount_rate=Decimal("1.5"))  # 150% discount is invalid
    
    def test_negative_price_validation(self, calculator):
        """Test that negative price is rejected."""
        with pytest.raises(Exception):  # Pydantic validation error
            ESPPPurchase(
                acquisition_date=date(2025, 10, 1),
                purchase_price=Decimal("-100"),
                quantity=Decimal("1"),
            )


class TestESPPPurchaseModel:
    """Test ESPPPurchase data model."""
    
    def test_hebrew_date_parsing(self):
        """Test parsing Hebrew date format."""
        purchase = ESPPPurchase(
            acquisition_date="1 2025 אוקט",
            purchase_price="240.87",
            quantity="6.32241",
        )
        
        assert purchase.acquisition_date == date(2025, 10, 1)
    
    def test_currency_symbol_parsing(self):
        """Test parsing price with currency symbol."""
        purchase = ESPPPurchase(
            acquisition_date=date(2025, 10, 1),
            purchase_price="$240.87",
            quantity="6.32241",
        )
        
        assert purchase.purchase_price == Decimal("240.87")
    
    def test_total_cost_calculation(self):
        """Test total cost at discounted price."""
        purchase = ESPPPurchase(
            acquisition_date=date(2025, 10, 1),
            purchase_price=Decimal("240.87"),
            quantity=Decimal("6.32241"),
        )
        
        total = purchase.total_cost()
        expected = Decimal("240.87") * Decimal("6.32241")
        
        assert abs(total - expected) < Decimal("0.01")


class TestCalculatedLotModel:
    """Test CalculatedLot data model."""
    
    def test_to_ibkr_entry(self):
        """Test IBKR entry format."""
        lot = CalculatedLot(
            acquisition_date=date(2025, 10, 1),
            quantity=Decimal("0.1023"),
            purchase_price=Decimal("240.87"),
            fmv=Decimal("283.38"),
            cost_basis=Decimal("28.99"),
            discount_amount=Decimal("42.51"),
            discount_percentage=Decimal("0.15"),
        )
        
        ibkr_entry = lot.to_ibkr_entry()
        
        assert ibkr_entry["acquisition_date"] == "2025-10-01"
        assert ibkr_entry["quantity"] == 0.1023
        assert abs(ibkr_entry["total_cost"] - 28.99) < 0.01
        assert ibkr_entry["currency"] == "USD"
    
    def test_validation_on_construction(self):
        """Test that cost basis validation runs on construction."""
        # This should pass - valid data
        lot = CalculatedLot(
            acquisition_date=date(2025, 10, 1),
            quantity=Decimal("1"),
            purchase_price=Decimal("85"),
            fmv=Decimal("100"),
            cost_basis=Decimal("100"),  # 100 * 1 = 100 ✓
            discount_amount=Decimal("15"),  # 100 - 85 = 15 ✓
            discount_percentage=Decimal("0.15"),
        )
        
        assert lot.cost_basis == Decimal("100")
