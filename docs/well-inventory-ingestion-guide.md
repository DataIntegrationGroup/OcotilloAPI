## Well Inventory ingestion guide

1. Open the `WellInventory_DataEntry` Google sheet: https://docs.google.com/spreadsheets/d/13_g0dSK4iHBAEGYYT5Af3mQbW0S0Sj_WAh0r1PxkMqk/edit?gid=98166971#gid=98166971
2. Make sure you are on the first tab, `WellInventoryDataEntry_Current`
3. In the Sheet toolbar, below the file name, click on `Well Inventory Validation`. This runs a baseline validation for the sheet.
4. After it runs, click the `well_inventory_validation_results` tab to view validation issues.
5. Attempt to resolve validation issues. If you need AMMP input, I typically leave a comment in the cell containing the well ID and tag whoever entered the data to review and resolve it. Right-click the cell and select Edit History to see who entered the data.
6. You can still proceed with importing while you wait for AMMP. However, you will want to make sure you remove the rows with issues from your downloaded copy before ingesting (see Steps 7-8)
7. Select File-->Download-->Comma Separated Values (csv) to download the data. Save it anywhere you can easily access it.
8. If your .csv has rows with known validation issues, remove/delete them.
9. Check your database connection. You will import into both staging and production. Connect to staging first.
10. In CLI or terminal, run `oco well-inventory-csv <file>`, where where `<file>` is the path to your saved .csv
	1. Example: `oco well-inventory-csv /Users/kelsey/Downloads/WellInventory_forupload_20261120.csv`
11. It will take a few minutes to run. When the run is completed, you will see a summary of the imports
	1. ![Import summary: 2 processed, 2 imported, 0 rows with issues](images/well-inventory-ingestion-summary.png)
12. If you receive validation error messages, take a look at the Resolving Common Issues section. Resolve the errors and re-ingest.
13. A successful ingestion returns the following message:
	1. ![Import summary: SUCCESS, 2 processed, 2 imported, 0 rows with issues](images/well-inventory-ingestion-summary-success.png)
14. Connect to production and re-run the ingestion.
15. Go back to the data entry spreadsheet and move the ingested records from the `WellInventoryDataEntry_Current` tab into the `Uploaded (all records)` tab.

### Resolving common issues

Often, the VALIDATION SUMMARY is enough to resolve issues. The VALIDATION SUMMARY is capped at 10 errors, so if you need to see the whole validation log, you can add the following flag to the ingest command: `--output json 2>/dev/null > wl_errors.json`. You can replace `wl_errors.json` with whatever file name you prefer. The .json log will be saved to the directory where you ran the command.

1. Missing organizations
	1. Add the missing organization(s) to the lexicon at core/lexicon.json
	2. Check your database connection and run the following command on staging first: `oco initialize-lexicon`. This updates the lexicon for the database you are connected to.
	3. Re-ingest.
	4. After ingestion is successful on staging, run `oco initialize-lexicon` on prod and ingest there as well.
2.  Date/time formatting
	1. This often happens after opening and re-saving the downloaded .csv
	2. Open the saved .csv and format the date/time rows as Custom using yyyy-mm-dd hh:mm:ss.
		1. ![Excel Format Cells dialog with Custom type yyyy-mm-dd hh:mm:ss](images/well-inventory-ingestion-excel-datetime-format.png)
	3. Save the .csv
	4. Re-ingest.