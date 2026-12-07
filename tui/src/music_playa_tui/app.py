import colorsys
import logging
import math
import time
from dataclasses import replace
from datetime import datetime
from io import BytesIO

from ascii_magic import AsciiArt
from PIL import Image, ImageOps
from rich.cells import cell_len
from rich.text import Text

from textual.app import App, ComposeResult
from textual.coordinate import Coordinate
from textual.events import Resize
from textual.theme import Theme
from textual.widgets import Footer, Header, DataTable, ProgressBar, Static
from textual.containers import Horizontal, HorizontalScroll, Vertical

from music_playa.interfaces import Library, Player, Visualizer
from music_playa.models import Track, PlaybackState, PlaybackMode

logger = logging.getLogger(__name__)
MODES = [PlaybackMode.IN_ORDER, PlaybackMode.SHUFFLE]
SEEK_STEP_SECONDS = 4.0
VOLUME_STEP = 0.05
COVER_ART_WIDTH_RATIO = 2.2
VISUALIZER_BAR_STEP = 2
VISUALIZER_BRIGHTNESS = 0.75
VISUALIZER_ATTACK_SECONDS = 0.08
VISUALIZER_RELEASE_SECONDS = 0.35
DEFAULT_ACCENT_COLOR = "#f2f0e8"
NO_COVER_COLOR = "#808080"
TITLE_SCROLL_GAP = 2
ACCENT_TEXT_MIN_LUMINANCE = 0.22


def _next_value[T](values: list[T], current: T) -> T:
    """The value after current in values, wrapping round to the first one."""
    return values[(values.index(current) + 1) % len(values)]

