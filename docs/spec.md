# TCG pricing tool spec

Dec 18, 2026. Copied into the repository on Dec 19, 2026 from the owner's design doc, with the decisions from the
issue audit folded in. This file is the spec that issues and agents work from; update it here when a decision changes.

## Goal and scope

A small desktop app that opens one or more TCGplayer pricing exports, sets each in-stock item’s price by the owner's
rules, and saves a file that goes back to TCGplayer, by hand or with the tool's Download and Save and upload
buttons. It runs locally with a plain window and a few options: no web page, no server.

In scope:

- Read the Seller Portal pricing export (CSV, and Excel if he saved it that way), by drag and drop or an Open button
- Drop out-of-stock rows, reprice the rest, enforce a minimum price
- Add shipping to larger items (sealed product, decks, boxes)
- Show a before/after preview and a summary before saving

- Download the export and upload the import through his own browser (see Download and upload)

Out of scope: an API or scraping of product pages, last-sold prices (the export doesn’t carry them), quantity
changes, and pressing Move to Live.

## Input: the pricing export

The tool reads the Seller Portal pricing export as-is, keyed on TCGplayer Id. The Dec 17 export has 2,003 rows
(1,211 Flesh and Blood, 780 Magic, 12 other), of which 552 are in stock (539 Flesh and Blood).

| Column | Used for |
| --- | --- |
| TCGplayer Id | Row key; must be unique in the output |
| Product Line, Set Name, Product Name, Number, Rarity, Condition | Display and filters; Condition exactly “Unopened” marks sealed product |
| TCG Market Price | Fallback when TCG Low is blank; used by the market switch and the underpriced flag |
| TCG Low Price | Base price (present on every in-stock row of the Dec 17 export) |
| TCG Low Price With Shipping, TCG Direct Low | Shown in the preview for context only |
| Total Quantity | Stock filter (0 = drop the row) |
| Add to Quantity | Written back as 0, never changed |
| TCG Marketplace Price | His current price, and the column the tool rewrites |
| Title, Photo URL | Passed through untouched (empty in this export) |

What the export looks like (Dec 17 file):

- Header: `TCGplayer Id,Product Line,Set Name,Product Name,Title,Number,Rarity,Condition,TCG Market Price,TCG Direct Low,TCG Low Price With Shipping,TCG Low Price,Total Quantity,Add to Quantity,TCG Marketplace Price,Photo URL`
- Every field is quoted, lines end in CRLF, no byte-order mark, prices have four decimal places (`"0.9900"`).
- Product Line values: `Flesh & Blood TCG`, `Magic`, and a few others (`Lorcana TCG`, `Pokemon`,
  `Dragon Ball Super Fusion World`, `Grand Archive`).
- Condition combines condition and printing, such as `Near Mint Rainbow Foil` or `Lightly Played Cold Foil`; sealed
  product is exactly `Unopened`.
- Blank prices are normal: 95 in-stock rows have no TCG Market Price, and TCG Direct Low is often blank.

File handling:

- **Required columns:** TCGplayer Id, Product Line, Product Name, Condition, TCG Market Price, TCG Low Price, Total
  Quantity, Add to Quantity, TCG Marketplace Price. Other columns are kept and passed through if present.
- **CSV:** read with the header row as-is, UTF-8 with or without a byte-order mark.
- **Excel (.xlsx):** read the first sheet with the same headers, as an optional extra. Cells are read as text, the way
  they would appear in the CSV: an Id stays `7771574`, never `7771574.0`, and prices become exact decimals.
- **Several exports:** open more than one file at once and merge them by TCGplayer Id. A duplicate Id with identical
  data is kept once; a duplicate with a different price or quantity keeps the first file's row and is flagged in the
  preview as a conflicting duplicate.
- **Validation on load:** stop with a clear message, naming the file and the column or row, if a required column is
  missing or a price or quantity holds text that isn't a number. A blank price is not an error.

## Pricing rules

Each in-stock row gets the TCG Low price, never below the minimum. On the Dec 17 export that changes 57 of 552
prices (56 down, 1 up) and takes total listed value from $263.08 to $256.09. His current prices already sit at or
near TCG Low, so most stay put.

The steps run in this order:

1. **Drop sold-out rows:** any row with Total Quantity 0 leaves the output (1,451 rows here).
2. **Base price:** TCG Low Price, the cheapest current listing for that exact card and condition. If it’s blank, use
   TCG Market Price; if both are blank, keep his current price and flag the row.
