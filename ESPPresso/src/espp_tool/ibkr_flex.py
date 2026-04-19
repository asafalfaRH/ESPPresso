"""
IBKR Flex Web Service API Client
================================

Uses IBKR's Flex Web Service to fetch reports (Activity, Positions, Cost Basis)
without browser automation. This is the recommended approach for automated data extraction.

Setup:
1. Login to IBKR Client Portal
2. Go to: Performance & Reports → Flex Queries → Configure Flex Web Service
3. Enable the service and generate a token
4. Create a Flex Query template that includes cost basis fields
5. Note the Query ID

Usage:
    from ibkr_flex import IBKRFlexClient
    
    client = IBKRFlexClient(token="your_token")
    report = await client.fetch_report(query_id="your_query_id")
"""

import asyncio
import aiohttp
import xml.etree.ElementTree as ET
from datetime import date, datetime
from decimal import Decimal
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, field


@dataclass
class FlexLot:
    """Represents a lot from IBKR Flex report."""
    symbol: str
    acquisition_date: date
    quantity: Decimal
    cost_basis: Decimal
    cost_per_share: Decimal
    currency: str = "USD"
    trade_date: Optional[date] = None
    
    @classmethod
    def _parse_date(cls, date_str: str) -> Optional[date]:
        """Parse a date string in various IBKR formats."""
        if not date_str or not date_str.strip():
            return None
        for fmt in ['%Y%m%d', '%Y-%m-%d']:
            try:
                return datetime.strptime(date_str.split(';')[0].split(' ')[0], fmt).date()
            except ValueError:
                continue
        return None
    
    @classmethod
    def from_xml(cls, element: ET.Element) -> Optional['FlexLot']:
        """Parse from XML element. Returns None for summary rows (no acquisition date)."""
        # Try multiple possible date field names
        acq_date = None
        for date_field in ['dateAcquired', 'openDateTime', 'acquiredDate', 'acquisitionDate', 'openDate', 'reportDate']:
            acq_date = cls._parse_date(element.get(date_field, ''))
            if acq_date:
                break
        
        if not acq_date:
            return None
        
        trade_date = cls._parse_date(element.get('tradeDate', ''))
        
        cost_basis_str = (element.get('costBasis') or element.get('costBasisMoney') or 
                          element.get('cost') or '0')
        cost_basis = abs(Decimal(cost_basis_str))
        
        cost_per_share_str = element.get('costBasisPerShare') or element.get('costBasisPrice') or '0'
        cost_per_share = Decimal(cost_per_share_str)
        
        quantity_str = element.get('quantity') or element.get('position') or '0'
        quantity = abs(Decimal(quantity_str))
        
        if cost_per_share == 0 and quantity > 0 and cost_basis > 0:
            cost_per_share = cost_basis / quantity
        
        return cls(
            symbol=element.get('symbol', ''),
            acquisition_date=acq_date,
            quantity=quantity,
            cost_basis=cost_basis,
            cost_per_share=cost_per_share,
            currency=element.get('currency', 'USD'),
            trade_date=trade_date,
        )


@dataclass
class FlexTransferLot:
    """Represents an individual lot within a transfer from IBKR Flex report."""
    symbol: str
    transfer_date: date
    quantity: Decimal
    acquisition_date: Optional[date] = None
    cost_basis: Optional[Decimal] = None
    cost_per_share: Optional[Decimal] = None
    
    @classmethod
    def from_xml(cls, element: ET.Element) -> 'FlexTransferLot':
        """Parse from TransferLot XML element."""
        quantity = Decimal(element.get('quantity', '0'))
        transfer_date_str = element.get('date', '')
        
        transfer_date = datetime.strptime(transfer_date_str, '%Y%m%d').date() if transfer_date_str else date.today()
        
        return cls(
            symbol=element.get('symbol', ''),
            transfer_date=transfer_date,
            quantity=abs(quantity),
        )


