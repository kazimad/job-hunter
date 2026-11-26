from __future__ import annotations

from typing import Dict

from . import bulldogjob, djinni, justjoin, nofluffjobs, remoteok, remotive, solidjobs, weworkremotely

# name -> (list_jobs, fetch_details)
# pracuj.pl and theprotocol.it are not here: both sit behind a Cloudflare bot challenge,
# and the project does not try to get around bot protection.
SOURCES: Dict[str, tuple] = {
    "justjoin": (justjoin.list_jobs, justjoin.fetch_details),
    "nofluffjobs": (nofluffjobs.list_jobs, nofluffjobs.fetch_details),
    "solidjobs": (solidjobs.list_jobs, solidjobs.fetch_details),
    "bulldogjob": (bulldogjob.list_jobs, bulldogjob.fetch_details),
    "djinni": (djinni.list_jobs, djinni.fetch_details),
    "remoteok": (remoteok.list_jobs, remoteok.fetch_details),
    "remotive": (remotive.list_jobs, remotive.fetch_details),
    "weworkremotely": (weworkremotely.list_jobs, weworkremotely.fetch_details),
}
