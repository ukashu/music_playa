from datetime import datetime

from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, DataTable, ProgressBar, Static
from textual.containers import Horizontal, Vertical

from music_playa.interfaces import Library, Player
from music_playa.models import Track, PlaybackState, PlaybackMode

MODES = [PlaybackMode.IN_ORDER, PlaybackMode.SHUFFLE]
SEEK_STEP_SECONDS = 4.0
VOLUME_STEP = 0.05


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
        ("<", "next_track", "Next"),
        (">", "previous_track", "Previous"),
        ("S", "stop", "Stop"),
        ("m", "cycle_mode", "Mode"),
        ("b", "seek_backward", "Seek back 4s"),
        ("f", "seek_forward", "Seek forward 4s"),
        ("N", "volume_down", "Volume down"),
        ("n", "volume_up", "Volume up"),
    ]
    CSS = """
        Screen {
            align: left top;
        }

        DataTable {
            width: 1fr;
        }

        #playback {
            width: 1fr;
            height: auto;
        }

        #track-title {
            width: 1fr;
            content-align: center middle;
        }

        #track-progress {
            width: 1fr;
            height: 1;
        }

        #track-progress-bar {
            width: 1fr;
        }

        #track-progress-bar > Bar {
            width: 1fr;
        }

        #track-progress-text {
            width: auto;
            content-align: right middle;
        }

        #playback-status {
            width: 1fr;
            height: 1;
            align: center middle;
            text-align: center;
        }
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

        with Vertical(id="playback"):
            yield Static("Nothing playing", id="track-title")
            with Horizontal(id="track-progress"):
                yield ProgressBar(total=1, show_percentage=False, show_eta=False, id="track-progress-bar")
                yield Static("00:00 / 00:00", id="track-progress-text")
            yield Static("", id="playback-status")

        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(0.1,self.refresh_playback)
        self.refresh_playback()

    def refresh_playback(self) -> None:
        track = self.player.current
        title = track.title if track else "Nothing playing"
        self.query_one("#track-title", Static).update(title)

        position = self.player.position
        duration = self.player.duration
        self.query_one("#track-progress-bar", ProgressBar).update(
            total=max(duration,1),
            progress=position,
        )
        self.query_one("#track-progress-text", Static).update(
            f"{_format_duration(position)} / {_format_duration(duration)}"
        )
        state = self.player.state
        if state is PlaybackState.PLAYING:
            playback_status = "⏸ Playing"
        elif state is PlaybackState.PAUSED:
            playback_status = "▶ Paused"
        else:
            playback_status = "▶ Stopped"

        mode = "Shuffle" if self.player.mode is PlaybackMode.SHUFFLE else "In order"
        self.query_one("#playback-status", Static).update(
            f"{playback_status}  |  Mode: {mode} | Volume: {round(self.player.volume * 100)}%"
        )

    def action_toggle_play(self) -> None:
        if self.player.state == PlaybackState.PLAYING:
            self.player.pause()
        else:
            self.player.play()

    def action_stop(self) -> None:
        self.player.stop()

    def action_next_track(self) -> None:
        self.player.next()

    def action_previous_track(self) -> None:
        self.player.previous()

    def action_cycle_mode(self) -> None:
        self.player.mode = _next_value(MODES, self.player.mode)

    def _seek_by(self, offset: float) -> None:
        duration = self.player.duration
        if self.player.current is None or duration <= 0:
            return
        position = min(max(self.player.position + offset, 0.0), duration)
        self.player.seek(position)

    def action_seek_forward(self) -> None:
        self._seek_by(SEEK_STEP_SECONDS)

    def action_seek_backward(self) -> None:
        self._seek_by(-SEEK_STEP_SECONDS)

    def _change_volume(self, offset: float) -> None:
        volume = min(max(self.player.volume + offset, 0.0), 1.0)
        self.player.set_volume(volume)

    def action_volume_down(self) -> None:
        self._change_volume(-VOLUME_STEP)

    def action_volume_up(self) -> None:
        self._change_volume(VOLUME_STEP)