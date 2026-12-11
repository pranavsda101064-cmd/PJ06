from __future__ import annotations
import argparse, json, time
from pathlib import Path

# Fine-tune a small YOLO detector for rail components/defects.
# Requires a YOLO-format dataset (data.yaml). Does not download datasets.

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--data', type=Path, required=True, help='YOLO data.yaml')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--model', default='yolov8n.pt')
    ap.add_argument('--epochs', type=int, default=20)
    ap.add_argument('--imgsz', type=int, default=640)
    ap.add_argument('--batch', type=int, default=8)
    ap.add_argument('--device', default='0')
    args=ap.parse_args()
    try:
        from ultralytics import YOLO
    except Exception as e:
        raise SystemExit(f'ultralytics not installed: {e}')
    args.out.mkdir(parents=True, exist_ok=True)
    model=YOLO(args.model)
    results=model.train(data=str(args.data), epochs=args.epochs, imgsz=args.imgsz, batch=args.batch, device=args.device, project=str(args.out/'runs'), name='train', exist_ok=True)
    card={
        'name':'rail-detector-yolo',
        'base':args.model,
        'dataset':str(args.data),
        'epochs':args.epochs,'imgsz':args.imgsz,'batch':args.batch,
        'date':time.strftime('%Y-%m-%d'),
        'notes':'Rail component/defect detector fine-tune. Verify dataset license before use; record provenance.'
    }
    (args.out/'model_card.json').write_text(json.dumps(card, indent=2), encoding='utf-8')
    print('done', args.out)

if __name__=='__main__':
    main()
