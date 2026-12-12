#!/usr/bin/env python3
import sys
from PIL import Image


def wf2png(infile):
    """Convert waterfall .dat file to .png"""
    try:
        with open(infile, "rb") as f:
            data = f.read()
        # Simple waterfall to PNG conversion
        # This is a placeholder - actual implementation depends on data format
        img = Image.frombytes("L", (len(data), 1), data)
        img.save(f"{infile}.png")
        print(f"Saved {infile}.png")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <waterfall.dat>")
        sys.exit(1)
    wf2png(sys.argv[1])
