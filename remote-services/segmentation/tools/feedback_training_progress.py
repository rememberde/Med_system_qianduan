"""True work counters; no time-based simulated percentage."""
import json
import math
import os
from pathlib import Path
import time
import uuid

_last_emit = 0.
_training_state = {}


def atomic_json(path, data):
    path = Path(path)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def event(phase, progress, message, **counts):
    return dict(phase=phase, progress=round(progress, 1), message=message,
                progress_updated_unix=time.time(), **counts)


def training_event(completed, total, steps_per_epoch):
    total = max(1, int(total)); completed = min(total, max(0, completed))
    steps_per_epoch = max(1, int(steps_per_epoch))
    epoch = min(math.ceil(total / steps_per_epoch), max(1, math.ceil(completed / steps_per_epoch)))
    epochs = math.ceil(total / steps_per_epoch)
    return event('training', 35 + 45 * completed / total,
                 f'正在训练：第 {epoch}/{epochs} 轮', completed_steps=completed,
                 total_steps=total, current_epoch=epoch, total_epochs=epochs)


def emit(data, force=False):
    global _last_emit
    path = os.environ.get('FEEDBACK_PROGRESS_FILE')
    if not path: return
    now = time.monotonic()
    if not force and now-_last_emit < 1: return
    try:
        atomic_json(path, data); _last_emit=now
    except OSError:
        # Progress reporting must not interrupt model optimisation.
        pass


def emit_training(completed, total):
    global _training_state
    if not os.environ.get('FEEDBACK_PROGRESS_FILE'): return
    _training_state = training_event(completed,total,int(os.environ.get('FEEDBACK_STEPS_PER_EPOCH','1')))
    emit(_training_state)


def emit_validation():
    if not _training_state: return
    data = dict(_training_state, phase='validating', message='正在检查本轮训练效果', progress_updated_unix=time.time())
    emit(data,force=True)


def read_event(path):
    try:
        data=json.loads(Path(path).read_text())
        return data if isinstance(data,dict) and data.get('phase') else {}
    except (OSError,ValueError):return {}


def update_timing(job, updates):
    updates=dict(updates)
    status=updates.get('status',job.get('status'))
    if status=='running' and not job.get('started_unix'):
        updates['started_unix']=time.time()
    started=job.get('started_unix',updates.get('started_unix'))
    if status in ('success','error','canceled'):
        updates['finished_unix']=job.get('finished_unix') or time.time()
    if started:
        ended=job.get('finished_unix',updates.get('finished_unix',time.time()))
        elapsed=max(0,int(ended-started))
        updates['elapsed_seconds']=elapsed
        updates['elapsed_text']=f'{elapsed//60} 分 {elapsed%60} 秒' if elapsed>=60 else f'{elapsed} 秒'
    if status=='running' and 'progress' in updates:
        updates['progress']=max(float(job.get('progress',0)),min(99.,float(updates['progress'])))
    if status in ('success','error','canceled'):
        updates['phase']={'success':'completed','error':'failed','canceled':'canceled'}[status]
    return updates


def yolo_callbacks(model, notify, stop_check):
    state={'batches':0,'last':0.,'phase':None,'progress':35.}
    def publish(data,force=False):
        now=time.monotonic()
        if force or now-state['last']>=1 or state['phase']!=data['phase']:
            data=dict(data,progress=max(state['progress'],data['progress']))
            state['progress']=data['progress']
            notify(**data);state['last']=now;state['phase']=data['phase']
    def epoch_start(trainer):
        stop_check();state['batches']=0
        batches=max(1,len(trainer.train_loader))
        data=training_event(trainer.epoch*batches,trainer.epochs*batches,batches)
        data.update(current_epoch=trainer.epoch+1,message=f'正在训练：第 {trainer.epoch+1}/{trainer.epochs} 轮')
        publish(data,True)
    def batch_end(trainer):
        stop_check();state['batches']+=1
        batches=max(1,len(trainer.train_loader))
        publish(training_event(trainer.epoch*batches+min(state['batches'],batches),trainer.epochs*batches,batches))
    def validation_start(_validator):
        publish(event('validating',0,'正在检查本轮训练效果'),True)
    model.add_callback('on_train_epoch_start',epoch_start)
    model.add_callback('on_train_batch_end',batch_end)
    model.add_callback('on_val_start',validation_start)
