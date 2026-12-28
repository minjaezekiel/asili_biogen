#!/usr/bin/env python3
"""A real campaign against a bacterial target, end to end.

Mycobacterium tuberculosis InhA (enoyl-ACP reductase): the target of
isoniazid, a first-line TB drug since 1952, and of triclosan. TB killed
an estimated 1.25 million people in 2023.

This is the whole pipeline in one file -- fetch a real experimental
structure, dock a set of molecules into it, and keep every result
including the failure. It needs the network and a container runtime
(Docker, Podman or Apptainer), and takes a few minutes.

    python docs/examples/run_inha_screen.py            # writes ./inha_screen.json
    python docs/examples/make_inha_report.py           # turns that into a report

The companion script then builds the report, and the PDF beside it in
this folder is what comes out of printing that report from a browser.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from asili import screen, store
from asili.sources import structures

#: Five molecules with published InhA activity.
ACTIVES = {
    "triclosan": "Oc1cc(Cl)ccc1Oc1ccc(Cl)cc1Cl",
    "hexachlorophene": "Oc1c(Cl)cc(Cl)c(Cl)c1Cc1c(O)c(Cl)cc(Cl)c1Cl",
    "isoniazid": "NNC(=O)c1ccncc1",
    "ethionamide": "CCc1cc(C(N)=S)ccn1",
    "genz-10850": "CCCCc1ccc(cc1)C(=O)Nc1ccc(cc1)S(N)(=O)=O",
}

#: Common small molecules with no reason to bind InhA. Not a proper decoy
#: set -- they are smaller and more polar than the actives, so molecular
#: weight alone separates much of this list. A real enrichment number
#: needs property-matched decoys (DUD-E, DEKOIS, LIT-PCBA).
DECOYS = {
    "caffeine": "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
    "paracetamol": "CC(=O)Nc1ccc(O)cc1",
    "glucose": "OCC1OC(O)C(O)C(O)C1O",
    "urea": "NC(N)=O",
    "nicotinamide": "NC(=O)c1cccnc1",
    "glycine": "NCC(=O)O",
    "vanillin": "COc1cc(C=O)ccc1O",
    "salicylic acid": "OC(=O)c1ccccc1O",
}


def main(out_dir: Path) -> int:
    """Fetch InhA, screen the set against it, and save the raw result."""
    db = out_dir / "inha.db"
    con = store.connect(db)
    store.init(con)

    t0 = time.time()
    print("1. fetching InhA (PDB 4R9S) from the RCSB ...", flush=True)
    info = structures.fetch(con, "4R9S", db_path=str(db))
    pdb = store.get_blob(con, info["sha256"]).decode()
    print(
        f"   {info['source']}, {len(pdb)} bytes  [{time.time() - t0:.0f}s]", flush=True
    )

    ligands = list({**ACTIVES, **DECOYS}.items())
    # One unparseable SMILES on purpose. A screen's whole value is that a
    # single bad input is recorded as a failure instead of ending the run
    # or, worse, vanishing from the results.
    ligands.append(("deliberately broken", "not-a-smiles"))

    print(f"2. docking {len(ligands)} molecules ...", flush=True)
    result = screen.screen(pdb, ligands, exhaustiveness=8)
    if not result.get("ran"):
        print("   could not run:", result.get("reason"))
        return 1

    path = out_dir / "inha_screen.json"
    path.write_text(json.dumps(result, indent=2))
    print(f"   {result['summary']}  [{time.time() - t0:.0f}s]", flush=True)
    print(f"   wrote {path}")
    con.close()
    return 0


if __name__ == "__main__":
    here = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    here.mkdir(parents=True, exist_ok=True)
    sys.exit(main(here))
