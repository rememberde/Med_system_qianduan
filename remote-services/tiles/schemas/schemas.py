from pydantic import BaseModel, conlist
from typing import Optional

int_pt = conlist(int, min_length=2, max_length=2)

class RegionRequest(BaseModel):
    level: int
    start_x: int
    start_y: int
    width: int
    height: int
    polygon: list[int_pt] 
    # Filter parameters
    filter_enable: bool = False
    filter_window: Optional[int] = None
    filter_level: Optional[int] = None
    filter_red: Optional[int] = 100
    filter_green: Optional[int] = 100
    filter_blue: Optional[int] = 100
    cellMode: Optional[str] = None
    cellAssignmentMode: Optional[str] = None
    segmentationConfidence: Optional[float] = None
    segmentation_confidence: Optional[float] = None
    cellSegmentationConfidence: Optional[float] = None
    cell_segmentation_confidence: Optional[float] = None
    fluorescenceConfidence: Optional[float] = None
    fluorescence_confidence: Optional[float] = None
    fluorescenceScoreThreshold: Optional[float] = None
    fluorescence_score_threshold: Optional[float] = None
    

    class Config:
        extra = "allow"