3. **Larger items:** apply the shipping adjustment in the next section, only for rows marked as a size other than
   Small.
4. **Minimum price:** raise anything under the minimum to the minimum, including rows that kept their current price.
   Default $0.25, set in the window. 487 rows end at the minimum here.
5. **Round:** to the cent, half up. TCGplayer rejects prices under $0.01, so no price is ever under $0.01.

The rules are a pure function of the row and the settings, so they live in one small module with unit tests and no
GUI code.

A price basis switch in the window changes step 2 to TCG Market Price (recent sales) instead, falling back to TCG Low
when market is blank. On this export that would raise 189 prices and take listed value to $377.71.

Listed value is the sum of price × Total Quantity over the in-stock rows ($263.08 before on the Dec 17 export; the
plain sum of prices would be $234.73).

The risk with TCG Low is one underpriced listing setting his price. The preview flags rows whose base price (step 2,
before any shipping adjustment) is under half of market and at least $1 below it: 15 here, such as Embrace Ursur at
$0.99 against a $6.83 market and a Lightly Played Brimming Blade (Red) at $6.49 against $19.87. Using the base price
keeps larger items, which are priced under their base on purpose, from being flagged for that alone.

Flags a row can carry: under half of market, shipping rate above the base price, no price data, conflicting duplicate.

## Shipping for larger items

Most of the inventory needs no shipping logic: singles are Small, orders of $5 or more ship free from his store, and
under $5 TCGplayer charges the buyer its $1.49 minimum. Only items TCGplayer sizes as Medium, Large or Extra Large
carry his own shipping rate, and those are rare.

