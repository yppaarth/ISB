# Technical Assessment - 1 — Solution

## Setup

```bash
pip install -r requirements.txt
```

## Folder structure expected

Place the provided data like this (matches the structure shown in the assessment):

```
assessment/
├── data/
│   ├── 10K/
│   │   ├── 2010/*.html
│   │   ├── 2011/*.html
│   │   ├── ... 2017/*.html
│   ├── link_by_areas.csv                        # columns: type, link
│   ├── Company Descriptions.csv                  # company_name, company_short_description, company_description
│   └── Industry Segments - Top 10 Keywords.xlsx  # industry_segment, keywords (comma separated)
├── output/            # all results are written here
├── src/
│   ├── config.py
│   ├── task1_keyword_search.py
│   ├── task2_scrape_jobs.py
│   └── task3_classify_cluster.py
└── main.py
```

All paths are centralized in `src/config.py` — edit that file if your data lives elsewhere.

## Running

```bash
python main.py --task 1      # keyword counting on 10-Ks
python main.py --task 2      # job posting scraper
python main.py --task 2 --browser  # task 2 with a real Chrome session if Naukri blocks requests
python main.py --task 3      # company classification + clustering
python main.py --task all    # everything
```

Or run any module directly, e.g. `python -m src.task1_keyword_search`.

## Task 1 — "high competition" / "technology competition" counting

`src/task1_keyword_search.py` strips HTML to normalized lowercase text (whitespace
collapsed so phrases split across lines still match), then uses two regexes built
from configurable synonym lists in `config.py`:

- **High competition** synonyms: high, intense, significant, substantial, strong,
  fierce, keen, considerable, severe, aggressive, stiff, heavy, growing, etc.
- **Technology competition** synonyms/variants: technology, technological, tech,
  digital, innovation/innovative — matched against competition/competitor(s)/
  competitive pressure.

The regex allows the adjective and the noun to be separated by up to 2 filler
words (e.g. "high level of competition"), so it isn't limited to exact
two-word phrases. Add/remove synonyms in `config.py` without touching the logic.

**Output:** `output/task1_competition_counts.csv`
Columns: `year, filename, count_high_competition, count_tech_competition`

## Task 2 — Job posting scraper

`src/task2_scrape_jobs.py` reads `link_by_areas.csv`, and for each area URL,
paginates (naukri appends `-<page>` before the query string) until a page
returns zero job cards. Each card is parsed for the fields requested in the
brief (job title, company, experience, salary, location, description, tags,
function area, posting date) plus `scraping_date` (today) and provenance
columns (`area_type`, `source_url`, `page`, `job_url`).

**Important caveat:** naukri.com's DOM/anti-bot behavior changes over time.
The scraper now tries Naukri's JSON search endpoint first and falls back to
HTML card parsing. If Naukri returns a recaptcha/bot-check response, the script
raises an error instead of overwriting the output with a blank CSV. Re-run with
`python -m src.task2_scrape_jobs --browser` or `python main.py --task 2 --browser`
to use a real Chrome session and complete any browser check interactively.

**Output:** `output/task2_job_postings.csv`

## Task 3 — Industry classification + clustering

`src/task3_classify_cluster.py`:

- **3.1 Classification:** TF-IDF vectorizes company descriptions (long
  description preferred, falls back to short if the long one is missing/too
  short) together with each industry's "top-10 keywords" string, then assigns
  each company to the industry with the highest cosine similarity. This is a
  nearest-centroid-style unsupervised classifier — appropriate since we're
  only given industry keyword sets, not labelled training examples.

- **3.2 Clustering:** TF-IDF + KMeans. The optimal `k` is chosen by scanning
  k=2..15 and selecting the k with the highest silhouette score (computed on
  a sample for speed at ~20k companies); inertia is logged alongside for a
  sanity-check elbow view. Silhouette is preferred over a manual elbow read
  because it directly quantifies cluster cohesion vs. separation.

**Outputs:**
- `output/task3_company_industry_classification.csv` — company_name, industry_segment, similarity_score
- `output/task3_company_clusters.csv` — company_name, cluster_label

## Notes

- All three modules are independently runnable/importable and log progress
  and warnings without crashing on a single bad record (a malformed HTML
  filing or unparsable job card is skipped, not fatal).
- Intermediate CSVs (per-task outputs) are all preserved in `output/` as
  requested in the assessment's submission notes.
