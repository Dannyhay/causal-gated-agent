"""Exercise the pinned numerical core with its coupled reference case."""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import sys

import numpy as np


def check(package):
    sys.path.insert(0, str(package.resolve()))
    from class_core import core, upstream_example
    config = upstream_example()
    config.sw_ls = config.sw_sl = config.sw_rad = True
    with contextlib.redirect_stdout(sys.stderr):
        model = core.model(config)
        model.run()
    out = model.out
    for key in ("T2m", "H", "LE", "G", "Q", "h"):
        if not np.isfinite(getattr(out, key)).all():
            raise ValueError(f"Nonfinite {key}")
    closure = float(np.abs(out.Q - out.G - out.H - out.LE).max())
    if closure >= 1e-5 or np.min(out.h) <= 0:
        raise ValueError("Invalid energy residual or layer depth")
    return dict(case="upstream coupled installation check", steps=len(out.H),
                max_abs_energy_residual_W_m2=closure,
                core_sha256=hashlib.sha256(Path(core.__file__).read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("class_local_package", type=Path)
    print(json.dumps(check(parser.parse_args().class_local_package), indent=2))