def _format_duration(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{minutes:02}:{seconds:02}"


def _brighten_color(color: str, amount: float) -> str:
    amount = min(max(amount, 0.0), 1.0)
    channels = [int(color[index : index + 2], 16) for index in (1, 3, 5)]
    return "#" + "".join(
        f"{round(channel + (255 - channel) * amount):02x}" for channel in channels
    )


def _relative_luminance(color: str) -> float:
    channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    linear_channels = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return (
        0.2126 * linear_channels[0]
        + 0.7152 * linear_channels[1]
        + 0.0722 * linear_channels[2]
    )


def _lighten_accent_for_text(color: str) -> str:
    if _relative_luminance(color) >= ACCENT_TEXT_MIN_LUMINANCE:
        return color

    low, high = 0.0, 1.0
    for _ in range(12):
        amount = (low + high) / 2
        if (
            _relative_luminance(_brighten_color(color, amount))
            < ACCENT_TEXT_MIN_LUMINANCE
        ):
            low = amount
        else:
            high = amount
    return _brighten_color(color, high)


def _contrast_text_color(color: str) -> str:
    return "#000000" if _relative_luminance(color) > 0.179 else "#ffffff"


def _sample_accent_color(image: Image.Image) -> str | None:
    square_image = ImageOps.fit(image, (64, 64)).convert("RGB")
    quantized = square_image.quantize(
        colors=24,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.NONE,
    )
    palette = quantized.getpalette()
    colors = quantized.getcolors(64 * 64)
    if palette is None or colors is None:
        return None

    vibrant_colors: list[tuple[float, str]] = []
    usable_colors: list[tuple[int, str]] = []
    for count, palette_index in colors:
        start = palette_index * 3
        red, green, blue = palette[start : start + 3]
        value = max(red, green, blue) / 255
        saturation = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)[1]
        color = f"#{red:02x}{green:02x}{blue:02x}"

        if value >= 0.18 and saturation >= 0.25:
            vibrant_colors.append((count * saturation**1.5, color))
        if 0.18 <= value <= 0.95:
            usable_colors.append((count, color))

    if vibrant_colors:
        return max(vibrant_colors, key=lambda candidate: candidate[0])[1]
    if usable_colors:
        return max(usable_colors, key=lambda candidate: candidate[0])[1]
    return None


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

        #playback {
            width: 1fr;
            height: 1fr;
            align: center middle;
            background: $playback-background;
            color: $playback-foreground;
        }

        #track-progress-bar > Bar > .bar--bar,
        #track-progress-bar > Bar > .bar--complete,
        #track-progress-bar > Bar > .bar--indeterminate {
            color: $playback-foreground;
            background: $playback-background;
        }

        #cover-art {
            width: 1;
            height: 1;
            content-align: center middle;
        }

        #cover-panel {
            width: auto;
            height: auto;
        }

        DataTable {
            width: 1fr;
            height: auto;
        }

        #track-title {
            width: auto;
            height: 1;
        }

        #track-title-scroll {
            width: 1fr;
            height: 1;
            align-horizontal: center;
            scrollbar-size-horizontal: 0;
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
        self._base_theme_name = "music-playa-default"
        self._base_theme: Theme = replace(
            self.current_theme,
            name=self._base_theme_name,
            primary=DEFAULT_ACCENT_COLOR,
            accent=DEFAULT_ACCENT_COLOR,
            variables={
                **self.current_theme.variables,
                "playback-background": DEFAULT_ACCENT_COLOR,
                "playback-foreground": _contrast_text_color(DEFAULT_ACCENT_COLOR),
            },
        )
        self.register_theme(self._base_theme)
        self.theme = self._base_theme_name
        self._cover_theme_name = "cover-art-accent"
        self._accent_color: str | None = None
        self._accent_text_color: str | None = None
        self._tracks = library.tracks
        self._highlighted_track_index: int | None = None
        self._tracks_by_row_key: dict[str, Track] = {}
        self._cover_track: Track | None = None
        self._cover_columns: int | None = None
        self._cover_pixels: list[list[tuple[str, str]]] | None = None
        self._visualizer_levels: list[float] = []
        self._visualizer_last_update: float | None = None
        self._visualizer_top_only = False
        self._track_title: str | None = None
        self._title_scroll_offset = 0
        self._title_scroll_cycle = 0
        self._title_scroll_view_width: int | None = None

    def compose(self) -> ComposeResult:
        song_list = DataTable(
            cursor_type="row",
            cursor_foreground_priority="css",
            id="song-list",
        )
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
                yield song_list
            with Vertical(id="playback"):
                with HorizontalScroll(id="track-title-scroll"):
                    yield Static("Nothing playing", id="track-title")
                with Horizontal(id="track-progress"):
                    yield ProgressBar(total=1, show_percentage=False, show_eta=False, id="track-progress-bar")
                    yield Static("00:00 / 00:00", id="track-progress-text")
                yield Static("", id="playback-status")

        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(0.1,self.refresh_playback)
        self.set_interval(0.15, self._advance_title_scroll)
        self.refresh_playback()

    def refresh_playback(self) -> None:
        track = self.player.current
        self._refresh_cover(track, self.size.width)
        self._refresh_song_list(track)
        self._refresh_visualizer()
        self._update_track_title(track.title if track else "Nothing playing")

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

    def _advance_title_scroll(self) -> None:
        scroll_widget = self.query_one("#track-title-scroll", HorizontalScroll)
        if scroll_widget.size.width != self._title_scroll_view_width:
            self._configure_title_scroll()
        if self._title_scroll_cycle <= 0:
            return

        self._title_scroll_offset = (
            self._title_scroll_offset + 1
        ) % self._title_scroll_cycle
        scroll_widget.scroll_to(x=self._title_scroll_offset, animate=False)

    def on_resize(self, event: Resize) -> None:
        if self.is_mounted:
            self._refresh_cover(self.player.current, event.size.width)
            self.call_after_refresh(self._refresh_visualizer)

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
        self._accent_text_color = _lighten_accent_for_text(color)
        self.register_theme(
            replace(
                self._base_theme,
                name=self._cover_theme_name,
                primary=self._accent_text_color,
                accent=self._accent_text_color,
                variables={
                    **self._base_theme.variables,
                    "playback-background": color,
                    "playback-foreground": _contrast_text_color(color),
                },
            )
        )
        if self.theme == self._cover_theme_name:
            self.theme = self._base_theme_name
        self.theme = self._cover_theme_name

    def _refresh_cover(self, track: Track | None, window_width: int) -> None:
        columns = max(1, window_width // 2)
        if track == self._cover_track and columns == self._cover_columns:
            return

        self._cover_track = track
        self._cover_columns = columns
        cover_widget = self.query_one("#cover-art", Static)
        song_list = self.query_one("#song-list", DataTable)
        cover_widget.styles.width = columns
        self._cover_pixels = None
        if columns < 3:
            self._set_placeholder_cover(columns, "NOCOVERART")
            return

        data = self.library.cover(track) if track is not None else None
        if data is None:
            self._set_placeholder_cover(columns, "NOCOVERART")
            return

        try:
            with Image.open(BytesIO(data)) as image:
                accent_color = _sample_accent_color(image)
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
            self._set_placeholder_cover(columns, "COVERARTERROR")
            return

        self._set_accent_color(accent_color)
        self._cover_pixels = [
            [(cell["character"], cell["full-hex-color"]) for cell in row]
            for row in ascii_rows
        ]
        cover_height = max(1, len(self._cover_pixels))
        cover_widget.styles.height = cover_height
        song_list.styles.height = cover_height
        self._render_cover()

    def _set_placeholder_cover(self, columns: int, label: str) -> None:
        self._set_accent_color(None)
        cover_widget = self.query_one("#cover-art", Static)
        song_list = self.query_one("#song-list", DataTable)
        height = max(1, round(columns / COVER_ART_WIDTH_RATIO))
        cover_widget.styles.width = columns
        cover_widget.styles.height = height
        repeated_label = (label * ((columns + len(label) - 1) // len(label)))[:columns]
        self._cover_pixels = [
            [(character, NO_COVER_COLOR) for character in repeated_label]
            for _ in range(height)
        ]
        song_list.styles.height = height
        self._render_cover()

    def _refresh_visualizer(self) -> None:
        if self.visualizer is None or self._cover_pixels is None:
            return

        bands = self.visualizer.bands()
        if not bands:
            bands = [0.0] * len(self._visualizer_levels)
            if not bands:
                return

        now = time.monotonic()
        elapsed = (
            0.1
            if self._visualizer_last_update is None
            else max(now - self._visualizer_last_update, 0.0)
        )
        self._visualizer_last_update = now

        if len(self._visualizer_levels) != len(bands):
            self._visualizer_levels = [0.0] * len(bands)
        for index, target in enumerate(bands):
            current = self._visualizer_levels[index]
            target = min(max(target, 0.0), 1.0)
            easing_time = (
                VISUALIZER_ATTACK_SECONDS
                if target > current
                else VISUALIZER_RELEASE_SECONDS
            )
            progress = 1.0 - math.exp(-elapsed / easing_time)
            self._visualizer_levels[index] = current + (target - current) * progress

        self._render_cover()

    def _render_cover(self) -> None:
        if self._cover_pixels is None:
            return

        height = len(self._cover_pixels)
        width = len(self._cover_pixels[0])
        bar_step = 1 if self._visualizer_top_only else VISUALIZER_BAR_STEP
        bar_count = min(
            (width + bar_step - 1) // bar_step, len(self._visualizer_levels)
        )
        bar_levels: list[tuple[int, float]] = []
        for index in range(bar_count):
            start = index * len(self._visualizer_levels) // bar_count
            end = (index + 1) * len(self._visualizer_levels) // bar_count
            level = max(self._visualizer_levels[start:end])
            bar_levels.append(
                (round(level * height), level * VISUALIZER_BRIGHTNESS)
            )

        art = Text()
        for row_index, row in enumerate(self._cover_pixels):
            for column_index, (character, base_color) in enumerate(row):
                bar_index = column_index // bar_step
                color = base_color
                is_bar_column = column_index % bar_step == 0
                if is_bar_column and bar_index < bar_count:
                    bar_height, brightness = bar_levels[bar_index]
                    in_bar = row_index >= height - bar_height
                    is_peak = row_index == height - bar_height
                    if bar_height > 0 and (
                        in_bar if not self._visualizer_top_only else is_peak
                    ):
                        color = _brighten_color(base_color, brightness)
                art.append(character, style=color)
            if row_index + 1 < height:
                art.append("\n")

        self.query_one("#cover-art", Static).update(art)

    def action_toggle_visualizer_mode(self) -> None:
        self._visualizer_top_only = not self._visualizer_top_only
        self._refresh_visualizer()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.player.select(self._tracks_by_row_key[event.row_key])
        self.player.play()
        self.refresh_playback()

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
            if row_index == current_index:
                style = self._accent_text_color or DEFAULT_ACCENT_COLOR
            else:
                style = ""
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
        if current_index is not None:
            song_list.move_cursor(row=current_index, column=0)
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