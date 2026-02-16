"""Post-meditation freshen-up animation.

A short, gentle wake-up sequence: the robot looks left, right, up,
then settles back to neutral with a playful antenna wiggle.
"""

import numpy as np
from numpy.typing import NDArray

from reachy_mini.motion.move import Move
from reachy_mini.utils import create_head_pose


class FreshenUpMove(Move):  # type: ignore
    """Short wake-up animation after meditation ends (~5 seconds)."""

    DURATION = 5.0

    # Keyframes: (time_s, pitch, yaw, roll, antenna_left_deg, antenna_right_deg)
    KEYFRAMES = [
        # t,   pitch, yaw,  roll, ant_l, ant_r
        (0.0,   0.0,   0.0,  0.0,   0.0,   0.0),   # neutral start
        (0.8,   0.0, -15.0,  0.0,  10.0, -10.0),   # look left
        (1.6,   0.0,  15.0,  0.0, -10.0,  10.0),   # look right
        (2.4, -10.0,   0.0,  0.0,  25.0, -25.0),   # look up, antennas spread
        (3.2,   5.0,   0.0,  3.0,  -5.0,   5.0),   # gentle nod down
        (4.0,  -3.0,   0.0, -2.0,  15.0, -15.0),   # slight tilt
        (5.0,   0.0,   0.0,  0.0,   0.0,   0.0),   # back to neutral
    ]

    @property
    def duration(self) -> float:
        return self.DURATION

    def evaluate(self, t: float) -> tuple[NDArray[np.float64] | None, NDArray[np.float64] | None, float | None]:
        """Evaluate freshen-up animation at time t."""
        t = min(t, self.DURATION)

        # Find surrounding keyframes
        prev = self.KEYFRAMES[0]
        nxt = self.KEYFRAMES[-1]
        for i in range(len(self.KEYFRAMES) - 1):
            if self.KEYFRAMES[i][0] <= t <= self.KEYFRAMES[i + 1][0]:
                prev = self.KEYFRAMES[i]
                nxt = self.KEYFRAMES[i + 1]
                break

        # Interpolation factor with sinusoidal easing
        seg_duration = nxt[0] - prev[0]
        if seg_duration > 0:
            raw_t = (t - prev[0]) / seg_duration
            ease_t = (1 - np.cos(raw_t * np.pi)) / 2  # ease-in-out
        else:
            ease_t = 1.0

        pitch = prev[1] + (nxt[1] - prev[1]) * ease_t
        yaw = prev[2] + (nxt[2] - prev[2]) * ease_t
        roll = prev[3] + (nxt[3] - prev[3]) * ease_t
        ant_l = prev[4] + (nxt[4] - prev[4]) * ease_t
        ant_r = prev[5] + (nxt[5] - prev[5]) * ease_t

        head_pose = create_head_pose(
            x=0, y=0, z=0,
            roll=roll, pitch=pitch, yaw=yaw,
            degrees=True,
        )
        antennas = np.deg2rad(np.array([ant_l, ant_r])).astype(np.float64)

        return (head_pose, antennas, 0.0)
