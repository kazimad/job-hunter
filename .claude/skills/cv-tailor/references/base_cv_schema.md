# base_cv.json / content.json schema

`base_cv.json` (path in `candidate.json` → `base_cv_json`) holds the candidate's untailored CV.
The skill copies it to `./content.json`, tailors it, adds `keywords` and `cover_letter`, and passes it to
`scripts/build_cv.py`. Both files use the same schema.

Text fields support `**bold**` segments (rendered bold; stripped for the ATS check). No other markup.

| Key | Type | Required | Meaning |
|---|---|---|---|
| `file_title` | string | yes | Target role used in the file names: `CV-<file_title>-<file_suffix>.docx`. A `/` is allowed (e.g. `"Warehouse/Logistics Coordinator"`). |
| `name` | string | yes | Full name, printed as the document title. |
| `headline` | string | no | One line under the name: target title + 3-4 top keywords separated by ` \| ` (max ~95 chars). |
| `contact_lines` | list of `{"left", "right"}` | yes | Contact rows; `right` is right-aligned on the same line. Typically 2 rows: location + email, work mode/authorization + phone; LinkedIn may go in a third row. |
| `summary` | string | yes | 3-4 sentence professional summary. |
| `skills` | list of strings | yes | One bullet per group, each starting with a bold label: `"**Label:** item, item, ..."`. Usually 3-5 groups; the last one is often `**Languages:**`. |
| `experience` | list of objects | yes | Most recent first. Each: `title`, `company`, `dates` (string, e.g. `"March 2021 - Present"`), optional `location`, `bullets` (list of strings). |
| `education` | list of strings | no | Degrees, vocational training, certifications, licences - one per bullet. |
| `extra_sections` | list of `{"title", "items"}` | no | Optional extra bulleted sections (e.g. `"VOLUNTEERING"`, `"PUBLICATIONS"`), printed after education. |
| `section_titles` | object | no | Overrides for headings: `summary`, `skills`, `experience`, `education`. Defaults: `SUMMARY`, `SKILLS`, `RELEVANT EXPERIENCE`, `EDUCATION & CERTIFICATIONS`. Use the CV language. |
| `page_size` | `"A4"` \| `"Letter"` | no | Default `A4`; use `Letter` for US/Canada. Ignored when a user template is used. |
| `font` | string | no | Default `Calibri`. |
| `keywords` | list of strings | no | Vacancy keywords for the ATS coverage report (empty in the base file; filled by the skill). |
| `cover_letter` | object | no | Added by the skill: `company`, `position`, `greeting`, `paragraphs` (list), `closing`, optional `date` (pre-formatted, e.g. for a non-English letter). |

## Example (fictional person)

```json
{
  "file_title": "Logistics Coordinator",
  "name": "Anna Becker",
  "headline": "",
  "contact_lines": [
    {"left": "**Location:** Hamburg, Germany", "right": "**Email:** anna.becker@example.com"},
    {"left": "**EU citizen | Open to on-site or hybrid roles**", "right": "**Phone:** +49 151 0000 0000"},
    {"left": "**LinkedIn:** linkedin.com/in/anna-becker-example", "right": ""}
  ],
  "summary": "Logistics Coordinator with 7 years of experience in inbound and outbound freight planning for retail and FMCG distribution centres. Coordinates carriers, customs brokers and warehouse teams to keep deliveries on time and costs under control, using SAP and Excel-based reporting.",
  "skills": [
    "**Logistics:** Transport Planning, Carrier Management, Freight Cost Control, Incoterms 2020, Customs Documentation, Route Optimization, Inventory Control, KPI Reporting",
    "**Tools:** SAP MM/WM, Microsoft Excel (Pivot Tables, VLOOKUP), Transport Management System (TMS), Microsoft Teams",
    "**Soft skills:** Stakeholder Communication, Problem Solving, Supplier Negotiation, Team Coordination",
    "**Languages:** German (Native), English (C1), Polish (B1)"
  ],
  "experience": [
    {
      "title": "Logistics Coordinator", "company": "Nordhafen Distribution GmbH", "location": "Hamburg",
      "dates": "April 2021 - Present",
      "bullets": [
        "Plan 120+ weekly inbound and outbound shipments across road and sea freight for a 30,000 m2 retail distribution centre.",
        "Cut average freight cost per pallet by 8% by renegotiating rates with 6 regional carriers and consolidating partial loads.",
        "Prepare customs and export documentation for non-EU shipments under Incoterms 2020 with zero customs holds in 2023."
      ]
    },
    {
      "title": "Warehouse Operations Assistant", "company": "FrischWare AG", "location": "Bremen",
      "dates": "September 2017 - March 2021",
      "bullets": [
        "Maintained stock records in SAP WM for 4,000+ SKUs, keeping inventory accuracy above 99%.",
        "Built weekly KPI reports in Excel (on-time delivery, picking errors) used by the site manager."
      ]
    }
  ],
  "education": [
    "Kauffrau fuer Spedition und Logistikdienstleistung (vocational qualification), IHK Hamburg",
    "Bachelor of Arts in Business Administration, Hamburg University of Applied Sciences (example)",
    "Forklift Operator Licence"
  ],
  "keywords": []
}
```

## Rules for a base file

- Facts only: employers, titles, dates, degrees, licences, language levels and numbers must come from the candidate's real CV.
- Bullets start with an action verb and, where the source has them, include numbers.
- Keep it complete rather than short - the skill trims per vacancy. Include every skill/tool the candidate really has.
