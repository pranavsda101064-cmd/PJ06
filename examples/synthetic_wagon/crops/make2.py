from PIL import Image
import os
src = r'C:\Users\ROG\.deepai-code\userdata\attachments\b37cfacc-b85c-4bc2-a00b-571df11ef8c6-06621b07-ad60-48d7-8291-702ffde59610.jpg'
im = Image.open(src).convert('RGB')
regions = {
  'left_btm': (30, 260, 190, 360),
  'right_btm': (520, 250, 678, 360),
  'right_top': (500, 140, 678, 260),
  'centre_top': (240, 0, 460, 140),
}
for name, box in regions.items():
    c = im.crop(box)
    c = c.resize((c.width * 4, c.height * 4), Image.LANCZOS)
    c.save(os.path.join(r'D:\Hackthon\PJ06\crops', name + '.png'))
print('ok')