@dataclass
class FlexTransfer:
    """Represents a position transfer from IBKR Flex report."""
    symbol: str
    transfer_date: date
    quantity: Decimal
    position_amount: Decimal  # Total cost basis
    cost_per_share: Decimal
    description: str
    direction: str  # IN or OUT
    isin: str = ""
    
    lots: 'List[FlexTransferLot]' = field(default_factory=list)  # Individual lots within this transfer
    @classmethod
    def from_xml(cls, element: ET.Element) -> 'FlexTransfer':
        """Parse from Transfer XML element."""
        quantity = Decimal(element.get('quantity', '0'))
        position_amount = Decimal(element.get('positionAmount', '0'))
        
        # Calculate cost per share
        cost_per_share = Decimal('0')
        if quantity != 0:
            cost_per_share = abs(position_amount / quantity)
        
        return cls(
            symbol=element.get('symbol', ''),
            transfer_date=datetime.strptime(element.get('date', ''), '%Y%m%d').date(),
            quantity=abs(quantity),  # Always positive
            position_amount=abs(position_amount),  # Always positive
            cost_per_share=cost_per_share,
            description=element.get('description', ''),
            direction=element.get('direction', ''),
            isin=element.get('isin', ''),
            lots=[],
        )


def enrich_transfers_with_sell_lots(
    transfers: List[FlexTransfer],
    sell_lots: List[FlexLot],
    quantity_tolerance: Decimal = Decimal("0.001"),
    max_days_after: int = 30,
) -> List[FlexLot]:
    """
    Cross-reference Transfer/TransferLot data with sell-trade Lot data to attach
    acquisition dates and cost bases to each TransferLot.

    Returns the list of sell_lots that were NOT matched to any transfer (orphans).
    """
    from datetime import timedelta

    available = list(sell_lots)

    for transfer in sorted(transfers, key=lambda t: t.transfer_date):
        t_date = transfer.transfer_date
        window_end = t_date + timedelta(days=max_days_after)

        candidates = [
            lot for lot in available
            if lot.trade_date is not None
            and t_date <= lot.trade_date <= window_end
        ]

        for tl in transfer.lots:
            # Try exact quantity match first
            best = None
            best_day_diff = max_days_after + 1
            for sl in candidates:
                if abs(sl.quantity - tl.quantity) < quantity_tolerance:
                    day_diff = (sl.trade_date - t_date).days if sl.trade_date else max_days_after + 1
                    if day_diff < best_day_diff:
                        best = sl
                        best_day_diff = day_diff

            if best is not None:
                tl.acquisition_date = best.acquisition_date
                tl.cost_basis = best.cost_basis
                if best.quantity > 0:
                    tl.cost_per_share = best.cost_basis / best.quantity
                candidates.remove(best)
                available.remove(best)
                continue

            # Fallback: combine multiple sell lots whose openDateTime matches and
            # whose quantities sum to the TransferLot quantity (e.g. 9 = 1 + 8).
            # To avoid matching lots from a different transfer's sell, restrict
            # to the nearest trade_date first, then widen if no match found.
            trade_dates_seen = sorted(set(
                sl.trade_date for sl in candidates if sl.trade_date is not None
            ))
            matched_fallback = False
            for td in trade_dates_seen:
                td_candidates = [sl for sl in candidates if sl.trade_date == td]
                by_acq: Dict[date, List[FlexLot]] = {}
                for sl in td_candidates:
                    by_acq.setdefault(sl.acquisition_date, []).append(sl)

                for acq_date, group in by_acq.items():
                    group_qty = sum(s.quantity for s in group)
                    if abs(group_qty - tl.quantity) < quantity_tolerance:
                        tl.acquisition_date = acq_date
                        tl.cost_basis = sum(s.cost_basis for s in group)
                        if group_qty > 0:
                            tl.cost_per_share = tl.cost_basis / group_qty
                        for s in group:
                            candidates.remove(s)
                            available.remove(s)
                        matched_fallback = True
                        break
                if matched_fallback:
                    break

        # For any TransferLot still without an acquisition date, default to transfer date
        for tl in transfer.lots:
            if tl.acquisition_date is None:
                tl.acquisition_date = transfer.transfer_date

    return available


