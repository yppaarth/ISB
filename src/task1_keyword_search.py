"""
Task 1
-------
For every 10-K HTML filing under TENK_ROOT_DIR/<year>/<filename>.html,
count occurrences of:
  (a) "high competition" and its synonyms
      (e.g. "high competition", "intense competition", "significant
       competitors", "fierce competitive pressure", ...)
  (b) "technology competition" and its synonyms, including word variants
      (e.g. "technology competition", "technological competitors",
       "tech competition", ...)

Output: a CSV with columns
  year, filename, count_high_competition, count_tech_competition

Run standalone:  python -m src.task1_keyword_search
"""
import os
import re
import glob
import pandas as pd
from bs4 import BeautifulSoup

try:
    from . import config
except ImportError:  # allow: python src/task1_keyword_search.py
    import config


def html_to_text(html_path: str) -> str:
    """Strip HTML tags/scripts/styles and return normalized plain text."""
    with open(html_path, "rb") as f:
        raw = f.read()
    soup = BeautifulSoup(raw, "lxml")
    for tag in soup(["script", "style", "head", "title", "meta", "[document]"]):
        tag.decompose()
    text = soup.get_text(separator=" ")
    # collapse whitespace/newlines so multi-line phrases like
    # "high\ncompetition" still match
    text = re.sub(r"\s+", " ", text)
    return text.lower()


def build_pattern(adjectives, nouns, max_gap_words=2):
    """
    Build a regex that matches ADJ (optionally followed by 0-2 filler words)
    then NOUN, with the noun allowed to appear in variant forms
    (competition/competitor/competitors/competitive).
    Also matches the reverse common phrasing "competition from <adj>
    ally-driven ..." is intentionally NOT covered - we focus on adjective
    -> noun ordering, which covers the overwhelming majority of natural
    10-K phrasing ("we face intense competition", "significant
    technological competitors", etc.)
    """
    adj_alt = "|".join(re.escape(a) for a in adjectives)
    noun_alt = "|".join(re.escape(n) for n in nouns)
    # allow the adjective to be a direct modifier possibly with a hyphen
    # or an intervening word ("high level of competition")
    pattern = (
        rf"\b(?:{adj_alt})\b"
        rf"\s+(?:[\w\-]+\s+){{0,{max_gap_words}}}"
        rf"\b(?:{noun_alt})\w*\b"
    )
    return re.compile(pattern, flags=re.IGNORECASE)


HIGH_COMPETITION_PATTERN = build_pattern(
    config.HIGH_COMPETITION_ADJECTIVES, config.COMPETITION_NOUNS
)
TECH_COMPETITION_PATTERN = build_pattern(
    config.TECH_COMPETITION_ADJECTIVES, config.COMPETITION_NOUNS
)


def count_occurrences(text: str, pattern: re.Pattern) -> int:
    return len(pattern.findall(text))


def process_filing(html_path: str, year: str) -> dict:
    text = html_to_text(html_path)
    high_count = count_occurrences(text, HIGH_COMPETITION_PATTERN)
    tech_count = count_occurrences(text, TECH_COMPETITION_PATTERN)
    return {
        "year": year,
        "filename": os.path.basename(html_path),
        "count_high_competition": high_count,
        "count_tech_competition": tech_count,
    }


def run(tenk_root_dir: str = None, output_csv: str = None) -> pd.DataFrame:
    tenk_root_dir = tenk_root_dir or config.TENK_ROOT_DIR
    output_csv = output_csv or config.TASK1_OUTPUT_CSV

    rows = []
    year_dirs = sorted(
        d for d in glob.glob(os.path.join(tenk_root_dir, "*")) if os.path.isdir(d)
    )
    if not year_dirs:
        raise FileNotFoundError(
            f"No year sub-folders found under {tenk_root_dir}. "
            "Expected structure: 10K/2010/*.html, 10K/2011/*.html, ..."
        )

    for year_dir in year_dirs:
        year = os.path.basename(year_dir)
        html_files = sorted(glob.glob(os.path.join(year_dir, "*.html")) +
                             glob.glob(os.path.join(year_dir, "*.htm")))
        for html_path in html_files:
            try:
                rows.append(process_filing(html_path, year))
            except Exception as e:
                print(f"[task1] WARNING: failed on {html_path}: {e}")

    df = pd.DataFrame(rows, columns=[
        "year", "filename", "count_high_competition", "count_tech_competition"
    ])
    df = df.sort_values(["year", "filename"]).reset_index(drop=True)
    df.to_csv(output_csv, index=False)
    print(f"[task1] Wrote {len(df)} rows to {output_csv}")
    return df


if __name__ == "__main__":
    run()
