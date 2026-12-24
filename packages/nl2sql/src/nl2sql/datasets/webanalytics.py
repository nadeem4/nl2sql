"""Web-analytics demo dataset: datasource, role table lists and guided questions.

The database is generated, not vendored: ``scripts/generate_demo_datasets.py``
writes ``nl2sql/datasets/webanalytics.sqlite`` from a fixed seed. Signed-in
sessions carry Chinook's customer email and id, so traffic can be joined back
to the same people; anonymous sessions leave both null. The data is synthetic
and owned by this repository; no third-party dataset is involved.
"""

from nl2sql.datasets.chinook import DEMO_ROW_LIMIT

WEBANALYTICS_DATASOURCE = {
    "id": "webanalytics",
    "type": "sqlite",
    # Row-limited, like the other two: see ``chinook.py``.
    "connection": {"database": "webanalytics.sqlite"},
    "limits": {"row_limit": DEMO_ROW_LIMIT},
    "description": (
        "Website traffic analytics: visitor sessions with their duration and bounce flag, the "
        "pages viewed in each session and time on page, the referrer domain and marketing channel "
        "(direct, organic, paid, social, email, referral) that brought the visit, the device, "
        "browser and operating system used, and conversion events such as signup, trial started, "
        "newsletter signup and purchase. Signed-in sessions carry the customer_email and "
        "customer_id of the same customers as the chinook music store; anonymous sessions do not."
    ),
}

# What each demo role may read here, as policy patterns.
WEBANALYTICS_ROLES = {
    # Nothing here identifies an employee or an agent, so the analyst reads it all.
    "analyst": {"allow": ["webanalytics"]},
    # Traffic shape without the people: sessions and conversions both carry a
    # customer email, so the viewer sees neither.
    "viewer": {
        "allow": [f"webanalytics.main.{t}" for t in ("devices", "page_views", "referrers")],
        "sample_questions": ["Which pages were viewed the most in 2013?"],
    },
}

WEBANALYTICS_QUESTIONS = [
    "Which pages were viewed the most in 2013?",
    "How many sessions came from each marketing channel?",
    "What is the bounce rate by device type?",
    "How many purchases were there per month in 2013?",
]

WEBANALYTICS_VERIFIED_QUERIES = [
    {
        "id": "most_viewed_pages",
        "description": "Pages ranked by the number of views in a calendar year",
        "questions": [
            "Which pages were viewed the most in {year}?",
            "Top {n} pages by views in {year}",
            "Most popular pages of {year}",
        ],
        "params": {
            "n": {"type": "int", "default": 10, "min": 1, "max": 100},
            "year": {"type": "int", "min": 2009, "max": 2013, "example": 2013},
        },
        "sql": (
            "SELECT page_path,\n"
            "       page_title,\n"
            "       COUNT(*) AS views\n"
            "FROM page_views\n"
            "WHERE CAST(strftime('%Y', viewed_at) AS INTEGER) = :year\n"
            "GROUP BY page_path, page_title\n"
            "ORDER BY views DESC, page_path\n"
            "LIMIT :n\n"
        ),
    },
    {
        "id": "monthly_purchases",
        "description": "Purchases made on the website in each month of a calendar year; a month with none is left out",
        "questions": [
            "How many purchases were there per month in {year}?",
            "Website purchases by month in {year}",
            "Monthly purchase conversions for {year}",
        ],
        "params": {"year": {"type": "int", "min": 2009, "max": 2013, "example": 2013}},
        "sql": (
            "SELECT strftime('%Y-%m', occurred_at) AS month,\n"
            "       COUNT(*) AS purchases\n"
            "FROM conversions\n"
            "WHERE event_type = 'purchase'\n"
            "  AND CAST(strftime('%Y', occurred_at) AS INTEGER) = :year\n"
            "GROUP BY month\n"
            "ORDER BY month\n"
        ),
    },
]
