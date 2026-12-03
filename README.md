# Dinith Farm — Meat Distribution App

Desktop app built with Python, CustomTkinter and SQLite.

## Run
```
pip install -r requirements.txt
python main.py
```
`requirements.txt` includes **reportlab** (PDF bills and loading lists) and **openpyxl** (Excel
reports) — run the `pip install` line again after updating.
The database `dinith_farm.db` is created automatically next to `main.py` on first run,
seeded with the categories **Chicken**, **Pork** and **Sausages**. New tables are added
automatically to an existing database — no data is lost when you update the code.
Back up the app by copying that one file.

## Screens
| Screen | What it does |
|---|---|
| **Main Stock** | Current kg of every product, stock value at cost & selling price, out-of-stock in red, movement history per product |
| **Stock Adjustments** | Deduct **Damaged** or **Expired** stock, or set stock to a **physical count** (Count Correction). *History* tab lists past adjustments |
| **Stock Log** | Complete history of a product: purchases (supplier), bills (shop), edits/cancels, returns, adjustments — with In/Out and running balance. *Verify All Stock*, *Export CSV* |
| **Inward Stock** | Record deliveries from suppliers (GRN). Saving adds the quantities to Main Stock. *History* tab lists past invoices |
| **Order Entry / Billing** | Bill a shop: add products, edit qty / price / discount in place. Saving deducts stock. *Saved Bills* tab: search, open a bill for editing, cancel a bill |
| **Lorry Loading** | Warehouse → Lorry: Route + SR + products/kg. Deducts Main Warehouse Stock and adds to that route's lorry stock for the session (Initial Load, then Top-Up Loads). Prints the Storekeeper Loading Sheet. Tabs: Lorry Stock, Lorries in Session, Load History |
| **Route Unload & Close** | Lorry → Warehouse: per product Total Loaded / Total Sold across all shop bills / Unload Remaining. *Confirm Unload & Close Route* returns the remainder to the warehouse, sends the route's bills to Finance and closes the route. *History* tab + Unload Sheet |
| **Shop Ledgers** | Every shop's credit balance and full ledger (bills posted when their route is unloaded & closed) |
| **Reports Center** | One screen for all reports: pick a report, period (calendar) and filters → Generate; summary totals at the bottom; Export to Excel |
| **Session End** | *Complete Session End* (replaces Complete Day-End): automatic check that every route lorry of the session is unloaded & closed, processed in Route Sale Settlements **and** its Route Cash Handover (SR's physical cash) is saved; pending routes/bills/SRs are listed and block it. Then stamps the end time, locks the session, writes the Session Excel report and opens the next session automatically |
| **Month-End** | Monthly Excel report + one backup archive (.rar with WinRAR, otherwise .zip) of the database, the month's reports and printouts; copy to USB |
| **Product Registry** | Register products with auto IDs (C-001, P-001 …) and buying/selling price per kg |
| **Supplier Registry** | Register the factories/companies that deliver meat (auto codes SUP-001 …) |
| **Route Registry** | Delivery routes (auto codes RT-001 …) with the areas they cover |
| **Shop Registry** | Customer shops (auto codes SH-0001 …), each assigned to one route |
| **Sales Reps (SR)** | Sales representatives (SR-01 …); each route has a default SR, each bill records its SR |
| **Settings** | Product Categories; Company & Printing (name, address, phone, bill footer, A5/A4 bill size) |

## Unit of Measure — KG or Packet (pkt)

Every product in the **Product Registry** has a **Unit of Measure**: `KG` (sold by weight) or `Packet` (sold as whole
packets, e.g. *Sausage 210g / 400g / 100g / 70g (Nelna)* and spice packets). It is chosen on the Register / Edit form
and can be changed at any time; the table shows the unit and every price with its badge (`Rs./kg` or `Rs./pkt`).

* **Upgrade:** `products.unit_type` was added with default `'KG'`, so every existing product stayed KG. On the first
  start of this version the four Nelna sausage packets and any product in a *Spices* category were switched to
  `Packet` once (01 kg / 05 kg items stay KG). A new product in a *Spices* category starts as Packet.
* **Entry screens** (Inward Stock, Stock Adjustments / Count Correction, Lorry Loading, Order Entry / Billing,
  Route Unload, Own Shops — dispatch, supplier inward, sales, write-offs, closing counts — and Dilini Farm Direct
  Loading): picking a product switches the labels to `Quantity (pkt)` / `Price (Rs./pkt)` (or kg). Packet items
  only accept whole numbers — `1.5` is refused with *"Packet items must be entered as whole packet counts."*;
  KG items take decimals exactly as before. The same rule is enforced again when saving (data layer).
* **Route Unload:** packets don't lose weight, so a packet product has no shrinkage allowance — every missing
  packet is an SR shortage.
* **History stays correct:** every transaction line saves `unit_type_at_time` next to `buying_price_at_time` /
  `selling_price_at_time` (SQLite AFTER INSERT triggers, like the price snapshots; Dilini Farm lines and ledger rows
  too). Changing a product's unit later never changes old invoices, bills or reports.
* **Quantity columns keep their names** (`quantity_kg`, `kg`, `closing_kg` …): for a Packet product they hold the
  packet count.
* **Reports, bills, PDFs, Excel:** every product row shows `15.500 kg` or `50 pkt` (in Excel the cell stays a
  number with a kg / pkt format). Totals never add kg and packets together: summaries list **Total Weight (kg)** and
  **Total Packets (pkt)** separately, and a total over both reads `15.500 kg · 50 pkt`.
* Farm Management and Live Processing are not affected (their own tables and screens).

## Free Issues / Bonus Stock on Inward Stock (GRN)

Suppliers sometimes give extra stock free (e.g. buy 10 sausage packets, get 1 free). Every Inward Stock line has:

* **Paid Qty** — what the supplier bills (kept in `purchase_items.quantity_kg`, as before).
* **Free Qty** — the free bonus (`purchase_items.free_qty`, added with default 0, so all older GRNs show 0 free).
* **Total Stock Added** = Paid + Free — shown live while typing.

Both follow the product's unit (whole packets for Packet items, decimals for KG). Paid, Free and Unit Cost can be
edited in place on the lines table (double-click). A line may be entirely free (Paid 0, Free > 0).

* **Main Stock** grows by Paid + Free (one `PURCHASE` stock movement per line), so free stock can be loaded, billed
  or sent to Own Shops like any other stock. The Stock Log notes it, e.g. *"Supplier: NELNA · incl. 1 pkt free issue"*.
* **Cost:** line total, GRN total and the supplier payable in Finance are **Paid Qty × Buying Price** only — free
  stock costs Rs. 0.00.
* **Reports:** Inward Stock History (Free Issues column + Paid / Free / Total Received / Buying Price / Purchase Cost
  per line), **Supplier Inward Purchase Report** (now one row per GRN line, with supplier subtotals and summary totals
  of paid, free and received weight / packets, total purchase cost and the value of the free stock at buying price),
  **Date-Wise Stock Movement** (*of which Free Issue* column + free totals), and the Purchases sheet of the Day /
  Session / Month-End Excel workbooks. Direct supplier deliveries into Own Shops are unchanged (no free qty).

## Fast entry on Inward Stock (keyboard only)
1. Type part of the supplier name → **Enter** picks the highlighted suggestion.
2. Type part of a product name *or* its ID (e.g. `chi bre` or `c-001`) → **↑/↓** to choose, **Enter**.
3. Type the quantity in kg → **Enter**.
4. Unit cost is pre-filled with the product's registered buying price — change it if needed → **Enter** adds the line.
5. The cursor returns to the product box for the next item. **Save Invoice** when done.

Adding the same product again at the same cost merges into one line. Select a line and press
**Delete** (or *Remove Selected Item*) to remove it.

## Own Shops (company-owned branches)
- **Shop Registry:** tick **Is Company-Owned Shop? (Own Shop)** on a shop (off by default). Own Shops show as
  "Own Shop" in the registry and are tagged **[OWN SHOP]** in the Order Entry shop list.
- **Own Shops ↗** (sidebar, under Finance Module) opens a separate window. The lobby shows a card per Own Shop with
  its name, route / location and live stock value; click a card to open that branch's workspace. The header shows the
  shop name, a shop switcher and **All Shops** to go back.
- Each Own Shop has its **own stock** (`own_shop_stock`, keyed by shop + product) and its own log
  (`own_shop_stock_log`) — never mixed with the Main Warehouse or another shop.
  - **Branch Live Stock:** kg on hand, buying price, retail price (double-click to set a shop-specific price) and
    values, plus this shop's stock log.
  - **Shop Stock Inward** (numbered OSI-00001), two sources:
    - *Main Warehouse Dispatch* — one table of products with **Main WH Live kg**, **Packed to Lorry** ✎ and
      **Actual Brought to Shop** ✎ (select a row and type; Enter / ↓ = next product, Tab = Actual; Actual fills in as
      Packed until you change it). **Packed kg leaves Main Stock** (Stock Log "Transfer to Own Shop", refused if the
      warehouse is short); **only Actual kg goes into the shop** at buying price. Packed − Actual is logged as
      **Transit / Dispatch Variance** (kg and Rs. at buying price) on the inward record only — it is never put in the
      shop's stock log, sales or losses, so ice / bag loss on the lorry never penalises the shopkeeper. Actual can't be
      more than Packed.
    - *Direct Supplier Delivery* — product, kg, unit cost; creates a normal supplier GRN (Finance › Supplier GRNs /
      payables); Main Stock is not touched.
    - Inward records live in `own_shop_inwards` / `own_shop_inward_items` (shop_id + inward_date). They count only as
      stock-in (Opening + Inward − Sales …); they never change Session Sales, gross profit, losses or Net Branch Profit.
  - **Shop Stock Adjustments:** write off Damaged / Expired / Trim Loss kg from this shop only, valued at buying
    price (OSA-00001). Can't write off more than the shop holds.
- Main Stock Movement report has a "− To Own Shops" column.

### Own Shop sessions (one independent lifecycle per shop)
- Every Own Shop runs its **own session** (`own_shop_sessions`: shop_id, `SH-0003-SES-001`, start / end
  date-time, Active / Closed), completely separate from the wholesale session and from the other Own Shops. The
  first session (001) opens automatically when a shop is flagged as an Own Shop. Own Shop work no longer needs the
  wholesale session to be open.
- Every shop inward (warehouse transfer or direct GRN), adjustment, sale, scale count, collection and expense is
  tagged with that shop's active `own_shop_session_id`.
- The lobby cards and the workspace header show the shop's active session number, start time and running duration.
- **Day Sales & Closing Stock** tab (count-based retail sales), one row per product of the shop:
  **Available Day Stock** = Opening + Inward − Adjustments / Wastage · **Closing Physical Stock** ✎ (what is left in
  the freezer at closing) · **Sold kg** = Available − Closing · **Session Price** ✎ (pre-filled with the shop's retail
  price, change it for this session if prices changed) · **Sale Value** = Sold × Session Price, with the live
  **Total Day Sales Amount** at the bottom. Select a row and type: Enter / ↓ = next product, Tab = price. Every entry
  is saved at once (`own_shop_session_lines`), so nothing is lost if the window closes. Yellow = still to count,
  green = counted, blue = session price changed. Buttons: Blanks = Sold Out (0 kg), Reset Prices to Retail, Clear.
  The second view, **Customer Bills**, is still there for credit / cheque / card customers who need a name or cheque
  details — those kg are part of the sold kg and keep their bill value (only the rest is priced at the session price).
- **Day Cash Handover / Close Day** tab, linked to the **Shopkeeper** from the Employee Registry (remembered per
  shop): Total Day Sales − Approved Shop Cash Expenses = **Total Owed to the Manager**, broken down into Card / Bank
  Transfer (bills + card / bank payments not on a bill ✎), Cheques, Customer Credit and Cash Sales → **Expected Cash to
  Hand Over**. Type the **Actual Cash Handed Over by Shopkeeper**; the **Actual Cash Shortage** (Expected − Handed Over)
  shows in red. If there is a shortage the **Manager Decision** panel asks *Charge Cash Shortage to Shopkeeper Salary?*
  - **No** → recorded as an unrecovered / waived shop cash variance (Rs. 0 to Payroll).
  - **Yes** → **Amount to Deduct from Salary** (defaults to the full shortage, can be a part — e.g. shortage
    Rs. 2,500, deduct Rs. 1,500; the Rs. 2,500 actual shortage is still recorded). It goes straight to Staff & Payroll as
    a deduction of that shopkeeper (SCS-00001 …).
- **✔ Close Shop Day** (that shop only) posts the count-based sale (OSS, *Count-based session sale*) for the
  kg not on bills, so the shop's stock ends exactly at the verified Closing Physical Stock = the **next session's
  Opening Stock**; records the handover and the manager decision; locks the session; opens the next one (002, 003 …);
  and saves the **Shop Day Cash Handover Report** (Excel: handover, product sales lines, session summary)
  in *Reports\Own Shops\Session Handover*. Any earlier session's report can be re-saved from the list on the right.
  Unsaved inward / adjustment / bill lines block the close.
- **Own Shop Reports** filter by Date Range or by one **Shop Session** (session number and start → end duration shown
  in the header and in the Excel export). *Shop Daily Summary* gives the full breakdown: opening stock, transfers /
  GRNs, retail sales, wastage, physical closing variance, closing stock, sales and gross profit, cash / card / cheque
  / credit collections, branch expenses, cash to hand over vs. handed over, and net branch profit.

### Own Shops — daily sales, balancing, finance & reports
- **Customer Bills** (inside Day Sales & Closing Stock): an **Individual Customer Bill** or a **Daily Counter
  Summary**. For each product enter kg, retail price (pre-filled with the shop price) and a line discount, plus an
  optional bill discount. The kg come off this shop's stock. Payment is split into Card / Bank Transfer, Cheque (bank
  from the Bank Registry, cheque no. and date), Customer Credit (needs the customer name) — the rest is Cash. Sales are
  numbered OSS-00001; a sale of the open session can be cancelled (kg go back).
- **Shop Finance** tab (per day): Cash / Card-Bank / Cheques / Customer Credit / Total cards; branch petty cash &
  expenses (Electricity, Ice, Polythene Bags, Cleaner Wages, Staff Meals …, paid from Petty Cash or Bank, OSE-00001),
  kept apart from route expenses; cheques received; and **Total Cash Sales − Shop Cash Expenses = Net Cash to Hand
  Over**.
