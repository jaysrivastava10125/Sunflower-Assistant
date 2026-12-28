"""LiveKit Agents CLI entrypoint for Sunflower (checks live env vars cleanly)."""

from __future__ import annotations

import os
import sys

REQUIRED_LIVE_ENV = (
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "GEMINI_API_KEY",
)


def check_live_env() -> list[str]:
    return [key for key in REQUIRED_LIVE_ENV if not os.getenv(key, "").strip()]


def main() -> int:
    missing = check_live_env()
    if missing:
        print("Sunflower Voice Brain cannot start in live mode yet.")
        print("Missing required environment variables:")
        for key in missing:
            print(f"  - {key}")
        print("\nCopy .env.example to .env, add your LiveKit Cloud and Gemini API keys,")
        print("and install the optional 'live' extra onto D: drive before running live.")
        return 1

    try:
        from livekit import agents  # type: ignore[import-not-found]
    except ImportError:
        print("Optional live dependencies are not installed yet.")
        print("Install 'livekit-agents' and 'google-genai' onto D: drive to start live voice.")
        return 1

    print(f"Sunflower live agent ready (livekit-agents module loaded: {agents.__name__}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
