"""Real PyChrono 10.0.0 force/torque baseline; Linux x86_64/Python 3.12 only."""

import argparse
import json
import math
from pathlib import Path
import platform
import sys


BUILD = "py312h98ab86c_0"
MASS, INERTIA_Z, FORCE, TORQUE, DURATION = 2.0, 0.5, 6.0, 1.0, 1.0


def check_sample(sample):
    expected = {"x_m": 0.5 * FORCE / MASS * DURATION**2,
                "vx_m_s": FORCE / MASS * DURATION, "ax_m_s2": FORCE / MASS,
                "omega_z_rad_s": TORQUE / INERTIA_Z * DURATION,
                "alpha_z_rad_s2": TORQUE / INERTIA_Z}
    errors = {key: abs(sample[key] / value - 1) for key, value in expected.items()}
    if not all(math.isfinite(value) and value <= 0.01 for value in errors.values()):
        raise ValueError(f"Force/mass or torque/inertia error exceeds 1%: {errors}")
    return {"expected": expected, "relative_errors": errors}


def simulate(chrono, dt):
    system = chrono.ChSystemNSC()
    system.SetGravitationalAcceleration(chrono.ChVector3d(0, 0, 0))
    system.SetTimestepperType(chrono.ChTimestepper.Type_EULER_IMPLICIT_LINEARIZED)
    body = chrono.ChBody()
    body.SetMass(MASS)
    body.SetInertiaXX(chrono.ChVector3d(0.3, 0.4, INERTIA_Z))
    body.EnableCollision(False)
    system.AddBody(body)
    accumulator = body.AddAccumulator()
    for _ in range(round(DURATION / dt)):
        body.EmptyAccumulator(accumulator)
        body.AccumulateForce(accumulator, chrono.ChVector3d(FORCE, 0, 0), body.GetPos(), False)
        body.AccumulateTorque(accumulator, chrono.ChVector3d(0, 0, TORQUE), True)
        system.DoStepDynamics(dt)
    sample = {"dt_s": dt, "time_s": system.GetChTime(), "x_m": body.GetPos().x,
              "vx_m_s": body.GetPosDt().x, "ax_m_s2": body.GetPosDt2().x,
              "omega_z_rad_s": body.GetAngVelLocal().z, "alpha_z_rad_s2": body.GetAngAccLocal().z}
    if not math.isclose(sample["time_s"], DURATION, abs_tol=1e-10):
        raise ValueError("Chrono did not advance to the requested time")
    return {**sample, **check_sample(sample)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New result JSON; existing files are rejected")
    args = parser.parse_args()
    if (platform.system(), platform.machine(), sys.version_info[:2]) != ("Linux", "x86_64", (3, 12)):
        raise ValueError("Requires the isolated Linux x86_64 / Python 3.12 release environment; see docs/solver-baseline.md")
    metadata = json.loads((Path(sys.prefix) / "conda-meta" / f"pychrono-10.0.0-{BUILD}.json").read_text())
    if (metadata["name"], metadata["version"], metadata["build"]) != ("pychrono", "10.0.0", BUILD):
        raise ValueError("Unexpected PyChrono package version/build")
    import pychrono.core as chrono

    if not Path(chrono.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("PyChrono was imported from outside the isolated environment")
    coarse, fine = [simulate(chrono, dt) for dt in (0.001, 0.0005)]
    changes = {key: abs(coarse[key] / fine[key] - 1) for key in coarse["expected"]}
    if not all(math.isfinite(value) and value <= 0.02 for value in changes.values()):
        raise ValueError(f"Halving time step changes result by more than 2%: {changes}")
    report = {"solver": "PyChrono 10.0.0", "build": BUILD, "platform": platform.platform(),
              "python": platform.python_version(), "dynamics_baseline_passed": True,
              "coarse": coarse, "fine": fine, "step_halving_relative_changes": changes}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        stream.write(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, ValueError) as error:
        print(f"Baseline failed: {error}", file=sys.stderr)
        sys.exit(1)
