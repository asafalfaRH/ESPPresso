# ☕ ESPPresso

### ESPP Tool & Espresso — Your daily dose of IBM ESPP cost basis management!

<p align="center">
  <img src="docs/gui-preview.png" alt="ESPPresso GUI" width="800">
</p>

<p align="center">
  <strong>🔴 For Red Hat Users</strong>
  <br>
  <a href="https://gitlab.cee.redhat.com/aalfanda/ESPPresso">gitlab.cee.redhat.com/aalfanda/ESPPresso</a>
</p>

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| ☕ **Modern GUI** | Professional dark-themed interface built with Flet |
| 🔄 **Auto-Sync** | Extract ESPP history from EquatePlus with one click |
| 🔗 **IBKR Integration** | Connect to IBKR Flex API for automatic transfer matching |
| 📦 **Transfer Validation** | IBKR lots grouped by transfer date with acquisition-date sub-lots |
| 📥 **CSV Export** | Download CSV files ready for IBKR cost basis upload |
| 🧮 **Smart Calculator** | Calculate FMV-based cost basis for IBKR transfers |
| 💵 **Sell Calculator** | Plan sales with tax estimation |
| 📋 **Lot Tracking** | Track completed transfers with persistent storage |
| 📊 **Real-time Logs** | See every step as it happens |
| 🔐 **Auto-Login** | Optional auto-fill for EquatePlus credentials |
| 🔒 **Safe & Secure** | Read-only access, credentials stored locally only |

---

## 🎯 What Problem Does This Solve?

When you transfer ESPP shares from **Computershare/EquatePlus** to **Interactive Brokers (IBKR)**, the cost basis is often **wrong**. 

IBKR doesn't know the Fair Market Value (FMV) of your ESPP purchases, so you need to manually update it. **ESPPresso** automates the entire process:

```
┌─────────────────────┐     ┌─────────────────────┐     ┌─────────────────────┐
│    EquatePlus       │ ──► │     ESPPresso       │ ──► │       IBKR          │
│  (Purchase History) │     │  (FMV Calculator)   │     │  (Cost Basis Entry) │
└─────────────────────┘     └─────────────────────┘     └─────────────────────┘
         │                           │                           │
    Auto-Sync              IBKR Flex API Match           CSV Upload Ready
```

---

## 📋 Prerequisites

| Requirement | Why |
|-------------|-----|
| **EquatePlus account** | To extract your ESPP purchase history |
| **IBKR account** | Where your transferred shares are |
| **IBKR Flex Query** | For automatic transfer matching (see Setup) |
| **Python 3.10+** | To run the tool |
| **Linux/WSL** | Tested on Linux (WSL2 works great) |

---

## 🚀 Quick Start

### Installation

```bash
# Clone the repository
git clone git@gitlab.cee.redhat.com:aalfanda/ESPPresso.git
cd ESPPresso

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install browser for EquatePlus sync
playwright install chromium

# Install the CLI (optional - for 'espp' command)
pip install -e .
```

### Launch the GUI ☕

**Option 1: Using the CLI (after `pip install -e .`)**
```bash
espp gui --web
```

**Option 2: Direct Python launch**
```bash
python -m espp_tool.cli gui --web
```

This opens ESPPresso in your browser at `http://127.0.0.1:PORT`

---

## 🖥️ GUI Overview

### 1️⃣ Sync Tab - The Main Dashboard

**Step 1: Configure IBKR Flex Query in IBKR Portal (one-time setup)**
1. **IMPORTANT**: First set up a Flex Query in your IBKR portal - this is required
2. Go to **Settings** tab in ESPPresso
3. Open the **Full Setup Guide** for step-by-step instructions
4. Enter your **IBKR Account ID**, **Flex Token**, and **Query ID**
5. (Optional) Add EquatePlus username/password for auto-login
6. Click **Save All Settings**

**Step 2: Start Sync**
1. Click **Start Sync** → Browser opens for EquatePlus login
2. Complete your login (username, password, 2FA) - or let auto-login fill it
3. ESPPresso extracts all your purchase data (READ-ONLY)
4. IBKR Flex API fetches your transfer history
5. **Automatic matching** links each IBKR lot to its EquatePlus acquisition date

**Step 3: Review & Export**
- View the **IBKR Cost Basis Validation** table grouped by transfer date
- Each transfer expands to show its acquisition-date sub-lots with:
  - Acquisition Date (from EquatePlus)
  - Quantity, IBKR Cost, FMV per share
  - Correct Cost Basis and delta (difference)
  - Status (OK / Wrong / Dividend)
- Click **CSV** to download the full lot history with both transfer and acquisition dates

### 2️⃣ Calculator Tab
Manual FMV calculator for quick calculations.

