from __future__ import annotations
import argparse, json, math, os, random, time
from pathlib import Path
import numpy as np

# Fine-tune Point Transformer V3 for rail point-cloud semantic segmentation.
# Runs inside .venvs/ptv3. Uses point_transformer_v3 package API.
# Expects dataset manifest JSON: {"train":[{"points":...,"labels":...}], "val":[...], "classes":[...]}

def load_ply_xyz_rgb(path: Path):
    # minimal binary/ascii ply xyzrgb reader
    with path.open('rb') as f:
        header = b''
        while not header.endswith(b'end_header\n'):
            line = f.readline(); header += line
        text = header.decode('ascii', 'ignore')
        n = 0; props=[]; fmt='binary_little_endian'
        for line in text.splitlines():
            if line.startswith('format '): fmt = line.split()[1]
            if line.startswith('element vertex'): n = int(line.split()[-1])
            if line.startswith('property '):
                parts=line.split(); props.append((parts[-1], parts[1]))
        names=[p[0] for p in props]
        if 'binary' in fmt:
            dtype_map={'float':'<f4','float32':'<f4','double':'<f8','uchar':'u1','uint8':'u1','int':'<i4','int32':'<i4','uint':'<u4','uint32':'<u4','short':'<i2','ushort':'<u2'}
            dt=np.dtype([(n,dtype_map.get(t,'<f4')) for n,t in props])
            data=np.fromfile(f, dtype=dt, count=n)
            xyz=np.stack([data['x'],data['y'],data['z']],axis=1).astype(np.float32)
            rgb=None
            if 'red' in names:
                rgb=np.stack([data['red'],data['green'],data['blue']],axis=1).astype(np.float32)
        else:
            arr=np.loadtxt(f, max_rows=n, dtype=np.float32)
            xyz=arr[:,:3].astype(np.float32); rgb=arr[:,3:6].astype(np.float32) if arr.shape[1]>=6 else None
    if rgb is None: rgb=np.zeros_like(xyz)
    if rgb.max()>1.5: rgb = rgb/255.0
    return xyz, rgb

def load_laz_xyz_rgb_labels(path: Path):
    import laspy
    las = laspy.read(str(path))
    xyz = np.stack([np.asarray(las.x), np.asarray(las.y), np.asarray(las.z)], axis=1).astype(np.float32)
    rgb = None
    names = list(las.point_format.dimension_names)
    if all(c in names for c in ('red','green','blue')):
        rgb = np.stack([np.asarray(las.red), np.asarray(las.green), np.asarray(las.blue)], axis=1).astype(np.float32)
        if rgb.max() > 255.5: rgb = rgb / 65535.0
        elif rgb.max() > 1.5: rgb = rgb / 255.0
    if rgb is None:
        rgb = np.zeros_like(xyz)
    label_name = next((n for n in ['classification','label','semantic','class'] if n in names), None)
    if label_name is None:
        y = np.zeros((len(xyz),), dtype=np.int64)
    else:
        y = np.asarray(getattr(las, label_name)).reshape(-1).astype(np.int64)
    return xyz, rgb.astype(np.float32), y

def load_labels(path: Path, n: int):
    s=path.suffix.lower()
    if s=='.npy': y=np.load(path).reshape(-1)
    elif s in ('.txt','.csv','.label'): y=np.loadtxt(path, dtype=np.int64).reshape(-1)
    elif s=='.bin': y=np.fromfile(path, dtype=np.int32).reshape(-1)
    else:
        # try ply scalar
        with path.open('rb') as f:
            header=b''
            while not header.endswith(b'end_header\n'): header+=f.readline()
            text=header.decode('ascii','ignore'); props=[]; fmt='binary_little_endian'; count=0
            for line in text.splitlines():
                if line.startswith('format '): fmt=line.split()[1]
                if line.startswith('element vertex'): count=int(line.split()[-1])
                if line.startswith('property '): parts=line.split(); props.append((parts[-1],parts[1]))
            names=[p[0] for p in props]
            label_name = next((c for c in ['label','class','scalar_label','semantic','sem_class'] if c in names), names[-1] if names else None)
            if 'binary' in fmt:
                dtype_map={'float':'<f4','float32':'<f4','double':'<f8','uchar':'u1','uint8':'u1','int':'<i4','int32':'<i4','uint':'<u4','uint32':'<u4','short':'<i2','ushort':'<u2'}
                dt=np.dtype([(pn,dtype_map.get(t,'<f4')) for pn,t in props])
                data=np.fromfile(f,dtype=dt,count=count)
                y=np.asarray(data[label_name]).reshape(-1).astype(np.int64)
            else:
                arr=np.loadtxt(f,max_rows=count)
                idx=names.index(label_name) if label_name in names else -1
                y=arr[:,idx].astype(np.int64)
    if len(y)!=n:
        # allow mismatch by trunc/pad
        y2=np.zeros((n,),dtype=np.int64); m=min(n,len(y)); y2[:m]=y[:m]; y=y2
    return y.astype(np.int64)

