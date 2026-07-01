"""
Task 3
-------
3.1  Classify ~20,000 companies into ONE of the given industry-segment
     labels, using only each company's description (short or long,
     whichever is populated/more informative -- we prefer the long
     description when available since it carries more signal, falling
     back to the short one).

     Approach: TF-IDF vectorize (a) each company's description and
     (b) each industry's "top-10 keywords" string, then assign each
     company to the industry with the highest cosine similarity between
     its description vector and that industry's keyword vector. This is
     an unsupervised nearest-centroid style classifier -- appropriate
     here since we are NOT given any labelled training examples, only
     keyword lists per label.

3.2  Cluster companies using ONLY their descriptions (no industry labels).
     Approach: TF-IDF -> KMeans, with the number of clusters k chosen by
     scanning a range of k and picking the one that maximizes the
     silhouette score (computed on a random sample for speed on ~20k
     documents). We also report inertia (elbow) for reference in the
     printed log so the choice can be sanity-checked visually if needed.

Outputs:
  task3_company_industry_classification.csv  (company_name, industry_segment, similarity_score)
  task3_company_clusters.csv                  (company_name, cluster_label)

Run standalone:  python -m src.task3_classify_cluster
"""
import re
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score

try:
    from . import config
except ImportError:  # allow: python src/task3_classify_cluster.py
    import config

RANDOM_STATE = 42


