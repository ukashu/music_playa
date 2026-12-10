from rich.text import Text
from textual.coordinate import Coordinate
from textual.message import Message
from textual.widgets import DataTable

from music_playa.models import Track
from music_playa_tui.widgets.cover_visualizer import DEFAULT_ACCENT_COLOR
from music_playa_tui.widgets.utils import format_duration


class SongList(DataTable):
    class TrackSelected(Message):
        def __init__(self, track: Track) -> None:
            super().__init__()
            self.track = track

    DEFAULT_CSS = """
        SongList {
            width: 1fr;
            height: auto;
        }
    """

    def __init__(self, tracks: list[Track]) -> None:
        super().__init__(
            cursor_type="row",
            cursor_foreground_priority="css",
            id="song-list",
        )
        self.tracks = tracks
        self._tracks_by_row_key: dict[str, Track] = {}
        self._highlighted_track_index: int | None = None
        self._highlighted_accent_text_color: str | None = None
        self.add_columns("Name", "Artist", "Album", "Length")
        for index, track in enumerate(tracks):
            row_key = f"track-{index}"
            self._tracks_by_row_key[row_key] = track
            self.add_row(
                track.title,
                track.artist,
                track.album,
                format_duration(track.duration),
                key=row_key,
            )

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.post_message(self.TrackSelected(self._tracks_by_row_key[event.row_key]))
        event.stop()

    def action_cursor_right(self) -> None:
        self._scroll_to_adjacent_column(1)

    def action_cursor_left(self) -> None:
        self._scroll_to_adjacent_column(-1)

    def _scroll_to_adjacent_column(self, direction: int) -> None:
        column_starts = [0]
        for column in self.ordered_columns[:-1]:
            column_starts.append(
                column_starts[-1] + column.get_render_width(self)
            )

        if direction > 0:
            target = next(
                (start for start in column_starts if start > self.scroll_x),
                self.max_scroll_x,
            )
        else:
            target = next(
                (start for start in reversed(column_starts) if start < self.scroll_x),
                0,
            )

        self.scroll_to(
            x=min(max(target, 0), self.max_scroll_x),
            animate=False,
        )

    def refresh_current_track(
        self, current_track: Track | None, accent_text_color: str | None
    ) -> None:
        current_index = next(
            (index for index, track in enumerate(self.tracks) if track is current_track),
            None,
        )
        if current_index is None and current_track is not None:
            current_index = next(
                (index for index, track in enumerate(self.tracks) if track == current_track),
                None,
            )

        if (
            current_index == self._highlighted_track_index
            and accent_text_color == self._highlighted_accent_text_color
        ):
            return

        rows_to_update: list[int] = []
        if self._highlighted_track_index is not None:
            rows_to_update.append(self._highlighted_track_index)
        if current_index is not None:
            rows_to_update.append(current_index)

        for row_index in rows_to_update:
            track = self.tracks[row_index]
            style = (
                accent_text_color or DEFAULT_ACCENT_COLOR
                if row_index == current_index
                else ""
            )
            for column_index, value in enumerate(
                (
                    track.title,
                    track.artist,
                    track.album,
                    format_duration(track.duration),
                )
            ):
                self.update_cell_at(
                    Coordinate(row_index, column_index), Text(value, style=style)
                )
        if current_index is not None:
            self.move_cursor(row=current_index, column=0)
        self._highlighted_track_index = current_index
        self._highlighted_accent_text_color = accent_text_color
