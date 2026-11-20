import importlib.metadata as md
import importlib.util
import os
import re
import subprocess
import sys
import tempfile

LIBS = ["geopandas", "pyogrio", "rasterio"]
VALID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def current_pins():
    pins, seen = [], set()
    for dist in md.distributions():
        name, version = dist.metadata["Name"], dist.version
        if not name or not version or not VALID.match(name):
            continue
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen:
            continue
        seen.add(key)
        pins.append(f"{name}=={version}")
    return sorted(pins, key=str.lower)


def main():
    env = os.path.basename(sys.prefix)
    if importlib.util.find_spec("arcpy") is None:
        sys.exit(
            f"This is not ArcGIS Pro's Python ({sys.executable}).\n"
            "Run this script with the python.exe inside your clone of arcgispro-py3."
        )
    if env.lower() == "arcgispro-py3":
        sys.exit("This is Pro's default environment, which can't be changed. Clone it first (see arcgis/SETUP.md).")
    libs = LIBS + ([] if importlib.util.find_spec("h5py") else ["h5py"])
    print(f"Installing {', '.join(libs)} into {sys.prefix}")
    with tempfile.NamedTemporaryFile("w", suffix="_pro_pins.txt", delete=False, encoding="ascii", errors="ignore") as f:
        f.write("\n".join(current_pins()) + "\n")
        pins = f.name
    try:
        code = subprocess.call([sys.executable, "-m", "pip", "install", *libs, "-c", pins])
    finally:
        os.remove(pins)
    if code:
        sys.exit(
            "\npip couldn't finish. The lines above name the package that conflicts; "
            "Pro's own packages were left unchanged."
        )
    subprocess.check_call(
        [sys.executable, "-c", "import geopandas, pyogrio, rasterio, h5py; print('FreeBoard libraries ready')"]
    )


if __name__ == "__main__":
    main()