class IBKRFlexClient:
    """
    Client for IBKR Flex Web Service API.
    
    Documentation: https://www.interactivebrokers.com/en/software/am/am/reports/flex_web_service_version_3.htm
    """
    
    BASE_URL = "https://gdcdyn.interactivebrokers.com/Universal/servlet/FlexStatementService"
    
    def __init__(self, token: str, version: int = 3):
        """
        Initialize Flex client.
        
        Args:
            token: Flex Web Service token from IBKR portal
            version: API version (default 3)
        """
        self.token = token
        self.version = version
        self.warnings: List[str] = []
    
    async def request_report(
        self,
        query_id: str,
        from_date: Optional[date] = None,
        to_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        """
        Request a Flex report to be generated.
        
        Args:
            query_id: ID of the saved Flex Query template
            from_date: Optional start date override
            to_date: Optional end date override
            
        Returns:
            Dict with ReferenceCode and URL for fetching results
        """
        params = {
            "t": self.token,
            "q": query_id,
            "v": str(self.version),
        }
        
        if from_date:
            params["fd"] = from_date.strftime("%Y%m%d")
        if to_date:
            params["td"] = to_date.strftime("%Y%m%d")
        
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{self.BASE_URL}.SendRequest",
                params=params,
                headers={"User-Agent": "ESPP-Tool/1.0"}
            ) as response:
                text = await response.text()
                
                # Debug: print raw response
                print(f"   Raw response ({len(text)} chars):")
                print(f"   {text[:500]}...")
                
                # Parse XML response
                try:
                    root = ET.fromstring(text)
                except ET.ParseError as e:
                    # Try to handle HTML error pages
                    if '<html' in text.lower():
                        self.warnings.append(f"Received HTML instead of XML")
                        return {"success": False, "error_message": "Received HTML error page"}
                    raise
                status = root.find('.//Status')
                
                if status is not None and status.text == 'Success':
                    reference_code = root.find('.//ReferenceCode')
                    url = root.find('.//Url')
                    
                    return {
                        "success": True,
                        "reference_code": reference_code.text if reference_code is not None else None,
                        "url": url.text if url is not None else None,
                    }
                else:
                    error_code = root.find('.//ErrorCode')
                    error_message = root.find('.//ErrorMessage')
                    
                    return {
                        "success": False,
                        "error_code": error_code.text if error_code is not None else None,
                        "error_message": error_message.text if error_message is not None else None,
                    }
    
    async def fetch_report(
        self,
        reference_code: str,
        url: str,
        max_attempts: int = 20,
        wait_seconds: int = 3,
    ) -> Optional[str]:
        """
        Fetch the generated report.
        
        Args:
            reference_code: Reference code from request_report
            url: URL from request_report
            max_attempts: Maximum number of fetch attempts
            wait_seconds: Seconds to wait between attempts
            
        Returns:
            XML report content or None if failed
        """
        fetch_url = f"{url}?t={self.token}&q={reference_code}&v={self.version}"
        
        async with aiohttp.ClientSession() as session:
            for attempt in range(max_attempts):
                async with session.get(
                    fetch_url,
                    headers={"User-Agent": "ESPP-Tool/1.0"}
                ) as response:
                    text = await response.text()
                    
                    # Check if report is ready (actual data, not error response)
                    # Must check for actual content, not just tag prefix
                    if ('<FlexStatements>' in text or '<OpenPositions>' in text or 
                        '<Transfers>' in text or '<Trades>' in text or
                        ('queryName=' in text and '<FlexStatement ' in text)):
                        return text
                    
                    # Check for errors / in-progress status
                    if '<ErrorCode>' in text:
                        root = ET.fromstring(text)
                        error_code = root.find('.//ErrorCode')
                        error_msg = root.find('.//ErrorMessage')
                        
                        code = error_code.text if error_code is not None else "?"
                        msg = error_msg.text if error_msg is not None else "Unknown"
                        
                        # 1019 = "Statement generation in progress" - just wait
                        if code == "1019":
                            self.warnings.append(f"⏳ IBKR generating report... (attempt {attempt + 1}/{max_attempts})")
                        else:
                            self.warnings.append(f"Fetch error {code}: {msg}")
                    else:
                        self.warnings.append(f"Report not ready, attempt {attempt + 1}/{max_attempts}")
                
                await asyncio.sleep(wait_seconds)
        
        return None
    
    async def get_report(
        self,
        query_id: str,
        from_date: Optional[date] = None,
        to_date: Optional[date] = None,
    ) -> Optional[str]:
        """
        Request and fetch a complete report.
        
        Args:
            query_id: Flex Query ID
            from_date: Optional start date
            to_date: Optional end date
            
        Returns:
            XML report content or None if failed
        """
        # Request report
        result = await self.request_report(query_id, from_date, to_date)
        
        if not result.get("success"):
            self.warnings.append(f"Request failed: {result.get('error_message')}")
            return None
        
        # Fetch report
        return await self.fetch_report(
            result["reference_code"],
            result["url"]
        )
    
    def parse_lots(self, xml_content: str, symbol: str = "IBM") -> List[FlexLot]:
        """
        Parse lots from Flex report XML.
        
        Args:
            xml_content: XML report content
            symbol: Stock symbol to filter (default IBM)
            
        Returns:
            List of FlexLot objects
        """
        lots = []
        
        try:
            root = ET.fromstring(xml_content)
            
            # Find lot elements (various possible paths)
            lot_paths = [
                './/OpenPosition',
                './/Lot',
                './/Trade',
                './/ChangeInPositionValue',
                './/Transfer',      # Transfer history (shares moved in/out)
                './/TransferLot',   # Individual lots within transfers
            ]
            
            # Debug: show what elements exist
            all_tags = set()
            for elem in root.iter():
                all_tags.add(elem.tag)
            self.warnings.append(f"DEBUG: XML contains these element types: {sorted(all_tags)}")
            
            found_any = False
            for path in lot_paths:
                elements = root.findall(path)
                if elements:
                    self.warnings.append(f"DEBUG: Found {len(elements)} elements at path {path}")
                    # Show first element's attributes
                    if elements:
                        first = elements[0]
                        self.warnings.append(f"DEBUG: First {path} element attributes: {list(first.attrib.keys())}")
                        # Show IBM-specific if exists
                        for el in elements:
                            if el.get('symbol', '').upper() == symbol.upper():
                                self.warnings.append(f"DEBUG: IBM element found with attrs: {dict(el.attrib)}")
                                found_any = True
                                break
                
                for element in elements:
                    if element.get('symbol', '').upper() == symbol.upper():
                        try:
                            lot = FlexLot.from_xml(element)
                            if lot is not None:  # Skip summary rows (no acquisition date)
                                lots.append(lot)
                        except Exception as e:
                            self.warnings.append(f"Error parsing lot: {e}")
            
            if not found_any:
                self.warnings.append(f"DEBUG: No {symbol} elements found in any lot path")
        
        except ET.ParseError as e:
            self.warnings.append(f"XML parse error: {e}")
        
        return lots
    
    def parse_open_positions(self, xml_content: str, symbol: str = "IBM") -> List[FlexLot]:
        """
        Parse ONLY current open positions from Flex report XML.
        
        This returns what you actually HOLD right now, not historical/sold lots.
        Use this for Portfolio Summary (current holdings).
        Use parse_lots() for historical cost basis validation.
        
        Args:
            xml_content: XML report content
            symbol: Stock symbol to filter (default IBM)
            
        Returns:
            List of FlexLot objects representing current holdings
        """
        positions = []
        
        try:
            root = ET.fromstring(xml_content)
            
            # Only look at OpenPosition elements - these are current holdings
            for element in root.findall('.//OpenPosition'):
                if element.get('symbol', '').upper() == symbol.upper():
                    try:
                        # Check if this is actual position data (has quantity > 0)
                        qty_str = element.get('quantity') or element.get('position') or '0'
                        qty = abs(Decimal(qty_str))
                        
                        if qty > 0:
                            lot = FlexLot.from_xml(element)
                            if lot is not None:
                                positions.append(lot)
                    except Exception as e:
                        self.warnings.append(f"Error parsing open position: {e}")
        
        except ET.ParseError as e:
            self.warnings.append(f"XML parse error: {e}")
        
        return positions

    def parse_transfers(self, xml_content: str, symbol: str = "IBM", direction: str = "IN") -> List[FlexTransfer]:
        """
        Parse transfers from Flex report XML.
        
        Args:
            xml_content: XML report content
            symbol: Stock symbol to filter (default IBM)
            direction: Transfer direction to filter (IN or OUT, default IN)
            
        Returns:
            List of FlexTransfer objects
        """
        transfers = []
        
        try:
            root = ET.fromstring(xml_content)
            
            for element in root.findall('.//Transfer'):
                elem_symbol = element.get('symbol', '').upper()
                elem_direction = element.get('direction', '').upper()
                
                # Filter by symbol and direction
                if elem_symbol == symbol.upper() and elem_direction == direction.upper():
                    try:
                        transfer = FlexTransfer.from_xml(element)
                        if transfer.quantity > 0:  # Skip zero-quantity transfers
                            transfers.append(transfer)
                    except Exception as e:
                        self.warnings.append(f"Error parsing transfer: {e}")
        
        except ET.ParseError as e:
            self.warnings.append(f"XML parse error: {e}")
        
        # Sort by date
        transfers.sort(key=lambda t: t.transfer_date)
        
        return transfers
    def parse_transfers_with_lots(self, xml_content: str, symbol: str = "IBM", direction: str = "IN") -> List[FlexTransfer]:
        """
        Parse transfers from Flex report XML, including individual lots.
        
        This method parses both Transfer (summary) and TransferLot (individual lots) elements,
        grouping lots under their parent transfer by date.
        
        Args:
            xml_content: XML report content
            symbol: Stock symbol to filter (default IBM)
            direction: Transfer direction to filter (IN or OUT, default IN)
            
        Returns:
            List of FlexTransfer objects with their lots populated
        """
        transfers_by_date = {}  # date -> FlexTransfer
        
        try:
            root = ET.fromstring(xml_content)
            
            # First, parse Transfer elements (summaries)
            for element in root.findall('.//Transfer'):
                elem_symbol = element.get('symbol', '').upper()
                elem_direction = element.get('direction', '').upper()
                
                if elem_symbol == symbol.upper() and elem_direction == direction.upper():
                    try:
                        transfer = FlexTransfer.from_xml(element)
                        if transfer.quantity > 0:
                            transfers_by_date[transfer.transfer_date] = transfer
                    except Exception as e:
                        self.warnings.append(f"Error parsing transfer: {e}")
            
            # Then, parse TransferLot elements (individual lots)
            for element in root.findall('.//TransferLot'):
                elem_symbol = element.get('symbol', '').upper()
                elem_direction = element.get('direction', '').upper()
                
                if elem_symbol == symbol.upper() and elem_direction == direction.upper():
                    try:
                        lot = FlexTransferLot.from_xml(element)
                        if lot.quantity > 0:
                            # Find parent transfer by date
                            if lot.transfer_date in transfers_by_date:
                                transfers_by_date[lot.transfer_date].lots.append(lot)
                            else:
                                # Create a transfer if it doesn't exist
                                transfer = FlexTransfer(
                                    symbol=element.get('symbol', ''),
                                    transfer_date=lot.transfer_date,
                                    quantity=lot.quantity,
                                    position_amount=Decimal('0'),
                                    cost_per_share=Decimal('0'),
                                    description=element.get('description', ''),
                                    direction=elem_direction,
                                    isin=element.get('isin', ''),
                                    lots=[lot],
                                )
                                transfers_by_date[lot.transfer_date] = transfer
                    except Exception as e:
                        self.warnings.append(f"Error parsing transfer lot: {e}")
        
        except ET.ParseError as e:
            self.warnings.append(f"XML parse error: {e}")
        
        # Convert to list and sort by date
        transfers = list(transfers_by_date.values())
        transfers.sort(key=lambda t: t.transfer_date)
        
        return transfers



