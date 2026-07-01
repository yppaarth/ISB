"""
Entry point that runs whichever tasks you ask for.

Usage:
    python main.py --task 1
    python main.py --task 2
    python main.py --task 3
    python main.py --task all
"""
import argparse

from src import task1_keyword_search, task2_scrape_jobs, task3_classify_cluster


def main():
    parser = argparse.ArgumentParser(description="Technical Assessment runner")
    parser.add_argument(
        "--task", choices=["1", "2", "3", "all"], default="all",
        help="which task to run"
    )
    parser.add_argument(
        "--browser", action="store_true",
        help="for task 2, use a real Chrome session if Naukri blocks plain requests"
    )
    parser.add_argument(
        "--browser-wait-seconds", type=int, default=90,
        help="for task 2 browser mode, wait time for completing Naukri browser checks"
    )
    args = parser.parse_args()

    if args.task in ("1", "all"):
        print("\n===== TASK 1: Competition keyword counting =====")
        task1_keyword_search.run()

    if args.task in ("2", "all"):
        print("\n===== TASK 2: Job posting scraper =====")
        try:
            task2_scrape_jobs.run(
                use_browser=args.browser,
                browser_wait_seconds=args.browser_wait_seconds,
            )
        except task2_scrape_jobs.Task2NoDataError as e:
            print(f"[task2] {e}")

    if args.task in ("3", "all"):
        print("\n===== TASK 3: Company classification + clustering =====")
        task3_classify_cluster.run()


if __name__ == "__main__":
    main()
