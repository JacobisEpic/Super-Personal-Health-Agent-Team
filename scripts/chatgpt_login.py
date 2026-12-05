"""Sign in with ChatGPT for STAR (local, interactive). Tokens stay in a 0600 file; never paste them anywhere.

    uv run --locked python -m scripts.chatgpt_login login      # opens the browser; approve ChatGPT plan usage
    uv run --locked python -m scripts.chatgpt_login status
    uv run --locked python -m scripts.chatgpt_login models     # account-specific model slugs for LLM_MODEL
    uv run --locked python -m scripts.chatgpt_login logout     # revokes the refresh token, clears local tokens
"""
import argparse
import json
import sys
import webbrowser

from app.chatgpt_auth import ChatGPTAuthError, CredentialStore, list_models, login


def open_browser(url):
    print("Opening your browser to Sign in with ChatGPT. If it does not open, visit:\n" + url)
    webbrowser.open(url)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["login", "status", "models", "logout"])
    parser.add_argument("--port", type=int, default=1455, help="Loopback callback port (default 1455)")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args(argv)
    store = CredentialStore()
    try:
        if args.command == "login":
            status = login(store, open_browser, port=args.port, timeout=args.timeout)
            print(f"You're using your ChatGPT plan. Signed in as {status['email']}.")
            print("Eligible STAR requests now use your plan. Manage usage: https://chatgpt.com/#settings")
        elif args.command == "status":
            print(json.dumps(store.status(), indent=2))
        elif args.command == "models":
            for m in list_models(store.access_token()):
                print(f"{m['slug']}\t{m['display_name']}")
        else:
            print(store.logout())
        return 0
    except ChatGPTAuthError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
