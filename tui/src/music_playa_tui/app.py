import logging
from datetime import datetime
from io import BytesIO

from ascii_magic import AsciiArt
from PIL import Image, ImageOps
from rich.text import Text

from textual.app import App, ComposeResult
from textual.coordinate import Coordinate
from textual.events import Resize
from textual.widgets import Footer, Header, DataTable, ProgressBar, Static
from textual.containers import Horizontal, Vertical

from music_playa.interfaces import Library, Player, Visualizer
from music_playa.models import Track, PlaybackState, PlaybackMode

logger = logging.getLogger(__name__)
MODES = [PlaybackMode.IN_ORDER, PlaybackMode.SHUFFLE]
SEEK_STEP_SECONDS = 4.0
VOLUME_STEP = 0.05
COVER_ART_WIDTH_RATIO = 2.2
VISUALIZER_BLOCK = "█"
VISUALIZER_SEPARATOR = "\u2009"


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
        (">", "next_track", "Next"),
        ("<", "previous_track", "Previous"),
        ("S", "stop", "Stop"),
        ("m", "cycle_mode", "Mode"),
        ("f", "seek_forward", "4s+"),
        ("b", "seek_backward", "4s-"),
        ("l", "volume_up", "VOL+"),
        ("q", "volume_down", "VOL-"),
        ("v", "toggle_visualizer_mode", "Visualizer mode"),
    ]
    CSS = """
        Screen {
            align: left top;
        }

        #main-content {
            width: 1fr;
            height: 1fr;
        }

        #library-content {
            width: 1fr;
            height: 1fr;
        }

        #playback {
            width: 1fr;
            height: auto;
        }

        #cover-art {
            width: 1;
            height: 1;
            content-align: center middle;
        }

        #cover-panel {
            width: auto;
            height: 1fr;
        }

        #visualizer {
            width: 1;
            height: 1fr;
            content-align: center middle;
        }

        DataTable {
            width: 1fr;
            height: 1fr;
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

    def __init__(
        self, player: Player, library: Library, visualizer: Visualizer | None = None
    ):
        super().__init__()
        self.library = library
        self.player = player
        self.visualizer = visualizer
        self._tracks = library.tracks
        self._highlighted_track_index: int | None = None
        self._tracks_by_row_key: dict[str, Track] = {}
        self._cover_track: Track | None = None
        self._cover_columns: int | None = None
        self._visualizer_top_only = False

    def compose(self) -> ComposeResult:
        song_list = DataTable(cursor_type="row", cursor_foreground_priority="renderable")
        song_list.add_columns("Name", "Artist", "Album", "Length")
        for index, track in enumerate(self._tracks):
            row_key = f"track-{index}"
            self._tracks_by_row_key[row_key] = track
            song_list.add_row(
                track.title,
                track.artist,
                track.album,
                _format_duration(track.duration),
                key=row_key,
            )
        with Vertical(id="main-content"):
            with Horizontal(id="library-content"):
                with Vertical(id="cover-panel"):
                    yield Static("No cover art", id="cover-art")
                    yield Static("", id="visualizer")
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
        self._refresh_song_list(track)
        self._refresh_cover(track, self.size.width)
        self._refresh_visualizer()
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

    def on_resize(self, event: Resize) -> None:
        if self.is_mounted:
            self._refresh_cover(self.player.current, event.size.width)
            self.call_after_refresh(self._refresh_visualizer)

    def _refresh_cover(self, track: Track | None, window_width: int) -> None:
        columns = window_width // 2
        if track == self._cover_track and columns == self._cover_columns:
            return

        self._cover_track = track
        self._cover_columns = columns
        cover_widget = self.query_one("#cover-art", Static)
        cover_widget.styles.width = columns
        self.query_one("#visualizer", Static).styles.width = columns
        if columns < 3:
            cover_widget.styles.height = 1
            cover_widget.update("")
            return

        data = self.library.cover(track) if track is not None else None
        if data is None:
            cover_widget.styles.height = 1
            cover_widget.update("No cover art")
            return

        try:
            with Image.open(BytesIO(data)) as image:
                square_image = ImageOps.fit(
                    image,
                    (columns, columns),
                )
                ascii_rows = AsciiArt.from_pillow_image(square_image).to_character_list(
                    columns=columns,
                    width_ratio=COVER_ART_WIDTH_RATIO,
                    full_color=True,
                )
        except (OSError, ValueError) as error:
            logger.warning("Unable to render cover art for %s: %s", track.path, error)
            cover_widget.styles.height = 1
            cover_widget.update("Cover art unavailable")
            return

        ascii_art = Text()
        for row_index, row in enumerate(ascii_rows):
            for cell in row:
                ascii_art.append(cell["character"], style=cell["full-hex-color"])
            if row_index + 1 < len(ascii_rows):
                ascii_art.append("\n")

        cover_widget.styles.height = max(1, len(ascii_rows))
        cover_widget.update(ascii_art)

    def _refresh_visualizer(self) -> None:
        if self.visualizer is None:
            return

        bands = self.visualizer.bands()
        visualizer_widget = self.query_one("#visualizer", Static)
        if not bands:
            visualizer_widget.update("")
            return

        width = visualizer_widget.size.width
        height = visualizer_widget.size.height
        if width <= 0 or height <= 0:
            return

        bar_count = min(
            width if self._visualizer_top_only else (width + 1) // 2,
            len(bands),
        )
        bar_heights: list[int] = []
        for index in range(bar_count):
            start = index * len(bands) // bar_count
            end = (index + 1) * len(bands) // bar_count
            level = min(max(max(bands[start:end]), 0.0), 1.0)
            bar_heights.append(round(level * height))

        bars = Text()
        for row in range(height):
            for index, bar_height in enumerate(bar_heights):
                if self._visualizer_top_only:
                    is_peak = bar_height == height - row
                    bars.append("_" if is_peak else " ", style="bold green" if is_peak else "")
                elif bar_height >= height - row:
                    bars.append(VISUALIZER_BLOCK, style="green")
                else:
                    bars.append(" ")
                if not self._visualizer_top_only and index + 1 < bar_count:
                    bars.append(VISUALIZER_SEPARATOR)
            if row + 1 < height:
                bars.append("\n")

        visualizer_widget.update(bars)

    def action_toggle_visualizer_mode(self) -> None:
        self._visualizer_top_only = not self._visualizer_top_only
        self._refresh_visualizer()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.player.select(self._tracks_by_row_key[event.row_key])
        self.player.play()

    def _refresh_song_list(self, current_track: Track | None) -> None:
        current_index = next(
            (index for index, track in enumerate(self._tracks) if track is current_track),
            None,
        )
        if current_index is None and current_track is not None:
            current_index = next(
                (index for index, track in enumerate(self._tracks) if track == current_track),
                None,
            )

        if current_index == self._highlighted_track_index:
            return

        song_list = self.query_one(DataTable)
        rows_to_update: list[int] = []
        if self._highlighted_track_index is not None:
            rows_to_update.append(self._highlighted_track_index)
        if current_index is not None:
            rows_to_update.append(current_index)

        for row_index in rows_to_update:
            track = self._tracks[row_index]
            style = "green" if row_index == current_index else ""
            for column_index, value in enumerate(
                (
                    track.title,
                    track.artist,
                    track.album,
                    _format_duration(track.duration),
                )
            ):
                song_list.update_cell_at(
                    Coordinate(row_index, column_index), Text(value, style=style)
                )
        self._highlighted_track_index = current_index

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