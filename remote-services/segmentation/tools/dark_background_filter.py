"""Display/result postprocess; never infer background from a W/L-transformed image."""
import re
import cv2
import numpy as np
import requests

RULE={'pixel_threshold':25,'dark_fraction':0.98,'blue_mean_max':15.0}

def as_bool(value, default=True):
    if value is None:return default
    if isinstance(value,bool):return value
    if isinstance(value,(int,float)):return bool(value)
    text=str(value).strip().lower()
    if text in ('false','0','no','off'):return False
    if text in ('true','1','yes','on'):return True
    raise ValueError('Invalid dark-background filter boolean')

def resolve_reference(image,payload,form,crop_url,default_enabled=True):
    enabled=as_bool(form.get('darkBackgroundFilter',payload.get('darkBackgroundFilter')),default_enabled)
    info={'enabled':enabled,'applied':False,'rule':dict(RULE),'source':'none'}
    if not enabled:
        info['skip_reason']='disabled';return None,info
    filtered=as_bool(payload.get('dark_filter_input_filtered',payload.get('filter_enable')),False)
    if not filtered:
        info['source']='original_input';return image,info
    descriptor=payload.get('dark_filter_original') or {}
    ufs=descriptor.get('ufs','');region=descriptor.get('region')
    if not re.fullmatch(r'[a-fA-F0-9]{24,32}',str(ufs)) or not isinstance(region,dict):
        info['skip_reason']='missing_original_reference';return None,info
    region={k:v for k,v in region.items() if k in ('level','start_x','start_y','width','height','polygon','polygon_type')}
    region['filter_enable']=False
    try:
        response=requests.post(crop_url.rstrip('/')+'/'+ufs+'/crop_region',json=region,timeout=(5,120))
        response.raise_for_status()
        reference=cv2.imdecode(np.frombuffer(response.content,np.uint8),cv2.IMREAD_COLOR)
        if reference is None or reference.shape!=image.shape:
            info['skip_reason']='original_reference_shape_mismatch';return None,info
    except (requests.RequestException,ValueError,cv2.error):
        info['skip_reason']='original_reference_unavailable';return None,info
    info['source']='unfiltered_region_crop';return reference,info

def filter_candidates(candidates,reference,info):
    stats=dict(info,before_count=len(candidates),after_count=len(candidates),filtered_count=0)
    if reference is None:return candidates,[],stats
    kept=[];rejected=[]
    for index,candidate in enumerate(candidates):
        if candidate.get('class_id',0)!=0:
            kept.append(candidate);continue
        x1,y1,x2,y2=map(int,candidate['mask_box'])
        mask=np.asarray(candidate['mask'],dtype=bool)
        if x1<0 or y1<0 or x2>reference.shape[1] or y2>reference.shape[0] or mask.shape!=(y2-y1,x2-x1):
            # An uncertain reference must not delete a prediction.
            kept.append(candidate);continue
        pixels=reference[y1:y2,x1:x2][mask]
        if not len(pixels):kept.append(candidate);continue
        fraction=float((pixels.max(axis=1)<=RULE['pixel_threshold']).mean())
        blue_mean=float(pixels[:,0].mean())
        if fraction>=RULE['dark_fraction'] and blue_mean<=RULE['blue_mean_max']:
            rejected.append({'candidate':candidate,'index':index,'black_fraction':fraction,
                'blue_mean':blue_mean,'mask_pixels':int(len(pixels)),
                'reason':'mostly_black_and_weak_blue_signal'})
        else:kept.append(candidate)
    stats.update(applied=True,after_count=len(kept),filtered_count=len(rejected))
    return kept,rejected,stats
