from datetime import datetime

from textual.app import App, ComposeResult
from textual.widgets import Digits, Footer, Header, DataTable

from music_playa.interfaces import Library
from music_playa.models import Track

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
            song_list.add_row(track.title, track.artist, track.album, track.duration)

        yield song_list

        yield Footer()