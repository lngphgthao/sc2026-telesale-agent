"""Exercise urllib cookie handling without a live server or LLM calls."""
import importlib.util
import io
from email.message import Message
from pathlib import Path
from urllib.request import BaseHandler, HTTPCookieProcessor, build_opener
from urllib.response import addinfourl


def test_smoke_preserves_customer_cookie_between_requests(monkeypatch):
    spec = importlib.util.spec_from_file_location("docker_smoke", Path(__file__).with_name("test_docker_stack.py"))
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    seen = []

    class Backend(BaseHandler):
        handler_order = 100

        def http_open(self, request):
            seen.append(request.get_header("Cookie"))
            headers = Message()
            if len(seen) == 1:
                headers.add_header("Set-Cookie", "sc.chat=owned-session; Path=/api; HttpOnly; SameSite=Lax")
            response = addinfourl(io.BytesIO(b'{}'), headers, request.full_url, 200)
            response.msg = "OK"
            return response

    monkeypatch.setattr(smoke, "opener", build_opener(HTTPCookieProcessor(), Backend()))
    smoke.request("http://frontend.test/api/sessions", "POST", {"channel": "web_chat"})
    smoke.request("http://frontend.test/api/sessions/session-1/turns", "POST", {"message": "hello"})
    smoke.request("http://frontend.test/api/sessions/session-1/end", "POST", {})
    assert seen == [None, "sc.chat=owned-session", "sc.chat=owned-session"]
