"""Deterministic fixture for exact, numerical and rendered-image checks."""
import sys
from pathlib import Path
import json

def main():
    mode = sys.argv[1]
    if mode == "exact":
        print("Catalyst validation fixture")
    elif mode == "numeric":
        print(json.dumps({"values":[0.0, 1.25, 3.5], "valid": True}))
    elif mode == "image":
        from PIL import Image
        image = Image.new("RGBA", (32, 32))
        image.putdata([(x*8,y*8,128,255) for y in range(32) for x in range(32)])
        image.save(Path(sys.argv[2])/"frame.png")
    else:
        raise ValueError("Unknown fixture mode")

if __name__ == "__main__":
    main()
