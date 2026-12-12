"""Objects exchanged by the image engine and application services."""

from dataclasses import dataclass

import numpy as np


@dataclass
class FaceSample:
    box: tuple[int, int, int, int]
    rgb: np.ndarray
    embedding: np.ndarray


@dataclass(frozen=True)
class Actor:
    id: int
    username: str
    display_name: str
    role: str
