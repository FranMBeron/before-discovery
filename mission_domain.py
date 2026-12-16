"""C-only prediction and evidence contract for the invented exposure stack."""
import json
import math

from ledger import file_digest


def _finite(value):
    return type(value) is float and math.isfinite(value)


def _close(a, b):
    return _finite(a) and math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-8)


def _validate_result(result):
    if (type(result) is not dict or result.keys() != {
            "unit", "frames", "stack", "flux", "uncertainty", "centroid"}
            or result["unit"] != "adu" or type(result["frames"]) is not list or not result["frames"]):
        raise ValueError("expected ADU measurement with per-exposure evidence")
    used = []
    products = set()
    for row in result["frames"]:
        if (type(row) is not dict or row.keys() != {
                "product", "x", "y", "flux", "weight", "background", "excluded"}
                or type(row["product"]) is not str or not row["product"].strip()
                or row["product"] in products or type(row["x"]) is not int or type(row["y"]) is not int):
            raise ValueError("invalid or repeated exposure")
        products.add(row["product"])
        values = (row["flux"], row["weight"], row["background"])
        if row["excluded"] is None:
            if not all(map(_finite, values)) or row["weight"] <= 0:
                raise ValueError("invalid exposure measurement")
            used.append(row)
        elif (row["excluded"] not in ("quality", "edge", "masked_aperture", "insufficient_background")
              or any(v is not None for v in values)):
            raise ValueError("invalid exposure exclusion")
    if not used:
        if any(result[k] is not None for k in ("stack", "flux", "uncertainty", "centroid")):
            raise ValueError("measurement without coverage")
        return 0, None
    image = result["stack"]
    weight = sum(row["weight"] for row in used)
    signal = result["flux"]
    if (not math.isfinite(weight) or type(image) is not list or len(image) != 3
            or any(type(row) is not list or len(row) != 3 or not all(map(_finite, row)) for row in image)
            or not _close(signal, sum(map(sum, image)))
            or not _close(signal, sum(row["weight"]*row["flux"] for row in used)/weight)
            or not _close(result["uncertainty"], 1/math.sqrt(weight))
            or result["uncertainty"] <= 0):
        raise ValueError("inconsistent weighted stack")
    centroid = result["centroid"]
    if signal > 0:
        if (type(centroid) is not list or len(centroid) != 2
                or not _close(centroid[0], sum(row[2]-row[0] for row in image)/signal)
                or not _close(centroid[1], (sum(image[2])-sum(image[0]))/signal)):
            raise ValueError("inconsistent stack centroid")
    elif centroid is not None:
        raise ValueError("unexpected centroid")
    snr = signal/result["uncertainty"]
    if not math.isfinite(snr):
        raise ValueError("invalid signal-to-noise ratio")
    return len(used), snr


class MissionDomain:
    version = "mission_stack.v1"
    implementation_sha256 = file_digest(__file__)

    def validate_prediction(self, name, prediction):
        if (name != self.version or type(prediction) is not dict
                or prediction.keys() != {"unit", "min_snr", "min_frames"}
                or prediction["unit"] != "adu" or not _finite(prediction["min_snr"])
                or not 0 < prediction["min_snr"] <= 1000 or type(prediction["min_frames"]) is not int
                or not 1 <= prediction["min_frames"] <= 100000):
            raise ValueError("expected a bounded S/N and coverage prediction")

    def assess(self, plan, result):
        used, snr = _validate_result(result)
        prediction = plan["prediction"]
        matched = used >= prediction["min_frames"] and snr is not None and snr >= prediction["min_snr"]
        summary = {k: result[k] for k in ("flux", "uncertainty", "unit", "centroid")}
        summary.update(track=plan["arguments"], used=used, excluded=len(result["frames"])-used)
        return json.dumps(summary, allow_nan=False, sort_keys=True), matched
