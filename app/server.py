import os

from waitress import serve

from . import create_app


def main():
    host = os.environ.get("DASHBOARD_HOST", "127.0.0.1")
    port = int(os.environ.get("DASHBOARD_PORT", "8080"))
    serve(create_app(), host=host, port=port, threads=4)


if __name__ == "__main__":
    main()
