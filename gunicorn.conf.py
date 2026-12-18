import os

port = os.environ.get("PORT", "10000")
bind = f"0.0.0.0:{port}"

# One process (the app loads scikit-learn and pandas, and Render's small plans
# have little memory to spare) serving requests on several threads. With the
# default single sync worker, every request waited for the one before it, so
# a page that asks for six things at once got them one after another.
worker_class = "gthread"
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
threads = int(os.environ.get("GUNICORN_THREADS", "8"))
# Screenshot imports and the AI coach call Gemini, which can take a while.
timeout = 120
graceful_timeout = 30
keepalive = 5
