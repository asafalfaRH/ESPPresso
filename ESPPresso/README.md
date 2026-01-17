# ☕ ESPPresso

### ESPP Tool & Espresso — Your daily dose of IBM ESPP cost basis management!

![GUI Screenshot](docs/gui-preview.png)

> 🔴 **For Red Hat Users** | Build & Design by **Asaf Alfandary**
> 
> Contribute: [gitlab.cee.redhat.com/aalfanda/ESPPresso](https://gitlab.cee.redhat.com/aalfanda/ESPPresso)

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| ☕ **Modern GUI** | Professional dark-themed interface built with Flet |
| 🔄 **Auto-Sync** | Extract ESPP history from EquatePlus with one click |
| 🧮 **Smart Calculator** | Calculate FMV-based cost basis for IBKR transfers |
| 📋 **Lot Tracking** | Track completed transfers with persistent storage |
| 📊 **Real-time Logs** | See every step as it happens |
| 🔒 **Safe & Secure** | Read-only access, no credentials stored |

---

## 🎯 What Problem Does This Solve?

When you transfer ESPP shares from **Computershare** to **Interactive Brokers (IBKR)**, the cost basis is often **wrong**. 

IBKR doesn't know the Fair Market Value (FMV) of your ESPP purchases, so you need to manually update it. **ESPPresso** automates the calculation:

```
┌─────────────────────┐     ┌─────────────────────┐     ┌─────────────────────┐
│    EquatePlus       │ ──► │     ESPPresso       │ ──► │       IBKR          │
│  (Purchase History) │     │  (FMV Calculator)   │     │  (Cost Basis Entry) │
└─────────────────────┘     └─────────────────────┘     └─────────────────────┘
```

---

## 📋 Prerequisites

| Requirement | Why |
|-------------|-----|
| **EquatePlus account** | To extract your ESPP purchase history |
| **IBKR account** | Where your transferred shares are |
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
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
pip install flet

# Install browser for EquatePlus sync
playwright install chromium

# Install the CLI
pip install -e .
```

### Launch the GUI ☕

```bash
source venv/bin/activate
python -c "from src.espp_tool.gui.app import run_gui; run_gui(web=True)"
```

This opens ESPPresso in your browser at `http://127.0.0.1:PORT`

---

## 🖥️ GUI Overview

### 1️⃣ Sync Tab
Connect to EquatePlus and extract your ESPP purchase history.

- Click **Start Sync** → Browser opens for login
- Complete your login (username, password, 2FA)
- ESPPresso extracts all your purchase data (READ-ONLY)
- View your purchase history with pagination

### 2️⃣ Calculator Tab (IBKR Cost Basis)
Calculate and track cost basis for IBKR transfers.

| Step | Action |
|------|--------|
| **Steps 1-6** | Follow on-screen instructions to navigate IBKR |
| **Step 7** | Enter Transfer Date and Account Number |
| **Step 8** | Add lots: Select acquisition date, enter quantity |
| **Copy** | Click to copy each Total Cost to clipboard |
| **Mark Done** | Save completed transfers for future reference |

### 3️⃣ Settings Tab
Configure your preferences and view system information.

---

## 🧮 How FMV is Calculated

ESPP shares are purchased at a **15% discount**. The IRS requires you to report the **Fair Market Value** (full price):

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

## 💻 CLI Commands

For those who prefer the command line:

| Command | Description |
|---------|-------------|
| `espp sync` | Extract data from EquatePlus |
| `espp ibkr-update --date DATE --account ID` | Calculate cost basis for a transfer |
| `espp calculate` | Manual FMV calculation |
| `espp setup` | Check installation & show guide |

### Example: CLI Mode

```bash
# Sync from EquatePlus
espp sync

# Calculate cost basis for a transfer
espp ibkr-update --date 2025-01-15 --account U12345678
```

---

## 📁 Project Structure

```
ESPPresso/
├── src/espp_tool/
│   ├── gui/              # Flet GUI application
│   │   ├── app.py        # Main application
│   │   ├── theme.py      # Red Hat color theme
│   │   └── components.py # Reusable UI components
│   ├── browser/          # Browser automation
│   │   └── equateplus.py # EquatePlus sync logic
│   ├── cli.py            # Command-line interface
│   ├── calculator.py     # FMV calculations
│   └── models.py         # Data models
├── config/               # Configuration files
├── data/                 # Synced data storage
│   ├── sync_result_new.json    # Latest sync data
│   └── calc2_completed.json    # Completed transfers
├── requirements.txt
└── README.md
```

---

## 🔒 Security & Safety

| Feature | Description |
|---------|-------------|
| ✅ **Read-Only** | Never modifies EquatePlus or IBKR automatically |
| ✅ **No Credentials Stored** | You login directly in the browser |
| ✅ **You Control Login** | Tool waits for you to complete 2FA |
| ✅ **All Actions Logged** | Real-time activity log shows every step |
| ✅ **Local Data Only** | Your data stays on your machine |

---

## ❓ FAQ

**Where do I find lot details in IBKR?**
1. Login to IBKR Client Portal
2. Go to **Performance & Reports** → **Tax Documents** → **Cost Basis**
3. Select your account, click **Continue**
4. Click **Position Transfer** tab
5. Select the transfer date
6. You'll see each lot with: Acquisition Date, Quantity, Total Cost

**What if I have multiple transfers?**
Use the Calculator tab for each transfer date. Mark each one as "Done" to track your progress.

**What if EquatePlus sync fails?**
1. Check the Activity Log for error details
2. The tool saves data as it goes - check `data/` folder
3. Try clicking **Start Sync** again

**Can I use this without EquatePlus?**
Yes! Use the CLI manual mode: `espp calculate`

---

## 🤝 Contributing

Contributions are welcome! 

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Merge Request

---

## 📄 License

MIT License - Use at your own risk.

---

## ⚠️ Disclaimer

- This tool is for **informational purposes only**
- Always consult a **tax professional** for tax advice
- Not affiliated with IBM, Red Hat, Computershare, or Interactive Brokers
- The author is not responsible for any errors in cost basis calculations

---

<p align="center">
  <strong>☕ ESPPresso</strong> — Making ESPP cost basis management a breeze!
  <br><br>
  <em>Build & Design by Asaf Alfandary</em>
</p>
