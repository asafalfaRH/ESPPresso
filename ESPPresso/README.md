# ☕ ESPPresso - ESPP Tool & Espresso

**Your daily dose of IBM ESPP cost basis management!**

Calculate Fair Market Value (FMV) for IBM ESPP shares and update IBKR cost basis.

![GUI Screenshot](docs/gui-preview.png)

> 🔴 **For Red Hat Users** | Build & Design by Asaf Alfandary
> 
> Contribute: [gitlab.cee.redhat.com/aalfanda/ESPPresso](https://gitlab.cee.redhat.com/aalfanda/ESPPresso)

## 🎯 What This Tool Does

When you transfer ESPP shares from Computershare to Interactive Brokers (IBKR), the cost basis is often wrong. This tool:

1. **Extracts** your ESPP purchase history from EquatePlus
2. **Calculates** the correct FMV-based cost basis
3. **Guides you** through updating IBKR with the correct values

## 📋 Prerequisites

Before using this tool, you need:

| Requirement | Why |
|-------------|-----|
| **EquatePlus account** | To extract your ESPP purchase history |
| **IBKR account** | Where your transferred shares are |
| **Python 3.10+** | To run the tool |
| **Linux/WSL** | Tested on Linux (WSL2 works) |

## 🚀 Quick Start

### Step 1: Install

```bash
# Clone the repository
git clone git@gitlab.cee.redhat.com:aalfanda/ESPPresso.git
cd ESPPresso

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install browser for EquatePlus sync
playwright install chromium

# Install the CLI
pip install -e .
```

### 🖥️ GUI Mode (Recommended)

For the best experience, launch the graphical interface:

```bash
espp gui
```

**Features:**
- 🎨 Professional Red Hat-themed dark UI
- 📊 Visual sync progress with real-time updates
- 💰 Interactive lot calculator with FMV display
- ⚙️ Easy settings management
- 📋 One-click copy to clipboard

### Step 2: Sync from EquatePlus (One-time)

This extracts ALL your ESPP purchase history:

```bash
espp sync
```

**What happens:**
1. Browser opens to EquatePlus login page
2. **You login** (username, password, MFA)
3. Tool extracts your purchase data (READ-ONLY)
4. Data saved to `data/sync_result_new.json`

**You only need to do this once** (or when you have new purchases).

### Step 3: Update IBKR Cost Basis

When you transfer shares to IBKR, run this for each transfer:

```bash
espp ibkr-update --date 2025-01-15 --account UXXXXXXXX
```

**What happens:**
1. Enter the lot details from IBKR (acquisition date, quantity)
2. Tool calculates the correct FMV-based cost
3. Shows you exactly what to enter in IBKR

**Example session:**
```
📋 Enter the lot details from IBKR for this transfer:
Format: YYYY-MM-DD, quantity (one lot per line, empty line to finish)

> 2024-07-01, 2.5000
✓ Added: 2024-07-01, 2.5000 shares
> 2024-07-31, 3.7500
✓ Added: 2024-07-31, 3.7500 shares
> 

📋 COST BASIS CALCULATION
======================================================================

   Acquisition Date: 2024-07-01
   FMV per share:    $185.50
   Quantity:         2.5000
   Calculation:      2.5000 × $185.50 = $463.75
   Total Cost:       $463.75
----------------------------------------------------------------------
   Acquisition Date: 2024-07-31
   FMV per share:    $192.25
   Quantity:         3.7500
   Calculation:      3.7500 × $192.25 = $720.94
   Total Cost:       $720.94
----------------------------------------------------------------------

TOTAL: $1,184.69
```

### Step 4: Enter in IBKR

Navigate to IBKR:
1. **Performance & Reports** → **Tax Documents** → **Cost Basis**
2. Select your account, click **Continue**
3. Click **Position Transfer** tab
4. Select the transfer date
5. Enter the **Total Cost** values shown above for each lot
6. Click **Save**

---

## 📋 Clipboard Guided Mode (Optional)

For easier entry, use `--browser` flag:

```bash
espp ibkr-update --date 2025-01-15 --account UXXXXXXXX --browser
```

This copies each value to your clipboard one at a time:
- Press Enter → value copied to clipboard
- Go to IBKR → Ctrl+V to paste
- Press Enter → next value
- Repeat until done

---

## 🧮 How FMV is Calculated

ESPP shares are purchased at a **15% discount**. The IRS requires you to report the **Fair Market Value** (full price), not the discounted price.

```
FMV = Purchase_Price ÷ (1 - 0.15)
FMV = Purchase_Price ÷ 0.85

Cost_Basis = FMV × Quantity
```

**Example:**
- Purchase Price: $157.68 (what you paid)
- FMV: $157.68 ÷ 0.85 = **$185.50** (what IRS wants)
- Quantity: 2.5000 shares
- Cost Basis: $185.50 × 2.5000 = **$463.75**

---

## 📁 Commands Reference

| Command | Description |
|---------|-------------|
| `espp gui` | **Launch graphical interface** (recommended) |
| `espp sync` | Extract data from EquatePlus (opens browser) |
| `espp ibkr-update --date DATE --account ID` | Calculate cost basis for a transfer |
| `espp ibkr-update ... --browser` | Clipboard guided mode |
| `espp calculate` | Manual FMV calculation (no EquatePlus) |
| `espp setup` | Check installation & show guide |
| `espp report --input FILE` | Generate reports from saved data |

---

## ❓ FAQ

### Where do I find the lot details in IBKR?

1. Login to IBKR Client Portal
2. Go to **Performance & Reports** → **Tax Documents** → **Cost Basis**
3. Select your account
4. Click **Position Transfer** tab
5. Select the transfer date
6. You'll see each lot with: Acquisition Date, Quantity, Total Cost

### What if I have multiple transfers?

Run `espp ibkr-update` once for each transfer date:

```bash
espp ibkr-update --date 2025-01-15 --account UXXXXXXXX
espp ibkr-update --date 2025-02-10 --account UXXXXXXXX
```

### What if EquatePlus sync fails?

The tool saves data as it goes. If it fails partway through:
1. Check `data/` folder for partial data
2. Try `espp sync` again (it will re-extract)

### Can I use this without EquatePlus?

Yes! Use manual mode:

```bash
espp calculate
```

Enter your purchase data manually (date, price, quantity).

---

## 🔒 Safety

- **READ-ONLY by default** - never modifies EquatePlus or IBKR automatically
- **You control the login** - tool waits for you to complete MFA
- **All actions logged** - see exactly what happened
- **No credentials stored** - you login directly in the browser

---

## 📄 License

MIT License - Use at your own risk.

## ⚠️ Disclaimer

- This tool is for informational purposes only
- Always consult a tax professional for tax advice
- Not affiliated with IBM, Red Hat, Computershare, or Interactive Brokers
