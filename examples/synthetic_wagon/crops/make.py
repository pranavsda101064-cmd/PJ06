from PIL import Image
import os
src = r'C:\Users\ROG\.deepai-code\userdata\attachments\b37cfacc-b85c-4bc2-a00b-571df11ef8c6-06621b07-ad60-48d7-8291-702ffde59610.jpg'
im = Image.open(src).convert('RGB')
os.makedirs(r'D:\Hackthon\PJ06\crops', exist_ok=True)
print(im.size)
regions = {
  'left_springs': (20, 170, 270, 330),
  'centre_gear': (250, 130, 470, 330),
  'right_springs': (420, 150, 678, 340),
  'wheels_rail': (60, 250, 620, 400),
}
for name, box in regions.items():
    c = im.crop(box)
    w, h = c.size
    c = c.resize((w * 3, h * 3), Image.LANCZOS)
    p = os.path.join(r'D:\Hackthon\PJ06\crops', name + '.png')
    c.save(p)
    print(name, c.size, p)
