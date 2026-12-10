from dataclasses import replace

from textual.containers import Horizontal, Vertical
from textual.app import App, ComposeResult
from textual.events import Resize
from textual.theme import Theme
from textual.widgets import Footer

from music_playa.interfaces import Library, Player, Visualizer
from music_playa.models import PlaybackMode, PlaybackState
from music_playa_tui.widgets import CoverVisualizer, PlaybackControls, SongList
from music_playa_tui.widgets.cover_visualizer import (
    DEFAULT_ACCENT_COLOR,
    contrast_text_color,
    lighten_accent_for_text,
)

MODES = [PlaybackMode.IN_ORDER, PlaybackMode.SHUFFLE]
SEEK_STEP_SECONDS = 4.0
VOLUME_STEP = 0.05


def _next_value[T](values: list[T], current: T) -> T:
    """The value after current in values, wrapping round to the first one."""
    return values[(values.index(current) + 1) % len(values)]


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
            height: auto;
        }
    """

    def __init__(
        self, player: Player, library: Library, visualizer: Visualizer | None = None
    ):
        super().__init__()
        self.library = library
        self.player = player
        self.visualizer = visualizer
        self._base_theme_name = "music-playa-default"
        self._base_theme: Theme = replace(
            self.current_theme,
            name=self._base_theme_name,
            primary=DEFAULT_ACCENT_COLOR,
            accent=DEFAULT_ACCENT_COLOR,
            variables={
                **self.current_theme.variables,
                "playback-background": DEFAULT_ACCENT_COLOR,
                "playback-foreground": contrast_text_color(DEFAULT_ACCENT_COLOR),
            },
        )
        self.register_theme(self._base_theme)
        self.theme = self._base_theme_name
        self._cover_theme_name = "cover-art-accent"
        self._accent_color: str | None = None
        self._accent_text_color: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="main-content"):
            with Horizontal(id="library-content"):
                yield CoverVisualizer(self.library, self.visualizer)
                yield SongList(self.library.tracks)
            yield PlaybackControls()
        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(0.1, self.refresh_playback)
        self.set_interval(
            0.15, self.query_one(PlaybackControls).advance_title_scroll
        )
        self.refresh_playback()

    def refresh_playback(self) -> None:
        track = self.player.current
        cover = self.query_one(CoverVisualizer)
        cover.set_track(track, self.size.width)
        self.query_one(SongList).styles.height = cover.cover_height
        self.query_one(SongList).refresh_current_track(
            track, self._accent_text_color
        )
        cover.refresh_visualizer()
        self.query_one(PlaybackControls).update_playback(self.player)

    def on_resize(self, event: Resize) -> None:
        if self.is_mounted:
            cover = self.query_one(CoverVisualizer)
            cover.set_track(self.player.current, event.size.width)
            self.query_one(SongList).styles.height = cover.cover_height
            self.call_after_refresh(cover.refresh_visualizer)

    def on_cover_visualizer_accent_changed(
        self, event: CoverVisualizer.AccentChanged
    ) -> None:
        self._set_accent_color(event.color)
        self.query_one(SongList).refresh_current_track(
            self.player.current, self._accent_text_color
        )

    def _set_accent_color(self, color: str | None) -> None:
        if color is None:
            if self._accent_color is None:
                return
            self._accent_color = None
            self._accent_text_color = None
            if self.theme == self._cover_theme_name:
                self.theme = self._base_theme_name
            return

        if color == self._accent_color:
            return

        self._accent_color = color
        self._accent_text_color = lighten_accent_for_text(color)
        self.register_theme(
            replace(
                self._base_theme,
                name=self._cover_theme_name,
                primary=self._accent_text_color,
                accent=self._accent_text_color,
                variables={
                    **self._base_theme.variables,
                    "playback-background": color,
                    "playback-foreground": contrast_text_color(color),
                },
            )
        )
        if self.theme == self._cover_theme_name:
            self.theme = self._base_theme_name
        self.theme = self._cover_theme_name

    def action_toggle_visualizer_mode(self) -> None:
        self.query_one(CoverVisualizer).toggle_visualizer_mode()

    def on_song_list_track_selected(self, event: SongList.TrackSelected) -> None:
        self.player.select(event.track)
        self.player.play()
        self.refresh_playback()

    def action_toggle_play(self) -> None:
        if self.player.state == PlaybackState.PLAYING:
            self.player.pause()
        else:
            self.player.play()

    def action_stop(self) -> None:
        self.player.stop()

    def action_next_track(self) -> None:
        self.player.next()
        self.refresh_playback()

    def action_previous_track(self) -> None:
        self.player.previous()
        self.refresh_playback()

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
