"""Load only the pinned, separately published RR-01/02 modules from local Git objects."""
import importlib.util
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "lab"
RR01 = "9294a5239fecdc887c62c6a4046415fbc11cdf97"
RR02 = "f3478c7cf42d86cdacc43cd0ae6e5daaa20e48e7"
PLAN = "7091421da52f103fa8b9e542aaf537fb814ab939"
PINS = {
    "prototype": (RR01, "receipt-recovery", "ea89f497aa5425110ee7dbbba5403d62f9a3c082c55512ee0e5f1c324155abc3"),
    "market": (RR02, "rr02-shadow", "56b9a40091794d6dab9bd6b0a8f20ecd6dac4f8bf3b11d80aa0d0e9c49ae708b"),
    "audit": (RR02, "rr02-shadow", "bb55c0307bd3a74cc655873b65fe661fcd56e61f915daab82ebdb494712ff689"),
}


def module(name):
    commit, directory, expected = PINS[name]
    location = f"{commit}:research/{directory}/{name}.py"
    body = subprocess.check_output(["git", "show", location], cwd=HERE)
    if sha256(body).hexdigest() != expected:
        raise ValueError(f"unexpected content for {location}")
    sys.path.insert(0, str(LAB))
    spec = importlib.util.spec_from_loader(name, loader=None)
    loaded = importlib.util.module_from_spec(spec)
    loaded.__file__ = str(HERE.parent / directory / f"{name}.py")
    exec(compile(body, location, "exec"), loaded.__dict__)
    return loaded
