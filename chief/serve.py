"""The time machine as a local web page: python3 -m chief serve <folder> [--port N] [--llm].

It listens on 127.0.0.1 only and sends nothing anywhere; with --llm, only the language layer's
masked calls go out. It handles one request at a time, so two threads never share the engine. Each
request builds one rider's timeline with chief.timeline, and the privacy rules there apply
unchanged.

  GET /                 Ask Chief: a chat page (chief/chat.html)
  GET /timeline         the time machine (chief/timeline.html)
  GET /api/riders       logins that asked a question, and the default window
  GET /api/ask          ?login=&q=&t=HH:MM  Chief's answer to one question at one minute
  GET /api/timeline     ?login=&org=&ask=&from=HH:MM&to=HH:MM  one rider's timeline as JSON
"""
import json
import sys
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import timeline
from .engine import Engine
from .language import from_args as llm_from
from .timeutil import clock

PAGE = Path(__file__).resolve().parent / "timeline.html"
CHAT = Path(__file__).resolve().parent / "chat.html"
MAX_WINDOW = timedelta(hours=6)


def make_handler(engine, llm=None):
    first, last = timeline.default_window(engine)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            args = {k: v[-1] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/":
                    return self._send(200, CHAT.read_bytes(), "text/html; charset=utf-8")
                if url.path == "/timeline":
                    return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
                if url.path == "/api/ask":
                    return self._json(200, self._ask(args))
                if url.path == "/api/riders":
                    return self._json(200, {"riders": [{"login": l, "org": o} for l, o in timeline.logins(engine)],
                                            "from": clock(first), "to": clock(last)})
                if url.path == "/api/timeline":
                    return self._json(200, self._timeline(args))
                return self._json(404, {"error": "not found"})
            except (LookupError, ValueError) as exc:
                return self._json(400, {"error": str(exc)})

        def _ask(self, args):
            login, text = (args.get("login") or "").strip(), (args.get("q") or "").strip()
            if not login:
                raise ValueError("Pick who is asking first.")
            if not text:
                raise ValueError("Type a question.")
            if args.get("t"):
                t = timeline.at_minute(args["t"], first)
            else:                                # default: the minute this rider last asked
                own = [q.at for q in engine.ix.questions.values() if q.login.strip().lower() == login.lower()]
                t = (max(own) if own else last).astimezone(first.tzinfo).replace(second=0, microsecond=0)
            tl = timeline.build(engine, login, org=args.get("org") or None, start=t, end=t, text=text, llm=llm)
            if llm:
                print(llm.summary(), file=sys.stderr)
            p = tl["points"][0]
            return {"login": tl["login"], "t": p["t"], "reply": p["reply"], "status": p["status"],
                    "summary": p["summary"], "mistakes": p["mistakes"]}

        def _timeline(self, args):
            if not args.get("login"):
                raise ValueError("give a login")
            start = timeline.at_minute(args["from"], first) if args.get("from") else first
            end = timeline.at_minute(args["to"], first) if args.get("to") else last
            if end - start > MAX_WINDOW:
                raise ValueError("a window can be at most %d hours" % (MAX_WINDOW.seconds // 3600))
            result = timeline.build(engine, args["login"], org=args.get("org") or None, start=start, end=end,
                                    text=args.get("ask") or None, llm=llm)
            if llm:
                print(llm.summary(), file=sys.stderr)
            return result

        def _json(self, code, obj):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _send(self, code, body, kind):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):          # request lines carry logins: keep them out of the log
            pass

    return Handler


def main(args):
    engine = Engine.from_folder(args.folder)
    if not engine.ix.questions:
        print("the folder has no questions", file=sys.stderr)
        return 2
    server = HTTPServer(("127.0.0.1", args.port), make_handler(engine, llm_from(args)))
    port = server.server_address[1]
    print("Ask Chief: http://127.0.0.1:%d/   Time machine: http://127.0.0.1:%d/timeline   (Ctrl+C to stop)" % (port, port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
