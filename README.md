# Tableau Public Wrapped 2026

A four slide "year on Tableau Public" carousel, built natively in Tableau and published on
Tableau Public. It opens on the author's own Wrapped; anyone can type their Tableau Public
username at the top to see theirs.

## How it works

```
Tableau Public web API  ──►  GitHub Action (run by hand)  ──►  data/carousel_rows.csv
                                                                     │
                         Tableau Desktop: extract the CSV, publish to Tableau Public
```

The data is pulled up front for a large group of authors, then published inside the workbook.
No Google Sheet, form or schedule is needed, because a year in review barely changes once the
year is over.

Who gets pulled (up to 4,000 profiles by default):

1. Everyone in `pipeline/roster.csv`, plus everyone they follow and everyone who follows them
2. Every 2026 Viz of the Day author, Tableau Visionaries, Hall of Fame Visionaries, Ambassadors
3. The people that groups 1 and 2 follow, until the cap is reached

Only authors with at least one public viz are kept. The endpoints are Tableau Public's own,
need no key, and are unofficial, so they can change without notice.

## Running a pull

1. Actions tab > Pull Wrapped data > Run workflow (year and profile cap can be changed there).
2. It runs for up to about five hours and commits `data/carousel_rows.csv` and
   `data/pulled_profiles.csv`.
3. Copy `data/carousel_rows.csv` next to the workbook, open it in Tableau Desktop, and save to
   Tableau Public.

Someone missing? Add their username to `pipeline/roster.csv`, run the pull again and republish.
A last run in early January captures the whole year.

## Local test

```
python pipeline/fetch_wrapped.py --sample
```

writes six made up profiles (sample.author, demo.vizzer, test.storyteller, first.timer,
quiet.explorer, long.names.test) so every persona, rhythm and Viz of the Day case can be
checked in Tableau Desktop.

## Files

- `pipeline/fetch_wrapped.py`: builds the list of authors, pulls them, writes the CSV.
- `pipeline/wrapped_stats.py`: works out every stat, persona, badge and sentence.
- `pipeline/roster.csv`: profiles to always include.
- `data/carousel_rows.csv`: what the workbook reads, including profile photo and thumbnail links.
- `data/slides.csv`: the four slides, for the navigation dots.
- `sheet/refresh_sheet.gs`: optional, only if you later want daily refreshes through a Google Sheet.
