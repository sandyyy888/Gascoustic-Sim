"""Regenerate src/gascoustic/gas/species.json (developer tool, not needed at run time).

Thermodynamic data: NASA 7-coefficient polynomials (McBride, Gordon & Reno, NASA TM-4513, 1993;
public domain), read from the copy that ships with Cantera (`pip install cantera`).
Lennard-Jones parameters: Kee, Coltrin & Glarborg, "Chemically Reacting Flow", and
Reid, Prausnitz & Poling, "The Properties of Gases and Liquids".
"""
import json
import os

import cantera as ct
import yaml

# our name: (NASA name, sigma [Angstrom], eps/k [K])
WANT = {
    "N2": ("N2", 3.621, 97.53), "O2": ("O2", 3.458, 107.4), "Ar": ("Ar", 3.33, 136.5),
    "CO2": ("CO2", 3.763, 244.0), "H2O": ("H2O", 2.605, 572.4), "CO": ("CO", 3.65, 98.1),
    "H2": ("H2", 2.92, 38.0), "OH": ("OH", 2.75, 80.0), "H": ("H", 2.05, 145.0),
    "O": ("O", 2.75, 80.0), "NO": ("NO", 3.621, 97.53), "N": ("N", 3.298, 71.4),
    "He": ("He", 2.576, 10.2), "Ne": ("Ne", 2.82, 32.8), "Kr": ("Kr", 3.655, 178.9),
    "Xe": ("Xe", 4.047, 231.0), "SF6": ("SF6", 5.128, 222.1), "NH3": ("NH3", 2.92, 481.0),
    "N2O": ("N2O", 3.828, 232.4), "CH4": ("CH4", 3.746, 141.4), "C2H4": ("C2H4", 3.971, 280.8),
    "C2H6": ("C2H6", 4.302, 252.3), "C3H8": ("C3H8", 4.982, 266.8),
    "nC4H10": ("C4H10,n-butane", 5.176, 357.0), "CH3OH": ("CH3OH", 3.626, 481.8),
    "C2H5OH": ("C2H5OH", 4.53, 362.6), "toluene": ("C7H8", 5.68, 495.3),
    "nC7H16": ("C7H16,n-heptane", 6.253, 459.6), "iC8H18": ("C8H18,isooctane", 6.414, 458.5),
    "JetA": ("Jet-A(g)", 7.047, 500.0),
}
MASS = {"H": 1.00794e-3, "C": 12.0107e-3, "N": 14.0067e-3, "O": 15.9994e-3, "Ar": 39.948e-3,
        "He": 4.002602e-3, "Ne": 20.1797e-3, "Kr": 83.798e-3, "Xe": 131.293e-3,
        "S": 32.065e-3, "F": 18.9984032e-3}


def main():
    path = os.path.join(os.path.dirname(ct.__file__), "data", "nasa_gas.yaml")
    with open(path) as fh:  # BaseLoader keeps "NO" a string instead of the boolean False
        data = {s["name"]: s for s in yaml.load(fh, Loader=yaml.BaseLoader)["species"]}
    out = {}
    for name, (nasa, sigma, eps) in WANT.items():
        s = data[nasa]
        comp = {k: float(v) for k, v in s["composition"].items()}
        th = s["thermo"]
        coeffs = [[float(x) for x in row] for row in th["data"]]
        rng = [float(x) for x in th["temperature-ranges"]]
        if len(coeffs) == 1:  # monatomic: one range
            coeffs, tmid = [coeffs[0], coeffs[0]], 1000.0
        else:
            tmid = rng[1]
        assert tmid == 1000.0, (name, tmid)
        out[name] = {"M": sum(MASS[k] * v for k, v in comp.items()), "atoms": comp,
                     "lo": coeffs[0], "hi": coeffs[1], "Trange": [rng[0], rng[-1]],
                     "sigma": sigma, "eps": eps}
    dest = os.path.join(os.path.dirname(__file__), "..", "src", "gascoustic", "gas", "species.json")
    with open(dest, "w") as fh:
        fh.write("{\n" + ",\n".join(f' "{k}": {json.dumps(v)}' for k, v in out.items()) + "\n}\n")
    print(f"wrote {len(out)} species to {os.path.normpath(dest)}")


if __name__ == "__main__":
    main()
