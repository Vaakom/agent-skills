"""Extract candidate document frames from pauses in a screen recording."""

import argparse
import csv
from pathlib import Path
import subprocess


WIDTH, HEIGHT = 256, 144
RATE = 5


def crop_region(value):
    try:
        x, y, width, height = map(float, value.split(","))
        if min(x, y) >= 0 and min(width, height) > 0 and x + width <= 1 and y + height <= 1:
            return x, y, width, height
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected x,y,width,height as fractions within the frame")


def samples(command, region):
    x, y, width, height = region
    filters = (
        f"fps={RATE},crop=iw*{width}:ih*{height}:iw*{x}:ih*{y},"
        f"scale={WIDTH}:{HEIGHT}:flags=area,format=gray"
    )
    with subprocess.Popen(
        [*command, "-vf", filters, "-threads", "1", "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE,
    ) as process:
        while frame := process.stdout.read(WIDTH * HEIGHT):
            if len(frame) != WIDTH * HEIGHT:
                raise RuntimeError("Incomplete decoded frame")
            yield frame
        if process.wait():
            raise RuntimeError("FFmpeg could not decode the video")


def change(first, second):
    return sum(abs(a - b) for a, b in zip(first[::5], second[::5])) / len(first[::5])


def sharpness(frame):
    total = 0
    for row in range(WIDTH, len(frame) - WIDTH, WIDTH):
        for i in range(row + 1, row + WIDTH - 1, 2):
            laplacian = 4 * frame[i] - frame[i - 1] - frame[i + 1] - frame[i - WIDTH] - frame[i + WIDTH]
            total += min(laplacian * laplacian, 4096)
    return total


def choose_frames(frames, threshold):
    candidates = []
    start = 0
    first = previous = next(frames)
    best = (sharpness(first), 0)
    last_index = 0
    for index, frame in enumerate(frames, 1):
        last_index = index
        if change(previous, frame) > threshold or change(first, frame) > threshold * 1.5:
            if index - start >= 3:
                candidates.append((*best, "pause"))
            start, first = index, frame
            best = (sharpness(frame), index)
        else:
            best = max(best, (sharpness(frame), index))
        previous = frame
    if last_index - start + 1 >= 3:
        candidates.append((*best, "pause"))

    return candidates, last_index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--name", help="Single folder name next to the video")
    parser.add_argument("--region", type=crop_region, default=(0.10, 0.20, 0.60, 0.58))
    parser.add_argument("--threshold", type=float, default=3.0)
    args = parser.parse_args()
    video = args.video.resolve(strict=True)
    if not video.is_file() or args.threshold <= 0:
        parser.error("video must be a file and threshold must be positive")

    command = [args.ffmpeg, "-nostdin", "-v", "error", "-i", str(video), "-map", "0:v:0", "-an"]
    try:
        candidates, last_index = choose_frames(samples(command, args.region), args.threshold)
    except StopIteration:
        parser.error("video contains no decodable frames")

    # Keep a sample in long gaps so a missed pause never looks like confirmed coverage.
    selected = {index: kind for _, index, kind in candidates}
    for left, right in zip([0, *sorted(selected)], [*sorted(selected), last_index]):
        if right - left > RATE * 2:
            for index in range(left + RATE, right, RATE):
                selected.setdefault(index, "review")
    if not selected:
        selected[0] = "review"

    if args.name and (args.name in ('.','..') or Path(args.name).name!=args.name or any(c in args.name for c in '/\\:')):
        parser.error("Use a single folder name")
    output = video.with_name(args.name or video.stem + "-кадры")
    if output.resolve().parent!=video.parent:
        parser.error("Output must stay next to the video")
    output.mkdir(exist_ok=True)
    if (output / "frames.csv").exists() or any(output.glob("frame-*.jpg")):
        parser.error(f"previous extraction exists in {output}")
    indices = sorted(selected)
    expression = "+".join(f"eq(n\\,{index})" for index in indices)
    subprocess.run(
        [*command, "-vf", f"fps={RATE},select={expression}", "-vsync", "vfr", "-q:v", "2",
         "-start_number", "1", "-n", str(output / "frame-%05d.jpg")],
        check=True,
    )
    if len(list(output.glob("frame-*.jpg"))) != len(indices):
        raise RuntimeError("Extracted frame count differs from the selection")

    with (output / "frames.csv").open("x", encoding="utf-8-sig", newline="") as manifest:
        writer = csv.writer(manifest)
        writer.writerow(["file", "seconds", "selection"])
        for number, index in enumerate(indices, 1):
            writer.writerow([f"frame-{number:05d}.jpg", f"{index / RATE:.1f}", selected[index]])
    print(f"{len(indices)} frames ({len(candidates)} pauses) in {output}")


if __name__ == "__main__":
    main()
