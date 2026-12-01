from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import ultralytics


def main() -> None:
    source = Path(ultralytics.__file__).parent / "assets" / "bus.jpg"
    output = Path("data/demo/bus_pan.mp4")
    output.parent.mkdir(parents=True, exist_ok=True)
    image = cv2.imread(str(source))
    if image is None:
        raise SystemExit(f"Could not read {source}")

    canvas = cv2.resize(image, (640, 360))
    writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*"mp4v"), 15, (640, 360))
    if not writer.isOpened():
        raise SystemExit("Could not open video writer")

    for index in range(180):
        offset = int(28 * np.sin(index / 28.0))
        transform = np.float32([[1, 0, offset], [0, 1, 0]])
        frame = cv2.warpAffine(
            canvas, transform, (640, 360), borderMode=cv2.BORDER_REFLECT_101
        )
        cv2.rectangle(frame, (0, 0), (640, 34), (10, 18, 29), -1)
        cv2.putText(
            frame,
            "DEMO FOOTAGE - NOT DTC SITE VIDEO",
            (16, 23),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.58,
            (220, 235, 248),
            1,
            cv2.LINE_AA,
        )
        writer.write(frame)
    writer.release()
    print(output.resolve())


if __name__ == "__main__":
    main()
