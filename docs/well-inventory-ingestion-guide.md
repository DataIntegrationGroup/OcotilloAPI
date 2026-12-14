## Well Inventory ingestion guide

1. Open the `WellInventory_DataEntry` Google sheet: https://docs.google.com/spreadsheets/d/13_g0dSK4iHBAEGYYT5Af3mQbW0S0Sj_WAh0r1PxkMqk/edit?gid=98166971#gid=98166971
2. Make sure you are on the first tab, `WellInventoryDataEntry_Current`
3. In the Sheet toolbar, below the file name, click on `Well Inventory Validation`, then `Validate Well Inventory Sheet`. This runs a baseline validation for the sheet.
4. After it runs, click the `well_inventory_validation_results` tab to view validation issues.
    1. Note that the first two validation rules regarding unknown headers for the `historical_notes` and `sample_collection_notes` are expected. These are known issues that will be addressed at a later time. You can ignore these for now.
5. Attempt to resolve validation issues. If you need AMMP input, I typically leave a comment in the cell containing the well ID and tag whoever entered the data to review and resolve it. Right-click the cell and select Edit History to see who entered the data.
6. You can still proceed with importing while you wait for AMMP. However, you will want to make sure you remove the rows with issues from your downloaded copy before ingesting (see Steps 7-8)
7. Now download the sheet. Select File-->Download-->Comma Separated Values (csv) to download the data. Save it anywhere you can easily access it.
8. If your downloaded .csv has rows with known validation issues, remove/delete them.
9. Add database credentials to your .env file. You'll be running ingestion commands via the CLI or terminal. Because of this, you'll need to add staging and prod database credentials to your .env file. You can switch between staging and prod by commenting out or uncommenting the appropriate credentials block.
   1. ![.env file with staging and prod database credentials](images/well-inventory-ingestion-env.png)
10. Connect to the database(s) via the Google Cloud proxy.
11. Connect to staging by uncommenting out the staging credential block in .env. Run `oco db-info` to double check your database connection. You will be ingesting into both staging and production, but will start with staging.
12. In CLI or terminal, run `oco well-inventory-csv <file>`, where where `<file>` is the path to your saved .csv
    1. Example: `oco well-inventory-csv /Users/kelsey/Downloads/WellInventory_forupload_20261120.csv`
13. It will take a few minutes to run. When the run is completed, you will see a summary of the imports
    1. ![Import summary: 2 processed, 2 imported, 0 rows with issues](images/well-inventory-ingestion-summary.png)
14. If you receive validation error messages, take a look at the Resolving Common Issues section. Resolve the errors and re-ingest.
15. A successful ingestion returns the following message:
    1. ![Import summary: SUCCESS, 2 processed, 2 imported, 0 rows with issues](images/well-inventory-ingestion-summary-success.png)
16. Connect to production and re-run the ingestion.
17. Go back to the data entry spreadsheet and move the ingested records from the `WellInventoryDataEntry_Current` tab into the `Uploaded (all records)` tab. A good check here is to make sure the number of records moved over matches the number of successfully imported records from the import summary.
18. Open the Ocotillo website (staging and prod) and check a few of the wells that were ingested to make sure they made it in.

### Resolving common issues

Often, the VALIDATION SUMMARY is enough to resolve issues. The VALIDATION SUMMARY is capped at 10 errors, so if you need to see the whole validation log, you can add the following flag to the ingest command: `--output json 2>/dev/null > wl_errors.json`. You can replace `wl_errors.json` with whatever file name you prefer. The .json log will be saved to the directory where you ran the command.

1. Missing organizations
    1. Before adding a new organization, check the organization name against the lexicon at core/lexicon.json to make sure it doesn't exist under a different, similar name (i.e., `NM OSE`, `NMOSE`, `OSE`, etc.)
    2. Add the missing organization(s) to the lexicon at core/lexicon.json
    3. Check your database connection and run the following command on staging first: `oco initialize-lexicon`. This updates the lexicon for the database you are connected to.
    4. Re-ingest.
    5. After ingestion is successful on staging, run `oco initialize-lexicon` on prod and ingest there as well.
    6. Open a PR with the updated lexicon.json file. Note that the PR does not need to be approved or merged to successfully ingest the data. The PR is just to update repo so all team members have access to the updated lexicon.
2.  Date/time formatting
	1. This often happens after opening and re-saving the downloaded .csv
	2. Open the saved .csv and format the date/time rows as Custom using yyyy-mm-dd hh:mm:ss.
		1. ![Excel Format Cells dialog with Custom type yyyy-mm-dd hh:mm:ss](images/well-inventory-ingestion-excel-datetime-format.png)
	3. Save the .csv
	4. Re-ingest.