How TCGplayer handles it ([Shipping Sizes](https://help.tcgplayer.com/hc/en-us/articles/201351456-Shipping-Sizes),
[Shipping Rates in Different Situations](https://help.tcgplayer.com/hc/en-us/articles/23216633721495-Understanding-Shipping-Rates-in-Different-Situations)):

- TCGplayer assigns each product one of four sizes, Small, Medium, Large or Extra Large, from its dimensions and
  weight. The seller sets a rate per size.
- An order’s shipping is the rate for its largest item, not a sum.
- The export has no size column, so the tool has to work it out.

**Knowing which items are larger.** Two sources together:

- **Auto-detect sealed product:** Condition “Unopened” means sealed (an Armory Deck and an SDCC set in this export,
  both sold out). These default to Medium.
- **Remember his marks:** he can set any row’s size in the preview. The tool saves it by TCGplayer Id in a small local
  settings file, so it sticks for future exports. A saved size wins over the Unopened default.

Alternatives considered: guessing from product names (“Deck”, “Box”) misfires on card names like Send Packing;
looking sizes up on TCGplayer needs scraping, which is out of scope.

**Factoring the shipping in.** His rates per size are Small $0, Medium $9.99, Large $14.90 and Extra Large $24.99,
entered once in the window. TCG Low and market are item prices alone, while his buyer pays item plus his rate.

Decision (Dec 17): match delivered price. A larger item’s price is the base price (TCG Low by default) minus his rate
for its size, so the buyer’s total matches it. Example: a Medium deck with a $40.00 TCG Low lists at $30.01. When the
rate is more than the base price, the minimum price applies and the preview flags the row.

## Output and import

The tool writes one CSV in the export’s own layout, with only TCG Marketplace Price changed, ready for Pricing >
Import in the Seller Portal
([TCGplayer help](https://help.tcgplayer.com/hc/en-us/articles/115002358027-Importing-and-Exporting-CSVs-to-Mass-Update-Prices-and-Quantities)).

What TCGplayer’s import expects, and how the tool meets it:

- **CSV only:** Excel input is accepted, but output is always CSV.
- **TCGplayer Id is the match key and must be unique:** merged exports are deduplicated before saving.
- **TCG Marketplace Price is required, $0.01 or more:** every output row has one.
- **Total Quantity is reference only; Add to Quantity adds or removes stock:** Total Quantity is copied as-is and Add
  to Quantity is written as 0, so no stock changes.
- **Same headers, same order:** headers are copied from the input, since TCGplayer checks them first.
- **Same format as the export:** every field quoted, CRLF line endings, UTF-8 without a byte-order mark, prices with
  four decimal places (`"0.2500"`), every other value written exactly as read.
- **Staged first:** an import lands in Staged Inventory, and nothing goes live until he presses Move to Live. That
  step is his review point.
- **Import needs Level 4:** he is.

File name: the first input's name plus `_repriced` and the date as `YYYY-MM-DD`, saved next to the input, never over
an existing file (a counter is added instead).

TCGplayer’s help doesn’t say what happens to products left out of the file. The safe reading is that they stay as
they are, which is what dropping sold-out rows relies on. The owner has decided to assume this (Dec 20, 2026) and
will confirm it with a full test import once the tool is finished (see Open questions).

## Download and upload

Decision (Dec 27, 2026): the tool drives the browser, hidden, so nothing pops up. There is no seller API to use.

- **Browser:** the installed Chrome, else Edge, driven by Playwright, with a profile folder of the tool's own. Chrome
  doesn't allow this on his everyday profile.
- **Sign-in:** when TCGplayer asks for one, a visible window opens and he signs in there himself. The window closes and
  the work goes on hidden. The tool never reads, fills or saves his password; the profile folder keeps the sign-in
  cookies, as any browser does.
- **Download:** presses Export From Live, saves the file in his Downloads folder, never over an existing one, and
  loads it in place of the files loaded before, whose older prices would win a merge.
- **Save and upload:** saves the repriced file as Save does, then Import To Staged, Continue and Save Updates. It
  stops before Save Updates when TCGplayer's summary mentions errors or duplicates, unless their count is clearly
  zero. The summary's real wording is not known yet, so the tool shows it. It never presses Move to Live.
- **Show browser:** a checkbox, off by default, that does the same in view, for when something goes wrong.
- **When the page differs:** the tool stops and names the button it missed and the ones it saw. It doesn't hide that
  the browser is automated or solve captchas; if TCGplayer refuses it, the manual way still works.

The button names come from TCGplayer's help, not from the signed-in page, so the first real run is a test.

## GUI design

One window, top to bottom: files, options, preview, summary, save. Every option change re-runs the rules at once, so
the preview is always current.

1. **Files:** drop one or more CSV or Excel exports onto the window, or use Open or Download; the loaded file names
   and row counts are listed, with a Clear button.
2. **Options:** price basis (TCG Low by default, or market); minimum price (default $0.25); shipping rate per size
   (Medium $9.99, Large $14.90, Extra Large $24.99); product line filter (All, `Flesh & Blood TCG`, `Magic`, Other =
   every other Product Line value).
3. **Preview table:** one row per in-stock item, sortable and searchable.
4. **Summary bar:** counts and totals for the current settings.
5. **Save:** writes the repriced CSV with every in-stock row, whatever the filter or "changed only" toggle shows, and
   shows where it went. Save and upload also sends it to Staged Inventory. The filter only narrows the preview
   (owner's decision, Dec 19).

Preview columns:

| Column | Notes |
| --- | --- |
| Product, Set, Condition, Qty | From the export |
| Market, TCG Low | Inputs to the rule |
| Direct Low, Low With Shipping | Context only |
| Current price | His price now |
| New price | Result of the rules |
| Change | Dollars and percent |
| Reason | TCG Low, market, market fallback, TCG Low fallback, kept (no price data), minimum, or shipping adjusted |
| Size | Small by default (Medium for Unopened); editable dropdown |
| Flags | Under half of market, shipping above base, no price data, conflicting duplicate |

Rows that moved are tinted (up and down in different colours), and flagged rows are marked for a closer look. A
“changed only” toggle hides the rest.

Summary bar, using the Dec 17 export as the example: 552 in stock, 1,451 sold-out rows dropped, 57 changed (56 down,
1 up), 487 at the minimum, 15 flagged as far under market, listed value $263.08 to $256.09.

## Tech stack, packaging and CI

A uv-based Python app with a Tkinter (ttk) window, the standard library for CSV, openpyxl only for Excel input,
tkinterdnd2 for file drop, platformdirs for the settings folder, and Playwright (about 43 MB on Windows) to drive the
installed browser.

| Toolkit | Install weight | Fit |
| --- | --- | --- |
| Tkinter + ttk (chosen) | None; ships with Python | Treeview covers the preview table; plain but fast to build |
| PySide6 (Qt) | About 100 MB+ of wheels | Nicer tables and theming; heavy for one window |
| Dear PyGui | Small, one wheel | Fast, but its table and file dialogs take more custom work |
| Flet | Large; Flutter runtime | Polished look, but furthest from “very lightweight” |

Tkinter is included in uv-managed Python builds, so `uv run` works with no system packages (checked: CPython 3.12 from
uv has Tk 9.0 on Linux and Tk 8.6.15 on Windows). Tk has no file drop of its own; tkinterdnd2 0.7.0 bundles tkdnd 2.10.3
for Tk 8 and Tk 9 on Windows, Linux and Apple Silicon Macs (checked: it loads under uv's CPython 3.12 on Linux, and on
Windows on Dec 20). Its wheel has no Tk 9 build for Intel Macs. A theme such as sv-ttk can be added later if the
default look bothers him.

Layout:

- `src/tcg_pricing_tool/pricing.py`: load, merge, rules, write. No GUI imports.
- `src/tcg_pricing_tool/preview.py`: the preview table's columns, search, sort and summary text. No GUI imports.
- `src/tcg_pricing_tool/gui.py`: the window, calling into `pricing.py`, `preview.py`, `options.py`, `settings.py` and
  `portal.py`.
- `src/tcg_pricing_tool/options.py`: option parsing, product line filter and change text for the window. No GUI imports.
- `src/tcg_pricing_tool/settings.py`: `settings.json` load, check and save. No GUI imports.
- `src/tcg_pricing_tool/portal.py`: the Seller Portal download and upload through a browser. No GUI imports.
- `browser-profile` in `platformdirs.user_data_dir("tcg_pricing_tool")`: the browser's own files, sign-in included.
- `settings.json` in `platformdirs.user_config_dir("tcg_pricing_tool")`: price basis, minimum price, shipping rates,
  saved item sizes by TCGplayer Id.
- `tests/`: pytest on made-up rows in the export's layout and hand-made edge cases, never a copy of a real export
  (the workflow's privacy rule).

Run with `uv run tcg-pricer`, or install once with `uv tool install`. Packaging as a single .exe or .app is left for
later.

CI: the repository is public, so GitHub Actions is free. One Ubuntu job on pull requests only, with
cancel-in-progress, stays around a minute a run (`.github/workflows/ci.yml`, from the py-flow template). A
`merge.yml` merges `merge:auto` PRs once CI passes. Tests also run locally (`uv run pytest`, a few seconds). No test
opens a window: `tests/test_gui.py` only inspects the module, and `tests/test_portal.py` drives a hidden browser
against a made-up portal on localhost, so both run in CI too.

## Open questions

- [ ] Do Download and Save and upload work on the real signed-in page? Not tried yet: see the README's first run.
- [x] Do products left out of the file keep their current listing? Decided Dec 20, 2026: the owner reports the
  import worked fine and asks to assume they do, so the tool keeps dropping sold-out rows. This is an assumption,
  not a verified result. The owner will do the full test by hand once the tool is finished, and reopen this
  question and the sold-out rule if a left-out product changed:
  1. Save a repriced file with two or three rows whose new prices he is happy to have go live.
  2. Import it with Pricing > Import and check that Staged Inventory shows those rows with the new prices.
  3. Press Move to Live.
  4. In live inventory, check that a product left out of the file kept its price and quantity, and that the imported
     rows show the new prices.
- [ ] Which computer will he run it on: Windows, Mac (Apple Silicon or Intel) or Linux? It matters now for checking
  drag and drop by hand, and later for packaging.

## Sources

- [Importing and Exporting CSVs to Mass Update Prices and Quantities](https://help.tcgplayer.com/hc/en-us/articles/115002358027-Importing-and-Exporting-CSVs-to-Mass-Update-Prices-and-Quantities)
- [Shipping Sizes](https://help.tcgplayer.com/hc/en-us/articles/201351456-Shipping-Sizes)
- [Understanding Shipping Rates in Different Situations](https://help.tcgplayer.com/hc/en-us/articles/23216633721495-Understanding-Shipping-Rates-in-Different-Situations)
- [How do I set shipping fees for my products?](https://help.tcgplayer.com/hc/en-us/articles/201400697-How-do-I-set-shipping-fees-for-my-cards-)
- The owner's TCGplayer pricing export of Dec 17, 2026 (not in the repository)
