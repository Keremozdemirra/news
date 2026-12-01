"""New post formats for the feed: rankings, quote cards, "by the numbers" cards, weekly explainers and guides.

Each is a carousel of dark 1080x1350 slides built by its own module, behind its own switch in desk.json growth
(format_ranking, format_quote, format_numbers, format_explainer, format_guide; all off). The single hook into the
scheduler is run() in schedule.py, called from `aidaily daily`. See schedule.py for the weekly plan.
"""
