import colorsys
import logging
import math
import time
from io import BytesIO

from ascii_magic import AsciiArt
from PIL import Image, ImageOps
from rich.text import Text
from textual.message import Message
from textual.widgets import Static

from music_playa.interfaces import Library, Visualizer
from music_playa.models import Track

logger = logging.getLogger(__name__)

COVER_ART_WIDTH_RATIO = 2.2
VISUALIZER_BAR_STEP = 2
VISUALIZER_BRIGHTNESS = 0.75
VISUALIZER_ATTACK_SECONDS = 0.08
VISUALIZER_RELEASE_SECONDS = 0.35
DEFAULT_ACCENT_COLOR = "#f2f0e8"
NO_COVER_COLOR = "#808080"
ACCENT_TEXT_MIN_LUMINANCE = 0.22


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


def lighten_accent_for_text(color: str) -> str:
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


def contrast_text_color(color: str) -> str:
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


class CoverVisualizer(Static):
    class AccentChanged(Message):
        def __init__(self, color: str | None) -> None:
            super().__init__()
            self.color = color

    DEFAULT_CSS = """
        CoverVisualizer {
            width: 1;
            height: 1;
            content-align: center middle;
        }
    """

    def __init__(
        self, library: Library, visualizer: Visualizer | None = None
    ) -> None:
        super().__init__("No cover art", id="cover-art")
        self.library = library
        self.visualizer = visualizer
        self._cover_track: Track | None = None
        self._cover_columns: int | None = None
        self.cover_height = 1
        self._cover_pixels: list[list[tuple[str, str]]] | None = None
        self._visualizer_levels: list[float] = []
        self._visualizer_last_update: float | None = None
        self._visualizer_top_only = False
        self._accent_color: str | None = None

    def set_track(self, track: Track | None, window_width: int) -> None:
        columns = max(1, window_width // 2)
        if track == self._cover_track and columns == self._cover_columns:
            return

        self._cover_track = track
        self._cover_columns = columns
        self.styles.width = columns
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
                square_image = ImageOps.fit(image, (columns, columns))
                ascii_rows = AsciiArt.from_pillow_image(
                    square_image
                ).to_character_list(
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
        self.cover_height = max(1, len(self._cover_pixels))
        self.styles.height = self.cover_height
        self._render_cover()

    def _set_accent_color(self, color: str | None) -> None:
        if color == self._accent_color:
            return
        self._accent_color = color
        if self.is_mounted:
            self.post_message(self.AccentChanged(color))

    def _set_placeholder_cover(self, columns: int, label: str) -> None:
        self._set_accent_color(None)
        height = max(1, round(columns / COVER_ART_WIDTH_RATIO))
        self.cover_height = height
        self.styles.width = columns
        self.styles.height = height
        repeated_label = (label * ((columns + len(label) - 1) // len(label)))[:columns]
        self._cover_pixels = [
            [(character, NO_COVER_COLOR) for character in repeated_label]
            for _ in range(height)
        ]
        self._render_cover()

    def refresh_visualizer(self) -> None:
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

        self.update(art)

    def toggle_visualizer_mode(self) -> None:
        self._visualizer_top_only = not self._visualizer_top_only
        self.refresh_visualizer()
