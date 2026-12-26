"""Entry points selected by the BESSY III CDR Bash runners."""

from pathlib import Path

TOP = Path(__file__).resolve().parent
FIXTURES = TOP / "fixtures"

GROUPS = {
    "si1-harmony-x": "1200_micro 1200_nano 2400_micro 2400_nano",
    "si2-delixirs": "1200 2400 1200_rp 2400_rp",
    "si3-qmap": "QMAP QMAP_rp",
    "si4-hr-rixs": "HRRIXS_400 HRRIXS_400_rp HRRIXS_1200 HRRIXS_1200_rp HRRIXS_6000 HRRIXS_6000_rp",
    "si5-csi": "",
    "si6-ai-xpress": "Si111_1st_hutch Si311_1st_hutch Si111_2nd_hutch Si311_2nd_hutch",
    "si7-10cubed": "STXM_B3_Rh STXM_B3_Rh_rp STXM_B3_Cryo_Rh STXM_B3_Cryo_Rh_rp",
    "si8-matname": "2400 1200 dcm111",
}


def entries():
    for beamline, scripts in GROUPS.items():
        relative = Path("beamlines") / beamline
        if beamline.startswith("si4"):
            relative /= "beamline"
        base = relative / "simulations"
        char = base / "characterization"
        for name in scripts.split():
            yield char / f"simulation_{name}.py", []
        if beamline.startswith("si1"):
            for variant in ["1200-micro", "2400-micro", "1200-nano", "2400-nano"]:
                yield char / "simulation_rp.py", ["--variant", variant]
        if beamline.startswith("si2"):
            for name in ["vls1_coherent", "vls2_coherent"]:
                yield base / "xpcs_branch" / f"simulation_{name}.py", []
            for name in ["1200", "1200_rp"]:
                yield (
                    base / "cdr_1200_low_energy_extension" / f"simulation_{name}.py",
                    [],
                )
        if beamline.startswith("si5"):
            yield (
                base / "cdr_vls_refocus" / "simulation_performance.py",
                ["--phase", "both"],
            )


def cdr_curve(table, energy):
    """Match the CDR producer's np.interp endpoint policy on a private copy."""
    import pandas as pd

    curve = table.sort_values("Energy[eV]")
    if curve["Energy[eV]"].iloc[0] <= energy <= curve["Energy[eV]"].iloc[-1]:
        return table
    index = 0 if energy < curve["Energy[eV]"].iloc[0] else -1
    endpoint = curve.iloc[[index]].assign(**{"Energy[eV]": energy})
    return pd.concat([curve, endpoint], ignore_index=True).sort_values("Energy[eV]")
