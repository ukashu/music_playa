import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from music_playa_tui.app import MusicApp
from music_playa import create_app

def main() -> None:
    load_dotenv(Path.cwd() / ".env")
    music_dir = os.environ.get("MUSIC_DIR")
    if not music_dir:
        print(
            "MUSIC_DIR is missing. Add it to .env in the directory you launched the app from.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    player, library, visualizer = create_app(music_dir)

    app = MusicApp(player, library, visualizer)
    app.run()

if __name__ == "__main__":
    main()