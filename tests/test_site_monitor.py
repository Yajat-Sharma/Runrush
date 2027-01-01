"""The site-down alert: /healthz on the app, and scripts/check_site.py that GitHub runs against it."""

import app as app_module
from routes import pages
from scripts import check_site


def test_healthz_is_ok_without_login(client):
    r = client.get('/healthz')
    assert r.status_code == 200 and r.get_json() == {'ok': True}
    assert r.headers['Cache-Control'] == 'no-store'


def test_healthz_reports_a_dead_database(client, monkeypatch):
    def broken():
        raise RuntimeError('secret connection string')
    monkeypatch.setattr(pages, 'get_db', broken)
    r = client.get('/healthz')
    assert r.status_code == 503 and r.get_json() == {'ok': False, 'reason': 'database'}


def run(*replies):
    """Feed check() these replies in turn; the last one repeats."""
    seen, waits = [], []

    def fetch(url):
        seen.append(url)
        reply = replies[min(len(seen), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply
    problem = check_site.check('https://x.test', fetch=fetch, wait=waits.append)
    return problem, seen, waits


OK = (200, {}, '{"ok": true}')


def test_healthy_site_has_no_problem():
    problem, seen, waits = run(OK)
    assert problem is None and seen == ['https://x.test/healthz'] and waits == []


def test_a_slow_wake_up_is_not_an_outage():
    problem, seen, _ = run(TimeoutError('timed out'), (502, {}, 'Bad Gateway'), OK)
    assert problem is None and len(seen) == 3


def test_suspended_by_render_says_so():
    problem, seen, _ = run((503, {'x-render-routing': 'suspend'}, 'This service has been suspended.'))
    assert 'suspended' in problem and '750' in problem
    assert len(seen) == check_site.ATTEMPTS


def test_other_failures_are_explained():
    assert 'database' in run((503, {}, '{"ok": false, "reason": "database"}'))[0]
    assert 'HTTP 500' in run((500, {}, 'oops'))[0]
    assert "didn't answer" in run(TimeoutError('timed out'))[0]


def test_a_page_that_is_not_the_app_is_a_problem():
    assert run((200, {}, '<html>parked domain</html>'))[0]


def test_version_without_healthz_counts_as_up():
    """Between adding the alert and deploying it, the live app has no /healthz."""
    assert run((404, {'x-render-origin-server': 'gunicorn'}, '<h1>Not Found</h1>'))[0] is None
    assert run((404, {'x-render-routing': 'no-server'}, 'Not Found'))[0]