### 3️⃣ Sell Tab
Plan share sales with estimated tax calculations.

### 4️⃣ Settings Tab
- IBKR Flex API configuration (Account ID, Flex Token, Query ID)
- Built-in **Setup Guide** with step-by-step Flex Query configuration instructions
- EquatePlus auto-login credentials
- Quick links to IBKR and EquatePlus portals

---

## 🔧 IBKR Flex Query Setup

To enable automatic transfer matching and cost basis validation, you need to create a Flex Query in IBKR:

> **IMPORTANT**: This configuration is crucial. If any section or field is missing,
> ESPPresso will not be able to extract your data correctly. The app also includes
> a built-in Setup Guide (Settings tab) that mirrors these instructions.

### Step 1: Create a New Flex Query

1. Login to **IBKR Client Portal** (portal.interactivebrokers.com)
2. Go to **Performance & Reports** → **Flex Queries**
3. Click **Create** → **Activity Flex Query**

### Step 2: Configure Query Settings

| Setting | Value |
|---------|-------|
| Query Name | `IBM ESPP Cost Basis` (or any name) |
| Date Format | `yyyyMMdd` |
| Date Period | Last 365 Calendar Days (or longer) |

### Step 3: Enable Required Sections (CRITICAL!)

Scroll down to **Sections** and enable the following. Click on each section name to expand and configure options and fields.

---

#### 📦 Transfers Section

**Options to enable:**
| Option | Enable |
|--------|--------|
| Transfer | ☑️ Yes |
| Lot | ☑️ Yes |

**Fields to enable:**
| Field | Enable |
|-------|--------|
| Symbol | ☑️ |
| Date | ☑️ |
| Date/Time | ☑️ |
| Quantity | ☑️ |
| Transfer Price | ☑️ |
| Position Amount | ☑️ |
| Description | ☑️ |
| ISIN | ☑️ |
| Direction | ☑️ |
| Delivering Broker | ☑️ |

---

#### 📊 Trades Section (for Cost Basis)

**Options to enable:**
| Option | Enable |
|--------|--------|
| Execution | ☑️ Yes |
| Closed Lots | ☑️ **Yes (CRITICAL!)** |
| Wash Sales | ☑️ Yes |

**Fields to enable:**
| Field | Enable |
|-------|--------|
| Cost Basis | ☑️ |
| Symbol | ☑️ |
| Trade Date | ☑️ |
| Quantity | ☑️ |
| Realized P/L | ☑️ |
| Orig Trade Price | ☑️ |
| Buy/Sell | ☑️ |
| Open Date Time | ☑️ |

---

#### 📈 Open Positions Section (for Current Holdings)

**Options to enable:**
| Option | Enable |
|--------|--------|
| Summary | ☑️ Yes |
| Lot | ☑️ Yes |

**Fields to enable:**
| Field | Enable |
|-------|--------|
| Symbol | ☑️ |
| ISIN | ☑️ |
| Quantity | ☑️ |
| Cost Basis Price | ☑️ |
| Cost Basis Money | ☑️ |
| Open Date Time | ☑️ |

---

#### 🏢 Corporate Actions Section (for Dividends)

**Options to enable:**
| Option | Enable |
|--------|--------|
| Detail | ☑️ Yes |
| Closed Lots | ☑️ Yes |

**Fields to enable:**
| Field | Enable |
|-------|--------|
| Symbol | ☑️ |
| Date/Time | ☑️ |
| Action Description | ☑️ |
| Value | ☑️ |
| Quantity | ☑️ |
| Cost Basis | ☑️ |
| Realized P/L | ☑️ |

---

#### 📊 Realized and Unrealized Performance Summary in Base (Optional)

**Fields to enable:**
| Field | Enable |
|-------|--------|
| Asset Class | ☑️ |
| Symbol | ☑️ |
| Total Realized and Unrealized P/L | ☑️ |

---

### Step 4: Delivery Configuration

| Setting | Value |
|---------|-------|
| Format | XML |
| Include Header | Yes |
| Include Trailer | Yes |

### Step 5: Save and Note Query ID

1. Click **Save** at the bottom
2. **Note the Query ID** (6-digit number shown after saving)

### Step 6: Generate Flex Token

1. On the Flex Queries page, click the gear icon
2. Click **Configure Flex Web Service**
3. Make sure the **Flex Web Service Status** checkbox is checked
4. Click **Generate New Token** (or use existing if still valid)
5. ⚠️ **Copy the token immediately!** (shown only once)
6. Note: Tokens have an expiration date - regenerate and update in Settings if expired

### Step 7: Enter in ESPPresso Settings

1. Open ESPPresso → **Settings** tab
2. Enter: Account ID, Flex Token, Query ID
3. Click **Save Settings**

