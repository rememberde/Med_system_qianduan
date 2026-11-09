"""Read-only parameter preview using the same real crop/split/planner as training."""
import hashlib
import json
import tempfile
import threading
import time
from pathlib import Path
from feedback_auto_parameters import configure

_lock = threading.Lock()
_cache = {}


def preview(trainer, payload, kind, batch):
    if not payload.get('md5') or not payload.get('regions'):
        return {'status':'error','message':'请选择训练区域'}, 400
    clean = {key:payload[key] for key in ('md5','regions','base_model_id','slice_size','overlap') if key in payload}
    key = hashlib.sha256(json.dumps([kind, batch, clean],sort_keys=True).encode()).hexdigest()
    # Serialise large crop previews to avoid parallel memory spikes.
    with _lock:
        cached = _cache.get(key)
        if cached and time.monotonic()-cached[0] < 60:
            return cached[1], 200
        try:
            with tempfile.TemporaryDirectory(prefix='feedback_parameter_preview_') as directory:
                dataset, stats = trainer._build_dataset(Path(directory), clean)
                result = configure(dataset,kind,batch,Path(directory))
            data = {'status':'success','parameters':{k:result[k] for k in ('epochs','lr0','patience')},
                    'summary':result['summary']}
            if len(_cache)>=8:_cache.clear()
            _cache[key] = (time.monotonic(), data)
            return data, 200
        except Exception:
            # Details belong to service logs, not the doctor's interface.
            import traceback
            traceback.print_exc()
            return {'status':'error','message':'暂时无法计算推荐参数，请稍后重试或手动设置'}, 400
