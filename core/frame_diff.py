"""Screen frame diffing (numpy only, no Qt) used to skip identical frames."""

from __future__ import annotations

from typing import Tuple


class FrameDiffer:
    """Percentage of the screen that changed, computed on a coarse grid."""

    def __init__(self, grid: Tuple[int, int] = (64, 36)) -> None:
        self.grid_w, self.grid_h = grid
        self._previous = None

    def reset(self) -> None:
        self._previous = None

    def score(self, image: "object") -> float:
        """Return 0..100 (percentage of cells that changed noticeably)."""
        try:
            import numpy as np
        except ImportError:  # numpy always ships with the app; be defensive
            return 100.0

        array = np.asarray(image)
        if array.ndim != 3 or array.size == 0:
            return 100.0

        # Average the first three channels (BGRA) into a coarse grayscale grid.
        rows = max(1, array.shape[0] // self.grid_h)
        cols = max(1, array.shape[1] // self.grid_w)
        trimmed = np.ascontiguousarray(
            array[: rows * self.grid_h, : cols * self.grid_w, :3]
        )
        grid = trimmed.reshape(self.grid_h, rows, self.grid_w, cols, 3).mean(axis=(1, 3, 4))

        if self._previous is None or self._previous.shape != grid.shape:
            self._previous = grid
            return 100.0

        delta = np.abs(grid - self._previous)
        changed = np.count_nonzero(delta > 6.0)
        self._previous = grid
        return float(changed) * 100.0 / float(grid.size)
