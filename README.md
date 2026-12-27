# TCG pricing tool

A small local desktop app that reprices a TCGplayer Seller Portal pricing export by your rules and saves a CSV
to import back. It can fetch the export and send the import through your own Chrome or Edge, or you can do both by
hand. The rules and window are described in [docs/spec.md](docs/spec.md).

## Run it

```
just run
```

## Reprice your listings

1. **Export.** Press Download (see below), or in the TCGplayer Seller Portal go to Pricing > Export and download your
   pricing file.
2. **Drop the file.** Skip this after Download. Drop the export (CSV or Excel) onto the tool's window, or use Open.
   You can load more than one export.
3. **Check the preview.** Set the price basis, minimum price, shipping rates and product line filter if you want
   to change them; the preview updates at once. Look at the Change column and at flagged rows (under half of
   market, shipping above base price, no price data, conflicting duplicate). Set a row's Size in the preview if
   it is not Small; the tool remembers it for future exports.
4. **Save.** Press Save. The tool writes a CSV next to the export, named like `<export>_repriced_YYYY-MM-DD.csv`,
   and never overwrites an existing file. It holds every in-stock row, whatever the filter shows. Sold-out rows are
   left out.
5. **Import.** Press Save and upload instead of Save, or in the Seller Portal go to Pricing > Import and upload the
   saved file.
6. **Review Staged Inventory.** The import lands in Staged Inventory first and nothing goes live yet. Check that
   the new prices are what you expect.
7. **Move to Live.** Press Move to Live to publish the new prices.

## Download and Save and upload

The buttons work in a hidden browser, so nothing pops up. Your first time, and whenever TCGplayer wants it, a browser
window opens for you to sign in. Tick Remember Me there to be asked less often. The window closes by itself.

- The tool never sees or saves your password. The sign-in itself is kept in the tool's own browser profile, on Windows
  `%LOCALAPPDATA%\tcg_pricing_tool\tcg_pricing_tool\browser-profile`. Delete that folder to sign out.
- Download saves the export in your Downloads folder and replaces the files loaded in the tool.
- Save and upload stops before anything is staged when TCGplayer's summary mentions errors or duplicates, unless it
  clearly says there are none. TCGplayer's exact wording isn't known yet, so it may stop on a good file and shows you
  the text. It never presses Move to Live.
- The buttons have not been tried on the real signed-in page yet. For the first run, tick Show browser, press
  Download and watch; then load a small file with two or three rows and press Save and upload. If a button isn't
  found, the message lists the ones the tool saw.
- TCGplayer's terms ask for permission to "crawl, scrape or spider" its sites. These buttons only press what you would
  press yourself, but whether TCGplayer is fine with that is for you to judge.

## Products left out of the file

Sold-out rows are not in the saved file. The tool assumes TCGplayer leaves products that are not in an import as
they are. This is not yet confirmed: the first time you import a file from this tool, check in Staged Inventory,
and again in live inventory after Move to Live, that a product left out kept its price and quantity. See Open
questions in the spec.
