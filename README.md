# TCG pricing tool

A small local desktop app that reprices a TCGplayer Seller Portal pricing export by your rules and saves a CSV
to import back. It talks to nothing online: you export and import the files yourself. The rules and window are
described in [docs/spec.md](docs/spec.md).

## Run it

```
uv run tcg-pricer
```

## Reprice your listings

1. **Export.** In the TCGplayer Seller Portal, go to Pricing > Export and download your pricing file.
2. **Drop the file.** Drop the export (CSV or Excel) onto the tool's window, or use Open. You can load more than
   one export.
3. **Check the preview.** Set the price basis, minimum price, shipping rates and product line filter if you want
   to change them; the preview updates at once. Look at the Change column and at flagged rows (under half of
   market, shipping above base price, no price data, conflicting duplicate). Set a row's Size in the preview if
   it is not Small; the tool remembers it for future exports.
4. **Save.** Press Save. The tool writes a CSV next to the export, named like `<export>_repriced_YYYY-MM-DD.csv`,
   and never overwrites an existing file. It holds every in-stock row, whatever the filter shows. Sold-out rows are
   left out.
5. **Import.** In the Seller Portal, go to Pricing > Import and upload the saved file.
6. **Review Staged Inventory.** The import lands in Staged Inventory first and nothing goes live yet. Check that
   the new prices are what you expect.
7. **Move to Live.** Press Move to Live to publish the new prices.

## Products left out of the file

Sold-out rows are not in the saved file. The tool assumes TCGplayer leaves products that are not in an import as
they are. This is not yet confirmed: the first time you import a file from this tool, check in Staged Inventory,
and again in live inventory after Move to Live, that a product left out kept its price and quantity. See Open
questions in the spec.