def load_points_and_labels(points_path: Path, labels_path: Path, n_hint: int | None = None):
    if points_path.suffix.lower() == '.laz':
        xyz,rgb,y = load_laz_xyz_rgb_labels(points_path)
        return xyz, rgb, y
    xyz,rgb = load_ply_xyz_rgb(points_path)
    y = load_labels(labels_path, len(xyz))
    return xyz, rgb, y

def sample_points(xyz,rgb,y,max_points,seed=0):
    n=len(xyz)
    if n<=max_points: return xyz,rgb,y
    rng=np.random.default_rng(seed)
    idx=rng.choice(n,max_points,replace=False)
    return xyz[idx],rgb[idx],y[idx]

class RailPCDataset:
    def __init__(self, items, classes, max_points=16000, augment=False, label_map=None):
        self.items=items; self.classes=classes; self.max_points=max_points; self.augment=augment
        self.label_map = {int(k):int(v) for k,v in (label_map or {}).items()}
    def __len__(self): return len(self.items)
    def __getitem__(self,i):
        it=self.items[i]
        ppath=Path(it['points'])
        lpath=Path(it.get('labels') or it['points'])
        xyz,rgb,y = load_points_and_labels(ppath, lpath)
        xyz,rgb,y=sample_points(xyz,rgb,y,self.max_points,seed=random.randint(0,10**9))
        if self.label_map:
            y=np.vectorize(lambda v: self.label_map.get(int(v), 0))(y).astype(np.int64)
        y = np.where((y>=0)&(y<len(self.classes)), y, 0).astype(np.int64)
        coord=xyz - xyz.mean(axis=0,keepdims=True)
        scale = np.linalg.norm(coord,axis=1).max() or 1.0
        coord = (coord/scale).astype(np.float32)
        feat = np.concatenate([coord.astype(np.float32), rgb.astype(np.float32)], axis=1)
        if self.augment:
            a=random.random()*2*math.pi; c,s=math.cos(a),math.sin(a)
            R=np.array([[c,-s,0],[s,c,0],[0,0,1]],dtype=np.float32)
            coord=(coord@R.T).astype(np.float32); feat[:,:3]=coord
        return coord.astype(np.float32), feat.astype(np.float32), y.astype(np.int64), it.get('name',ppath.name)

def collate(batch):
    coords,feats,labels,names=[],[],[],[]
    offset=0
    for coord,feat,y,name in batch:
        coords.append(coord); feats.append(feat); labels.append(y); names.append(name); offset+=len(coord)
    import torch
    return {
        'coord': torch.from_numpy(np.concatenate(coords)),
        'feat': torch.from_numpy(np.concatenate(feats)),
        'label': torch.from_numpy(np.concatenate(labels)),
        'offset': torch.tensor([len(c) for c in coords]).cumsum(0).int(),
        'names': names,
    }

