"""Run the NoiseQKD ProVerif models with each set of broken components.

    python3 formal/run_models.py [passive|active] [seconds per run] [only]

Needs `proverif` (2.05 was used) on the path. For each of the eight ways of
breaking X25519, ML-KEM and the QKD keys it takes the comment marks off the
matching lines of the model, runs ProVerif, and prints one row of answers.
The variants and ProVerif's full output go to formal/out/. `only` names one
set, such as DH+QKD or none, to run that one alone.
"""

import itertools
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "out"
COMPONENTS = ("DH", "KEM", "QKD")
MODELS = {
    # model file, the name of each query in the order the file has them
    "passive": ("noiseqkd_passive.pv", ("secret",)),
    "active": ("noiseqkd.pv", ("S1", "S2", "A1", "R", "A2")),
}
DEFAULT_TIMEOUT = 3600
RESULT = re.compile(r"^RESULT .* (is true|is false|cannot be proved)\.$", re.M)
ANSWER = {"is true": "true", "is false": "false", "cannot be proved": "unproved"}


def variant(text, broken):
    for component in broken:
        text, count = re.subn(r"\(\*%s (.*?) \*\)" % component, r"\1", text)
        if count == 0:
            raise ValueError(f"no line marked {component}")
    return text


def run(model, names, broken, timeout):
    label = "+".join(broken) if broken else "none"
    path = OUT / f"{model.removesuffix('.pv')}-{label}.pv"
    path.write_text(variant((HERE / model).read_text(), broken))
    start = time.monotonic()
    try:
        output = subprocess.run(
            ["proverif", str(path)], capture_output=True, text=True, timeout=timeout
        ).stdout
    except subprocess.TimeoutExpired as stopped:
        output = stopped.stdout or ""
        if isinstance(output, bytes):
            output = output.decode()
    path.with_suffix(".out").write_text(output)
    answers = [ANSWER[found] for found in RESULT.findall(output)]
    answers += ["no answer"] * (len(names) - len(answers))
    return label, answers, time.monotonic() - start


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "passive"
    timeout = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_TIMEOUT
    only = sys.argv[3] if len(sys.argv) > 3 else ""
    model, names = MODELS[which]
    OUT.mkdir(exist_ok=True)
    print(f"{model}: broken | " + " | ".join(names) + " | seconds", flush=True)
    for size in range(len(COMPONENTS) + 1):
        for broken in itertools.combinations(COMPONENTS, size):
            if only and only != ("+".join(broken) or "none"):
                continue
            label, answers, took = run(model, names, broken, timeout)
            print(f"{label} | " + " | ".join(answers) + f" | {took:.0f}", flush=True)


if __name__ == "__main__":
    main()
