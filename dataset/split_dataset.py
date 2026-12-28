"""split_dataset.py — 70/15/15 split BY SESSION (brief leakage rule).

Scans raw/<session>/ for files named <OBJECTID>_<session>_v###.jpg (or any
file; session = parent folder name). Copies into train/, val/, test/.
Usage: python split_dataset.py [--dry]
"""
import argparse, os, random, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
VALID_IDS = {"P01","P02","P03","M01","M02","M03","R01","R02","R03"}
ID2MAT = {"P":"PLASTIC","M":"METAL","R":"PAPER"}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    random.seed(a.seed)

    # group files by (object_id, session)
    groups = {}
    for session in sorted(os.listdir(RAW)) if os.path.isdir(RAW) else []:
        sdir = os.path.join(RAW, session)
        if not os.path.isdir(sdir): continue
        for fn in os.listdir(sdir):
            oid = fn.split("_")[0].upper()
            if oid not in VALID_IDS:
                print(f"SKIP unknown object id: {fn}"); continue
            groups.setdefault((oid, session), []).append((sdir, fn))

    splits = {"train": [], "val": [], "test": []}
    for key, files in sorted(groups.items()):
        files = files[:]
        random.shuffle(files)
        n = len(files)
        n_tr, n_va = int(n * 0.70), int(n * 0.15)
        # a session's frames all go to ONE split when tiny; else proportional
        if n <= 4:
            pick = random.choice(["train", "train", "val", "test"])
            splits[pick].extend(files)
        else:
            splits["train"].extend(files[:n_tr])
            splits["val"].extend(files[n_tr:n_tr+n_va])
            splits["test"].extend(files[n_tr+n_va:])

    counts = {}
    for split, files in splits.items():
        for sdir, fn in files:
            oid = fn.split("_")[0].upper()
            mat = ID2MAT[oid[0]]
            dst = os.path.join(HERE, split, mat)
            if not a.dry: os.makedirs(dst, exist_ok=True)
            if not a.dry: shutil.copy2(os.path.join(sdir, fn), os.path.join(dst, fn))
            counts[(split, mat)] = counts.get((split, mat), 0) + 1
    print(f"{'DRY RUN' if a.dry else 'DONE'}: {sum(len(v) for v in splits.values())} files")
    for k in sorted(counts): print(f"  {k[0]}/{k[1]}: {counts[k]}")

if __name__ == "__main__":
    main()
