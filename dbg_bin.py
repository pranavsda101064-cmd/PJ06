
"""What does the stored binary actually hold?"""
from pathlib import Path
import numpy as np
RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\c9d30e3c-d171-46ef-bae3-309490b4ca68")
b = (RUN / "scene" / "points.bin").stat().st_size
print("points.bin bytes", b, "-> count", b // 15)
ply = RUN / "scene" / "points.ply"
print("ply header:", ply.read_text(errors="ignore")[:400].replace(chr(10), " | "))

