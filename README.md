# Tableau Public Wrapped 2026

A four slide "year on Tableau Public" carousel, built natively in Tableau. Anyone who signs up
can type their username into the viz and see their own year: persona, numbers, calendar,
publishing rhythm, top vizzes and Viz of the Day wins.

## How it fits together

```
Google Form (sign up)  ──►  form responses, published as CSV
                                   │
GitHub Action, daily 4:17am ET  ◄──┘   pipeline/fetch_wrapped.py pulls each profile
        │                              from the Tableau Public profile API
        ▼
data/carousel_rows.csv (committed to this repo)
        │
Google Sheet, Apps Script pulls the CSV daily at 7am  (sheet/refresh_sheet.gs)
        │
Tableau Public workbook, connected to the Google Sheet, refreshes once a day
```

Nothing here needs a password or key: the repo is public, the form responses are
published as CSV, and the sheet reads the CSV from GitHub's raw file link.

A new sign up shows up within about a day. Until then the viz tells them they are in
the queue.

## Setup (once)

1. **Repo.** Push this folder to a new public GitHub repo.
2. **Form.** Create a Google Form with one short answer question:
   "Your Tableau Public profile link or username". In the form's Responses tab, link it
   to a new spreadsheet. In that spreadsheet: File > Share > Publish to web, pick the
   responses tab, format CSV, Publish. Copy the link.
3. **Roster link.** In the GitHub repo: Settings > Secrets and variables > Actions >
   Variables > New repository variable. Name `ROSTER_CSV_URL`, value: the link from step 2.
4. **First run.** Actions tab > Refresh Wrapped data > Run workflow. Check that
   `data/carousel_rows.csv` appears or updates.
5. **Data sheet.** Create a Google Sheet called "Tableau Wrapped data". Extensions > Apps
   Script, paste `sheet/refresh_sheet.gs`, set `CSV_URL` to
   `https://raw.githubusercontent.com/ajeyvishnu/tableau-public-wrapped/main/data/carousel_rows.csv`,
   run `refreshWrappedData` (allow access), then run `createDailyTrigger`.
6. **Tableau.** In Tableau Wrapped 2026 carousel: Data > replace the `carousel_rows`
   source with the Google Sheet's `data` tab (same column names, so every sheet keeps
   working). Keep `slides.csv` as it is (it never changes). Put the real form link and the
   viz link into the two placeholders (see below).
7. **Publish.** Save to Tableau Public and tick "Keep my data in sync". Tableau Public
   then refreshes from the sheet once a day.

## Placeholders to fill in

- `[WRAPPED LINK]` on slide 4 and `#TableauPublicWrapped`: the published viz link.
- The sign up link behind "Sign up" on the "not found yet" message: the Google Form link.

## Local test

```
python pipeline/fetch_wrapped.py --sample
```

writes six made up profiles (sample.author, demo.vizzer, test.storyteller, first.timer,
quiet.explorer, long.names.test) so every persona, rhythm and Viz of the Day case can be
checked in Tableau Desktop before going live.

## Files

- `pipeline/fetch_wrapped.py`: pulls profiles, builds both CSVs.
- `pipeline/wrapped_stats.py`: works out every stat, persona, badge and sentence.
- `pipeline/roster.csv`: profiles to always include (add yours).
- `data/carousel_rows.csv`: what the workbook reads. `data/wrapped_rows.csv`: the full table.
- `data/slides.csv`: the four slides, for the navigation dots.
- `sheet/refresh_sheet.gs`: the Google Sheet's daily import.