---

## 🧮 How FMV is Calculated

ESPP shares are purchased at a **15% discount**. The IRS requires you to report the **Fair Market Value** (full price), not the discounted price you paid.

```
FMV = Purchase_Price ÷ 0.85

Cost_Basis = FMV × Quantity
```

**Example:**
| Field | Value |
|-------|-------|
| Purchase Price | $157.68 (what you paid) |
| FMV | $157.68 ÷ 0.85 = **$185.50** |
| Quantity | 2.5000 shares |
| **Cost Basis** | $185.50 × 2.5000 = **$463.75** |

---

## 📥 CSV Export for IBKR

When you click the **📥 CSV** button for a transfer, ESPPresso generates a file like:

```csv
Symbol,Quantity,Acquisition Date,Cost Basis,FMV Per Share,Transfer Date,Lot
IBM,3.21170,20251201,959.88,298.87,20260114,Lot A
IBM,0.78830,20251101,240.40,304.96,20260114,Lot B
```

**File is saved to:**
- **WSL**: `C:\Users\<username>\Downloads\`
- **Linux**: `~/Downloads/`

---

## 💻 CLI Commands

| Command | Description |
|---------|-------------|
| `espp gui` | Launch graphical interface |
| `espp gui --web` | Launch GUI in web browser |
| `espp gui --demo` | Launch with demo data (for testing) |
| `espp sync` | Extract data from EquatePlus (CLI mode) |
| `espp calculate` | Manual FMV calculation |
| `espp setup` | Check installation & show guide |

---

## 📁 Project Structure

```
ESPPresso/
├── src/espp_tool/
│   ├── gui/              # Flet GUI application
│   │   ├── app.py        # Main application
│   │   └── theme.py      # Red Hat color theme
│   ├── browser/          # Browser automation
│   │   ├── equateplus.py # EquatePlus sync logic
│   │   └── ibkr.py       # IBKR browser automation
│   ├── cli.py            # Command-line interface
│   ├── calculator.py     # FMV calculations
│   ├── ibkr_flex.py      # IBKR Flex API client
│   └── models.py         # Data models
├── data/                 # Synced data storage
│   ├── equateplus_sync_*.json  # Sync results
│   ├── ibkr_settings.json      # IBKR configuration
│   └── ibkr_cost_basis_*.csv   # Exported CSVs
├── requirements.txt
├── setup.py
└── README.md
```

---

## 🔒 Security & Safety

| Feature | Description |
|---------|-------------|
| ✅ **Read-Only** | Never modifies EquatePlus or IBKR automatically |
| ✅ **Local Storage** | Credentials stored only on your machine |
| ✅ **You Control Login** | Tool waits for you to complete 2FA |
| ✅ **All Actions Logged** | Real-time activity log shows every step |
| ✅ **No Cloud** | All data stays on your machine |

---

## ❓ FAQ

<details>
<summary><strong>How do I get my IBKR Flex Token?</strong></summary>

1. Login to IBKR Client Portal
2. Go to **Settings** → **Reporting** → **Flex Queries**
3. Click **Flex Web Service** at the bottom
4. Click **Generate** to create a new token
5. Copy the token to ESPPresso Settings
</details>

<details>
<summary><strong>What if some lots show "No match"?</strong></summary>

This means the IBKR lot quantity doesn't exactly match any EquatePlus purchase. You can manually select the correct acquisition date from the dropdown menu.
</details>

<details>
<summary><strong>Where do I find lot details in IBKR?</strong></summary>

1. Login to IBKR Client Portal
2. Go to **Performance & Reports** → **Tax Documents** → **Cost Basis**
3. Select your account, click **Continue**
4. Click **Position Transfer** tab
5. Select the transfer date
</details>

<details>
<summary><strong>Can I use this on Windows?</strong></summary>

Yes! Use WSL2 (Windows Subsystem for Linux). The tool automatically saves CSV files to your Windows Downloads folder when running in WSL.
</details>

---

## 🤝 Contributing

Contributions are welcome! All Red Hat employees are invited to contribute.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Merge Request

**Ideas for contributions:**
- Support for other brokers
- Additional tax calculations
- UI improvements
- Bug fixes

---

## 📄 License

MIT License - Use at your own risk.

---

## ⚠️ Disclaimer

- This tool is for **informational purposes only**
- Always verify calculations and consult a **tax professional** for tax advice
- Not affiliated with IBM, Red Hat, Computershare, or Interactive Brokers
- The author is not responsible for any errors in cost basis calculations

---

<p align="center">
  <strong>☕ ESPPresso</strong> — Making ESPP cost basis management a breeze!
  <br><br>
  <strong>Questions?</strong> Contact: aalfanda@redhat.com
</p>
