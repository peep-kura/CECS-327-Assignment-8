"""TCP server: answers the three supported queries via the distributed engine.

    python server.py --config config.json [--demo]
"""
import argparse
import socketserver
import traceback

from iot.bootstrap import build_engine
from iot.common import REJECT_MESSAGE, match_query, recv_msg, send_msg
from iot.config import load_config


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            req = recv_msg(self.request)
            qid = match_query(req.get("text", ""))
            if qid is None:
                send_msg(self.request, {"ok": False, "result": REJECT_MESSAGE})
                return
            print(f"[server] {self.client_address[0]} asked query {qid}")
            send_msg(self.request, {"ok": True, "result": self.server.engine.run(qid)})
        except Exception as exc:
            traceback.print_exc()
            try:
                send_msg(self.request, {"ok": False, "result": f"Server error: {exc}"})
            except OSError:
                pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--demo", action="store_true", help="use synthetic data instead of databases")
    ap.add_argument("--port", type=int)
    args = ap.parse_args()
    cfg = load_config(args.config)
    engine = build_engine(cfg, demo=args.demo)
    port = args.port or cfg["server"]["port"]
    with Server((cfg["server"]["host"], port), Handler) as srv:
        srv.engine = engine
        print(f"[server] listening on {cfg['server']['host']}:{port}")
        srv.serve_forever()


if __name__ == "__main__":
    main()
