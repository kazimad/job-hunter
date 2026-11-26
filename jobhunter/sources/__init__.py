from __future__ import annotations

from typing import Callable, Dict, List

from ..models import Job
from . import justjoin, nofluffjobs

# name -> (list_jobs, fetch_details)
SOURCES: Dict[str, tuple] = {
    "justjoin": (justjoin.list_jobs, justjoin.fetch_details),
    "nofluffjobs": (nofluffjobs.list_jobs, nofluffjobs.fetch_details),
}
