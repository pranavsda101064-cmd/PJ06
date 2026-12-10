import torch, time
print('avail', torch.cuda.is_available(), torch.cuda.device_count())
a = torch.zeros(1024, 1024, device='cuda')
print('alloc ok', a.sum().item(), torch.cuda.mem_get_info())
b = torch.zeros(3000, 3000, device='cuda')
print('big ok', b.sum().item(), torch.cuda.mem_get_info())
