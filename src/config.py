"""
Central configuration: file paths and keyword/synonym lists.
Edit the paths below to point at wherever you've placed the provided data.
"""
import os

# ----------------------------------------------------------------------
# PATHS  (change these to match where you unzip the provided data)
# ----------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR = os.path.join(BASE_DIR, "data")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")

# Task 1: root folder that contains one sub-folder per year (2010, 2011, ...),
# each containing the 10-K .html filings, exactly as shown in your screenshot:
#   Technical Assessment / 10K / 2010 / 1750.html ...
TENK_ROOT_DIR = os.path.join(DATA_DIR, "10K")

# Task 2
LINK_BY_AREAS_CSV = os.path.join(DATA_DIR, "link_by_areas.csv")
JOBS_OUTPUT_CSV = os.path.join(OUTPUT_DIR, "task2_job_postings.csv")

# Task 3
COMPANY_DESCRIPTIONS_FILE = os.path.join(DATA_DIR, "Company Descriptions.csv")
INDUSTRY_KEYWORDS_FILE = os.path.join(DATA_DIR, "Industry Segments - Top 10 Keywords.xlsx")
TASK3_CLASSIFICATION_OUTPUT = os.path.join(OUTPUT_DIR, "task3_company_industry_classification.csv")
TASK3_CLUSTERING_OUTPUT = os.path.join(OUTPUT_DIR, "task3_company_clusters.csv")

TASK1_OUTPUT_CSV = os.path.join(OUTPUT_DIR, "task1_competition_counts.csv")

os.makedirs(OUTPUT_DIR, exist_ok=True)

# ----------------------------------------------------------------------
# TASK 1 KEYWORD / SYNONYM CONFIG
# ----------------------------------------------------------------------
# "High competition" and synonyms. Written as regex fragments (word order
# flexible: adjective + "competition"/"competitors"/"competitive").
HIGH_COMPETITION_ADJECTIVES = [
    "high", "highly", "intense", "intensive", "significant", "substantial",
    "strong", "fierce", "keen", "considerable", "severe", "aggressive",
    "vigorous", "extensive", "stiff", "heavy", "increasing", "increased",
    "growing", "rigorous",
]

# "Technology/technological competition" and synonyms.
TECH_COMPETITION_ADJECTIVES = [
    "technology", "technological", "tech", "digital", "innovation",
    "innovative",
]

# nouns that can follow the adjective to make a valid "competition" phrase
COMPETITION_NOUNS = ["competition", "competitors", "competitor", "competitive pressure"]
