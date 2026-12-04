from datetime import datetime

from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, DataTable

from music_playa.interfaces import Library, Player
from music_playa.models import Track, PlaybackState, PlaybackMode

MODES = [PlaybackMode.IN_ORDER, PlaybackMode.SHUFFLE]


def _next_value[T](values: list[T], current: T) -> T:
    """The value after current in values, wrapping round to the first one."""
    return values[(values.index(current) + 1) % len(values)]

def _format_duration(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{minutes:02}:{seconds:02}"


class MusicApp(App):
    BINDINGS = [
        ("k", "toggle_play", "Play/Pause"),
        ("n", "forward", "Next"),
        ("N", "backward", "Previous"),
        ("S", "stop", "Stop"),
        ("m", "cycle_mode", "Mode")
    ]
    CSS = """
    Screen { align: left top; }
    DataTable { width: 1fr; }
    """

    def __init__(self, player: Player, library: Library):
        super().__init__()
        self.library = library
        self.player = player

    def compose(self) -> ComposeResult:
        song_list = DataTable(cursor_type="row")
        song_list.add_columns("Name", "Artist", "Album", "Length")
        for track in self.library.tracks:
            song_list.add_row(
                track.title, track.artist, track.album, _format_duration(track.duration)
            )

        yield song_list

        yield Footer()

    def action_toggle_play(self) -> None:
        if self.player.state == PlaybackState.PLAYING:
            self.player.pause()
        else:
            self.player.play()

    def action_stop(self) -> None:
        self.player.stop()

    def action_forward(self) -> None:
        self.player.next()

    def action_backward(self) -> None:
        self.player.previous()

    def action_cycle_mode(self) -> None:
        self.player.mode = _next_value(MODES, self.player.mode)