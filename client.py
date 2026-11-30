"""TCP client: accepts only the three supported queries.

    python client.py --host <server-ip> --port 5000
"""
import argparse
import socket

from iot.common import REJECT_MESSAGE, SUPPORTED_QUERIES, match_query, recv_msg, send_msg


def ask(host, port, text):
    with socket.create_connection((host, port), timeout=60) as s:
        send_msg(s, {"text": text})
        return recv_msg(s)["result"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    args = ap.parse_args()
    print("Supported queries:")
    for i, q in SUPPORTED_QUERIES.items():
        print(f"  {i}. {q}")
    print("Type a query exactly as shown (or 'quit').\n")
    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in ("quit", "exit"):
            break
        if not text:
            continue
        if match_query(text) is None:          # reject locally, never reaches the server
            print(REJECT_MESSAGE + "\n")
            continue
        try:
            print("\n" + ask(args.host, args.port, text) + "\n")
        except (OSError, ConnectionError) as exc:
            print(f"Could not reach the server: {exc}\n")


if __name__ == "__main__":
    main()