def clean_text(text: str) -> str:
    if not isinstance(text, str):
        return ""
    text = text.lower()
    text = re.sub(r"http\S+|www\S+", " ", text)
    text = re.sub(r"[^a-z\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def load_company_descriptions(path: str = None) -> pd.DataFrame:
    path = path or config.COMPANY_DESCRIPTIONS_FILE
    if path.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(path)
    else:
        df = pd.read_csv(path)

    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    required = {"company_name", "company_short_description", "company_description"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Company descriptions file missing columns: {missing}")

    # prefer the long description; fall back to the short one when the
    # long one is missing/too short to be informative
    def pick_description(row):
        long_d = str(row["company_description"]) if pd.notna(row["company_description"]) else ""
        short_d = str(row["company_short_description"]) if pd.notna(row["company_short_description"]) else ""
        return long_d if len(long_d.strip()) >= 30 else short_d

    df["description_used"] = df.apply(pick_description, axis=1)
    df["description_clean"] = df["description_used"].apply(clean_text)
    df = df[df["description_clean"].str.len() > 0].reset_index(drop=True)
    return df


def load_industry_keywords(path: str = None) -> pd.DataFrame:
    path = path or config.INDUSTRY_KEYWORDS_FILE
    if path.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(path, header=None)
    else:
        df = pd.read_csv(path, header=None)

    # File has 2 columns: industry segment name, comma-separated top-10 keywords.
    # Drop a possible header row if col B doesn't look like a keyword list.
    df = df.rename(columns={0: "industry_segment", 1: "keywords"})
    df = df.dropna(subset=["industry_segment", "keywords"]).reset_index(drop=True)
    first_segment = str(df.loc[0, "industry_segment"]).strip().lower()
    first_keywords = str(df.loc[0, "keywords"]).strip().lower()
    if first_segment in ("industry_segment", "industry segment") or first_keywords in ("keywords", "top_10_keywords", "tags"):
        df = df.iloc[1:].reset_index(drop=True)

    df["keywords_clean"] = df["keywords"].apply(clean_text)
    df = df[df["keywords_clean"].str.len() > 0].reset_index(drop=True)
    return df


# ----------------------------------------------------------------------
# 3.1 Classification
# ----------------------------------------------------------------------
def classify_companies(companies_df: pd.DataFrame, industries_df: pd.DataFrame) -> pd.DataFrame:
    corpus = list(companies_df["description_clean"]) + list(industries_df["keywords_clean"])

    vectorizer = TfidfVectorizer(stop_words="english", max_features=20000, ngram_range=(1, 2))
    tfidf = vectorizer.fit_transform(corpus)

    n_companies = len(companies_df)
    company_vecs = tfidf[:n_companies]
    industry_vecs = tfidf[n_companies:]

    sims = cosine_similarity(company_vecs, industry_vecs)  # (n_companies, n_industries)
    best_idx = np.argmax(sims, axis=1)
    best_score = sims[np.arange(n_companies), best_idx]

    result = pd.DataFrame({
        "company_name": companies_df["company_name"].values,
        "industry_segment": industries_df["industry_segment"].values[best_idx],
        "similarity_score": best_score,
    })
    return result


# ----------------------------------------------------------------------
# 3.2 Clustering
# ----------------------------------------------------------------------
def choose_optimal_k(X, k_range=range(2, 16), sample_size=3000, random_state=RANDOM_STATE):
    n = X.shape[0]
    sample_idx = None
    if n > sample_size:
        rng = np.random.RandomState(random_state)
        sample_idx = rng.choice(n, size=sample_size, replace=False)

    scores = {}
    for k in k_range:
        km = KMeans(n_clusters=k, random_state=random_state, n_init=10)
        labels = km.fit_predict(X)
        X_eval = X[sample_idx] if sample_idx is not None else X
        labels_eval = labels[sample_idx] if sample_idx is not None else labels
        try:
            score = silhouette_score(X_eval, labels_eval)
        except Exception:
            score = -1
        scores[k] = (score, km.inertia_)
        print(f"[task3] k={k:2d}  silhouette={score:.4f}  inertia={km.inertia_:.1f}")

    best_k = max(scores, key=lambda k: scores[k][0])
    return best_k, scores


def cluster_companies(companies_df: pd.DataFrame, k_range=range(2, 16)) -> pd.DataFrame:
    vectorizer = TfidfVectorizer(stop_words="english", max_features=20000, ngram_range=(1, 2))
    X = vectorizer.fit_transform(companies_df["description_clean"])

    # never try more clusters than we have samples
    n_samples = X.shape[0]
    k_range = [k for k in k_range if k < n_samples]
    if not k_range:
        k_range = [max(2, n_samples - 1)] if n_samples > 2 else [1]

    best_k, scores = choose_optimal_k(X, k_range=k_range)
    print(f"[task3] Chosen optimal number of clusters: k={best_k} "
          f"(highest average silhouette score = {scores[best_k][0]:.4f}). "
          "Silhouette is preferred over pure elbow/inertia here because it "
          "directly measures cluster cohesion vs separation and doesn't "
          "require a subjective 'elbow' judgement call.")

    km = KMeans(n_clusters=best_k, random_state=RANDOM_STATE, n_init=10)
    labels = km.fit_predict(X)

    result = pd.DataFrame({
        "company_name": companies_df["company_name"].values,
        "cluster_label": labels,
    })
    return result, best_k


def run(companies_path: str = None, industries_path: str = None,
        classification_out: str = None, clustering_out: str = None):
    companies_path = companies_path or config.COMPANY_DESCRIPTIONS_FILE
    industries_path = industries_path or config.INDUSTRY_KEYWORDS_FILE
    classification_out = classification_out or config.TASK3_CLASSIFICATION_OUTPUT
    clustering_out = clustering_out or config.TASK3_CLUSTERING_OUTPUT

    companies_df = load_company_descriptions(companies_path)
    industries_df = load_industry_keywords(industries_path)
    print(f"[task3] Loaded {len(companies_df)} companies, {len(industries_df)} industry labels")

    classification_result = classify_companies(companies_df, industries_df)
    classification_result.to_csv(classification_out, index=False)
    print(f"[task3] Wrote classification -> {classification_out}")

    clustering_result, best_k = cluster_companies(companies_df)
    clustering_result.to_csv(clustering_out, index=False)
    print(f"[task3] Wrote clustering (k={best_k}) -> {clustering_out}")

    return classification_result, clustering_result


if __name__ == "__main__":
    run()