def evaluate(model, head, loader, device, num_classes):
    import torch
    model.eval(); head.eval()
    correct=0; total=0; hist=np.zeros((num_classes,num_classes),dtype=np.int64)
    with torch.no_grad():
        for b in loader:
            point={'coord':b['coord'].to(device),'feat':b['feat'].to(device),'offset':b['offset'].to(device),'grid_size':0.02}
            out=model(point)
            feat = out['feat'] if isinstance(out,dict) else out.feat
            logits=head(feat.float())
            pred=logits.argmax(-1).cpu().numpy(); y=b['label'].numpy()
            pred=pred[:len(y)]
            m=(y>=0)&(y<num_classes)
            pred=pred[m]; y=y[m]
            correct += int((pred==y).sum()); total += int(len(y))
            for t,p in zip(y,pred): hist[t,p]+=1
    iou=[]
    for c in range(num_classes):
        tp=hist[c,c]; fp=hist[:,c].sum()-tp; fn=hist[c,:].sum()-tp; den=tp+fp+fn
        if den>0: iou.append(tp/den)
    return {'acc': (correct/total if total else 0.0), 'miou': float(np.mean(iou) if iou else 0.0), 'total': total}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--manifest', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--epochs', type=int, default=5)
    ap.add_argument('--batch-size', type=int, default=1)
    ap.add_argument('--lr', type=float, default=1e-4)
    ap.add_argument('--max-points', type=int, default=16000)
    ap.add_argument('--num-classes', type=int, default=None)
    ap.add_argument('--base-weights', type=Path, default=Path('data/models/ptv3-scannet/scannet-semseg-pt-v3m1-0-base/model/model_best.pth'))
    ap.add_argument('--device', default='cuda')
    ap.add_argument('--max-train', type=int, default=0)
    ap.add_argument('--max-val', type=int, default=0)
    args=ap.parse_args()
    import torch
    import point_transformer_v3 as ptv3
    from point_transformer_v3.convert import convert_state_dict

    man=json.loads(args.manifest.read_text(encoding='utf-8'))
    classes=man.get('classes',[])
    num_classes=args.num_classes or len(classes) or 20
    train_items=man['train']; val_items=man.get('val',[])
    random.shuffle(train_items)
    if not val_items and len(train_items)>4:
        n=max(1,int(len(train_items)*0.15)); val_items=train_items[:n]; train_items=train_items[n:]
    if args.max_train>0: train_items=train_items[:args.max_train]
    if args.max_val>0: val_items=val_items[:args.max_val]
    label_map = man.get('label_map') or {}
    train_ds=RailPCDataset(train_items,classes,max_points=args.max_points,augment=True,label_map=label_map)
    val_ds=RailPCDataset(val_items,classes,max_points=args.max_points,augment=False,label_map=label_map)
    train_loader=torch.utils.data.DataLoader(train_ds,batch_size=args.batch_size,shuffle=True,collate_fn=collate)
    val_loader=torch.utils.data.DataLoader(val_ds,batch_size=1,shuffle=False,collate_fn=collate)

    device=args.device if torch.cuda.is_available() else 'cpu'
    config=dict(ptv3.get_preset('ptv3').config)
    model=ptv3.PointTransformerV3(config=config)
    # load base weights
    if args.base_weights.exists():
        state=torch.load(str(args.base_weights), map_location='cpu', weights_only=False)
        state=state.get('state_dict',state) if isinstance(state,dict) else state
        converted,dropped=convert_state_dict(state, model.state_dict())
        missing,unexpected=model.load_state_dict(converted, strict=False)
        print('base loaded, missing',len(missing),'unexpected',len(unexpected))
    head=torch.nn.Linear(config['dec_channels'][0], num_classes)
    model.to(device); head.to(device)
    opt=torch.optim.AdamW(list(model.parameters())+list(head.parameters()), lr=args.lr, weight_decay=1e-4)
    scaler=torch.amp.GradScaler('cuda', enabled=(device=='cuda'))

    args.out.mkdir(parents=True, exist_ok=True)
    best={'miou':-1}
    history=[]
    for epoch in range(1,args.epochs+1):
        model.train(); head.train(); total_loss=0.0; n=0
        for b in train_loader:
            opt.zero_grad(set_to_none=True)
            point={'coord':b['coord'].to(device),'feat':b['feat'].to(device),'offset':b['offset'].to(device),'grid_size':0.02}
            with torch.amp.autocast('cuda', enabled=(device=='cuda')):
                out=model(point)
                feat=out['feat'] if isinstance(out,dict) else out.feat
                logits=head(feat.float())
                y=b['label'].to(device)[:logits.shape[0]]
                loss=torch.nn.functional.cross_entropy(logits.float(), y, ignore_index=-1)
            scaler.scale(loss).backward(); scaler.step(opt); scaler.update()
            total_loss += float(loss.item()); n+=1
        metrics={'epoch':epoch,'train_loss': total_loss/max(1,n)}
        if val_items:
            m=evaluate(model,head,val_loader,device,num_classes); metrics.update({f'val_{k}':v for k,v in m.items()})
        else:
            metrics['val_miou']=0.0
        history.append(metrics)
        print(json.dumps(metrics))
        score=metrics.get('val_miou', -metrics['train_loss'])
        if score >= best.get('miou',-1):
            best={'miou':score,'epoch':epoch}
            torch.save({'model':model.state_dict(),'head':head.state_dict(),'config':config,'classes':classes,'num_classes':num_classes,'epoch':epoch,'metrics':metrics}, args.out/'best.pt')
        (args.out/'history.json').write_text(json.dumps(history,indent=2), encoding='utf-8')
    # model card
    card = {
        'name':'ptv3-rail-semanticrail3d',
        'base':'Pointcept/PointTransformerV3 ScanNet (CC-BY-NC-4.0 base weights) + fine-tuned head on SemanticRail3D v2',
        'dataset':{'name':'SemanticRail3D v2','source':'https://zenodo.org/records/15641832','license':'CC-BY-4.0'},
        'classes':classes,'num_classes':num_classes,'epochs':args.epochs,'max_points':args.max_points,
        'best':best,'history':history,'date':time.strftime('%Y-%m-%d'),
        'notes':'Fine-tuned on consumer GPU; validate before operational use. Base checkpoint license is CC-BY-NC-4.0.'
    }
    (args.out/'model_card.json').write_text(json.dumps(card,indent=2), encoding='utf-8')
    print('done', args.out)

if __name__=='__main__':
    main()


