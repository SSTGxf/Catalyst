"""Exact bytes, structured numeric JSON, and decoded RGBA pixel checks."""
import hashlib
import io
import json
import math
from decimal import Decimal, localcontext

def digest(data):
    return hashlib.sha256(data).hexdigest()

def exact(left, right, case):
    return {"passed": left == right, "baseline_bytes": len(left),
            "candidate_bytes": len(right)}

def decode_numeric(data):
    def reject(value):
        raise ValueError("Nonfinite JSON value: " + value)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    return json.loads(data.decode("utf-8"), parse_constant=reject,
                      parse_int=Decimal, parse_float=Decimal, object_pairs_hook=unique)

def numeric(left, right, case):
    a, b = decode_numeric(left), decode_numeric(right)
    atol, rtol = Decimal(str(case["atol"])), Decimal(str(case["rtol"]))
    compared, failures, first = 0, 0, None
    max_error = Decimal(0)
    def fail(path, reason):
        nonlocal failures, first
        failures += 1
        if first is None:
            first = {"path": path, "reason": reason}
    def walk(x, y, path, depth=0):
        nonlocal compared, max_error
        if depth > 128:
            raise ValueError("JSON nesting exceeds 128")
        if isinstance(x, Decimal) and isinstance(y, Decimal):
            if not x.is_finite() or not y.is_finite() or any(abs(v.adjusted()) > 10000 or len(v.as_tuple().digits) > 10000 for v in (x,y)):
                raise ValueError("Unsupported numeric magnitude or precision")
            compared += 1
            # Decimal avoids binary rounding of integers or high precision JSON.
            error = abs(x-y)
            max_error = max(max_error, error)
            if error > atol + rtol * abs(x):
                fail(path, "numeric tolerance exceeded")
        elif type(x) is not type(y):
            fail(path, "type mismatch")
        elif isinstance(x, dict):
            if x.keys() != y.keys():
                fail(path, "object keys differ")
            for k in sorted(x.keys() & y.keys()):
                walk(x[k], y[k], path+"/"+k.replace("~","~0").replace("/","~1"), depth+1)
        elif isinstance(x, list):
            if len(x) != len(y):
                fail(path, "array lengths differ")
            for i, (u,v) in enumerate(zip(x,y)):
                walk(u,v,path+"/"+str(i),depth+1)
        elif x != y:
            fail(path, "value differs")
    with localcontext() as context:
        context.prec = 30010
        walk(a,b,"$")
    return {"passed": failures == 0, "numeric_values": compared,
            "mismatches": failures, "first_mismatch": first,
            "max_absolute_error": str(max_error), "atol": case["atol"], "rtol": case["rtol"]}

def decode_image(data):
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Install requirements-validation.txt for image checks") from exc
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format != "PNG" or getattr(im, "n_frames", 1) != 1 or im.mode not in ("RGB", "RGBA"):
                raise ValueError("Expected a single-frame 8-bit RGB or RGBA PNG")
            if im.width * im.height > 16_000_000:
                raise ValueError("Image exceeds 16 megapixels")
            return im.convert("RGBA")
    except Image.DecompressionBombError as exc:
        raise ValueError("Image exceeds safe decoding limits") from exc

def image(left, right, case):
    from PIL import ImageChops
    a,b = decode_image(left), decode_image(right)
    if a.size != b.size:
        return {"passed": False, "reason": "dimensions differ",
                "baseline_size": list(a.size), "candidate_size": list(b.size)}
    diff = ImageChops.difference(a,b)
    bands = diff.split()
    worst = bands[0]
    for band in bands[1:]:
        worst = ImageChops.lighter(worst, band)
    counts = worst.histogram()
    pixels = a.width*a.height
    changed = sum(counts[case["pixel_tolerance"]+1:])
    fraction = changed/pixels
    mae = sum(sum(i*n for i,n in enumerate(band.histogram())) for band in bands)/(4*pixels)
    return {"passed": fraction <= case["max_changed_fraction"], "size": list(a.size),
            "changed_pixels": changed, "changed_fraction": fraction,
            "max_channel_error": max(i for i,n in enumerate(counts) if n),
            "mean_absolute_channel_error": mae, "pixel_tolerance": case["pixel_tolerance"],
            "max_changed_fraction": case["max_changed_fraction"]}

from .sequence import compare_sequence
from .masked import masked_text

COMPARATORS = {"exact": exact, "numeric": numeric, "image": image, "image_sequence": compare_sequence, "masked_text": masked_text}
