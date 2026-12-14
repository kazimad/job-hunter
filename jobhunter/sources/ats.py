"""Company career boards on common applicant tracking systems (ATS), plus Oracle HCM and EPAM.

Each company is one entry in config.json → "companies":
  {"name": "Acme", "ats": "ashby", "slug": "acme"}
  {"name": "Ciklum", "ats": "oracle", "host": "ialmme.fa.ocs.oraclecloud.com", "site": "CX_1001",
   "public": "https://explore-jobs.ciklum.com/en/sites/ciklum-career"}
  {"name": "Jabra", "ats": "workday", "host": "gn.wd3.myworkdayjobs.com", "tenant": "gn", "site": "jabraCareers"}
  Workday boards of global companies can be narrowed with "facets" (Workday appliedFacets), e.g.
  {"name": "Accenture", ..., "facets": {"locationCountry": ["<country id>"]}}

All of these are public, documented-or-widely-used job feeds that the companies' own career pages read from.
make_source(company) -> (list_jobs, fetch_details)
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Callable, List, Tuple

from ..http import get_json, get_json_h, get_text, next_data, polite_pause
from ..models import Job, html_to_text
from ..salary import make_range

SEARCH_TERMS = ["android", "kotlin"]  # for ATSes with server-side search (Workday, Oracle, EPAM)


def infer_workplace(*texts: str) -> str:
    t = " ".join(x or "" for x in texts).lower()
    if re.search(r"\bhybrid|hybryd", t):
        return "hybrid"
    if re.search(r"\bremote\b|zdaln|fully remote|work from home|\bwfh\b|anywhere", t):
        return "remote"
    if re.search(r"on-?site|in office|stacjonarn|office-based", t):
        return "office"
    return ""


def _job(c: dict, ats: str, jid: str, **kw) -> Job:
    return Job(source=ats, external_id=f"{c.get('slug') or c.get('tenant') or c['name']}/{jid}",
               company=c["name"], **kw)


# ---------------- Ashby: https://api.ashbyhq.com/posting-api/job-board/<slug> ----------------
def _ashby(c: dict):
    def list_jobs() -> List[Job]:
        d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{c['slug']}?includeCompensation=true")
        out = []
        for j in d.get("jobs") or []:
            if j.get("isListed") is False:
                continue
            wt = str(j.get("workplaceType") or "").lower()
            workplace = "remote" if j.get("isRemote") or wt == "remote" else "hybrid" if wt == "hybrid" else "office" if wt == "onsite" else ""
            locs = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
            comp = j.get("compensation") or {}
            ranges = []
            for tier in comp.get("compensationTiers") or []:
                for comp_part in tier.get("components") or []:
                    if comp_part.get("compensationType") == "Salary":
                        r = make_range(comp_part.get("minValue"), comp_part.get("maxValue"), comp_part.get("currencyCode"),
                                       {"1 YEAR": "year", "1 MONTH": "month", "1 HOUR": "hour"}.get(comp_part.get("interval"), "year"),
                                       "unknown")
                        if r:
                            ranges.append(r)
            out.append(_job(c, "ashby", j["id"], title=j.get("title", ""), url=j.get("jobUrl", ""),
                            workplace=workplace, location=", ".join(x for x in locs if x),
                            salary=comp.get("compensationTierSummary") or "", salary_ranges=ranges,
                            description=html_to_text(j.get("descriptionHtml")), apply_url=j.get("applyUrl") or j.get("jobUrl", ""),
                            published_at=j.get("publishedAt", ""), details_loaded=True))
        return out
    return list_jobs, lambda job: job


# ---------------- Greenhouse: boards-api.greenhouse.io/v1/boards/<slug>/jobs ----------------
def _greenhouse(c: dict):
    base = f"https://boards-api.greenhouse.io/v1/boards/{c['slug']}/jobs"

    def list_jobs() -> List[Job]:
        out = []
        for j in get_json(base).get("jobs") or []:
            loc = (j.get("location") or {}).get("name", "")
            out.append(_job(c, "greenhouse", str(j["id"]), title=j.get("title", ""), url=j.get("absolute_url", ""),
                            workplace=infer_workplace(loc, j.get("title", "")), location=loc,
                            published_at=j.get("updated_at", "")))
        return out

    def fetch_details(job: Job) -> Job:
        d = get_json(f"{base}/{job.external_id.split('/', 1)[1]}")
        job.description = html_to_text(html.unescape(d.get("content") or ""))
        job.workplace = job.workplace or infer_workplace(job.location, job.description[:1500])
        job.apply_url, job.details_loaded = job.url, True
        return job
    return list_jobs, fetch_details


# ---------------- Lever: api(.eu).lever.co/v0/postings/<slug>?mode=json ----------------
def _lever(c: dict):
    host = "api.eu.lever.co" if c.get("region") == "eu" else "api.lever.co"

    def list_jobs() -> List[Job]:
        out = []
        for j in get_json(f"https://{host}/v0/postings/{c['slug']}?mode=json"):
            cat = j.get("categories") or {}
            wt = str(j.get("workplaceType") or "").lower()
            workplace = {"remote": "remote", "hybrid": "hybrid", "onsite": "office"}.get(wt) or infer_workplace(cat.get("location", ""))
            sr = j.get("salaryRange") or {}
            ranges = [r for r in [make_range(sr.get("min"), sr.get("max"), sr.get("currency"),
                                             {"per-year-salary": "year", "per-month-salary": "month", "per-hour-wage": "hour",
                                              "per-day-wage": "day"}.get(sr.get("interval"), "year"), cat.get("commitment", ""))] if r]
            lists = "\n\n".join(f"{l.get('text', '')}\n{html_to_text(l.get('content'))}" for l in j.get("lists") or [])
            out.append(_job(c, "lever", j["id"], title=j.get("text", ""), url=j.get("hostedUrl", ""),
                            workplace=workplace, location=", ".join(cat.get("allLocations") or [cat.get("location", "")]),
                            salary_ranges=ranges, description=f"{j.get('descriptionPlain', '')}\n\n{lists}\n\n{j.get('additionalPlain', '')}".strip(),
                            apply_url=j.get("applyUrl") or j.get("hostedUrl", ""), details_loaded=True))
        return out
    return list_jobs, lambda job: job


# ---------------- Recruitee: <slug>.recruitee.com/api/offers/ ----------------
def _recruitee(c: dict):
    def list_jobs() -> List[Job]:
        out = []
        for o in get_json(f"https://{c['slug']}.recruitee.com/api/offers/").get("offers") or []:
            workplace = "remote" if o.get("remote") and not o.get("hybrid") else "hybrid" if o.get("hybrid") else "office" if o.get("on_site") else ""
            sal = o.get("salary") or {}
            # employment_type_code says "permanent" even for hourly B2B rates, so the contract type is left unknown
            ranges = [r for r in [make_range(sal.get("min"), sal.get("max"), sal.get("currency"), sal.get("period") or "month", "")] if r]
            out.append(_job(c, "recruitee", str(o["id"]), title=o.get("title", ""), url=o.get("careers_url", ""),
                            workplace=workplace, location=o.get("location") or o.get("country") or "",
                            salary_ranges=ranges,
                            description=html_to_text(f"{o.get('description', '')}\n{o.get('requirements', '')}"),
                            apply_url=o.get("careers_apply_url") or o.get("careers_url", ""),
                            published_at=o.get("published_at", ""), details_loaded=True))
        return out
    return list_jobs, lambda job: job


# ---------------- SmartRecruiters: api.smartrecruiters.com/v1/companies/<slug>/postings ----------------
def _smartrecruiters(c: dict):
    base = f"https://api.smartrecruiters.com/v1/companies/{c['slug']}/postings"

    def list_jobs() -> List[Job]:
        out, offset = [], 0
        while offset < 2000:
            d = get_json(f"{base}?limit=100&offset={offset}")
            for j in d.get("content") or []:
                loc = j.get("location") or {}
                workplace = "remote" if loc.get("remote") else "hybrid" if loc.get("hybrid") else ""
                out.append(_job(c, "smartrecruiters", j["id"], title=j.get("name", ""),
                                url=f"https://jobs.smartrecruiters.com/{c['slug']}/{j['id']}",
                                workplace=workplace, location=", ".join(x for x in [loc.get("city"), loc.get("country", "").upper()] if x),
                                seniority=((j.get("experienceLevel") or {}).get("label") or "").lower(),
                                published_at=j.get("releasedDate", "")))
            offset += 100
            if offset >= (d.get("totalFound") or 0):
                break
            polite_pause()
        return out

    def fetch_details(job: Job) -> Job:
        d = get_json(f"{base}/{job.external_id.split('/', 1)[1]}")
        sec = ((d.get("jobAd") or {}).get("sections")) or {}
        job.description = "\n\n".join(html_to_text((sec.get(k) or {}).get("text")) for k in
                                      ("companyDescription", "jobDescription", "qualifications", "additionalInformation") if sec.get(k))
        if not job.workplace:
            job.workplace = infer_workplace(job.description[:2000]) or "office"
        job.apply_url, job.details_loaded = d.get("applyUrl") or job.url, True
        return job
    return list_jobs, fetch_details


# ---------------- Workable: apply.workable.com/api/v3/accounts/<slug>/jobs ----------------
def _workable(c: dict):
    def list_jobs() -> List[Job]:
        out, token = [], None
        for _ in range(20):
            body = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
            if token:
                body["token"] = token
            d = get_json(f"https://apply.workable.com/api/v3/accounts/{c['slug']}/jobs", method="POST", body=body)
            for j in d.get("results") or []:
                loc = j.get("location") or {}
                wp = str(j.get("workplace") or "").lower()
                out.append(_job(c, "workable", j["shortcode"], title=j.get("title", ""),
                                url=f"https://apply.workable.com/{c['slug']}/j/{j['shortcode']}/",
                                workplace="remote" if wp == "remote" or (j.get("remote") and wp != "hybrid") else "hybrid" if wp == "hybrid" else "office",
                                location=", ".join(x for x in [loc.get("city"), loc.get("country")] if x),
                                published_at=j.get("published", "")))
            token = d.get("nextPage")
            if not token:
                break
            polite_pause()
        return out

    def fetch_details(job: Job) -> Job:
        d = get_json(f"https://apply.workable.com/api/v2/accounts/{c['slug']}/jobs/{job.external_id.split('/', 1)[1]}")
        job.description = html_to_text(f"{d.get('description', '')}\n{d.get('requirements', '')}\n{d.get('benefits', '')}")
        job.apply_url, job.details_loaded = job.url, True
        return job
    return list_jobs, fetch_details


# ---------------- Traffit: <slug>.traffit.com/public/job_posts/published ----------------
def _traffit(c: dict):
    def list_jobs() -> List[Job]:
        out = []
        for page in range(1, 20):
            d = get_json_h(f"https://{c['slug']}.traffit.com/public/job_posts/published",
                           {"X-Request-Page-Size": "50", "X-Request-Current-Page": str(page)})
            for j in d:
                ad = j.get("advert") or {}
                values = {v.get("field_id"): v.get("value") for v in ad.get("values") or []}
                text = "\n\n".join(html_to_text(str(v)) for k, v in values.items() if k != "geolocation" and v)
                locs = ad.get("locations") or []
                out.append(_job(c, "traffit", str(j["id"]), title=ad.get("name", ""), url=j.get("url", ""),
                                workplace=infer_workplace(text[-1500:], text[:600]),
                                location=", ".join(l.get("locality", "") for l in locs if l.get("locality")),
                                description=text, apply_url=j.get("url", ""),
                                published_at=j.get("valid_start", ""), details_loaded=True))
            if len(d) < 50:
                break
            polite_pause()
        return out
    return list_jobs, lambda job: job


# ---------------- Personio: <slug>.jobs.personio.de/xml ----------------
def _personio(c: dict):
    def list_jobs() -> List[Job]:
        root = ET.fromstring(get_text(f"https://{c['slug']}.jobs.personio.de/xml?language=en"))
        out = []
        for p in root.iter("position"):
            jid = p.findtext("id") or ""
            desc = "\n\n".join(f"{d.findtext('name') or ''}\n{html_to_text(d.findtext('value'))}" for d in p.iter("jobDescription"))
            office = p.findtext("office") or ""
            out.append(_job(c, "personio", jid, title=p.findtext("name") or "",
                            url=f"https://{c['slug']}.jobs.personio.de/job/{jid}",
                            workplace=infer_workplace(office, p.findtext("name") or "", desc[:1500]), location=office,
                            seniority=(p.findtext("seniority") or "").lower(), description=desc,
                            apply_url=f"https://{c['slug']}.jobs.personio.de/job/{jid}", details_loaded=True))
        return out
    return list_jobs, lambda job: job


# ---------------- Workday: <host>/wday/cxs/<tenant>/<site>/jobs ----------------
def _workday(c: dict):
    base = f"https://{c['host']}/wday/cxs/{c['tenant']}/{c['site']}"

    def list_jobs() -> List[Job]:
        out = {}
        for term in c.get("search", SEARCH_TERMS):
            d = get_json(f"{base}/jobs", method="POST",
                         body={"appliedFacets": c.get("facets", {}), "limit": 20, "offset": 0, "searchText": term})
            for j in d.get("jobPostings") or []:
                path = j.get("externalPath", "")
                out[path] = _job(c, "workday", path.rsplit("/", 1)[-1], title=j.get("title", ""),
                                 url=f"https://{c['host']}/en-US/{c['site']}{path}",
                                 workplace=infer_workplace(j.get("remoteType", ""), j.get("locationsText", "")),
                                 location=j.get("locationsText", ""))
            polite_pause()
        return list(out.values())

    def fetch_details(job: Job) -> Job:
        path = job.url.split(f"/{c['site']}", 1)[1]
        info = (get_json(f"{base}{path}") or {}).get("jobPostingInfo") or {}
        job.description = html_to_text(info.get("jobDescription"))
        job.workplace = infer_workplace(info.get("remoteType", "")) or job.workplace or infer_workplace(job.description[:2000])
        job.location = info.get("location") or job.location
        job.apply_url, job.details_loaded = info.get("externalUrl") or job.url, True
        return job
    return list_jobs, fetch_details


# ---------------- Oracle HCM Candidate Experience (Ciklum) ----------------
def _oracle(c: dict):
    api = f"https://{c['host']}/hcmRestApi/resources/latest"

    def list_jobs() -> List[Job]:
        out = {}
        for term in c.get("search", SEARCH_TERMS):
            finder = f"findReqs;siteNumber={c['site']},keyword={term},limit=100,sortBy=POSTING_DATES_DESC"
            d = get_json(f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                         f"&finder={urllib.parse.quote(finder, safe='=;,')}")
            for item in d.get("items") or []:
                for r in item.get("requisitionList") or []:
                    wt = str(r.get("WorkplaceTypeCode") or r.get("WorkplaceType") or "").lower()
                    workplace = "remote" if "remote" in wt else "hybrid" if "hybrid" in wt else "office" if wt else ""
                    locs = [r.get("PrimaryLocation", "")] + [s.get("Name", "") for s in r.get("secondaryLocations") or []]
                    out[r["Id"]] = _job(c, "oracle", r["Id"], title=r.get("Title", ""),
                                        url=f"{c['public']}/job/{r['Id']}", workplace=workplace,
                                        location=", ".join(x for x in locs if x), published_at=r.get("PostedDate", ""))
            polite_pause()
        return list(out.values())

    def fetch_details(job: Job) -> Job:
        jid = job.external_id.split("/", 1)[1]
        finder = f'ById;Id="{jid}",siteNumber={c["site"]}'
        d = get_json(f"{api}/recruitingCEJobRequisitionDetails?onlyData=true&expand=all&finder={urllib.parse.quote(finder, safe='=;,')}")
        it = (d.get("items") or [{}])[0]
        job.description = "\n\n".join(html_to_text(it.get(k)) for k in
                                      ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr",
                                       "CorporateDescriptionStr") if it.get(k))
        job.apply_url, job.details_loaded = job.url, True
        return job
    return list_jobs, fetch_details


# ---------------- EPAM: careers.epam.com/api/jobs/v2/search/careers?q=android ----------------
def _epam(c: dict):
    def list_jobs() -> List[Job]:
        out = {}
        for term in c.get("search", SEARCH_TERMS):
            d = (get_json(f"https://careers.epam.com/api/jobs/v2/search/careers?lang=en&size=100&q={term}") or {}).get("data") or {}
            for j in d.get("jobs") or []:
                if j.get("is_expired") or j.get("is_hidden"):
                    continue
                vt = str(j.get("vacancy_type") or "").lower()
                countries = [x.get("name", "") for x in j.get("country") or [] if isinstance(x, dict)]
                url = "https://careers.epam.com" + ((j.get("seo") or {}).get("url") or "")
                out[j["uid"]] = _job(c, "epam", j["uid"], title=j.get("name", ""), url=url,
                                     workplace="remote" if "remote" in vt else "hybrid" if "hybrid" in vt else "office",
                                     location=", ".join(countries), seniority=str(j.get("seniority") or "").lower(),
                                     skills=j.get("skills") or [], description=html_to_text(j.get("description")),
                                     apply_url=url, published_at=j.get("created_at", ""), details_loaded=True)
            polite_pause()
        return list(out.values())
    return list_jobs, lambda job: job


# ---------------- SAP SuccessFactors career sites (EY): <host>/<site>/search/?q=android ----------------
def _successfactors(c: dict):
    base = c["base"].rstrip("/")            # e.g. https://careers.ey.com
    site = c["site"]                        # e.g. ey

    def list_jobs() -> List[Job]:
        out = {}
        for term in c.get("search", SEARCH_TERMS):
            start = 0
            while start < 200:
                page = get_text(f"{base}/{site}/search/?q={urllib.parse.quote(term)}&startrow={start}")
                rows = re.findall(r'<tr class="data-row">(.*?)</tr>', page, re.S)
                for r in rows:
                    m = re.search(r'<a[^>]*class="jobTitle-link"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', r, re.S)
                    if not m:
                        continue
                    href, title = m.group(1), html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
                    jid = href.rstrip("/").rsplit("/", 1)[-1]
                    loc = re.search(r'class="colLocation[^"]*"[^>]*>(.*?)</td>', r, re.S)
                    loc = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", loc.group(1) if loc else ""))).strip()
                    out[jid] = _job(c, "successfactors", jid, title=title, url=base + href, location=loc,
                                    workplace=infer_workplace(title, loc))
                if len(rows) < 25:
                    break
                start += 25
                polite_pause()
            polite_pause()
        return list(out.values())

    def fetch_details(job: Job) -> Job:
        page = get_text(job.url)
        m = re.search(r'class="jobdescription"[^>]*>(.*?)</span>\s*(?:</div>|<p class="jobfooter)', page, re.S) \
            or re.search(r'class="jobdescription"[^>]*>(.*)', page, re.S)
        job.description = html_to_text(m.group(1)) if m else ""
        d = re.search(r'itemprop="datePosted"[^>]*content="([^"]+)"', page)
        job.published_at = d.group(1) if d else job.published_at
        job.workplace = job.workplace or infer_workplace(job.title, job.location, job.description)
        job.apply_url, job.details_loaded = job.url, True
        return job
    return list_jobs, fetch_details


# ---------------- AgileEngine: own WordPress careers site, schema.org JobPosting on each vacancy page ----------------
def _agileengine(c: dict):
    def list_jobs() -> List[Job]:
        page = get_text("https://join.agileengine.com/open-positions/")
        out = {}
        for url, title in re.findall(r'<h3 class="job-title">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
            title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
            jid = url.rstrip("/").rsplit("/", 1)[-1]
            out[jid] = _job(c, "agileengine", jid, title=title, url=url)
        return list(out.values())

    def fetch_details(job: Job) -> Job:
        page = get_text(job.url)
        for block in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S):
            try:
                d = json.loads(block, strict=False)
            except ValueError:
                continue
            if d.get("@type") != "JobPosting":
                continue
            countries = d.get("applicantLocationRequirements") or []
            countries = countries if isinstance(countries, list) else [countries]
            job.location = ", ".join(x.get("name", "") for x in countries if x.get("name"))
            job.description = html_to_text(d.get("description"))
            job.skills = [s for s in d.get("skills") or [] if isinstance(s, str)]
            job.published_at = d.get("datePosted", "")
            job.workplace = "remote" if d.get("jobLocationType") == "TELECOMMUTE" else infer_workplace(job.description)
            job.apply_url, job.details_loaded = job.url, True
            return job
        raise RuntimeError(f"AgileEngine: no JobPosting data on {job.url}")
    return list_jobs, fetch_details


# ---------------- Vinted: Next.js careers site, Greenhouse EU jobs are embedded in __NEXT_DATA__ of /jobs ----------------
def _vinted(c: dict):
    def list_jobs() -> List[Job]:
        pp = next_data(get_text(c.get("url") or "https://careers.vinted.com/jobs"))
        out = {}
        for board in ((pp.get("jobs") or {}).get("dataMap") or {}).values():
            for j in board.get("jobs") or []:
                jid = str(j["id"])
                offices = [o.get("location") or o.get("name") or "" for o in j.get("offices") or []]
                loc = "; ".join(dict.fromkeys(x for x in offices if x)) or ", ".join(
                    x for x in [(j.get("city") or {}).get("name"), (j.get("country") or {}).get("name")] if x)
                desc = html_to_text(html.unescape(j.get("content") or ""))
                out[jid] = _job(c, "vinted", jid, title=j.get("title", ""), url=j.get("absolute_url", ""),
                                location=loc, workplace="hybrid" if re.search(r"\bhybrid|hybryd", desc, re.I) else infer_workplace(j.get("title", ""), loc),
                                description=desc, apply_url=j.get("absolute_url", ""),
                                published_at=j.get("first_published") or j.get("updated_at") or "", details_loaded=True)
        if not out:
            raise RuntimeError("Vinted: no jobs in __NEXT_DATA__ (site layout changed?)")
        return list(out.values())
    return list_jobs, lambda job: job


# ---------------- Allegro: jobs.allegro.eu WordPress JSON (/wp-json/api/v1/offer?page=N) + SAP SuccessFactors job pages ----------------
def _allegro(c: dict):
    def list_jobs() -> List[Job]:
        out, page, pages = {}, 1, 1
        while page <= pages and page <= 40:
            d = get_json(f"https://jobs.allegro.eu/wp-json/api/v1/offer?page={page}")
            pages = int(d.get("max_pages") or 1)
            for o in d.get("offers") or []:
                jid = str(o["id"])
                out[jid] = _job(c, "allegro", jid, title=html.unescape(o.get("name", "")), url=o.get("url", ""),
                                location=o.get("location") or "", apply_url=o.get("url", ""))
            page += 1
            polite_pause()
        return list(out.values())

    def fetch_details(job: Job) -> Job:
        page = get_text(job.url)
        m = re.search(r'itemprop="description"[^>]*>(.*)', page, re.S)
        body = m.group(1) if m else ""
        cut = re.search(r'<div class="joblayouttoken|<div class="jobFooter|</main>', body)
        job.description = html_to_text(body[:cut.start()] if cut else body[:60000])
        if not job.description:
            raise RuntimeError(f"Allegro: no description on {job.url}")
        loc = re.search(r'class="jobGeoLocation">\s*(.*?)\s*</span>', page, re.S)
        job.location = html.unescape(re.sub(r"\s+", " ", loc.group(1))).strip() if loc else job.location
        a = re.search(r'class="[^"]*dialogApplyBtn[^"]*"[^>]*href="([^"]+)"', page)
        job.apply_url = urllib.parse.urljoin(job.url, html.unescape(a.group(1))) if a else job.url
        job.workplace = "hybrid" if re.search(r"\bhybrid|hybryd", job.description, re.I) \
            else infer_workplace(job.title, job.location, job.description[:1500])
        job.details_loaded = True
        return job
    return list_jobs, fetch_details


# ---------------- Booksy: careers.booksy.com (Chatter ATS feed over Workable) /api/jobs ----------------
def _booksy(c: dict):
    def list_jobs() -> List[Job]:
        out, page = {}, 1
        while page <= 20:
            d = get_json_h(f"https://careers.booksy.com/api/jobs?page={page}",
                           {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
            for j in d.get("jobs") or []:
                jid = str(j["id"])
                loc = j.get("formatted_address") or j.get("location_country") or ""
                countries = j.get("custom_label_1") or ""
                remote = str(j.get("location_telecommuting")) == "1" or str(j.get("contract_type", "")).lower() == "remote"
                out[jid] = _job(c, "booksy", jid, title=j.get("job_title", ""), url=j.get("job_url", ""),
                                location=countries or loc,
                                workplace="remote" if remote else infer_workplace(j.get("job_title", ""), loc),
                                description=html_to_text(j.get("description_html")),
                                apply_url=j.get("application_url") or j.get("job_url", ""),
                                published_at=j.get("ats_created_timestamp_utc") or j.get("first_seen_timestamp") or "",
                                details_loaded=True)
            if page >= int(d.get("results_pages") or 1):
                break
            page += 1
            polite_pause()
        return list(out.values())
    return list_jobs, lambda job: job


ADAPTERS = {
    "agileengine": _agileengine, "vinted": _vinted, "allegro": _allegro, "booksy": _booksy, "ashby": _ashby, "greenhouse": _greenhouse, "lever": _lever, "recruitee": _recruitee,
    "smartrecruiters": _smartrecruiters, "workable": _workable, "traffit": _traffit,
    "personio": _personio, "workday": _workday, "oracle": _oracle, "epam": _epam, "successfactors": _successfactors,
}


def make_source(company: dict) -> Tuple[Callable, Callable]:
    return ADAPTERS[company["ats"]](company)
