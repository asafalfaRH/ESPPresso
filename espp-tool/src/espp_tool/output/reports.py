"""
Report Generator for ESPP Tool
==============================

Generates various report formats (JSON, CSV) for data persistence
and external use (e.g., importing into IBKR).
"""

import csv
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import List, Optional

from ..models import ESPPPurchase, CalculatedLot, SyncResult


class ReportGenerator:
    """
    Generates reports in various formats.
    
    Supported formats:
    - JSON: Complete data with all fields
    - CSV: Tabular format for import/export
    - IBKR: Format specifically for Interactive Brokers cost basis entry
    """
    
    def __init__(self, output_dir: str = "data"):
        """
        Initialize report generator.
        
        Args:
            output_dir: Directory for output files
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
    
    def _get_filename(self, prefix: str, extension: str) -> Path:
        """Generate filename with timestamp."""
        timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        return self.output_dir / f"{prefix}_{timestamp}.{extension}"
    
    def save_json(
        self, 
        result: SyncResult, 
        filename: Optional[str] = None
    ) -> Path:
        """
        Save sync result as JSON.
        
        Args:
            result: SyncResult to save
            filename: Optional custom filename
            
        Returns:
            Path to saved file
        """
        if filename:
            filepath = self.output_dir / filename
        else:
            filepath = self._get_filename("equateplus_sync", "json")
        
        result.save_to_file(str(filepath))
        return filepath
    
    def save_csv(
        self, 
        lots: List[CalculatedLot], 
        filename: Optional[str] = None
    ) -> Path:
        """
        Save calculated lots as CSV.
        
        Args:
            lots: List of CalculatedLot to save
            filename: Optional custom filename
            
        Returns:
            Path to saved file
        """
        if filename:
            filepath = self.output_dir / filename
        else:
            filepath = self._get_filename("calculated_lots", "csv")
        
        with open(filepath, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            # Header
            writer.writerow([
                "Acquisition Date",
                "Quantity",
                "Purchase Price (Discounted)",
                "FMV (per share)",
                "Total Cost Basis",
                "Discount Amount",
                "Discount Percentage",
            ])
            
            # Data rows
            for lot in lots:
                writer.writerow([
                    lot.acquisition_date.isoformat(),
                    float(lot.quantity),
                    float(lot.purchase_price),
                    float(lot.fmv),
                    float(lot.cost_basis),
                    float(lot.discount_amount),
                    f"{float(lot.discount_percentage) * 100:.2f}%",
                ])
            
            # Summary row
            total_quantity = sum(lot.quantity for lot in lots)
            total_cost_basis = sum(lot.cost_basis for lot in lots)
            writer.writerow([])
            writer.writerow([
                "TOTAL",
                float(total_quantity),
                "",
                "",
                float(total_cost_basis),
                "",
                "",
            ])
        
        return filepath
    
    def save_ibkr_format(
        self, 
        lots: List[CalculatedLot], 
        filename: Optional[str] = None
    ) -> Path:
        """
        Save in format suitable for IBKR cost basis entry.
        
        This format matches what you would enter in:
        Performance & Reports -> Tax Documents -> Cost Basis -> Position Transfer
        
        Args:
            lots: List of CalculatedLot to save
            filename: Optional custom filename
            
        Returns:
            Path to saved file
        """
        if filename:
            filepath = self.output_dir / filename
        else:
            filepath = self._get_filename("ibkr_cost_basis", "csv")
        
        with open(filepath, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            # Header matching IBKR format
            writer.writerow([
                "Symbol",
                "Acquisition Date",
                "Quantity",
                "Total Cost (USD)",
                "Currency",
                "Source",
            ])
            
            # Data rows
            for lot in lots:
                writer.writerow([
                    "IBM",
                    lot.acquisition_date.isoformat(),
                    float(lot.quantity),
                    float(lot.cost_basis),
                    "USD",
                    "EquatePlus ESPP",
                ])
        
        return filepath
    
    def save_tax_report(
        self, 
        lots: List[CalculatedLot],
        tax_rate: Decimal = Decimal("0.25"),
        filename: Optional[str] = None
    ) -> Path:
        """
        Generate tax calculation report.
        
        Note: This is for reference only. Always consult a tax professional.
        
        Args:
            lots: List of CalculatedLot
            tax_rate: Capital gains tax rate (default 25% for Israel)
            filename: Optional custom filename
            
        Returns:
            Path to saved file
        """
        if filename:
            filepath = self.output_dir / filename
        else:
            filepath = self._get_filename("tax_reference", "csv")
        
        with open(filepath, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            # Disclaimer
            writer.writerow(["=== TAX REFERENCE REPORT (CONSULT A TAX PROFESSIONAL) ==="])
            writer.writerow([])
            
            # Header
            writer.writerow([
                "Acquisition Date",
                "Quantity",
                "FMV (Cost Basis per share)",
                "Total Cost Basis",
                "Note",
            ])
            
            # Data rows
            for lot in lots:
                writer.writerow([
                    lot.acquisition_date.isoformat(),
                    float(lot.quantity),
                    float(lot.fmv),
                    float(lot.cost_basis),
                    "FMV used as cost basis (discount taxed in payroll)",
                ])
            
            # Summary
            total_cost_basis = sum(lot.cost_basis for lot in lots)
            total_quantity = sum(lot.quantity for lot in lots)
            
            writer.writerow([])
            writer.writerow(["SUMMARY"])
            writer.writerow(["Total Shares", float(total_quantity)])
            writer.writerow(["Total Cost Basis", float(total_cost_basis)])
            writer.writerow(["Tax Rate (Reference)", f"{float(tax_rate) * 100}%"])
            writer.writerow([])
            writer.writerow(["NOTE: The ESPP discount was already taxed in your payroll."])
            writer.writerow(["Capital gains tax is calculated on: Sell Price - FMV"])
        
        return filepath
    
    def save_comprehensive_report(
        self,
        purchases: List[ESPPPurchase],
        lots: List[CalculatedLot],
        filename: Optional[str] = None
    ) -> Path:
        """
        Save comprehensive report with all data including transacted quantities.
        
        Args:
            purchases: List of ESPPPurchase with transacted data
            lots: List of CalculatedLot with FMV calculations
            filename: Optional custom filename
            
        Returns:
            Path to saved file
        """
        if filename:
            filepath = self.output_dir / filename
        else:
            filepath = self._get_filename("comprehensive_report", "csv")
        
        with open(filepath, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            # Header
            writer.writerow([
                "Acquisition Date",
                "Purchase Price ($)",
                "Purchased Quantity",
                "Transacted Quantity",
                "Remaining Quantity",
                "FMV (per share)",
                "Total Cost Basis",
                "Status",
            ])
            
            # Create a lookup for calculated lots by date
            lots_by_date = {lot.acquisition_date: lot for lot in lots}
            
            # Data rows
            total_purchased = Decimal("0")
            total_transacted = Decimal("0")
            total_remaining = Decimal("0")
            total_cost_basis = Decimal("0")
            
            for purchase in purchases:
                lot = lots_by_date.get(purchase.acquisition_date)
                
                fmv = float(lot.fmv) if lot else ""
                cost_basis = float(lot.cost_basis) if lot else ""
                
                transacted = float(purchase.transacted_quantity) if purchase.transacted_quantity else ""
                remaining = float(purchase.remaining_quantity) if purchase.remaining_quantity is not None else ""
                
                writer.writerow([
                    purchase.acquisition_date.isoformat(),
                    float(purchase.purchase_price),
                    float(purchase.quantity),
                    transacted,
                    remaining,
                    fmv,
                    cost_basis,
                    purchase.status,
                ])
                
                total_purchased += purchase.quantity
                if purchase.transacted_quantity:
                    total_transacted += purchase.transacted_quantity
                if purchase.remaining_quantity is not None:
                    total_remaining += purchase.remaining_quantity
                if lot:
                    total_cost_basis += lot.cost_basis
            
            # Summary
            writer.writerow([])
            writer.writerow([
                "TOTAL",
                "",
                float(total_purchased),
                float(total_transacted) if total_transacted else "",
                float(total_remaining) if total_remaining else "",
                "",
                float(total_cost_basis),
                "",
            ])
        
        return filepath
    
    def generate_all_reports(
        self, 
        result: SyncResult
    ) -> dict:
        """
        Generate all report types.
        
        Args:
            result: SyncResult containing all data
            
        Returns:
            Dictionary of report type -> file path
        """
        reports = {}
        
        # JSON (complete data)
        reports["json"] = self.save_json(result)
        
        # CSV (calculated lots)
        if result.calculated_lots:
            reports["csv"] = self.save_csv(result.calculated_lots)
            reports["ibkr"] = self.save_ibkr_format(result.calculated_lots)
            reports["tax"] = self.save_tax_report(result.calculated_lots)
        
        # Comprehensive report with transacted data
        if result.purchases and result.calculated_lots:
            reports["comprehensive"] = self.save_comprehensive_report(
                result.purchases, 
                result.calculated_lots
            )
        
        return reports
