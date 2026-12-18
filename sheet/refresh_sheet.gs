/**
 * Tableau Wrapped: pulls the carousel data from GitHub into this Google Sheet.
 *
 * Setup (once):
 *   1. In the Google Sheet: Extensions > Apps Script, paste this file, save.
 *   2. Set CSV_URL below to your repo's raw file, for example
 *      https://raw.githubusercontent.com/<your user>/<your repo>/main/data/carousel_rows.csv
 *   3. Run refreshWrappedData once and allow access when Google asks.
 *   4. Run createDailyTrigger once. The sheet then refreshes itself every morning,
 *      after the GitHub Action has rebuilt the CSV.
 *
 * Tableau Public reads the "data" tab and refreshes from it once a day.
 */
const CSV_URL = 'https://raw.githubusercontent.com/ajeyvishnu/tableau-public-wrapped/main/data/carousel_rows.csv';
const TAB = 'data';

function refreshWrappedData() {
  const resp = UrlFetchApp.fetch(CSV_URL, { muteHttpExceptions: true });
  if (resp.getResponseCode() !== 200) throw new Error('Could not read ' + CSV_URL + ' (' + resp.getResponseCode() + ')');
  const rows = Utilities.parseCsv(resp.getContentText());
  if (rows.length < 2) throw new Error('The CSV came back empty, so the sheet was left as it was.');
  const ss = SpreadsheetApp.getActive();
  const sh = ss.getSheetByName(TAB) || ss.insertSheet(TAB);
  sh.clearContents();
  sh.getRange(1, 1, rows.length, rows[0].length).setValues(rows);
  const extra = sh.getMaxRows() - rows.length;
  if (extra > 1000) sh.deleteRows(rows.length + 1, extra - 1000);
}

function createDailyTrigger() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'refreshWrappedData')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('refreshWrappedData').timeBased().everyDays(1).atHour(7).create();
}
