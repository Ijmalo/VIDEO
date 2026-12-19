"""Medición de guard.is_protected con N originales (auditoría de rendimiento 0.11.0, apartado 4).
Uso: python scripts/bench/guard_bench.py CARPETA N"""
import os, sys, time, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from visorpericial.services import guard
d = Path(sys.argv[1]); n = int(sys.argv[2])
files = sorted(str(p) for p in d.iterdir())[:n]
guard._providers.clear(); guard.add_provider(lambda: files)
for name, dest in (("nueva", str(d.parent / "salida_nueva.mp4")), ("existente", files[n//2]), ("ajena_existente", __file__)):
    ts=[]
    for _ in range(5):
        t=time.perf_counter(); r=guard.is_protected(dest); ts.append(time.perf_counter()-t)
    ts.sort(); print(n, name, r, round(ts[2]*1000,1), "ms")