async def setup_flex_service_instructions():
    """Print instructions for setting up IBKR Flex Web Service."""
    print("""
╔══════════════════════════════════════════════════════════════════════════════╗
║                    IBKR Flex Web Service Setup                               ║
╚══════════════════════════════════════════════════════════════════════════════╝

To use the automated IBKR data extraction, you need to set up the Flex Web Service:

1. LOGIN to IBKR Client Portal
   https://portal.interactivebrokers.com

2. NAVIGATE to Flex Queries
   Performance & Reports → Flex Queries

3. CREATE a Flex Query template (if not exists)
   - Click "Create" or "+"
   - Name: "Cost Basis Report" (or similar)
   - Include fields: Symbol, Quantity, Cost Basis, Date Acquired, Currency
   - Save and note the Query ID

4. ENABLE Flex Web Service
   - Go to: Flex Queries → Configure Flex Web Service (gear icon)
   - Toggle "Enable" to ON
   - Set token expiration (recommend: 1 year)
   - Optionally restrict by IP
   - Click "Generate Token"
   - COPY the token (it won't be shown again!)

5. SAVE Configuration
   Create a file: config/ibkr_flex.yaml
   
   flex_token: "your_token_here"
   query_id: "your_query_id"
   account_id: "UXXXXXXXX"

6. RUN the tool
   espp ibkr-validate --flex

Need help? See IBKR documentation:
https://www.interactivebrokers.com/en/software/am/am/reports/flex_web_service_version_3.htm
""")


