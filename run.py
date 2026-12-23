"""启动本地应用。python run.py --no-browser 可关闭自动打开网页。"""
import threading
import webbrowser

import uvicorn

from planner.server import app, init


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Check startup without binding a port")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if args.check:
        init()
        print("Startup OK")
        raise SystemExit(0)
    host = "127.0.0.1"
    if not args.no_browser:
        threading.Timer(1.3, webbrowser.open, args=(f"http://{host}:{args.port}",)).start()
    uvicorn.run(app, host=host, port=args.port, access_log=False)
