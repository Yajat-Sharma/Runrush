---
name: speed-check
description: Find out why a RunRush page is slow and make it faster, by counting database queries and page weight before and after. Use when a page or action feels slow, before and after changing a query, or when asked about performance.
---

# Speed check

On the live site every database query costs about 70 ms, because the web server and the database are in different regions. The number of queries matters far more than how clever each one is.

1. Run `python scripts/speed_report.py` and keep the output. It lists queries, size and time per page.
2. For one live page, read the `Server-Timing` response header in the browser's network panel: it gives the time and the query count.
3. Look for, in this order:
   - a query inside a loop: fetch everything at once with a join, a subquery or `IN (...)`
   - several queries over the same rows: read the rows once and work the answers out in Python, like `pick_personal_bests` in `services/run_service.py`
   - read, then insert or update: use `ON CONFLICT ... DO UPDATE`
4. Page weight: put CSS and JavaScript in `static/css/dashboard/` or `static/js/dashboard/`, not inside a template, and link them with `{{ asset('...') }}`. That adds a version to the address, so browsers keep the file for a year and still get changes at once.
5. Run the report again and give the before and after numbers. Lower the limit for that page in `tests/test_page_speed.py` so the gain lasts.
6. Finish with the `release-check` skill.