async def test_flex_api():
    """Test the Flex API with saved config."""
    import yaml
    from pathlib import Path
    
    config_path = Path(__file__).parent.parent.parent / "config" / "ibkr_flex.yaml"
    
    if not config_path.exists():
        print(f"❌ Config not found: {config_path}")
        return
    
    with open(config_path) as f:
        config = yaml.safe_load(f)
    
    print("=" * 60)
    print("IBKR Flex API Test")
    print("=" * 60)
    print(f"Token: {config['flex_token'][:10]}...")
    print(f"Query ID: {config['query_id']}")
    print(f"Account: {config['account_id']}")
    print()
    
    client = IBKRFlexClient(token=config['flex_token'])
    
    print("📤 Requesting report...")
    result = await client.request_report(config['query_id'])
    
    if not result.get('success'):
        print(f"❌ Request failed: {result.get('error_message')}")
        print(f"   Error code: {result.get('error_code')}")
        return
    
    print(f"✅ Request successful!")
    print(f"   Reference code: {result['reference_code']}")
    
    print("\n📥 Fetching report (may take a few seconds)...")
    xml_content = await client.fetch_report(result['reference_code'], result['url'])
    
    if not xml_content:
        print("❌ Failed to fetch report")
        for w in client.warnings:
            print(f"   ⚠️ {w}")
        return
    
    print(f"✅ Report received! ({len(xml_content)} bytes)")
    
    # Parse for IBM transfers (incoming)
    transfers = client.parse_transfers(xml_content, symbol="IBM", direction="IN")
    
    print(f"\n📊 Found {len(transfers)} IBM incoming transfers:")
    print("=" * 80)
    print(f"{'Date':<12} {'Qty':>6} {'Cost Basis':>14} {'Per Share':>12}")
    print("-" * 80)
    
    total_qty = Decimal('0')
    total_cost = Decimal('0')
    
    for t in transfers:
        print(f"{t.transfer_date}  {t.quantity:>6}  ${t.position_amount:>12,.2f}  ${t.cost_per_share:>10,.2f}")
        total_qty += t.quantity
        total_cost += t.position_amount
    
    print("-" * 80)
    avg_cost = total_cost / total_qty if total_qty > 0 else Decimal('0')
    print(f"{'TOTAL':<12} {total_qty:>6}  ${total_cost:>12,.2f}  ${avg_cost:>10,.2f}")
    print("=" * 80)
    
    # Save raw XML for debugging
    debug_path = Path(__file__).parent.parent.parent.parent / "output" / "flex_response.xml"
    debug_path.parent.mkdir(exist_ok=True)
    with open(debug_path, 'w') as f:
        f.write(xml_content)
    print(f"\n💾 Raw XML saved to: {debug_path}")
    
    if client.warnings:
        print("\n⚠️ Warnings:")
        for w in client.warnings:
            print(f"   {w}")


