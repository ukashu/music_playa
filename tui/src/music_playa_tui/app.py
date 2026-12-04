from datetime import datetime

from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, DataTable

from music_playa.interfaces import Library
from music_playa.models import Track


def _format_duration(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{minutes:02}:{seconds:02}"


class MusicApp(App):
    CSS = """
    Screen { align: left top; }
    DataTable { width: 1fr; }
    """

    def __init__(self, library: Library):
        super().__init__()
        self.library = library

    def compose(self) -> ComposeResult:
        song_list = DataTable(cursor_type="row")
        song_list.add_columns("Name", "Artist", "Album", "Length")

        for track in self.library.tracks:
            song_list.add_row(
                track.title, track.artist, track.album, _format_duration(track.duration)
            )

        yield song_list

        yield Footer()