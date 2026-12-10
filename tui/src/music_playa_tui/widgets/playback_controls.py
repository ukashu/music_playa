from rich.cells import cell_len
from textual.app import ComposeResult
from textual.containers import Horizontal, HorizontalScroll, Vertical
from textual.widgets import ProgressBar, Static

from music_playa.interfaces import Player
from music_playa.models import PlaybackMode, PlaybackState
from music_playa_tui.widgets.utils import format_duration

TITLE_SCROLL_GAP = 2


class PlaybackControls(Vertical):
    DEFAULT_CSS = """
        PlaybackControls {
            width: 1fr;
            height: 1fr;
            align: center middle;
            background: $playback-background;
            color: $playback-foreground;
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

        #track-progress-bar > Bar > .bar--bar,
        #track-progress-bar > Bar > .bar--complete,
        #track-progress-bar > Bar > .bar--indeterminate {
            color: $playback-foreground;
            background: $playback-background;
        }

        #track-progress-text {
            width: auto;
            content-align: right middle;
        }

        #track-title-scroll {
            width: 1fr;
            height: 1;
            align-horizontal: center;
            scrollbar-size-horizontal: 0;
        }

        #track-title {
            width: auto;
            height: 1;
        }

        #playback-status {
            width: 1fr;
            height: 1;
            align: center middle;
            text-align: center;
        }
    """

    def __init__(self) -> None:
        super().__init__(id="playback")
        self._track_title: str | None = None
        self._title_scroll_offset = 0
        self._title_scroll_cycle = 0
        self._title_scroll_view_width: int | None = None

    def compose(self) -> ComposeResult:
        with HorizontalScroll(id="track-title-scroll"):
            yield Static("Nothing playing", id="track-title")
        with Horizontal(id="track-progress"):
            yield ProgressBar(
                total=1,
                show_percentage=False,
                show_eta=False,
                id="track-progress-bar",
            )
            yield Static("00:00 / 00:00", id="track-progress-text")
        yield Static("", id="playback-status")

    def update_playback(self, player: Player) -> None:
        track = player.current
        self._update_track_title(track.title if track else "Nothing playing")

        position = player.position
        duration = player.duration
        self.query_one("#track-progress-bar", ProgressBar).update(
            total=max(duration, 1),
            progress=position,
        )
        self.query_one("#track-progress-text", Static).update(
            f"{format_duration(position)} / {format_duration(duration)}"
        )
        if player.state is PlaybackState.PLAYING:
            playback_status = "⏸ Playing"
        elif player.state is PlaybackState.PAUSED:
            playback_status = "▶ Paused"
        else:
            playback_status = "▶ Stopped"

        mode = "Shuffle" if player.mode is PlaybackMode.SHUFFLE else "In order"
        self.query_one("#playback-status", Static).update(
            f"{playback_status}  |  Mode: {mode} | Volume: {round(player.volume * 100)}%"
        )

    def _update_track_title(self, title: str) -> None:
        if title == self._track_title:
            return
        self._track_title = title
        self._configure_title_scroll()

    def _configure_title_scroll(self) -> None:
        if self._track_title is None:
            return

        title_widget = self.query_one("#track-title", Static)
        scroll_widget = self.query_one("#track-title-scroll", HorizontalScroll)
        viewport_width = scroll_widget.size.width
        if viewport_width <= 0:
            return

        self._title_scroll_cycle = (
            cell_len(self._track_title) + 2 * TITLE_SCROLL_GAP + 1
        )
        self._title_scroll_view_width = viewport_width
        ticker_segment = (
            f"{self._track_title}{' ' * TITLE_SCROLL_GAP}|"
            f"{' ' * TITLE_SCROLL_GAP}"
        )
        repeats = (
            (viewport_width + self._title_scroll_cycle - 1)
            // self._title_scroll_cycle
            + 2
        )
        title_widget.update(ticker_segment * repeats)
        self._title_scroll_offset = 0
        scroll_widget.scroll_to(x=self._title_scroll_offset, animate=False)

    def advance_title_scroll(self) -> None:
        scroll_widget = self.query_one("#track-title-scroll", HorizontalScroll)
        if scroll_widget.size.width != self._title_scroll_view_width:
            self._configure_title_scroll()
        if self._title_scroll_cycle <= 0:
            return

        self._title_scroll_offset = (
            self._title_scroll_offset + 1
        ) % self._title_scroll_cycle
        scroll_widget.scroll_to(x=self._title_scroll_offset, animate=False)
