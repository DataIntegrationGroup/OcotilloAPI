## Water level ingestion guide

1. Open the `WaterLevels_DataEntry` Google sheet (https://docs.google.com/spreadsheets/d/1FZNoF7t9_xp3-pVx6JkwOm03the3yCyUS4oO81bOA0Q/edit?usp=sharing)
2. Make sure you are on the first tab, `WLDataEntry_Current`
3. In the Sheet toolbar, below the file name, click on `Water Level Validation`, then `Validate Water Level Sheet`. This runs a baseline validation for the sheet.
4. After it runs, click the `water_level_validation_results` tab to view validation issues.
5. Attempt to resolve validation issues. If you need AMMP input, I typically leave a comment in the cell containing the well ID and tag whoever entered the data to review and resolve it. Right-click the cell and select `Show edit history` to see who entered the data.
6. You can still proceed with importing while you wait for AMMP. However, you will want to make sure you remove the rows with issues from your downloaded copy before ingesting (see Steps 7-8)
7. Now you'll download the sheet. Select File-->Download-->Comma Separated Values (csv) to download the data. Save it anywhere you can easily access it.
8. If your downloaded .csv has rows with known validation issues, remove/delete them.
9. Add database credentials to your .env file. You'll be running ingestion commands via the CLI or terminal. Because of this, you'll need to add staging and prod database credentials to your .env file. You can switch between connecting to staging or prod by commenting/uncommenting the appropriate credentials block.
    1. ![Env file with database credentials](images/water-level-ingestion-env.png)
10. Connect to the database(s) via the Google Cloud proxy.
11. Connect to staging by uncommenting the staging credential block in .env. Run `oco db-info` to double check your database connection. You will be ingesting into both staging and production, but will start with staging.  
12. In CLI or terminal, run `oco water-levels bulk-upload --file <file>`, where `<file>` is the path to your saved .csv
	1. Example: `oco water-levels bulk-upload --file /Users/kelsey/Downloads/WaterLevels_forupload_20261120.csv`
13. It will take a few minutes to run. When the run is completed, you will see a summary of the imports.
	1. ![Import summary: 37 processed, 29 imported, 8 rows with date/time validation errors](images/water-level-ingestion-summary-with-issues.png)
14. If you receive validation error messages, take a look at the [Resolving Common Issues](#resolving-common-issues) section at the bottom of this document. Resolve the errors and re-ingest.
15. A successful ingestion returns the following message:
	1. ![Import summary: SUCCESS, 37 processed, 37 imported, 0 rows with issues](images/water-level-ingestion-summary-success.png)
16. Connect to production and re-run the ingestion.
17. Go back to the data entry spreadsheet and move the ingested records from the `WLDataEntry_Current` tab into the `Imported (all records)` tab. A good check here is to make sure the number of records moved over matches the number of successfully imported records from the import summary.
18. Open the Ocotillo website (staging and prod) and check a few of the wells that were ingested to make sure they made it in.

### Resolving common issues

Oftentimes, the VALIDATION SUMMARY is enough to resolve issues. The VALIDATION SUMMARY is capped at 10 errors, so if you need to see the whole validation log, you can add the following flag to the ingest command: `--output json 2>/dev/null > wl_errors.json`. You can replace `wl_errors.json` with whatever file name you prefer. The .json log will be saved to the directory where you ran the command.

1. Date/time formatting
	1. This often happens after opening and re-saving the downloaded .csv
	2. Open the saved .csv and format the date/time rows as Custom using yyyy-mm-dd hh:mm:ss.
		1. ![Excel Format Cells dialog with Custom type yyyy-mm-dd hh:mm:ss](images/water-level-ingestion-excel-datetime-format.png)
	3. Save the .csv
	4. Re-ingest.
2. Depth to water (DTW) is greater than the total well depth. 
	1. Example error message: "depth_to_water_ft minus measuring point height (8013.36) must be less than well depth (20.0)."
	2. If you encounter this issue, check the DTW value, as it may have been entered incorrectly. Also check the total depth and compare to OSE records. You can also have AMMP investigate and tell you what needs to be corrected so that DTW is less than the total well depth.
3. Other/Misc
	1. If you need input from AMMP to resolve an issue (e.g., DTW is below the well's total depth), leave a comment on the `well_name` cell in the data entry spreadsheet, tagging whoever entered the data to review. Right-click the cell and select Edit History to see who entered the data.