- **Live Processing Labor → Staff & Payroll** (the only link out of the Live module; no other Live calculation
  changed, and runs saved before this have labor 0 and keep their figures)
  - **Processing Labor / Staff Wages** (Costs card of Chicken and Pork runs): **➕ Add Worker** rows, each an employee
    from the Employee Registry (read-only list) with a *Daily Wage / Salary for This Run (Rs.)*. **Total Processing
    Labor Cost** sums them. Saved in `live_run_labor`; the total is `live_runs.labor`.
  - **Formulas:** labor is a direct run expense, like transport and waste:
    - *Total Run Cost* = Live Purchase + Transport + Waste + Labor + Other.
    - *Ancillary Cost per Bird / Animal* = (Transport + Waste + Labor + Other) ÷ Animals.
    - It flows into the ON / S/L allocated cost (count × ancillary per bird), the Pork category allocations, every
      Run Calculation Summary (one line per worker), the Run PDF and the Run History *Labor* column.
  - **`live_labor_payroll_ledger`:** one line per employee per run (Employee ID / name, Run ID, Run Date, Chicken /
    Pork, Earned Wage). It is rewritten whenever the run is saved, edited or deleted.
  - **Staff & Payroll:**
    - *Payroll sheet:* a read-only **+ Live Processing Wages** column (with run count) and card. Double-click a row
      or press **Live runs…** to see the Run IDs and dates.
    - *Payslip and Excel:* the payslip shows the runs. The Excel export adds a *Live Processing Wages* sheet.
    - *Net payable:* Base + Bonuses + Live Processing Wages − Advances − Loan Installment − SR Route Shortages −
      Shop Cash Shortages.
    - *Which runs count:* the open payroll month pays every unlocked run dated in that month or earlier.
  - **Complete Payroll Month-End** snapshots the wages (`payroll_live_wages`, `payroll_lines.live_wages`) and locks
    the ledger lines. A locked wage can't be changed or removed, and its run can't be deleted; other run fields can
    still be edited.
  - **Finance:** the P&L "Staff Salaries" line stays Base + Bonuses (Live wages are a Live run cost).
- **Live — Working Date, Close Live Day and Supplier Finance** (Live-only tables; nothing is synced to the
  company Finance, Wholesale Sessions, Own Shops, Payroll or Farm)
  - **Live Working Date** (`live_settings.live_current_open_date`): shown in the bar under the Live title next to the
    system date. New Chicken / Pork runs default to it; older dates can still be typed to transcribe old records.
  - **✔ Close Live Day [date]:**
    - With runs: *"Are you sure you want to close Live Day … Once closed, runs on this date will be locked …"*
      (**Yes, Close Day** / Cancel).
    - Without runs: *"No processing runs were recorded for … close this day as a No-Run / Holiday day …"*
      (**Yes, Close Empty Day** / Cancel).
    - Every date is logged in `live_daily_closures` (Open / Closed / Closed - No Runs). Runs on a closed date
      can't be saved, edited or deleted.
    - **↺ Re-open last closed day** steps back one day.
  - **Run History & Reports:** a *Day Status* column, and a **Live Days (Daily Continuity)** tab showing one row
    per date (runs, live kg, cost, profit). It flags missing dates.
  - **💰 Supplier Finance** (`live_supplier_ledger`): pick a Live supplier to see Total Purchased / Owed (+), Total
    Paid (−) and the Outstanding Balance.
    - *Entries:* a Live Stock Purchase is KG × Rate (or a lump sum); a Payment to Supplier needs a reference
      (Bank BOC online, Cheq HNB 11/23, Cash …) and an amount.
    - *Ledger table:* Date · Details · (+) Amount We Owe · (−) Amount We Pay · Balance, in date order. The running
      balance is recalculated whenever an older date is added or edited.
    - *Export:* **Print / Export Supplier Ledger (.xlsx)**.
    - *From runs:* a run saved with **Auto-post purchase (KG × Rate) to this Supplier's Live Finance Ledger**
      (ticked by default) appears automatically and follows later edits of the run. **Post earlier runs** adds
      runs saved before the ledger existed.
- **Default Product & Supplier Registry** (in `database.py`, `DEFAULT_PRODUCTS` / `DEFAULT_SUPPLIERS`)
  - **Suppliers:** Nelna, Anthonies, Dinith Farm, CIC and Crisbo are added if they are missing. Names are matched
    ignoring case, and "ANTHONEYS" counts as Anthonies, so nothing is doubled.
  - **Products:** 51 products are registered once, only into an empty Product Registry:
    - IDs **PRD-001 … PRD-051**.
    - Chicken 29, Pork 9, Beef 1, Sausages & Processed 12.
    - Brand labels General, Nelna, Anthonies, Dinith Farm, CIC and Crisbo.
    - kg, with Rs. 0.00 buying and selling prices.
  - **No duplicates:** a flag (`app_settings.registry_seeded`) makes sure restarting never adds them again.
  - **Product Registry:** has a *Brand / Supplier* field and column (`products.brand`). Name, category, brand and
    prices can be edited any time; the Product ID stays. New products continue the PRD- series.
- **Own Shops — per-shop working dates and Close Shop Day** (replaces Own Shop sessions; Wholesale Sessions,
  Lorry Loading, Billing, Main Stock, Finance, Payroll, Farm and Live are unchanged)
  - **Working date:** every Own Shop has its own **Current Open Working Date** (YYYY-MM-DD), shown in the bar at
    the top next to the system date. It's stored in `own_shop_sessions.business_date` plus the additive table
    `own_shop_daily_closures` (Open / Closed / Holiday). Closing a day in one shop never changes another shop.
  - **Entries:** stock inward, adjustments, bills, closing stock counts, shop expenses and the cash handover are
    all recorded for that date, even when it is earlier than today (backdated entry). The date boxes are fixed to
    it. Buying and selling prices are frozen on each day's lines (`buying_price_at_time`, `selling_price_at_time`).
  - **✔ Close Shop Day [date]:**
    - *Normal close* (Day Cash Handover / Close Day tab): Sold = Opening + Inward − Closing Physical Stock, the
      count-based sale, gross and net profit, and Expected Cash vs Cash Handed Over. A shortage goes to
      `shop_cash_shortages`, tagged with the shop and date. The date is marked Closed, the closing stock becomes
      the next calendar day's opening stock, and that day opens.
    - *Holiday / Zero-Activity Day* (no inward, no sales, no expenses): *"No entries recorded for [Shop] on
      [date]. Close as Holiday / Zero-Activity Day and carry opening stock forward to [next date]?"* (Yes / No).
    - A day can't be closed before its date has come.
  - **Locked days:** a closed day is locked. **↺ Re-open last closed day** (login password and a reason) re-opens
    the latest closed day, but only while the next day is still empty and no shortage of that day was already
    deducted in Payroll. Its count sale is cancelled and its kg go back into stock.
  - **Reports:** all Own Shop reports filter by Shop + Date Range (or *One Shop Day*) and show *Date* and *Day
    Status* instead of a session number. Earlier sessions became days dated the day they closed.
  - **🧾 Daily Sales, Profit & Stock Balance:** Shop + From / To date. Columns are Shop Name, Date, Day Status,
    Product, Available Stock, Sold Qty, New Stock Balance, Selling Price, Total Sale and Profit, then the TOTAL row
    and the 5-line Financial Summary. **Export to Excel (.xlsx)** writes one sheet, `Daily_Report`.
  - **Month-End:** every Own Shop must have closed its days up to the month's last day.
- **Live › Run History & Reports › Run PDF** is now one short page, like the hand-written sheet:
  - *Where it went*: one line per shop / destination with ON kg, Li / Gi and animals, and S/L kg and animals. Then
    a TOTAL line and the ice line, e.g. "(113.3 + 8.9) − 3% ice = 118.5 kg" and "238.1 − 2% ice = 233.3 kg".
  - *What was sold*: ON and S/L net kg, sold kg, cost price / kg, selling price / kg, revenue, profit, and TOTAL.
  - A small *Summary*: animals, live weight, net output, yield, total cost, revenue, profit.
  - The full step-by-step working is still on screen and in **Run Excel**.