async def validate_vs_equateplus():
    """Validate IBKR transfers against EquatePlus calculated cost basis."""
    import yaml
    import csv
    from pathlib import Path
    
    config_path = Path(__file__).parent.parent.parent / "config" / "ibkr_flex.yaml"
    equateplus_path = Path(__file__).parent.parent.parent / "data" / "ibkr_cost_basis_2026-01-16_000304.csv"
    comprehensive_path = Path(__file__).parent.parent.parent / "data" / "comprehensive_report_2026-01-15_230430.csv"
    
    if not config_path.exists():
        print(f"❌ Config not found: {config_path}")
        return
    
    if not equateplus_path.exists():
        print(f"❌ EquatePlus data not found: {equateplus_path}")
        return
    
    # Load EquatePlus data with purchase prices for FMV calculation
    equate_lots = []
    with open(equateplus_path, newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            equate_lots.append({
                'date': datetime.strptime(row['Acquisition Date'], '%Y-%m-%d').date(),
                'quantity': Decimal(row['Quantity']),
                'cost': Decimal(row['Total Cost (USD)']),
            })
    
    # Load comprehensive report for purchase prices
    purchase_prices = {}
    if comprehensive_path.exists():
        with open(comprehensive_path, newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row['Acquisition Date'] and row['Acquisition Date'] != 'TOTAL':
                    try:
                        acq_date = datetime.strptime(row['Acquisition Date'], '%Y-%m-%d').date()
                        purchase_prices[acq_date] = {
                            'purchase_price': Decimal(row['Purchase Price ($)']),
                            'fmv': Decimal(row['FMV (per share)']),
                            'quantity': Decimal(row['Purchased Quantity']),
                        }
                    except:
                        pass
    
    # Enrich equate_lots with FMV data
    for lot in equate_lots:
        if lot['date'] in purchase_prices:
            lot['purchase_price'] = purchase_prices[lot['date']]['purchase_price']
            lot['fmv_per_share'] = purchase_prices[lot['date']]['fmv']
        else:
            # Calculate FMV from cost/qty
            lot['fmv_per_share'] = lot['cost'] / lot['quantity'] if lot['quantity'] > 0 else Decimal('0')
            lot['purchase_price'] = lot['fmv_per_share'] * Decimal('0.85')
    
    # Sort by date
    equate_lots.sort(key=lambda x: x['date'])
    
    # Load IBKR data
    with open(config_path) as f:
        config = yaml.safe_load(f)
    
    client = IBKRFlexClient(token=config['flex_token'])
    
    print("=" * 90)
    print("IBKR vs EquatePlus Cost Basis Validation")
    print("=" * 90)
    
    print("\n📤 Fetching IBKR transfers...")
    xml_content = await client.get_report(config['query_id'])
    
    if not xml_content:
        print("❌ Failed to fetch IBKR report")
        return
    
    transfers = client.parse_transfers(xml_content, symbol="IBM", direction="IN")
    
    print(f"✅ Got {len(transfers)} IBKR transfers and {len(equate_lots)} EquatePlus lots\n")
    
    # Summary comparison
    ibkr_total_qty = sum(t.quantity for t in transfers)
    ibkr_total_cost = sum(t.position_amount for t in transfers)
    
    equate_total_qty = sum(l['quantity'] for l in equate_lots)
    equate_total_cost = sum(l['cost'] for l in equate_lots)
    
    print("📊 SUMMARY COMPARISON")
    print("-" * 90)
    print(f"{'Source':<20} {'Total Qty':>12} {'Total Cost':>16} {'Avg Cost/Share':>16}")
    print("-" * 90)
    print(f"{'IBKR Transfers':<20} {ibkr_total_qty:>12.2f} ${ibkr_total_cost:>14,.2f} ${ibkr_total_cost/ibkr_total_qty:>14,.2f}")
    print(f"{'EquatePlus Calc':<20} {equate_total_qty:>12.5f} ${equate_total_cost:>14,.2f} ${equate_total_cost/equate_total_qty:>14,.2f}")
    print("-" * 90)
    
    qty_diff = ibkr_total_qty - equate_total_qty
    cost_diff = ibkr_total_cost - equate_total_cost
    
    print(f"{'DIFFERENCE':<20} {qty_diff:>12.5f} ${cost_diff:>14,.2f}")
    print()
    
    # Detailed lot-level validation for each transfer
    print("\n" + "=" * 90)
    print("📋 DETAILED LOT-LEVEL VALIDATION")
    print("=" * 90)
    print("\nFor each IBKR transfer, showing possible EquatePlus lots and expected FMV:")
    
    # Map transfers to likely EquatePlus lots based on timing
    # Transfers usually happen within ~2 months of acquisition
    from datetime import timedelta
    
    for transfer in transfers:
        if transfer.transfer_date.year < 2025:
            continue
            
        print(f"\n{'─' * 90}")
        print(f"📦 TRANSFER: {transfer.transfer_date}")
        print(f"{'─' * 90}")
        print(f"   IBKR Quantity:    {transfer.quantity} shares")
        print(f"   IBKR Cost Basis:  ${transfer.position_amount:,.2f}")
        print(f"   IBKR Per Share:   ${transfer.cost_per_share:,.2f}")
        
        # Find EquatePlus lots that could be in this transfer
        # Look for lots acquired within 60 days before the transfer
        possible_lots = []
        for lot in equate_lots:
            days_diff = (transfer.transfer_date - lot['date']).days
            if 0 <= days_diff <= 60:  # Acquired within 60 days before transfer
                possible_lots.append(lot)
        
        if possible_lots:
            print(f"\n   📊 POSSIBLE ACQUISITION LOTS ({len(possible_lots)} found):")
            print(f"   {'─' * 80}")
            print(f"   {'Acq Date':<12} {'Qty':>10} {'Purchase $':>12} {'FMV/Share':>12} {'Total FMV':>14}")
            print(f"   {'─' * 80}")
            
            for lot in possible_lots:
                total_fmv = lot['quantity'] * lot['fmv_per_share']
                print(f"   {lot['date']}  {lot['quantity']:>10.5f} ${lot.get('purchase_price', Decimal('0')):>10.2f} ${lot['fmv_per_share']:>10.2f} ${total_fmv:>12.2f}")
            
            print(f"   {'─' * 80}")
            
            # Show FMV validation for each possible lot
            print(f"\n   🔍 FMV VALIDATION:")
            for lot in possible_lots:
                fmv_diff = transfer.cost_per_share - lot['fmv_per_share']
                fmv_diff_pct = (fmv_diff / lot['fmv_per_share']) * 100 if lot['fmv_per_share'] > 0 else Decimal('0')
                
                if abs(fmv_diff) < Decimal('3'):
                    status = "✅ MATCH"
                elif abs(fmv_diff) < Decimal('10'):
                    status = "⚠️ CLOSE"
                else:
                    status = "❌ DIFF"
                
                print(f"   {status} Acq {lot['date']}: IBKR ${transfer.cost_per_share:.2f} vs FMV ${lot['fmv_per_share']:.2f} (diff: ${fmv_diff:+.2f}, {fmv_diff_pct:+.1f}%)")
        else:
            print(f"\n   ⚠️ No matching EquatePlus lots found within 60 days before transfer")
    
    print(f"\n{'═' * 90}")
    
    # Summary reference table with all details needed for IBKR
    print("\n📖 REFERENCE: ALL EQUATEPLUS LOTS - USE THIS FOR IBKR VALIDATION")
    print("=" * 100)
    print(f"{'Acquisition Date':<16} {'Quantity':>12} {'FMV/Share':>14} {'TOTAL COST':>16}")
    print("=" * 100)
    
    grand_total_qty = Decimal('0')
    grand_total_cost = Decimal('0')
    
    for lot in equate_lots:
        total_cost = lot['quantity'] * lot['fmv_per_share']
        grand_total_qty += lot['quantity']
        grand_total_cost += total_cost
        print(f"{lot['date']}        {lot['quantity']:>12.5f}   ${lot['fmv_per_share']:>12.2f}   ${total_cost:>14,.2f}")
    
    print("-" * 100)
    avg_fmv = grand_total_cost / grand_total_qty if grand_total_qty > 0 else Decimal('0')
    print(f"{'TOTAL':<16} {grand_total_qty:>12.5f}   ${avg_fmv:>12.2f}   ${grand_total_cost:>14,.2f}")
    print("=" * 100)
    
    print("\n💡 HOW TO USE:")
    print("   In IBKR Position Transfer → Cost Basis, for each lot:")
    print("   1. Find the Acquisition Date")
    print("   2. Verify Quantity matches")
    print("   3. Verify Total Cost matches the TOTAL COST column above")
    print("=" * 100)
    
    print("=" * 90)


if __name__ == "__main__":
    import sys
    if "--test" in sys.argv:
        asyncio.run(test_flex_api())
    elif "--validate" in sys.argv:
        asyncio.run(validate_vs_equateplus())
    else:
        asyncio.run(setup_flex_service_instructions())
