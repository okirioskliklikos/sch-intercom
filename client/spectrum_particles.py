"""Αρχικά δεδομένα των σωματιδίων του Φάσματος, ανεξάρτητα από Qt."""
from functools import lru_cache
import math

import numpy as np

RAYS = 239
DENSITY = 305
DOTS = round(DENSITY * .19 / .64)
SPEED = 1.2
CENTER = .31
GAIN = 1.5


@lru_cache(maxsize=1)
def particle_data() -> bytes:
    """Σταθερός πίνακας GPU, επτά float ανά κουκκίδα, ίδια ακολουθία με tools/spectrum.html."""
    seed = 71

    def rand() -> float:
        nonlocal seed
        seed = (seed * 16807) % 2147483647
        return seed / 2147483647

    # Το HTML παράγει πρώτα όλες τις θέσεις για πυκνότητα έως 400%.
    capacity = math.ceil(400 * .19 / .64)
    values = np.fromiter((rand() for _ in range(RAYS * (4 + 4 * capacity))),
                         dtype=np.float64).reshape(RAYS, -1)
    angle = math.tau * (np.arange(RAYS) + values[:, 0] * .32) / RAYS
    dots = values[:, 4:].reshape(RAYS, capacity, 4)[:, :DOTS]
    data = np.empty((RAYS, DOTS, 7), np.float32)
    data[:, :, 0] = np.cos(angle)[:, None]
    data[:, :, 1] = np.sin(angle)[:, None]
    data[:, :, 2] = math.tau * values[:, 2, None]
    data[:, :, 3] = (.18 + .78 * values[:, 1, None]) * (.45 + .55 * dots[:, :, 2])
    data[:, :, 4] = dots[:, :, 0]
    data[:, :, 5] = (.38 + .23 * values[:, 3, None]) * (.89 + .22 * dots[:, :, 1]) * .64
    data[:, :, 6] = 2.3 + 1.8 * dots[:, :, 3]
    return data.tobytes()