- **Month-End calendar controls (Wholesale & Finance — Farm and Live are not affected)**
  - **Active accounting month** (`active_accounting_month` in `app_settings`, YYYY-MM) is shown on the Month-End
    screen, which opens on that month. Closing it moves it to the next month that isn't closed.
  - **Date window:** Month-End for a month opens on its second-to-last calendar day (29/30 Nov, 30/31 Dec, 27/28
    Feb, 28/29 Feb in a leap year) or any time after the month has ended. Clicking *Run Month-End* earlier shows
    *"Month-End for November 2026 cannot be closed yet. Month-End opens on 2026-11-29 (last 2 days of the month)
    or anytime in December."* Months close in order.
  - **Reminder popup:** when the app opens (after login) or a new session is started, and the calendar is already
    in a later month than the open month, *"Month-End Required: …"* appears with **Go to Month-End Now** and
    **Close**.
  - **Lorry Loading block:** in a new calendar month, saving a lorry load is blocked until the previous month's
    Month-End is completed ("Lorry Loading Blocked: You must complete Month-End for November 2026 before loading
    lorries in December 2026."). It unlocks as soon as Month-End is done.
- **Clean report layout (every report screen and Excel export)** — Reports Center, Financial Reports, Farm, Live,
  Own Shops and the Month-End / Payroll workbooks all use one look (`clean_report.py`):
  - a light-blue title band (report · shop / session / period), then the table;
  - each report shows only its essential columns. The other figures stay in the data, and a column that is blank
    or the same on every row (e.g. *Shop* when one shop is chosen) is hidden automatically;
  - a bold, shaded **TOTAL** row (added to reports that had none, totalling only the columns that add up);
  - a short labelled **Summary** box under the table, then the note;
  - Excel: one clean sheet per report, bold headers, `0.00` weights, `#,##0.00` money, TOTAL row, Summary box,
    auto-fitted widths, landscape one page wide. The columns kept per report are listed in `ESSENTIAL` in
    `clean_report.py`.
- **🧾 Session Summary Report** (Own Shop Reports › second tab): pick one Own Shop + one session.
  - Product table: Product Name, Available Stock (kg) = Opening + Inward − Adjustments, Sold Qty (kg) = Available −
    Closing, New Stock Balance (kg) = Closing, Selling Price (Rs./kg), Total Sale = Sold × Selling Price,
    Profit = Sold × (Selling − Buying Price).
  - Uses the exact `selling_price_at_time` / `buying_price_at_time` saved when that session closed.
  - Bold **TOTAL** row, then a 5-line Session Financial Summary: Total Day Sales, Shop Expenses (cash),
    Net Session Profit (= gross product profit − shop expenses), Cash Handed Over vs Expected Cash, Cash Shortage
    (and how much was charged to the shopkeeper's salary).
  - **⬇ Export to Excel (.xlsx)**: one sheet `Session_Report`, saved to `Reports\Own Shops\Session Reports`.
  - An open session shows the closing stock entered so far; products not counted yet are left out of the totals.
- **📅 Shop Stock Inward Report** (Own Shop Reports › third tab, or *📅 Inward Report* on the inward screen): a
  monthly calendar where every day with a delivery is a bold badge — green = Main Warehouse, blue = Supplier, teal =
  both, orange outline = transit variance; the number is the deliveries that day. Click a day (or *Whole Month*, or a
  From → To range) to filter the table: Date, Shop, Inward No, Source, Product, Packed to Lorry kg, Actual Brought kg,
  Transit kg / Rs., Cost, Total Stock Value Rs., with totals and **⬇ Export to Excel**. Also included in the
  all-reports workbook and in Month-End (`Own_Shop_Stock_Inward_Report.xlsx` per shop + a sheet in the all-shops file).
- **📊 Own Shop Reports** (top bar): date range + one Own Shop or *All Own Shops Combined*:
  Shop Stock & Movement Log · Shop Sales & Profit (gross, discounts, net, retail cost of goods, gross profit, branch
  expenses, stock losses, net branch profit) · Shop Finance & Cash Balancing (per shop per day) · Shop Expense
  Breakdown · **Shop Day Cash Handover** (per session: shopkeeper, total sales, card / cheque / credit / cash,
  expected vs. handed over, actual shortage, manager decision, deducted from salary, unrecovered) · **Session Sales &
  Closing Stock** (per product: available, closing, sold, session price, sale value, gross profit). **Export to Excel**
  saves the report on screen; **All Reports** saves one workbook with a sheet each (Reports\Own Shops). Month-End also
  saves `Own_Shop_Cash_Handover_Report.xlsx` per shop.

## Installing on a new Windows PC
1. Copy the `DinithFarmApp` folder (from `DinithFarmApp_Clean_Install.zip`) to **`C:\DinithFarmApp\`** — not to
   Program Files (Windows write-protects that, and the app keeps its data in its own folder).
2. Double-click **`Setup_and_Install.bat`** (internet needed the first time). It finds Python 3.10+ (or installs
   Python 3.12 silently with `winget`, PATH included), creates a private `venv` in the folder, upgrades pip, installs
   `requirements.txt`, creates the empty database and puts a **Dinith Farm Distribution** shortcut on the Desktop.
3. Start the app from that shortcut (it runs **`Run_DinithFarm.bat`**, which starts `pythonw.exe` — no black window).
   First login **admin / 1234**; change it in Settings › Account & Backup.
- **Everything stays in the app folder** (`app_paths.py`; the .exe folder if frozen with PyInstaller):
  `dinith_farm.db`, `Backups\`, `Reports\`, `Printouts\`, `logs\error.log` (errors when started without a console).
- **A brand-new database contains only the defaults:** 27 Sri Lankan banks, categories Chicken / Pork / Sausages,
  5 expense categories, 6 job positions, the active session SES-001, the open payroll month and the admin login —
  no products, stock, bills, shops or other test data.
- **Moving existing data:** after setup, Settings › Account & Backup › *Restore Database from Backup* (a `.db` or a
  Month-End `.zip` / `.rar`) — or copy `dinith_farm.db` into the folder before the first start.

## Count Correction (physical stocktake)
- **Stock Adjustments** has three tabs: **Damaged / Expired** (write-offs only), **Count Correction** and **History**.
- **Count Correction** lists every product in one table (search + category filter): Product, Category, live
  **System Stock (kg)**, editable **Actual Physical (kg)**, **Difference** (+ green surplus / − red deficit) and
  **Variance (Rs.)** = difference × buying price. Click a row and type the scale weight — Enter or ↓ saves it and opens
  the next product, ↑ goes back, Delete clears a row; blank rows are skipped. **Counts can only be equal to or LOWER than the
  system stock** (shortages) — a higher count is refused on screen and when saving; extra stock must come in
  through Inward Stock (GRN). **Save Count Correction Batch** saves all
  products whose count differs as ONE batch (`CC-001`, date + time + notes) and sets Main Stock to the counted kg.
- Separate tables `count_corrections` / `count_correction_items`; Stock Log type **Count Correction**. Not tied to any
  session: never part of session loss, unload shrinkage, Session End figures or session / layered P&L (date-range
  P&L shows it only as a memo line). Blocked for dates in a closed month or in the future.
- **Reports Center › Count Correction Report** (date range, Batch ID, category, product; Excel export): batch, date /
  time, product, system stock before, actual counted, difference, buying price, variance; footer Total Surplus,
  Total Deficit, Net. Month-End adds `01_Main_Wholesale_Reports/Count_Correction_Report.xlsx`.

## Login (single user)
- The app opens on a login card (Dinith Farm — Meat Distribution): Username, Password (• masked, *Show Password*),
  **Login** or Enter. A wrong entry shows *Invalid Username or Password* in red. After login there are no
  restrictions — every screen and module window (Finance, Own Shops, Payroll, Settings, Backups) is fully open.
- First start: `user_account` gets one account — username **admin**, password **1234** (salted PBKDF2-SHA256 hash).
  Change it in **Settings › Account & Backup › Account Security** (current password + new + confirm; the username
  can be changed too). A red note reminds you while the default password is still in use.
- **🔒 Logout / Lock App** (bottom of the sidebar) covers the whole window with the login card and hides the
  Finance / Own Shops / Payroll windows until the password is entered again; everything comes back as it was.

## Month-End (whole business) & Backup / Restore (anytime)
- **Month-End** (main window › CLOSING) closes one calendar month for the Main Warehouse, Finance, every Own Shop and
  salary advances at once. Pre-close checks: every route of the active session unloaded & closed, and every Own Shop's
  open session holding no entries of that month (run Close Shop Day first) — the button stays disabled until all ✗
  items are fixed. Warnings: month not ended yet, unsettled bills, earlier unclosed months.
- Closing writes `month_closings` (locks: no bill, GRN, adjustment, lorry load, unload, payment, expense, loan
  installment, Own Shop entry or salary advance dated in that month can be added, changed, cancelled or deleted) and
  `month_closing_balances` — Main Warehouse stock, each Own Shop's stock, shop credit dues, supplier payables and
  uncleared cheques (in & out) carried into the next month.
- Month-End no longer makes a backup archive (the old `.rar` / `.zip` packaging has been removed).
  **📁 Export Month Reports to Folder…** is optional and works any time. It writes the month's Excel reports to a
  folder you choose: `01_Main_Wholesale_Reports`, `02_Own_Shops_Reports`, `03_Finance_Accounts_Reports`,
  `04_Payroll_Salaries_Reports`, plus closing balances once the month is closed. Every report is also in the Reports
  Center at any time.
- **💾 Backup Database Now (save anywhere)** is in Settings › Account & Backup, as the **💾 Backup Now** button in
  the left menu, and on the Month-End screen.
  - A Windows *Save As* dialog lets you pick any folder or drive (Desktop, D:, a USB flash drive). The file name is
    `DinithFarm_FullBackup_YYYY-MM-DD_HHMM.db`.
  - The copy uses SQLite's online backup API and is integrity-checked, so it is safe while the app is open. It holds
    every record of every module (Wholesale, Finance, Own Shops, Payroll, Farm) up to that moment.
  - `last_backup_date` is saved in `app_settings`, and each backup is listed under **Backup history** with its path
    and size.
- **Daily backup reminder**: after login, if no backup was taken today, a non-blocking pop-up says how many days it
  has been since the last backup. It offers **Backup Now (Choose Location)** or **Close / Remind Me Later**.
- **♻ Restore Data from Backup File (.db)**: pick a backup file.
  - The file is checked first: it must be real SQLite, healthy, and have the Dinith Farm tables. Old Month-End
    `.zip` files still work.
  - The current data is saved as `Backups\pre_restore_safety.db` (plus a timestamped copy), then the backup is copied
    in and upgraded to this app version.
  - The app restarts, so every screen continues from the exact moment of that backup. The backup's username and
    password come back with it.

## Input validation (all modules)
- **Live keystroke filters** (ui_common `add_input_rule`): phone fields accept digits only, max 10; NIC accepts
  9 digits + V/X or 12 digits; cheque numbers digits only, max 6; dates digits and '-' only (typing 20261116 becomes
  2026-11-16); money / kg fields accept numbers only. Leaving a field that is incomplete or wrong turns its border red.
- **Save checks** (database.py `clean_phone`, `clean_nic`, `clean_email`, `clean_cheque_no`, `check_not_future`,
  `clean_name`): Sri Lankan phone = 10 digits starting with 0 (Shop, Supplier, SR, Employee, company phone; spaces in
  old records are removed on save); NIC old/new format and unique per employee; email optional but must look like
  name@domain.com; cheques = exactly 6 digits, a registered bank, maturity date not before the bill / GRN / payment
  date, and no duplicate number for the same bank (a bounced cheque may be re-entered); GRN, inward, expense, shop
  sale and salary-advance dates must be real YYYY-MM-DD dates and not in the future; names are trimmed and can't be
  blank. When a save is refused the message names the problem and the failing field is outlined in red with the
  cursor placed in it.

## Employee Loans (Staff & Payroll › Employee Loans) — separate from salary advances
- **Issue a loan:** Employee, Loan Date, Start Payroll Month (e.g. 2026-11), Total Loan Amount, and either the Monthly
  Installment or the Number of Months (the installment is worked out, rounded up to the cent), Disbursement Method
  (Cash, Bank Transfer, or Cheque with bank from the Bank Registry, cheque no. and date) and notes. Numbered ELN-00001.
- **Finance sync:** every loan is written at once to Finance as a **Staff Loan Disbursement (Cash/Bank Outflow)**
  (`finance_cash_flows`, CF-00001: date, employee, loan ID, method, amount); a cheque also goes to the Cheque Tracker
  (Outgoing). It reduces cash / bank but is **not** an operating expense, so the P&L is unchanged. A loan can be deleted
  only before any repayment (its Finance entry and pending cheque go too; also after its cheque bounced).
- **Loans table:** Loan ID, Employee, Total Loan, Monthly Installment, Total Paid So Far, Remaining Balance, Status
  (Active / Completed). Select a loan to see its repayments and record an **Extra / Direct Repayment** (Cash or Bank
  Transfer) → Finance **Staff Loan Cash/Bank Inflow**. A loan paid off becomes Completed.
- **Payroll sheet:** new column **− Loan Installment** (next to Salary Advances, Route Shortages and Shop Cash
  Shortages). Each Active loan with Start Month ≤ the payroll month deducts min(installment, remaining balance), so the
  last installment never over-deducts. **Pause / Adjust…** (loan installments box) skips or changes one loan's
  installment for the open month with a reason; the balance simply carries on.
  Net Payable = Base Salary + Bonuses − Salary Advances − Loan Installment − SR Route Shortages − Shop Cash Shortages.
- **Payroll Month-End** writes each installment to `employee_loan_repayments` (ELR-…, linked to the payroll month),
  reduces the Remaining Balance and marks a loan reaching 0.00 as Completed. The payslip shows *Loan Installment
  Deducted* and *Remaining Loan Balance*; the payroll Excel (and Month-End `04_Payroll_Salaries_Reports`) has an
  **Employee Loans Summary** sheet.
- **Finance › Staff Loan Cash Flows** lists every disbursement and direct repayment. **Financial Reports › Cash & Bank
  Flow** shows every money movement split Cash vs Bank (shop receipts, staff loan repayments in; supplier payments,
  expenses, bank loan installments, salary advances, staff loan disbursements out) with net cash / net bank; Month-End
  saves it as `03_Finance_Accounts_Reports/Cash_and_Bank_Flow.xlsx` with the staff loan movements sheet.

## Damaged / Expired stock in the Session report
- The **Session Financial Report** shows route values only: Damaged and Expired stock are **not** deducted from the
  session's profit (a memo line shows what was recorded in the session). They are still deducted in **Month-End** and in
  the date-period Profit & Loss (*less Damaged / Expired stock (at cost)*).

## Route Cash Handover (Finance › Route Sale Settlements)
- Route Sale Settlements has two views: **Bill Settlements** (Cash / Cheque / Due per bill, as before) and **Route Cash
  Handover**. A warning next to the title lists every route whose cash still needs verifying.
- Route Cash Handover lists every route of the chosen session with its SR. Select one:
  - **Expected Cash to Hand Over (Rs.)** (read-only) = cash settled on this session's bills of the route + (ticked by
    default) cash collected in this session on older due bills of the same route.
    **minus Current Session Expenses paid in Cash from this route's cash** (fuel, meals … entered in Finance ›
    Operating Expenses). When the session has more than one route, the expense form asks *Paid from which route's cash?*
    (one route → picked automatically). Cheque / bank-transfer expenses and Monthly Overheads never touch the handover.
    Adding an expense after the handover was saved turns the route to *Re-verify*. Handovers of closed sessions keep the
    figures they were verified with.
  - Type **Actual Cash Handed Over by SR (Rs.)**; **Actual Cash Shortage (Rs.)** = Expected − Handed Over shows live in
    red (0.00 when the SR hands over enough; any excess shows as *cash over*).
  - **Save Route Cash Settlement**: with a shortage a dialog shows *Actual Cash Shortage Detected: Rs. X* and asks
    *Do you want to charge this cash shortage to [SR]'s Salary?* — **No** saves SR Salary Deduction = Rs. 0.00 (an
    unrecovered company cash variance); **Yes** shows **Amount to Deduct from SR Salary (Rs.)**, pre-filled with the full
    shortage and editable down to a part (never more than the shortage).
  - Every bill of the route must be settled and the lorry unloaded & closed first. If more cash is settled on the route
    after saving, the route shows *Re-verify* and must be saved again (it can be re-saved until Payroll deducts it).
- Records: `route_cash_handovers` (RCH-00001 …: session, route, SR, expected, handed over, shortage, charged, approved
  deduction, status). A charged deduction appears in Finance › SR Shortage Ledger as **Route Cash Handover Shortage** and
  in Staff & Payroll on the SR's employee (via the SR link in Employees) next to SR route shortages and advances, with
  session, route, date, actual shortage and approved deduction; it prints on the payslip. Payroll Month-End marks it
  Deducted. If the SR is not linked to an employee the save warns you; the deduction waits until the link is made.
- **Complete Session End is blocked** while any route with settled bills has no saved (or an out-of-date) Route Cash
  Handover; the Session End screen and the error message list each Route / SR still pending.
- **Reports:** the Session Financial Report / Profit & Loss show a *Route Cash Handover* block and a dedicated
  **Route Cash Handover & Shortages** table (Session ID, Date, Route, SR Name, Expected Cash, Actual Handed Over, Actual
  Cash Shortage, Charged to SR Salary, Unrecovered Company Cash Variance, with totals), also in its Excel export. The
  unrecovered part is deducted in the profit layers as *Unrecovered route cash variance*. The same table is a report of
  its own in Financial Reports, and Month-End saves `03_Finance_Accounts_Reports/Route_Cash_Handover_and_Shortages.xlsx`
  (the P&L file includes it too).

## Prices: live defaults for new entries, locked prices for history
- **Live default-price sync.** Saving a new Buying or Selling Price in the Product Registry reaches every open entry
  screen at once — no restart: Inward GRN (pre-filled cost), Billing (pre-filled selling price), Route Unload & Close
  (shrinkage at buying / SR shortage at selling price), Stock Adjustments & Count Correction, and in Own Shops: Shop Stock
  Inward (Warehouse Dispatch values, Direct Supplier cost), Day Sales & Closing Stock (session price = the shop's
  retail price unless typed for this session) and Shop Stock Adjustments. Unsaved lines that still carry the old default
  move to the new price; any price you typed yourself (an override) is kept. A shop with its own retail price
  (Branch Live Stock) keeps that price.
- **Historical price snapshots.** Every transaction line stores `buying_price_at_time` and `selling_price_at_time`,
  written by the database itself the moment the line is saved (SQLite triggers, so no screen can forget): GRN lines
  (`purchase_items`), bill lines (`sales_items`), returns, lorry loads, route unload lines, unload shrinkage,
  SR shortages, stock adjustments, count corrections, and in Own Shops inward lines, adjustments, sale lines, scale
  counts, the session closing lines and the shop stock log. Rows saved before this upgrade took the price they had
  already stored (cost / price on the line); only where a line never stored a selling price was the registry price
  of the upgrade day used, once.
- **Reports never use today's price for the past.** Revenue, cost of goods, shrinkage, losses and profit come from the
  saved line prices. A closed session keeps the stock value saved when it ended; Own Shop closing stock is valued at
  the buying price saved on its last movement. Only "Current Live Stock" style screens value stock at today's price.
- **Product Registry › Price History** lists every price change (old → new buying / selling, when, and the session
  that was active) — table `product_price_history`.

## Farm Management (separate window, completely standalone)

Opened only from the green **Farm ↗** button in the main sidebar. It has its own left menu:
**Home · Batches · Daily Flock & Weight · Booster · Farm Costs & Balance · Farm Reports**.

**Isolation.** Farm data lives only in new `farm_*` tables (`farm_batches`, `farm_daily_flock`, `farm_bird_sales`, `farm_buyer_payments`, `farm_booster_ledger`, `farm_ledger`, `farm_categories`, `farm_settings`, `farm_audit`), created
the first time the Farm window opens. Farm screens use their own database connection, so a Farm save never refreshes
or notifies any company screen. Nothing appears in Billing, Stock, Products, Sessions, Own Shops, Finance, Payroll, the
Notification Bar, the Reports Center or Month-End, and no company table is read or changed.

- **Home**: totals (active batches, live birds, losses) plus one card per active batch showing Day #, starting chicks,
  current live count, latest average weight and farm-recorded costs.
- **Batches**: create and edit batches with Batch Code (the next free BATCH-00N is suggested), Placement Date,
  Starting Chick Count, Breed, Source Notes, Comments and Status (Active / Completed). The overview table shows the
  same figures; double-click a batch to open its ledger. A batch can only be deleted while it has no ledger lines.
- **Daily Flock & Weight** (the chick-count book):
  - Pick the batch at the top. The Date defaults to the day after the last line, and older dates are allowed.
  - Batch Day # = Date − Placement + 1. It fills itself in, and you can type over it.
  - Average Bird Weight in **g or kg**. Switching the unit converts the number (150 g ⇄ 0.150 kg), and the ledger shows
    each weight in the unit it was entered. Sample Size and individual sample weights are optional.
  - Chicks Added / Daily Deaths / Other Removals all default to 0. The **Previous Balance** and **Closing Chick
    Balance** are shown live before saving.
  - A closing balance below 0 is blocked. Saving a second daily line for the same batch and date asks first.
  - **Count Correction / Adjustment**: enter the physical recount and a **mandatory reason**. The book balance is set
    to the recount on that date. The line shows in orange with the difference and is written to the audit trail.
  - Click any line to edit or delete it. Balances are recalculated in date order, so a missed day typed in later
    lands in the right place.
- **Backfilling older paper pages** into a running batch:
  - **Placement Date and Starting Chick Count can be changed at any time** in Batches. Every Day # that followed
    the old placement date is renumbered (Day # typed by hand is kept), and all running balances are recalculated.
    The placement date can't be later than the first Daily Flock / Bird Sales line; the message names that date.
  - Every ledger is sorted strictly by **Date**, then by entry order within the same date: Daily Flock, Booster,
    Farm Costs & Balance, and Bird Sales. Adding, editing or deleting an older line recalculates every later Closing
    Chick Balance, Booster Remaining Balance and Farm Running Balance from the earliest date forward.
  - If an older line would make a **later** date go negative, saving is blocked with the exact date. For example:
    *"This change on 2026-11-11 would push a LATER date negative — BATCH-001 · 2026-11-17 (Day 8): the live bird
    balance would be −21 … or a paper line that was skipped before that date."* The Booster stock check works the
    same way.
  - **⚡ Quick Backfill** keeps the batch and advances the date after each Save, so a month of pages takes seconds:
    - Daily Flock: jumps to the next day without a daily line.
    - Booster: same booster, date + 1 day.
    - Farm Costs: keeps scope, batch, category and payment note; same date or + 1 day.
  - Daily Flock shows **"⚠ N day(s) without a daily line — first YYYY-MM-DD (click to fill)"**. Click it to open
    that date.
- **Bird Sales / Harvests** (`farm_bird_sales`, `farm_buyer_payments`): a batch can be sold in several dispatches
  (e.g. Day 28, Day 31, Day 35). Open it from the menu, or with **Record Bird Sale** on Batches, Daily Flock or a
  Home card.
  - **Sale fields:**
    - Sale ID (FS-001 …), Batch, Sale Date (older dates allowed) and Batch Day # (filled in, editable).
    - Buyer, Birds Sold. This can't be more than the live count on that date.
    - Total Live Weight (kg), with Avg Weight per Bird shown.
    - **Rate per kg** or **Rate per Bird**. The Total Sale Value is calculated; type over it for a manual value, or
      use **↺ auto** to go back.
    - Payment Mode **Cash / Paid in Full**, **Credit (Pay Later)** or **Partial Payment** (with Amount Paid Now).
      Remaining Buyer Balance Due is shown, plus Notes.
  - **Outstanding Farm Buyer Dues** sits below the form: buyer, batch, sale date, sale value, paid so far and
    balance due. **All Sales** lists every harvest.
  - **💵 Record Buyer Payment** records a later installment: payment date, amount (up to the due) and method / notes.
    Its list also lets you delete a later payment.
  - **Kept in step automatically:**
    - **Live count:** birds sold come off the live count. On Daily Flock & Weight they show as their own **Birds
      Sold** column (blue). Closing = Previous + Added − Deaths − Other Removals − Birds Sold. A sale on a day without
      a daily line gets its own line.
    - **Mortality %** stays deaths ÷ starting chicks, and the Booster Dosage Calculator uses the reduced live count.
    - **Receipts:** every amount received, at the sale and later, goes into Farm Costs & Balance on the date it was
      received. It is a *Bird / Farm Sales Receipt* inflow of that batch, shown in blue. These lines can only be
      changed in Bird Sales, so the buyer's balance always matches.
    - **Deleting a sale** puts the birds back and removes its payments and receipts.
    - **Batch Completion Prompt:** when a sale brings the live count to 0, the app asks *"All birds in this batch have
      been sold. Mark batch as Completed?"*
- **Booster** (`farm_booster_ledger`): a stock & usage book for each batch.
  - Each line has Date, Booster Name / Type, Unit (ml, g, L, packets, doses …), Stock Received / Filled, Amount Used,
    Amount Wasted and Notes.
  - Amounts accept decimals or paper-book fractions: `1/2`, `2 1/2`, `3 1/4`, `4-1/2`, `½`. They show as fractions
    (93 3/4) on screen, in Excel and in PDFs.
  - Remaining Balance = Previous + Received − Used − Wasted, kept separately for each batch and booster. Stock can't
    go below zero, and a booster keeps one unit within a batch.
  - The **Dosage Calculator** reads the batch's current live count. You enter the Dosage Rate from your own label or
    vet instructions and choose per 1 chick or per 1,000 chicks. It shows the Calculated Suggested Requirement as a
    reference only: nothing is pre-filled and the figure is never saved.
- **Farm Costs & Balance** (`farm_ledger`, `farm_categories`, `farm_settings`): the farm's own money book.
  - **Internal Farm Ledger Balance — Not Synced to Company Finance.**
  - Each entry has a Date (older dates allowed) and a Scope: a Specific Batch or Farm Overall.
  - Fields: Category, Description, optional Qty × Unit Price (fills the amount automatically, or type a lump sum),
    Expense / Outflow or Receipt / Inflow (one per line) and Payment Note / Method.
  - **Categories…** manages the pre-seeded list (Chicks, Feed (Starter / Finisher), Medicine (Beheth), Vaccine /
    Booster, Paddy Husk / Litter (Dahaiya), Water / Utilities, Labor / Wages, Transport, Equipment / Repairs, Bird /
    Farm Sales Receipt, Other). You can add or rename categories, hide unused ones, and delete any category with no
    entries. A category's type (Expense / Receipt / Both) decides where Qty × Price goes.
  - An optional **Farm Opening Balance** can be set.
  - Running farm balance = Opening + receipts − expenses, in date order. It may go negative. Each batch also has its
    own running balance.
  - Cards show the Farm Overall and Selected Batch ledger balances. A batch's Total Farm Costs come from its expenses
    here.
- **Farm Reports**: filter by All Batches or one batch and by a From–To date range. Each report has **Export Excel**
  and **Print / PDF**, and **Export All 6 Reports** puts them in one workbook. Files go to `Reports\Farm\` and stay
  out of the company Reports Center and Month-End.
  1. Batch Summary & Live Flock Status: starting chicks, added, deaths, mortality %, live count, latest weight, age,
     total batch cost and cost per live bird, as at the To date.
  2. Daily Flock, Mortality & Average Weight History, laid out like the paper chart, with daily and cumulative
     mortality %.
  3. Booster Stock, Usage, Waste & Remaining Balance: per batch and booster, plus the ledger lines.
  4. Farm Expenses, Receipts & Running Balance Ledger, with the balance brought forward.
  5. Farm Costs Breakdown by Category & Batch: expenses and receipts pivots, plus totals and cost per bird for each
     batch.
  6. **Full Batch Profitability Summary**: for one batch or all batches, and a date range.
     - **Summary card:** billed sales revenue, cash collected, pending buyer credit, total direct batch costs, and
       Direct Batch Net Profit / Loss.
     - **Shared overheads:** tick **Include Shared Farm Overall Costs** to share out the Farm Overall expenses of the
       period. Choose an equal split across the batches active in the period, or a custom % per batch. The card then
       adds the shared amount and True Net Batch Profit After Farm Overheads.
     - **KPIs:** birds placed, birds sold, deaths and mortality %, live weight sold, average weight at sale, cost per
       kg produced, and net profit per bird sold.
     - **Tabs:** Revenue (every partial harvest), Direct batch costs by category (Chicks, Feed, Medicine,
       Vaccine / Booster, Paddy Husk / Dahaiya, Utilities, Labor, Other) and a per-batch comparison.
  Also available: Farm Change History (audit trail).

### Farm — FCR tracking & Batch Worker Pay Sheets (farm-only)

Everything below lives in its own `farm_*` tables (`farm_batch_fcr`, `farm_fcr_pay_rates`, `farm_batch_workers`,
`farm_batch_payments`, `farm_batch_payment_lines`). Nothing is written to Staff & Payroll, Company Finance,
Wholesale, Own Shops, Dilini Farm or Live Processing. The only outside read is the employee name list (read-only),
used to fill the worker dropdown; the name is copied as text.

- **Daily Flock & Weight › FCR Tracking (Day-by-day):** one row per day from Day 0 to the batch's current age (no Day 70 limit): Avg Weight (from the daily entries),
  Cumulative Food per bird (double-click to type it, in g, or e.g. `1.85kg`), FCR = Food ÷ Weight to 3 decimals
  ("—" when there is no weight), and a guide weight/FCR with the difference. The guide curve is an approximate
  broiler guide for Day 0–70 (blank after Day 70); it can be replaced with your breed's chart.
- **Farm Settings › FCR Worker Payment Rates (Per 1,000 Birds):** 50 default rows from 2.00 → Rs. 0 to
  1.51 → Rs. 98,000. Double-click a rate to change it; add, delete, or reset to the defaults.
  FCR above 2.00 pays Rs. 0. Below the lowest FCR in the chart, the lowest row's rate is used. A missing FCR row uses
  the next higher (worse) row.
- **Assign Worker(s):** on Batches, in Worker Pay Sheets and in the pay sheet window. Pick an employee or type
  any name; for a shared batch give split % that total 100.
- **Generate Batch Worker Pay Sheet:** offered automatically when the last birds are sold, or from Batches /
  Worker Pay Sheets. The Final FCR is the last FCR-table day (rounded to 2 decimals). It also shows
  Total Feed kg ÷ Total Live Sold kg as a reference (feed kg = the qty on Feed lines in Farm Costs), and you can
  override it with a reason. Payout = (Eligible Birds ÷ 1,000) × rate. Eligible Birds = Total Birds Sold, or
  Starting Chicks Placed. An optional bonus/adjustment needs notes. The rate is snapshotted; chart edits never
  change a saved sheet.
- On confirm, one **Labor / Wages** expense per worker is posted to Farm Costs & Balance for that batch
  (source WORKER_PAY, protected from editing — cancel the pay sheet instead).
- **Worker Pay Sheets** section: list, printable PDF, Excel, cancel (with reason).
- **Farm Reports › Farm Worker Batch Payments:** by pay sheet and by worker, with Excel export.

## Live — Chicken & Pork Processing Runs (separate window, completely standalone)
Opened only from the orange **Live ↗** button in the main sidebar. It has its own menu: **Home · Chicken
Processing · Pork Processing · Live Suppliers · Run History & Reports · Live Settings**.

**Isolation.** Live uses only new `live_*` tables (`live_suppliers`, `live_settings`, `live_pork_categories`,
`live_runs`, `live_run_rows`), created the first time the Live window opens, and its own database connection.
- It never reads or changes the wholesale Suppliers, shops, products, stock, Farm, Own Shops, Finance, Payroll,
  Sessions, the notification bar, the Reports Center or Month-End.
- Destinations and buyers are free text.
- Every run saves its own weights, prices, ice and yield percentages, costs, supplier and rounding mode, plus the
  full calculation. Changing the Live defaults later never rewrites a saved run.

**Live Suppliers**: a Live-only registry (LS-001 …) with name, animal specialty (Chicken / Pork / Both),
contact / location and notes. A supplier can be hidden (Active off). Runs can also use a one-off supplier name
typed in directly.

**Destinations / Buyers** (🏪 in the Live menu): a Live-only list (LD-001 …) with name, contact / location,
notes and Active.
- Registered names appear first in the Destination / Buyer list on Chicken and Pork rows. You can still type any
  name.
- Renaming a destination updates the saved runs' rows. Deleting it only removes it from the list.
- Nothing here is linked to the shops or customers of other modules.

**Run header (Chicken & Pork)**: Date (older dates allowed), Run ID (LIVE-YYYY-001 …), Live Supplier and
Reference, Number of Animals, Total Live Weight (kg), Live Buying Rate (Rs./kg), and Live Purchase Cost (weight ×
rate). Costs are Transport, Waste and Other. The rounding mode is chosen per run.

**Chicken Processing**
- **Output rows** are entered by destination, separately for **ON (Skin On)** and **S/L (Skinless)**:
  - ON rows: ON kg and count, plus Liver, Gizzard, or one combined Li/Gi weight.
  - S/L rows: S/L kg and count.
  - S/L rows also take Liver / Gizzard / Li/Gi weights.
  - **Include Li/Gi & By-Product Weight in Gross**: a tick box, on by default, saved with the run. When it is on,
    each style's by-products are added to that style's gross (ON and S/L) before the ice weightage.
  - **Cost price → Selling price**: below the processing costs, each style shows its **Cost Price per kg**: the
    ledger whole-rupee figure (or 2 decimals in Full Precision), the exact break-even price, the allocated cost ÷
    pricing weight, and the cost per bird. Type the Selling Price there to see the profit per kg, total profit and
    revenue straight away.
- **Defaults** (Live Settings; can be changed per run): ON ice 3%, S/L ice 2%, ON yield 80%, S/L yield 70%.
- **Step-by-step calculation**, updated live on the right of the screen:
  1. ON gross, ON ice deduction, ON net; S/L gross, S/L ice deduction, S/L net.
  2. Live weight allocated to ON = ON net ÷ ON yield. S/L allocation = live weight − ON allocation.
  3. Expected S/L = S/L allocation × S/L yield. S/L Yield Variance is shown in kg and %, positive above expected
     and negative for a shortfall. The implied ON expected output and its difference from the actual ON net are
     shown too.
  4. Costs: total run cost; ancillary cost per bird = (transport + waste + other) ÷ animals; average cost per bird.
     ON / S/L allocated cost = allocated live kg × rate + count × ancillary per bird, then cost per bird. A check
     confirms ON + S/L = total run cost.
  5. Pricing: pricing weight, exact and displayed cost price per kg, selling price, profit per kg, revenue, and
     profit (shown in red when it is a loss).
  6. Total run profit is reconciled against total revenue − total run cost.
- **Warnings**: a banner appears when ON + S/L counts don't equal the run's animals, or when the S/L allocation
  goes negative. Saving then asks first.
- **Rounding modes**:
  - *Match Ledger (whole kg)*: net output and the ON allocation are cut to 1 decimal as in the book. The pricing
    weight is the whole kg (rounded down), and the cost price is shown in whole rupees. Profit always uses the exact
    cost price.
  - *Full Precision*: exact figures throughout.
- **Built-in check** (Live Settings): the engine reproduces the 18/11 yield run (ON allocation 205.8, S/L 398.9,
  expected 279.2, +13.1 kg) and the 19/11 pricing run (total cost Rs. 309,646.50; ON Rs. 95,581.50 at Rs. 810/kg;
  S/L Rs. 214,065 at Rs. 918/kg; revenue Rs. 327,490; profit Rs. 17,843.50).

**Pork Processing**
- Chicken ice and yield figures are never used.
- You set up Pork output categories in Live Settings (Pork Leg, Loin, Head, Belly, Curry Cut, Fat …), each with an
  optional Ice % and optional Expected Yield %. They start blank (unset).
- Rows have category, destination, gross kg, ice %, yield % and selling price per kg.
- A **Cost Allocation Method** must be chosen for every run and is shown in its summary and reports:
  - *By Net Output Weight %*.
  - *By Live Weight Allocation*: net ÷ category yield; needs a yield on each category used.
  - *Run-Level Overall Cost Only*.

**Run History & Reports**
- **Filters**: Date range, Animal and Live Supplier.
- **Run History**:
  - Click a run to see its full calculation summary and its destination or category rows.
  - Buttons: **Open / Edit Run** and **Delete Run**.
  - Export: **Excel** (run list + supplier report + one sheet per run) and **Print / PDF**.
- **Supplier Quality & Yield Report**: for each supplier, it shows:
  - runs and animals; live kg and average live kg per animal;
  - net meat output and Meat Recovery / Dressing Yield %;
  - average S/L yield variance in kg and %;
  - average waste cost per animal;
  - average net profit per kg and per animal.

  Suppliers are ranked by dressing yield within each animal type, and top performers are shown in green. It exports
  to Excel and PDF.
- Files are saved in `Reports\Live\`.

## Staff & Payroll (separate window)
- **Staff & Payroll ↗** (sidebar, under Own Shops) opens its own window. Payroll runs by payroll month (YYYY-MM);
  exactly one month is open at a time, independent of sessions and the inventory Month-End.
- **Job Positions:** editable list (Sales Representative (SR), Driver, Storekeeper, Computer Operator, Shop Cashier,
  Butcher/Helper to start). Tick "Sales Representative position" on any position whose holders have SR profiles.
- **Employees:** EMP-001 …, full name, NIC, phone, job position (searchable), assigned location (Main Warehouse or an
  Own Shop), base monthly salary, Active / Inactive. For an SR position choose the **SR Profile Link**: an existing
  SR (`sales_reps`, matched by name automatically) or *Create new SR profile* — their Route Unload & Close
  shortages then flow into payroll.
- **Salary Advances:** ADV-00001 …, employee, date, amount, Cash / Bank Transfer, notes. Unrecovered advances are
  summed per employee for the open payroll month (an advance dated in a later month waits for that month).
- **Bonuses & Allowances:** any label (Sales Target Bonus, Attendance Bonus, Overtime … or your own) + amount, per
  employee for the open month — base salaries are not changed.
- **Monthly Payroll Sheet:** Base + Bonuses − Advances − Shortages = Net Payable for every active employee.
  *Shortages* = SR Route Shortages + **Own Shop Cash Shortages** the manager charged at Close Shop Day (shown with the
  shop, session number, date, actual shortage and the manager-approved deduction; the difference shows as *Waived*;
  Adjust / Waive… can still change the deduction with a reason). Month-End marks them Deducted.
  Select an employee to see the breakdown; SR shortages (pending, period up to the payroll month) show Shortage No.,
  Session, Date, Route, Product, kg and value. **Adjust / Waive…** waives part or all of one shortage with a reason;
  every adjustment is kept (Audit trail, History & Audit). **Payslip (selected)** / **Print All Payslips** make A5
  PDF payslips (Printouts\Payroll\YYYY-MM); **Export Payroll to Excel** saves the sheet + bonus / advance /
  shortage detail sheets.
- **Complete Payroll Month-End:** marks the month's advances and SR shortages *Deducted / Settled* (the Finance SR
  Shortage Ledger can no longer undo them), locks the month (closed months show a frozen snapshot; payslips reprint
  from it), carries a negative net forward as next month's advance, saves *Reports\Payroll\Payroll_Summary_YYYY-MM.xlsx*,
  optionally posts the total net salaries to Finance as a **Monthly Staff Salaries** monthly overhead expense, and
  opens the next payroll month.
- Tables: `job_positions`, `employees`, `salary_advances`, `payroll_items`, `payroll_shortage_adjustments`,
  `payroll_months`, `payroll_lines`, `payroll_line_items`, `payroll_audit_log` (payroll_db.py, payroll_window.py,
  payroll_print.py).

## Bank Registry
- **Settings › Manage Banks** lists every bank (name, optional short code, Active/Inactive). Add a bank, select one
  to rename it or change its code, or **Deactivate / Activate** it. It starts with 27 Sri Lankan licensed commercial
  and specialised banks (BOC, People's Bank, ComBank, HNB, Sampath, Seylan, NTB, NDB, DFCC, PABC, Union Bank, Cargills,
  Amana, NSB, RDB, HDFC, SMIB, SDB, HSBC, Standard Chartered, Citibank, Habib, MCB, Indian Bank, IOB, SBI, Public Bank).
- Every cheque form uses a **searchable bank dropdown** of the *active* banks: Route Sale Settlements, Shop Due Ledger,
  Supplier payments, Operating Expenses and Bank Loan installments. Typing `BOC`, `Com` or `Sampath` filters at once;
  a cheque can't be saved with a bank that isn't in the list (checked again by the database layer).
- Both Cheque Trackers have an **All banks / bank** filter.
- Adding, renaming or (de)activating a bank updates every open bank dropdown immediately (both windows).
- Renaming a bank doesn't change cheques already saved; old cheques typed before the registry keep their text.

## Notification Bar & Alert Center
A compact **Alerts** bar sits under the session bar in both the main app and the Finance window. Badges are
red (urgent/overdue), amber (warning/upcoming) or grey (all clear):
`Checks: X Due Soon / Y Overdue` · `Stock: X Out | Y Low` · `Shop Dues: X Overdue` · `Supplier Dues: X Pending` ·
`Routes Open: X | Loans Due: Y`. They refresh every 60 seconds **and immediately after any save** (GRN, lorry load,
bill, route unload, settlement, cheque … — every database write notifies the bars). Click a badge, or
**View All Alerts**, to open the **Alert Center** on that tab:
1. **Check Countdowns** — every uncleared cheque (received and issued) by maturity date: check no., shop/supplier,
   amount, check date and a countdown (*Due Today*, *In 2 Days*, *3 Days Overdue*); click **✔ Mark Cleared** in the
   row to clear it. "Due soon" window = Settings › Alerts (default 3 days).
2. **Stock Alerts** — products at 0.000 kg (red, OUT OF STOCK) and below their **Low Stock Alert Level** (amber).
   The level is set per product in the Product Registry (default 20.000 kg).
3. **Aged Shop Dues** — every unpaid shop bill with date, amount, unpaid balance and age (*18 days old*); red when
   older than **Credit Warning Days** (Settings › Alerts, default 14).
4. **Aged Supplier Bills** — unpaid / part-paid GRNs with age and remaining payable.
5. **Operations & Loans** — lorries still out in the active session (red after 24 hours) and bank-loan installments
   overdue or due within 5 days.

## Unload shrinkage & SR shortages
- **Settings › Unload Tolerance** — *Allowable Unload Shrinkage Threshold*: either a **Percentage (%) of Total Loaded**
  (e.g. 0.5%) or a **Fixed Maximum (kg)** (e.g. 2.000 kg). It applies per product on each route unload; the screen
  shows a worked example. Changing it affects future unloads only (each unload remembers the rule it used).
- **Route Unload & Close** table: ID · Product Name · Total Loaded · Sold – All Bills · **Expected Unload**
  (= Loaded − Sold) · **Actual Unload ✎** (starts at Expected — double-click to type what the warehouse scale shows) ·
  **Shrinkage / Loss** · **SR Shortage**, all live. Missing = Expected − Actual: up to the allowed threshold it is
  Shrinkage, anything above is SR Shortage (e.g. threshold 2 kg, 10 kg missing → 2 kg shrinkage + 8 kg SR shortage).
  If the scale shows *more* than expected, the difference is recorded as a negative shrinkage (gain).
- **Confirm Unload & Close Route** adds only the **Actual Unload** kg to Main Warehouse Stock, records each shrinkage
  line in `session_shrinkage_adjustments` (session, route, SR, month; value at **buying price**) and each SR shortage
  in the **SR Shortage Ledger** (`sr_shortages`, SRS-00001 …; value at **selling price**) against the route's SR.
- **Finance › SR Shortage Ledger**: pending / resolved shortages by SR and session; select one or more and *Mark
  Recovered (cash)* or *Mark Deducted (salary)* (with date and notes), or *Undo*.
- **Profit**: shrinkage (at cost) and SR-shortage stock (at cost) are deducted as write-offs; recovered/deducted SR
  shortages are added back at selling price.
- **Reports**: Reports Center and Financial Reports → *Unload Shrinkage & SR Shortages* (per session or dates;
  shrinkage kg & Rs. per session, SR shortages kg & Rs. by SR and session, pending vs recovered). The Session report
  and the Month-End report include *Unload Shrinkage* and *SR Shortages* sheets and summary totals.

## Billing (Order Entry) — from lorry stock
1. Pick the **Route (lorry out)** — only routes whose lorry is loaded and not yet closed in the active session are
   listed (picking a shop picks its route too) — then the shop → **Enter**. The SR who took the lorry out is filled in.
2. Type a product (name or ID) → **Enter**. Only products on that lorry are offered; the line under the entry bar
   shows **Remaining in Lorry (kg)**; the price is pre-filled with the registered selling price.
3. Qty → **Enter** → price → **Enter** → discount → **Enter** adds the line.
   Discount can be rupees for the line (`150`) or a percentage (`5%`).
4. **Edit on the fly:** double-click Qty, Price/kg or Discount on any line (or select a line and
   press **Enter**). **Tab** moves to the next cell, **Enter** saves, **Esc** cancels.
5. Each line shows the live **Remaining in Lorry (kg)** after this bill. Lines selling below cost (or over the
   lorry) show in red.

6. **Route & Shop lock:** once the bill has at least one item, the Route and Shop boxes are locked (note: *Remove
   all items or save bill to change Route/Shop*). Removing every item, saving or clearing the bill unlocks them.
7. **Bill-Wide Discount** (below the table, on top of the item discounts): choose **Rs.** or **%** and type the value
   (default 0). The summary shows **Subtotal (after item discounts)**, the **Bill-Wide Discount** and the
   **Final Net Bill Total** (never below 0.00). The printed bill shows Gross → Item Discounts → Subtotal → Bill
   Discount → Net Bill Total. Finance (Route Sale Settlements, shop ledgers) and all reports use the Final Net Bill
   Total; product/category reports spread the bill-wide discount over the lines in proportion to their value.

**Stock rules for bills**
- Bills take their kg from the **route's lorry stock** (lorry stock = loaded − billed). **Main Warehouse Stock is not
  touched** — it was deducted when the lorry was loaded.
- A bill can't be saved (or a line added) if it would take more than is left in the lorry — add a Top-Up Load first.
- Editing a saved bill re-checks the lorry; cancelling a bill puts its kg back on the lorry.
- There are **no shop returns**: shops are billed only for what they kept.

## Sessions (replace Global Day-End)
A **session** is one delivery cycle — it can last 1, 2, 3 or more days, because vans sometimes come back days later.
- Exactly **one session is active** at a time. Its number and start date/time are shown in the bar at the top of
  the main app **and** the Finance window (*Session End ›* opens the Session End screen).
- Every new **lorry load, bill, route unload, inward invoice, stock adjustment, settlement / payment and
  session expense** is tagged with the active session.
- With **no active session**, lorry loading, bills, route unloads, inward stock, adjustments and session expenses are refused
  with a clear message — start a session first.
- When the app was upgraded, it opened **SES-001** automatically and put every not-yet-reconciled bill into it.
  Older, already-delivered bills simply show "—" as their session.

## Session routine (the strict pipeline)
1. A session is always open: the next one starts automatically when one ends (SES-00n, start date & time recorded). If none is active, *Start New Session* on the Session End screen.
2. **Step 1 – Lorry Loading (Warehouse → Lorry):** choose the Route and SR, add the products and kg, *Save Load*
   (LOAD-00001 …). The kg leave the Main Warehouse (Stock Log: *Lorry Loading*) and become the route's lorry stock;
   the Storekeeper Loading Sheet prints. Loading the same route again in the session is a **Top-Up Load**.
3. **Step 2 – Order Entry / Billing (Lorry → Shops):** as the SR reports each shop's sale, bill it from that
   route's lorry (see *Billing*). Bills can be entered over several days.
4. **Step 3 – Route Unload & Close (Lorry → Warehouse):** pick the route; the product summary shows Total Loaded,
   Total Sold across all shop bills and **Unload Remaining in Lorry = Loaded − Sold**. *Confirm Unload & Close Route*
   (UNL-00001 …), in one go:
   - adds the remaining kg back into Main Warehouse Stock (Stock Log: *Route Unload*)
   - marks all the route's bills Delivered → they appear in **Finance › Route Sale Settlements** (never before), and
     each bill is posted to its shop's credit ledger
   - marks the route **Closed/Unloaded** for the session (no more bills or top-ups for it)
   Then record Cash, Cheque(s) and/or Due for each bill in *Route Sale Settlements*.
5. **Complete Session End** (Session End screen). An automatic check runs first:
   1. has every route lorry loaded in this session been through **Route Unload & Close**?
   2. have all bills of the closed routes been processed in **Route Sale Settlements** (Cash, Cheque or Due)?
   (plus: nothing unsaved on other screens). Anything pending blocks it and is listed by route with the bill numbers,
   with buttons to jump to Route Unload & Close or the Settlements screen. When everything is clear it records the
   end date & time, **locks** the session (its bills and session expenses can't change), opens the **next session
   (e.g. SES-002) automatically**, and writes
   **Reports/<YYYY-MM>/Session_SES-00n.xlsx** (Summary, Session Profit & Loss, Bills, Bill Items, Sales by Product,
   Session Expenses, Lorry Loading, Route Unloads, Purchases, Adjustments, Stock Movements, Stock, Shop Balances)
   . Collecting a shop's remaining Due later (Shop Due Ledger) is still allowed and is recorded in the new session.
6. **Month-End:** pick the month → *Create Month-End Backup*: writes **MonthEnd_<month>.xlsx** (summary, the
   month's layered **Profit & Loss** incl. monthly overheads and loans, **Sessions** of the month with each
   session's profit, **Expenses** (session + overheads), daily summary, sales by shop and product, purchases,
   adjustments, stock, balances) and packs the database (a safe copy),
   `Reports/<month>` and that month's printouts into **Backups/DinithFarm_MonthEnd_<month>_<time>.rar**.
   RAR needs WinRAR installed (`C:\Program Files\WinRAR\Rar.exe`); without it the backup is a **.zip**.
   *Copy Selected to USB / Folder…* copies it to a pen drive. To restore: close the app and copy
   `database\dinith_farm.db` from the backup over the one in the Dinith Farm folder.

**Unsaved work:** if you leave a screen (or close the app) with an unsaved bill, inward invoice, stock
adjustment or typed returns, the app reminds you. Stock only changes when you press the screen's Save button.

PDFs are saved in the **Printouts/<date printed>/** folder next to `main.py` and opened in your PDF viewer
(print with Ctrl+P). Bill/Saved Bills has *View / Print* for a single bill and an optional
"Print bill after saving" tick box.

## Stock accuracy
- **Stock Adjustments:** choose a reason → product → kg → Enter.
  - *Damaged* / *Expired*: the kg you type is deducted.
  - *Count Correction*: type the kg you **physically counted**; the system works out the difference
    (up or down) at the moment you save. Damaged/expired lines for the same product are applied first,
    so the count always sets the final figure.
  - Each line can have its own note (e.g. "freezer fault"); adjustments can't be edited afterwards.
- **Stock Log:** pick a product (or double-click a product on *Main Stock*). Every line shows date/time,
  type, reference (GRN / BILL / RET / ADJ), who it relates to (supplier, shop, route, note), kg in/out and the
  running balance. *Matches Main Stock?* confirms the closing balance equals Main Stock. Filter by date range
  or type (purchases, sales, returns, damaged/expired, count corrections). *Export CSV* opens in Excel.
- **Verify All Stock** rebuilds every product's stock from its full history and confirms it matches
  Main Stock — any difference is listed.

## Finance & Accounts (separate window)
Click **Finance Module ↗** at the top of the main sidebar. It opens in its own window (you can keep both open);
it uses the same database, so figures are always current (⟳ Refresh, and it refreshes when you switch back to it).

**1 · Incoming & Expenses**
- **Route Sale Settlements** — every bill of an unloaded & closed route. Select a bill
  and record how it was paid: **Cash** + any number of **Cheques**; whatever is left is **Due (credit)**. Split
  payments are fine (e.g. part cash, part cheque, rest due). A bill can be settled with nothing paid (all on due).
  Filters: Not settled / Due / Paid / All, route, search.
- **Cheques** need Cheque Number, Bank and Cheque Date (maturity) — the form won't accept a cheque without them.
- **Shop Due Ledger** — running Due balance per shop (billed, paid, cheques pending, due, oldest unpaid bill).
  *Receive Payment* applies cash/cheques to that shop's **oldest unpaid bills first**. Tabs show the unpaid bills
  and the full payment history.
- **Cheque Tracker (Incoming)** — every shop cheque with a **countdown** (in N days / DUE TODAY / N days OVERDUE),
  highlighted yellow for today and red when overdue; it recalculates every minute. *Mark as Cleared / Finalized*,
  or *Bounced…* (with a reason) — a bounced cheque's amount goes **back onto the shop's Due** and its bills.
- **Operating Expenses** — *Add Expense*: date, amount, category, **Allocation Type (required)**, payment method
  (Cash / Cheque / Bank Transfer), notes.
  - **Current Open Day Expense** (van fuel, route meals …) — linked to the active session and reduces **that
    session's** profit. Needs an active session.
  - **Monthly Overhead Expense** (electricity, water, rent …) — tagged only with a month (**MM-YYYY**, defaults to
    the expense date's month). Never part of a session report; it appears only in Monthly / date-range reports
    and the Month-End report.
  The allocation must be chosen again for every expense. Expenses saved before sessions existed became monthly
  overheads of their month. Categories start as Electricity / Current Bill, Water Bill, Staff Food / Meals, Fuel / Transport and
  Personal / Misc; **+ New** adds your own (✕ removes an unused one). Cheque expenses need cheque details and appear
  in the Outgoing Cheque Tracker. The list filters by This Session / This Month / Last Month / All, category and type
  (Session / Overhead); a mistaken entry can be deleted (not once its session is closed).
- **Bank Loans** — *Add New Loan*: bank/loan name, principal received, monthly installment, tenure (12 / 24 / 36 /
  48 / 60 months or Custom) and the first installment date. The screen shows, as you type,
  **Total payable = installment × months** and **Total Extra Paid (Interest) = total payable − principal**.
  Each loan shows paid vs remaining months, remaining balance and next due date (red when overdue); the schedule
  lists every installment with its due date.
  - **⚙ Edit Loan / Penalty Rules** (per loan): name, notes, **Monthly Due Date** (day, e.g. 1st), **Penalty Start /
    Grace Date** (day, e.g. 5th — if a grace day is earlier in the month than the due day it means the next month),
    **Late Deduction** in Rs. or % of the installment, and **Frequency**: *Per Day* (every day from the penalty start
    date up to and including the payment date) or *One-Time Late Fee* per overdue installment. A live example shows
    what the rule costs.
  - **✔ Mark Installment Paid** pays the next unpaid installment: payment date, method (cash / bank transfer / cheque),
    regular installment and the **Late Penalty**, calculated by the rule up to the payment date and editable to the
    bank statement's exact fee. The fee is frozen on that date — nothing more accrues for that installment. A cheque
    covers installment + fee. *Adjust Late Fee…* corrects a paid installment's fee later (not for cheque payments).
  - While an installment is unpaid past its penalty start date the fee **accruing up to today** shows in the schedule,
    the loan card, the cards at the top and the alerts (amount = installment + fee accruing).
  - The **loan summary card** and the loans table show **Total Extra Paid Due to Late Penalties (Rs.)**; the schedule
    shows Due Date, Fee From, Regular installment, Paid Date, Late Fee, Total Paid and status (Paid / Paid late /
    Paid (Pre-System) / Overdue + fee).
  - **Add / Mark Already Paid Installments** (loans taken before the software): enter the number already paid (e.g.
    14 of 36 → #1–#14) or pick months from the schedule. They become **Paid (Pre-System)** with Rs. 0.00 late fee,
    dated on their due dates, reduce the remaining balance and tenure, set the next due date to the first unpaid
    month and stop overdue alerts for those months. They are not counted in the Cash & Bank Flow or the P&L (the money
    was paid before the software). *Undo* removes the marks. Saving a new loan whose first date is in the past offers
    this at once.
  - **Schedule anchoring (Next Unpaid Installment Due Date).** Both *Add New Loan* and the Already Paid dialog have a
    **Next Unpaid Installment Due Date** field. It defaults to the first loan due day after today, so with a due day
    of 18 on 2026-11-18 it shows 2026-12-18.
    - Installments already paid (Pre-System) are dated month-by-month **before** that date: with 4 paid, #1 is
      2026-08-18 … #4 is 2026-11-18.
    - The first unpaid installment (#5) falls **on** that date, and later ones follow month-by-month. The Due Date and
      Fee From columns move with it.
    - *Add New Loan* also takes **Already paid before this software (installments)**, so an existing loan is entered
      in one step.
  - **🗓 Recalculate / Fix Schedule Dates** fixes an existing loan without deleting it.
    - Choose the due date for the next unpaid installment. A preview shows every installment's new date next to its
      old one.
    - Pre-system installments are re-dated. Installments paid through the software keep their real paid date and
      frozen late fee; only their due date is updated.
  - Reports: **Loan Summary** adds *Total Extra Paid Due to Late Penalties*, late fee accruing, pre-system count and
    the penalty rule, plus an installment breakdown table (Due Date, Paid Date, Regular Installment, Extra Late Fee
    Paid, Total Paid). **Loan Schedules** shows the same per installment. Late fees appear in the P&L as *Late payment
    penalty (bank fee)* next to each loan's installments and in the Cash & Bank Flow as *Bank loan late penalty*.

**2 · Outgoing Supplier Payments**
- **Supplier GRNs** — every Inward Stock invoice (GRN) with total, cash paid, cheques, **Payable Due**. Select one
  and pay it by cash and/or cheques; the rest stays payable.
- **Supplier Payables** — payable due per supplier; *Pay Supplier* applies to the **oldest GRNs first**.
- **Cheque Tracker (Outgoing)** — our cheques to suppliers with the same countdown, so you know when money leaves
  the bank. Bounced → the amount goes back onto the supplier's Payable Due.

**3 · Reports — Financial Reports** (Period: **Session** / Daily / Monthly / Custom, ◀ ▶ to step; Generate; Export
to Excel). Only the filters the chosen report uses are shown.
- **Session** reports: sales, write-offs and expenses of that session only — Current Open Day Expenses are deducted,
  **monthly overheads and loan installments are excluded**. The P&L ends at **3. Session Net Profit**.
- **Daily / Monthly / Custom** reports: session expenses by expense date, plus **monthly overheads only for months
  the range covers completely** (a one-day report doesn't carry a whole month's electricity bill; the note says
  which months were included or left out), then loan installments.
- **Profit & Loss (Layered)**:
  Gross Route Sales − discounts − route returns = **Net Sales**; − buying (GRN) cost of the kg kept =
  **1. Gross Product Profit**; − damaged / expired / count-correction losses = **2. Net Profit before Expenses &
  Loans**; − session expenses (= **3a**) − monthly overheads − **Staff Salaries** = **3. Net Profit after
  Operating Expenses (without loans)**; − loan installments paid in the period = **4. Final Net Profit**. Each line
  also shows its % of Net Sales. Filter by route / shop.
  - **Staff Salaries (from Staff & Payroll)**: for every full month in the period, basic + bonuses, one line per
    work location, e.g. *"less Staff Salaries — Main Warehouse, 2 staff (payroll 2026-11, paid 2026-12-01)"*.
  - An open payroll month uses the current figures and says so.
  - A **MEMO** line shows the net salary paid / payable (after advances, staff loans and shortage deductions).
  - If the payroll was also posted to Finance as *Monthly Staff Salaries*, that expense is replaced by the payroll
    line, so salaries are never counted twice.
  - This also applies to the Month-End **Monthly Summary (Excel)** › Profit & Loss tab.
- Sub-reports: Collections (Cash vs Cheque vs Due by shop), Payments Received, Cheques (received / issued;
  pending / cleared / bounced), Supplier Payment History, Expense Breakdown by Category, Expense List, Loan
  Schedules, Loan Summary — each with its own filters and footer totals, all exportable to Excel
  (`Reports/Finance/`).

The sidebar warns when shop cheques are due to bank today/overdue, or our cheques are due.
Shop payments also post to the **Shop Ledgers** in the main app (credit), and bounced cheques post a debit, so the
ledger balance always equals the shop's Due.

## Dropdowns (every registered item)
Every place you choose a supplier, product, route, shop, SR, category or adjustment reason is a
**searchable dropdown** filled from the database:
- **Type to filter** — e.g. `Chi` shows Chicken Breast and Chicken Wings; several words match all of them
  (`chi bre`). Product IDs work too (`c-001`).
- **↓ / ↑** move through the list, **Enter** or **Tab** picks, **Esc** closes. The **▾** button (or ↓ in an
  empty box) shows the whole list.
- **Strict:** only items in the list are accepted. Half-typed or made-up names can't be saved — the form says
  "Pick … from the list", and when you leave the box it goes back to the last valid choice and flashes red.
  Typing a full name exactly (e.g. `Chicken Wings`) and leaving the box picks it automatically.
- **Live refresh:** adding, renaming or deleting a product, supplier, route, shop, SR or category updates the
  dropdowns on every other screen immediately — no restart. A renamed item already chosen on a form follows the
  new name; a deleted one is cleared.
- In Billing the **Shop** list follows the chosen **Route** (changing the route clears a shop from another route),
  and the SR fills in from the shop's route.

## Session-wise reports
Both the **Reports Center** and **Financial Reports** have a **Select Session** dropdown, listed as
`SES-001 (2026/11/20 to 2026/11/23)`. Picking a session replaces the date range. Every session report shows — on
screen and as the first line of the Excel export — **`Session: SES-001 | Duration: 2026/11/20 to 2026/11/23`**.
- Reports Center: stock movement (entries made between the session's start and end time), damaged/expired, sales,
  bill-wise, SR, route and supplier purchase reports all work per session. (Live Stock is always "now".)
- Financial Reports → **Session Financial Report**: Gross Sales, Discounts, Returns, **Net Sales**, **Product Cost
  (GRN)**, write-offs, **Session-Only Operating Expenses** (no monthly overheads, no loans) and **Final Session Net
  Profit**, followed by the money on that session's bills: **Cash Collected**, **Cheques Received** (and how much is
  still uncleared), **Shop Dues Added**, plus anything collected during the session against older bills.

## Reports Center
Choose a **Report Type**, a **Period** (Today, This Week, This Month, Last Month… or Custom with the ▾ calendar
pickers) and any of the filters that apply (the others are greyed out): **SR**, **Route**, **Shop** (the list follows
the chosen route), **Supplier**, **Product Category**, **Product** (the list follows the category). *Generate Report* fills the table — click a column heading
to sort. The footer always totals what's loaded. *Export to Excel* saves exactly that view (bold headers, sized
columns, the summary and a note) to `Reports/Custom/` or wherever you choose.

| Report | Shows |
|---|---|
| Current Live Stock | Every product: category, buying & selling price, available kg, value at cost and selling, potential profit |
| Date-Wise Stock Movement | Per product: opening, + purchases, − bills, + route returns, − damaged/expired, ± count corrections, closing |
| Stock Adjustments | Damaged / Expired lines with kg and loss at buying price (split in the footer) |
| Sales Report | Per product: billed kg, gross, discount, returned kg/value, net sale, buying cost, profit, margin % |
| Bill-Wise Detailed | Same figures per bill, with shop, route, SR and status |
| SR Performance | Per SR: bills, shops, gross, discount, returns, return %, net revenue, profit, margin — ranked |
| Route-Wise Sales | Same, per route |
| Supplier Inward Purchase | Every delivery (GRN) grouped by supplier with subtotals: items, kg, average Rs./kg, invoice total |

**Profit** = net sale − buying cost of the kg the shop kept (billed − returned). The buying cost is captured on each
bill line when it's saved; bills saved before this version use the product's current buying price.
Bills that haven't been reconciled yet have no returns. Cancelled bills are never counted.

**Sales Reps:** add them in *Sales Reps (SR)*, set each route's default SR in *Route Registry*. In Billing the SR
fills in from the shop's route and can be changed per bill. Bills from before this version show as *Unassigned*.

## Files
| File | Purpose |
|---|---|
| `main.py` | App window, sidebar navigation, light/dark mode |
| `database.py` | All SQLite access: tables, ID generation, stock updates |
| `stock_view.py` | Main Stock dashboard |
| `inward_view.py` | Inward Stock (purchases) + history |
| `products_view.py` | Product Registry |
| `suppliers_view.py` | Supplier Registry |
| `billing_view.py` | Order Entry / Billing + saved bills |
| `loading_view.py` | Lorry Loading (Warehouse → Lorry) |
| `alerts.py` | Alert data (cheques, stock, dues, GRNs, routes, loans) for the bar and the Alert Center |
| `alert_center.py` | Alert Center window |
| `unload_view.py` | Route Unload & Close (Lorry → Warehouse) + history |
| `ledger_view.py` | Shop Ledgers |
| `returns_view.py` | (old — no longer used, can be deleted) |
| `adjustments_view.py` | Stock Adjustments + history |
| `stocklog_view.py` | Stock Log |
| `reports_center.py` | Reports Center data: the 8 reports + Excel export |
| `reports_center_view.py` | Reports Center screen |
| `salesreps_view.py` | Sales Reps (SR) registry |
| `finance_window.py` | Finance & Accounts window (settlements, dues, cheques, supplier payments) |
| `finance_db.py` | Finance data: receipts, supplier payments, cheques, expenses, loans |
| `finance_reports.py` | Financial reports: layered P&L and sub-reports |
| `sessions_view.py` | Sessions (start / end, checks, session reports) — replaces Global Day-End |
| `monthend_view.py` | Month-End |
| `reports.py` | Excel reports (openpyxl) |
| `backup.py` | Backup Database Now (any folder / USB, SQLite online backup), daily reminder status, restore |
| `printing.py` | PDF bills and loading lists (reportlab) |
| `routes_view.py` | Route Registry |
| `shops_view.py` | Shop Registry |
| `settings_view.py` | Settings → Product Categories |
| `ui_common.py` | Shared colours, table widgets (incl. in-place editing), auto-suggest entry |
| `live_window.py` | Live module window (Chicken & Pork processing runs, Live Suppliers, reports, settings) |
| `live_db.py` | Live data (only `live_*` tables, own connection) + Chicken / Pork calculation engines |
| `live_reports.py` | Live run summary, run history, Supplier Quality & Yield report, Excel / PDF |
| `farm_window.py` | Farm Management window (standalone: Home, Batches, Daily Flock & Weight …) |
| `farm_db.py` | Farm data — only `farm_*` tables, own connection, no link to company data |
| `farm_reports.py` | Farm-only reports + Excel / PDF export (Reports\\Farm\\) |

## Business rules
- **Product ID** = first letter of the category + 3-digit sequence: `C-001`, `P-001`, `S-001`.
  Categories sharing a first letter share one sequence, so IDs never collide.
- **Supplier code** `SUP-001`…, **GRN number** `GRN-00001`…, **route** `RT-001`…, **shop** `SH-0001`…, **bill** `BILL-00001`…, **return** `RET-00001`…, **adjustment** `ADJ-00001`… are generated automatically.
- Quantities are in **kg with 3 decimals** (grams); money to 2 decimals.
- Saving an inward invoice writes the invoice, its items, the stock increase and a stock-movement
  record in **one transaction** — all of it saves, or none of it does.
- Every Main Warehouse stock change is logged in `stock_movements` (PURCHASE, LORRY_LOAD, ROUTE_UNLOAD, ADJ_DAMAGED, ADJ_EXPIRED, ADJ_COUNT; older direct bills: SALE, SALE_EDIT, SALE_CANCEL, SALE_RETURN) — this is what the Stock Log reads.
- Lorry stock is never stored separately: it is always *loaded − billed* for that route in that session, so it can't drift.
- When this version was installed, routes that already had open bills got an automatic lorry trip whose load equals
  those bills (their kg had already left Main Stock), so they close with Route Unload & Close like any other route.
- A product with stock history, a supplier with invoices, a route with shops, or a shop with bills can't be deleted.
- Saved invoices can't be edited (that would silently change stock). A correction feature
  (stock adjustment / invoice reversal) is a natural next step.
- Stock value uses each product's *current* registered buying/selling price.

## Database schema
- `route_trips(id, session_id, route_id, sr_id, status LOADED/CLOSED, opened_at, closed_at, unload_no, rec_id, unload_kg, unload_value, notes)` — one lorry per route per session
- `lorry_loads(id, load_no, trip_id, session_id, route_id, sr_id, load_type INITIAL/TOPUP/MIGRATED, load_date, total_kg, total_value, notes, created_at)` + `lorry_load_items(load_id, product_id, quantity_kg, unit_cost)`
- `route_unload_items(trip_id, product_id, loaded_kg, sold_kg, unload_kg, unit_cost)`
- `sales_orders.item_discount_total` (= `discount_total`, item discounts), `subtotal` (after item discounts), `bill_disc_type` (AMT/PCT), `bill_disc_value`, `overall_bill_discount` (Rs.); `net_total` = Final Net Bill Total. `sales_items.bill_disc_share` = each line's share of the bill-wide discount
- `sales_orders.stock_mode` — `LORRY` (billed from a lorry) or `WAREHOUSE` (older direct bills)
- `route_unload_items` + `expected_kg, actual_kg, shrink_kg, shortage_kg`; `route_trips` + `shrink_kg, shrink_value, shortage_kg, shortage_value, rule_text`
- `session_shrinkage_adjustments(id, session_id, trip_id, route_id, sr_id, unload_no, period_month, product_id, loaded_kg, expected_kg, actual_kg, shrink_kg, unit_cost, value, created_at)`
- `sr_shortages(id, shortage_no, session_id, trip_id, route_id, sr_id, unload_no, period_month, product_id, shortage_kg, unit_price, value, unit_cost, status PENDING/RECOVERED/DEDUCTED, resolved_date, resolved_notes, created_at)`
- settings `shrink_mode` (PCT/KG) and `shrink_value`; `credit_warn_days` (14), `cheque_soon_days` (3)
- `products.low_stock_kg` — Low Stock Alert Level (default 20)
- `employee_loans`, `employee_loan_repayments`, `employee_loan_month_overrides` — Employee Loans; `finance_cash_flows` — staff loan disbursements / repayments in Finance (not P&L)
- `route_cash_handovers` — Route Cash Handover per session + route (expected vs handed over, shortage, SR salary deduction)
- `product_price_history` — every registry price change; `buying_price_at_time` / `selling_price_at_time` on every transaction line table
- `shops.is_own_shop`, `purchase_invoices.dest_shop_id`; `own_shop_stock`, `own_shop_stock_log`, `own_shop_inwards`
  (+items; `packed_kg`, `transit_kg`, `transit_value` / `total_packed_kg`), `own_shop_session_lines` (closing kg + session price per product, frozen at close), `shop_cash_shortages` (SCS-00001: actual shortage, charged?, deduct_amount, status PENDING / DEDUCTED / WAIVED), `own_shop_adjustments` (+items), `own_shop_prices`, `own_shop_sales` (+items), `own_shop_counts`
  (+items), `own_shop_expenses`, `own_shop_sessions` — Own Shops (own_shops_db.py; screens in own_shops_window.py / own_shops_extra.py)
- `banks(id, bank_name, short_code, is_active)` — Bank Registry (seeded with Sri Lankan banks when empty)
- `categories(id, name, prefix)`
- `products(product_id, name, category_id, buying_price, selling_price, unit_type KG/Packet)`
- `unit_type_at_time` (KG / Packet) on every transaction line table that has the price snapshots, plus
  `dilini_direct_loadings`; `dilini_finance_ledger.unit_type` (NULL = kg)
- `suppliers(id, supplier_code, name, contact_person, phone, email, address, notes)`
- `purchase_invoices(id, grn_no, supplier_id, supplier_invoice_no, invoice_date, total_amount, notes)`
- `purchase_items(id, invoice_id, product_id, quantity_kg = Paid Qty, unit_cost, line_total = Paid × cost, free_qty)`
- `stock(product_id, quantity_kg, updated_at)`
- `stock_movements(id, product_id, change_kg, movement_type, reference, created_at)`
- `routes(id, route_code, name, description)`
- `shops(id, shop_code, name, route_id, owner_name, phone, address, notes)`
- `sales_orders(id, bill_no, shop_id, route_id, order_date, status, gross_total, discount_total, net_total, notes)`
- `sales_items(id, order_id, product_id, quantity_kg, unit_price, discount_pct, discount_amount, line_total)`
- `sales_returns(id, return_no, trip_date, route_id, total_kg, total_value, notes)`
- `sales_return_items(id, return_id, order_id, sales_item_id, product_id, quantity_kg, unit_net_price, value)`
- `stock_adjustments(id, adj_no, adj_date, total_kg, total_value, notes)`
- `stock_adjustment_items(id, adjustment_id, product_id, reason, system_kg, change_kg, unit_cost, value, note)`
- `route_reconciliations(id, rec_no, trip_date, route_id, return_id, bill_count, billed_total, return_value, net_sales, notes)`
- `shop_ledger(id, shop_id, entry_date, entry_type, reference, description, debit, credit, recon_id)`
- `sessions(id, session_no, started_at, ended_at, status ACTIVE/CLOSED, start_notes, end_notes, report_path, bills, billed, return_value, net_sales, purchases, adjustments, expenses, stock_value)` — only one ACTIVE
- `session_id` on `sales_orders`, `route_reconciliations`, `sales_returns`, `purchase_invoices`, `stock_adjustments`, `shop_receipts`, `supplier_payments`, `loan_payments`, `expenses`
- `loading_logs(id, session_id, route_id, bills, total_kg, file_path, created_at)`
- `expenses.allocation` (`SESSION` / `MONTHLY`), `expenses.period_month` (YYYY-MM, shown as MM-YYYY)
- `day_closures(...)` — legacy Global Day-End history (no longer locks anything)
- `month_backups(id, month, archive_path, archive_type, size_bytes, copied_to)`
- `sales_reps(id, sr_code, name, phone, notes, active)`; `routes.default_sr_id`, `sales_orders.sr_id`, `sales_items.unit_cost`
- Finance: `cheques`, `shop_receipts` + `shop_receipt_allocations`, `supplier_payments` + `supplier_payment_allocations`, `expense_categories`, `expenses`, `loans`, `loan_payments`; `sales_orders.settled_at`, `cheques.payee`
- `app_settings(key, value)`
- Bill status: `OPEN` → `DELIVERED` (after route reconciliation) or `CANCELLED`

## DILINI FARM (SH-0024)

Sidebar → **DILINI FARM ↗** opens its own window (like Farm and Live). It keeps its data in its own `dilini_*`
tables; the Product Registry, shop SH-0024 and the Live runs are only *read*.

* **Working date bar** – Dilini Farm has its own working date. *Close Dilini Farm Day [date]* locks that day's
  loadings and moves to the next day (an empty day closes as a Holiday / No-Entry day). *Re-open* steps back one day.
* **Direct Loading (Channel 1)** – invoice style: type a product (name or ID); its Buying Price shows read-only.
  Enter Quantity (kg) and Selling Price → Add, repeat for each item, then **Save Loading** (all lines at once).
  Every line is posted to the Dilini Farm Finance Ledger as (+) KG × Selling Price; the buying price is saved on
  the line for the margin report. *Saved Loadings* lists past lines (delete a wrong one there). *Does not move main
  warehouse stock.*
* **Live Dispatches — LD-001 (Channel 2)** – every Live run output row sent to LD-001 / DILINI FARM, read-only.
  Charged on net kg after ice × the run's price (or on weight sent — toggle). Posted to the ledger once; editing or
  deleting the Live run updates / removes its ledger row.
* **Finance Ledger** – Opening Balance from the book, manual (−) Cash / Bank payments, item returns (KG × Price),
  deductions and (+) extra charges. Running balance in date order.
* **Reports** – Combined Supply & Margin Summary and the Account Statement, any date range, Export to Excel.

## Live — Processing Weight Difference & Recovery

How much of the live weight bought from a supplier comes back as final net meat (after ice). Built only from what
each run already saved (live weight, animals, supplier link, ON / S/L or Pork category net output) — no Live formula
was changed, ice is never deducted twice, and no table was added (`live_yield.py` only reads `live_*` tables).

* **Per run** (Chicken & Pork run screens, Run History calculation, Run Excel):
  Total Processed Output = ON net + S/L net (Pork: sum of category nets) · Processing Weight Difference = live
  received − processed output · Recovery % = output ÷ live × 100 · Avg Difference per Animal = difference ÷ animals.
  Output above the live weight shows a **negative** difference and is flagged ⚠ for review (never hidden or clamped).
* **Main Live Summary** (Run History) adds Processing Weight Difference, Processing Recovery % and Avg Difference /
  Animal — always weight-weighted (Σ output ÷ Σ live), never an average of run percentages.
* **Live Suppliers → Supplier Processing Performance**: pick a supplier (or *Unassigned Supplier*), date range and
  Chicken / Pork / All → 12 totals + every run; click a run for its full calculation.
* **Run History & Reports** → *Supplier Comparison* (ranked by weighted recovery within each animal type, green /
  amber / red against the weighted benchmark, trend per supplier, analytical note) and *Weight Difference
  (Date-wise)*. The green **Processing Weight Reports (.xlsx)** menu exports Supplier-Wise Summary, Supplier-Wise
  Processing History, Supplier Comparison, Date-Wise Weight Difference — or all 4 in one workbook.

## Staff & Payroll — Daily-Rate Salary, Attendance, Commission (payroll_daily.py)

No monthly base salary: regular salary = the stored daily salary records (Present days × that day's saved rate).

* **Employees** – *Daily Salary Rate (Rs.)* per employee. A changed rate applies from today; days already
  generated keep their snapshot (`employee_rate_history`, `employee_daily_salary.daily_rate_at_time`).
* **Daily Attendance** – pick a date, tick Present or Absent per employee, Save. Unticked = *Not Yet Recorded*
  (Rs. 0.00). Present → one daily salary record for that employee and date (duplicates are impossible).
  Editing a saved past day asks *"Are you sure you want to edit the recorded attendance for [Name] on [date]?"*
  and a required Reason Note (logged in `employee_attendance_audit`); Present → Absent voids that day's unpaid
  salary. Dates in a closed payroll month are locked.
* **Commission & Payments** – owner-decided commission (COM-00001 …) and salary already paid (SPY-00001 …), each its
  own traceable line.
* **Live Processing Wages** – already linked by employee ID per run (Run ID + date, re-saving a run never duplicates).
* **Payroll** – Total Gross Earnings = Regular Daily Salary + Live Processing Wages + Commission (+ any Bonuses);
  Net Payable = Gross − Salary Payments − Salary Advances − Loan Installments − Shortages. Month-End locks the
  daily salary, commissions and payments with the month. Loans, advances and shortages are unchanged.
* **Salary Reports** – Payroll Summary, Salary History, Attendance Register, Attendance Edits; filters Employee,
  Month or From/To, Attendance Status, Earning Source/Type; Excel export (one or all four).

## Staff & Payroll — Half Day attendance

* **Daily Attendance** has three mutually exclusive boxes per employee: **Present** (Day's Salary = 1.0 × Daily
  Rate), **Half Day** (0.5 × Daily Rate, e.g. 3,000.00 → 1,500.00) and **Absent** (0.00). Ticking one unticks the
  other two; Status and Day's Salary update at once.
* Stored as attendance status `HALF` (the `employee_attendance` table was rebuilt once to allow it — every row and id
  copied) and `employee_daily_salary.day_fraction` (1.0 / 0.5, existing days = 1.0); amount = daily_rate_at_time ×
  fraction.
* **Editing a saved past day** (Present ↔ Half Day ↔ Absent) still needs the Yes / No confirmation and a Reason Note.
  Present ↔ Half Day re-prices the stored day from its own saved rate (never today's rate), → Absent voids the unpaid
  day, and the audit log records old / new status, the reason and the salary effect. Days locked by a closed payroll
  month can't be changed.
* **Days Came** = Present + 0.5 × Half Days (e.g. 20 + 3 half = 21.5), shown as 21.5 on the Monthly Payroll Sheet,
  breakdown, payslip (*"20 Present + 3 Half Day = 21.5 Days Came"*), Month-End log and Excel. **Attendance Salary** is
  always the sum of the saved day salaries, so mid-month rate changes stay exact.
* **Salary Reports** (screen + .xlsx): Payroll Summary shows Full Days (Present), Half Days, Absent Days and Total
  Payable Days; the Attendance Register has a Half Day filter and a Payable Day column; Salary History lists half days
  as *"0.5 day × Rs. …"*. Loans, advances, Live Processing wages, extra rows and shortages are unchanged.

## Live — Supplier Farms / Locations (one supplier, many farms)

* **Live Suppliers → Supplier Register**: select a supplier → *Supplier Farms / Locations* panel underneath: add,
  edit or deactivate its farms (Farm ID LF-001…, Farm Name / Branch, Location / Village, Notes). A farm with runs
  can't be deleted (untick Active instead). Table: `live_supplier_farms`.
* **Chicken & Pork runs**: *Source Farm* next to the Live Supplier lists only that supplier's farms plus
  *Unspecified / General Farm*. The run saves `farm_id` and `farm_name_snapshot` — renaming a farm later never
  changes the name on past runs. Runs saved before this update count as *Unspecified / General Farm* until edited.
* **Supplier Finance is unchanged**: still one ledger and one running balance per supplier; the farm name only
  appears in the purchase line's Details text.
* **Reports**: Farm filter (after a supplier is chosen) on Run History, Supplier Processing Performance and the
  Date-wise report; new **Supplier & Farm Comparison** tab and Excel sheet — every supplier's farms side by side,
  ranked by weighted recovery within Chicken and Pork separately, with each farm's rank inside its supplier.

## Live — Chicken runs follow the book (Match Ledger)

ON net = (ON kg + Li/Gi) − ON ice % in whole kg (190.9 − 3% = 185) · live used for ON = ON net × 100 ÷ ON yield,
cut to 1 decimal (231.2) · remaining for S/L = live − that (429.2) · expected S/L = remaining × S/L yield ÷ 100, cut to
1 decimal (300.4) · S/L net = S/L kg − S/L ice % in whole kg (291) · **S/L Difference = expected − net (9.4)** ·
transport + waste (+ labor + other) per animal cut to 1 decimal (15000 ÷ 299 = 50.1) · ON cost = ON live × rate +
ON animals × per-animal (÷ ON net → cost/kg 788) · S/L cost = S/L live × rate + S/L animals × per-animal ·
profit = ON net × price + S/L net × price − total cost (20,616). Saved Match Ledger runs were recalculated once
from their own inputs (a copy of the database before that: dinith_farm.db.before_book_method.bak).


## Live — Pork Processing in two linked stages

Pork Processing (inside the Live window) now has four tabs. Everything is kept in additive `live_pork_*` tables
(`live_pork_intake`, `live_pork_stock`, `live_pork_moves`, `live_pork_cutting`, `live_pork_sales`,
`live_pork_adjustments`, `live_pork_price_log`) — code in `live_pork.py`, `live_pork_window.py`,
`live_pork_reports.py`. Chicken Processing, Supplier Finance rules, Live Day-End rules and every other module are
unchanged (`live_db.py` is not modified).

- **① Animal Intake:** Date, Intake Run ID (PI-2026-001), Live Supplier + Source Farm (Live Supplier registry),
  Animal Count, Total Live Weight, Live Buying Rate, Direct Intake Costs (transport, intake labor, other).
  Purchase Cost = Live kg × Rate. Removal % (default 25%, saved per intake) → Primary Meat Weight = Live kg × 75%.
  Base Meat Cost / kg = (Purchase + Direct Costs) ÷ Primary Meat kg. Leg + Shoulder + Loin + Head must equal the
  Primary Meat Weight within 0.01 kg (remaining kg shown live; saving is blocked until it reconciles). The parts enter
  stock at the base cost / kg. Optional: post the purchase (KG × Rate) to the supplier's Live Supplier Finance ledger
  as an ordinary purchase line (removed again if the intake is deleted).
- **② Stock & Sales:** kg on hand, weighted-average stock cost / kg and the separate Selling Price / kg for Leg,
  Shoulder, Loin, Head, P/C/L, Nukal and Fat. Double-click a price to change it; prices out of the suggested order
  Head < Loin < Shoulder < Leg give a warning but are kept. Sell from stock (buyer, kg, price → revenue, cost / kg at
  the moment of sale, profit). Opening stock / count corrections (+ kg at a cost, − kg at the average cost, reason).
- **③ Cutting:** pick Leg / Shoulder / Loin / Head, see its stock kg and cost / kg, enter Weight Issued (can't exceed
  stock) and Direct Cutting Expenses. Outputs: P/C/L, Nukal, Fat (saleable) and Return Mass, P/F (waste — Rs. 0, not
  stock). Step by step: Total Outputs, Total Difference, Expected Water Loss (Live Settings %, default 2.5%, applied
  once and saved on the batch), Unexplained Variance = Difference − Water Loss. Outside ± 0.05 kg → warning banner and
  an explanation / review note is required. Net P/C/L Cost / kg = (Source Cost + Expenses − Nukal kg × rate − Fat kg ×
  rate) ÷ P/C/L kg. P/C/L enters stock at that cost; Nukal and Fat at their recovery rates (default Rs. 200 / 300).
- **④ Pork History & Reports:** Animal Intake & Primary Allocation Log, Live Primary & Cut Stock Balances, Pork
  Cutting Batch & Variance Report, Pork Sales & Profit, Pork Stock Movements — Date range, Supplier and Stage filters,
  one report or all of them to .xlsx, and delete a selected record.
- **Snapshots:** every record keeps the weights, removal %, water-loss %, rates, costs and selling prices it was saved
  with. A record can be deleted only while it is the latest stock movement of each item it touched, so deleting never
  changes the cost of later records. Pork records follow the Live Day lock (not on a closed Live Day).
- **Live Settings › Pork Processing:** Removal %, Pork Cutting Water-Loss %, variance tolerance, Nukal / Fat rates,
  plus a built-in check of the 100 kg @ Rs. 1,750 intake and the 79.6 kg Shoulder cutting examples.
- The old Pork run form (one-step runs in Run History) only appears as an extra tab while such runs exist.

## Staff & Payroll — Employee Loans: Weekly / Monthly schedules and Skip / Defer

- **Create New Employee Loan:** Employee, Loan Date, Loan Amount, **Repayment Frequency** (Monthly — default — or
  Weekly), **First Installment Due Date**, and either the Installment Amount or the Number of Installments (weeks /
  months). Installments are equal; any remainder goes on the last one (e.g. Rs. 10,000 in 3 → 3,333.33 + 3,333.33 +
  3,333.34). Every installment is stored with its own due date in `employee_loan_schedule` (Pending / Paid /
  Skipped). The disbursement still goes to Finance as a Staff Loan Disbursement, exactly as before.
- **Skip / Defer Next Installment** (Employee Loans › selected loan): needs a reason. The next pending date becomes
  "Skipped (Deferred)" at Rs. 0.00; that installment and every later pending one move forward one period (+7 days or
  +1 month, same day of the month). No installment is doubled, the remaining balance doesn't change, and the final
  payoff date moves out one week / month. Logged in the loan's history (`employee_loan_events`) and the payroll audit.
- **Payroll deduction:** each payroll month deducts the sum of the pending installments due on or before the month's
  last day (a weekly loan deducts the 4 or 5 weeks due that month; skipped dates are left out). Closing the month marks
  those installments Paid and records the repayment (balance goes down) as before. Payslip and Payroll Sheet show
  which dates were deducted and which were skipped.
- **Direct repayments** on a scheduled loan are taken off the last installment(s) first, so the loan finishes sooner.
- **Schedule view:** Installment #, Due Date, Amount, Status, Paid In, Notes, plus Total Paid, Remaining Balance, Next
  Due and Final Payoff. Loans list and the Employee Loans Summary (Excel) show Repayment frequency, Next Due and Final
  Payoff.
- Older month-based loans (made before this change) keep working as before (Pause / Adjust on the Payroll Sheet).
  Salary Advances, attendance, daily salary, Live wages and extra rows are unchanged.

## Farm — Booster Name / Type Registry

- **Farm Settings › Booster Name / Type Registry** (`farm_booster_types`): add a booster name / type with a default
  unit (ml, g, pkt, bottle …) and notes; edit it; activate / deactivate it. Names are unique (not case-sensitive).
  First start: filled automatically with every booster name already in the booster ledger (with its unit) plus the
  three names the old dropdown offered (Booster, Vaccine, Electrolyte). No ledger line, quantity or balance changes.
- **Farm › Booster:** the Booster Name / Type dropdown lists the ACTIVE registry entries A–Z, with a "+ Add New" button
  next to it. Choosing a booster pre-fills its unit (the batch's unit if it already has lines, otherwise the
  registry's default unit). Lines can only be saved for registered names; each line is linked to its registry entry
  (`farm_booster_ledger.booster_type_id`).
- **Renaming** a type relabels its existing ledger lines (shown in Booster, Farm Reports and Excel under the new name);
  dates, quantities and running balances are unchanged, and the rename is in the Farm audit.
- **Deactivating** hides the type from new lines; its stock, balances and history stay visible.
- The booster form is now laid out in two columns so Unit, Stock Received, Used and Wasted fit on smaller screens.

## Live — Pork Intake: Leg + Loin + Shoulder allocation and a separate Head Amount

- **Primary Part Allocation** has three fields: **Leg, Loin, Shoulder**. Under them: Primary Meat Weight, Allocated to
  Leg + Loin + Shoulder, and Remaining / Unallocated (always signed: `+63.000`, `-5.000`).
- **Head Amount (kg)** is a separate field, entered by hand (never filled in automatically).
  **Head Difference = Remaining − Head Amount** (signed, 3 decimals) with a status: Positive (amber — weight left beyond
  the Head), Zero (green — matches), Negative (red — Head is more than the remainder).
- **Saving:** the weights are saved exactly as entered — nothing is balanced or adjusted. If the Head Difference is not
  0.000 (beyond ±0.001 kg) or Leg + Loin + Shoulder is more than the Primary Meat Weight, a review warning asks before
  saving. Leg, Loin, Shoulder and Head each go into their own stock once, at the unchanged Initial Base Meat Cost / kg
  ((Purchase + Direct Intake Costs) ÷ Primary Meat Weight). A non-zero Head Difference therefore stays outside stock
  (positive) or adds stock (negative) — it is shown on every intake so it can be reviewed.
- Each intake stores `alloc_method`, `allocated3_kg`, `remaining_kg`, `head_diff_kg` (additive columns). Intakes saved
  before this update load normally; their figures are worked out from their saved weights.
- The step-by-step calculation (Intake screen, "View Steps" / double-click a saved intake, and the History report /
  Excel) shows Primary Meat, Leg, Loin, Shoulder, Allocated, Remaining, Head Amount and Head Difference with its status.
  Example built into Live Settings' check: 687.000 kg − (235.600 + 158.500 + 229.900) = +63.000; Head 62.000 → +1.000.

## Live — Pork Intake: Primary Part Allocation Cost per kg

- The Primary Part Allocation summary also shows **Base Meat Cost (Rs./kg)**, **Primary Part Allocation Cost
  (Rs./kg)** = Total Cost ÷ (Leg + Loin + Shoulder) kg — the same Total Cost as the Base Meat Cost (Animal Purchase
  Cost + Direct Intake Costs) — and the **Cost Difference** = Allocation Cost − Base Meat Cost (signed, e.g.
  `+Rs. 153.16/kg`), with a note on how much higher / lower the cost is when spread over the three prime cuts only.
  "—" when no Leg / Loin / Shoulder kg is entered.
- For comparison only: stock is still valued at the Base Meat Cost; nothing else changes.
- Saved on each new intake (`primary_part_allocation_cost_per_kg`, `base_vs_allocation_cost_diff`); older intakes show
  the figures worked out from their saved totals. Shown in the step-by-step calculation, View Steps, Recent intakes,
  the Intake & Allocation report and its Excel export. Example (built-in check): 1,190,800 ÷ 678.453 = 1,755.17;
  1,190,800 ÷ 624.000 = 1,908.33; difference +153.16.

## Farm — Automatic FCR (from Daily Flock & Weight and Booster)

- **Daily Flock & Weight › FCR Tracking (Day-by-day)** fills itself — no feed typing. Columns: Day Number, Date,
  Alive Birds (closing chick balance on that date), Avg Weight (g), **Total Live Weight (kg) = Avg Weight ÷ 1,000 ×
  Alive Birds**, **Cumulative Booster Used (kg)** = every Booster "used" line of the batch dated on / before that day
  (kg as is, g ÷ 1,000), **FCR = Cumulative Booster Used ÷ Total Live Weight** (3 decimals; 2 for the pay chart),
  Guide Weight, Guide FCR, vs Guide. Days without an Avg Weight show "—". Adding, editing or deleting a Daily Flock
  or Booster line (even back-dated) updates it immediately.
- Booster lines in other units (ml, packets, doses …) can't be turned into kg, so they are left out of the total; the
  screen and the FCR report list them in amber.
- **Worker Pay Sheet:** the Final FCR is the last day with an automatic FCR; the sheet also saves that day's Alive
  Birds, Total Live Weight and Cumulative Booster Used (new columns on `farm_batch_payments`). Manual override still
  works; the rate chart in Farm Settings is unchanged.
- **Farm Reports:** new "FCR Tracking (Day-by-day)" report (+ Excel); Worker Batch Payments and the printable pay sheet
  show Alive Birds, Total Live Weight, Cumulative Booster Used and FCR. Old manual "Cumulative Food" entries stay in
  the database (`farm_batch_fcr`) but are no longer used.

## Own Shops — opening stock, per-shop buying / selling prices, stock editing, Egg unit

- **Egg** is a third Unit of Measure (Product Registry: KG / Packet / Egg). Eggs are counted in whole numbers like
  packets, shown as "15 egg" / "Rs./egg", and kept separate in totals ("348.910 kg · 237 pkt · 15 egg").
- **Branch Live Stock** (each Own Shop): double-click **On Hand**, **Buying Price** or **Retail Price** to edit them
  for that shop only. A stock edit is posted for the shop's open working day as a correction (Scale Count Variance,
  note "Stock edited by hand"), so the day's balancing stays right. Buying / retail prices are this shop's own
  (`own_shop_cost_prices`, `own_shop_prices`); a blank price goes back to the product's price; ● marks a shop price.
  The shop buying price is used for its stock value, wastage, counts and cost of sales (warehouse transfers still
  carry the main buying price).
- **Opening stock (2 Dec 2026)** loaded from the MANAMPITIYA / DIYASENPURA sheets as an "Opening Stock" movement on a
  closed opening day (1 Dec), so it is the Opening of the first working day in every report. New products: Burger
  Patty, Chips, Suwada Paha (pkt), Quail Eggs (egg), Curry 25g, Curry 50g, Chilly Powder, Pepper Powder (pkt, new
  Spices category). Family 01 kg and Jumbo 01 kg (Nelna) are now Packet; Pet Food is KG.
