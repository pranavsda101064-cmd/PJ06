
from PIL import Image, ImageDraw
import os

SRC = r"C:\Users\ROG\.deepai-code\userdata\attachments\b37cfacc-b85c-4bc2-a00b-571df11ef8c6-06621b07-ad60-48d7-8291-702ffde59610.jpg"
photo = Image.open(SRC).convert("RGB")
os.makedirs(r"D:\Hackthon\PJ06\crops", exist_ok=True)

# Locate the two wheel discs and the two spring clusters precisely, then save
# tight crops with a guide grid so the next render can use them cleanly.
for name, box in {
    "wheel_left": (95, 255, 315, 415),
    "wheel_right": (430, 255, 650, 415),
    "spring_left": (30, 175, 240, 340),
    "spring_right": (455, 165, 660, 330),
}.items():
    c = photo.crop(box)
    c = c.resize((c.width * 3, c.height * 3), Image.LANCZOS)
    c.save(os.path.join(r"D:\Hackthon\PJ06\crops", name + ".png"))
    print(name, box, c.size)

