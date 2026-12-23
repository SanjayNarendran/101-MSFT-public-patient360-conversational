"""Every publisher the change watch follows (research of 14 December 2026, change-feeds.md Part A).

Sources whose robots.txt or terms forbid polling carry method 'email' and polling_allowed=False: they are followed by
an email subscription and never fetched. `trust_validators` marks publishers whose ETag/Last-Modified reflect content
(conditional requests); page headers on cms.gov, AMA and eCQI only show generation time and are never trusted.
`llm_allowed` is False where a licence or the site's content signals keep page text out of a model; those items are
stored as metadata and hashes and go to a person.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

DAY, WEEK, SIX_HOURS, HOUR = 1440, 10080, 360, 60

FR_TERMS = ['coding', 'maternity', 'obstetric', '"ICD-10"', 'DRG', '"physician fee schedule"', 'outpatient',
            '"Medicare Advantage"']


@dataclass(frozen=True)
class Source:
    source_id: str
    name: str
    family: str
    method: str
    url: str | None
    cadence_minutes: int
    parser: str
    polling_allowed: bool = True
    trust_validators: bool = False
    crawl_delay: float | None = None
    timeout: float | None = None
    llm_allowed: bool = True
    full_text: bool = False    # reads the publisher's full document, so its quotes outrank a listing's
    note: str = ""
    config: dict = field(default_factory=dict, hash=False, compare=False)

    def cadence_for(self, now: dt.datetime) -> int:
        """Minutes to the next check; rule seasons can shorten it on weekdays."""
        months = self.config.get("season_months")
        if months and now.month in months and now.weekday() < 5:
            return int(self.config.get("season_cadence", self.cadence_minutes))
        return self.cadence_minutes

    def row(self) -> dict:
        return {"source_id": self.source_id, "name": self.name, "family": self.family, "method": self.method,
                "url": self.url, "cadence_minutes": self.cadence_minutes, "polling_allowed": self.polling_allowed}


CMS_SITEMAP = "https://www.cms.gov/sitemap.xml"

SOURCES: list[Source] = [
    # --- federal rules ------------------------------------------------------------------------------------------------
    Source("fr-documents", "Federal Register: CMS final and proposed rules", "federal", "api",
           "https://www.federalregister.gov/api/v1/documents.json", SIX_HOURS, "federal_register",
           timeout=60,
           note="JSON with effective and comment dates; checked hourly on weekdays in April, May, July, August and "
                "November.",
           config={"terms": FR_TERMS, "lookback_days": 400, "season_months": [4, 5, 7, 8, 11],
                   "season_cadence": HOUR}),
    Source("fr-public-inspection", "Federal Register public inspection (filed before publication)", "federal",
           "api", "https://www.federalregister.gov/api/v1/public-inspection-documents/current.json", HOUR,
           "public_inspection", note="Filings appear about 8:45 a.m. Eastern the day before publication."),
    Source("fr-opps-rule-text", "Federal Register: OPPS final rule full text", "federal", "api",
           "https://www.federalregister.gov/api/v1/documents.json", DAY, "opps_rule_text", timeout=60,
           full_text=True,
           note="Reads each new OPPS/ASC final rule once (its raw text, or the reference build's identical copy) for "
                "the sentences that set the conversion factor and the 340B remedy offset.",
           config={"lookback_days": 400}),
    Source("ecfr-482", "eCFR: 42 CFR 482.59 and 482.21 (obstetric services and QAPI)", "federal", "api",
           "https://www.ecfr.gov/api/versioner/v1/versions/title-42.json", DAY, "ecfr_versions",
           config={"title": 42, "part": "482", "sections": ["482.59", "482.21"]}),
    Source("cms-sitemap-rules", "cms.gov sitemap: payment rules, enforcement letters, risk adjustment", "federal",
           "sitemap", CMS_SITEMAP, DAY, "sitemap", timeout=60,
           note="The sitemap's per-page dates are generation time, so every page of URLs is read and compared.",
           config={"publisher": "CMS", "kind": "guidance", "include": [
               r"/(fy|cy)-?\d{4}-(ipps|ltch|opps|pfs|physician-fee-schedule)[^/]*(proposed|final)-rule",
               r"ipps-(proposed|final)-rule-home-page", r"/acute-inpatient-pps/fy-\d{4}",
               r"/physician/federal-regulation-notices", r"/hospital-outpatient-pps/(regulations|annual-policy)",
               r"enforcement-discretion", r"risk-adjustment", r"/medicare-advantage-rates-statistics",
               r"rate-announcement", r"advance-notice"],
               "kind_rules": [[r"proposed-rule", "proposed"], [r"final-rule", "final"],
                              [r"enforcement-discretion", "guidance"]]}),
    Source("cms-newsroom", "cms.gov newsroom sitemap: fact sheets and press releases", "federal", "sitemap",
           "https://www.cms.gov/sitemap-newsroom.xml", DAY, "sitemap",
           config={"publisher": "CMS newsroom", "kind": "bulletin", "include": [
               r"rate-announcement", r"advance-notice", r"medicare-advantage", r"physician-fee-schedule",
               r"outpatient-prospective-payment", r"inpatient-prospective-payment", r"\bipps\b", r"\bopps\b",
               r"maternity", r"maternal", r"obstetric", r"risk-adjustment", r"\bradv\b", r"icd-10", r"coding",
               r"program-integrity", r"prior-authorization"]}),
    Source("cms-mln-connects", "MLN Connects newsletter (GovDelivery)", "federal", "email",
           "https://public.govdelivery.com/topics/USCMS_7819/feed.rss", WEEK, "none", polling_allowed=False,
           note="GovDelivery's robots.txt disallows /topics/, so the newsletter is read from the email subscription."),
    Source("cms-enforcement-letter", "HHS maternity enforcement discretion letter (PDF)", "federal", "file",
           "https://www.cms.gov/files/document/cms-enforcement-discretion-maternity-care-services-cpt-guidance-"
           "letter-508.pdf", DAY, "file_head", trust_validators=True,
           config={"title": "HHS maternity enforcement discretion letter", "kind": "guidance",
                   "lifecycle_id": "cpt-2027-maternity"}),
    Source("cms-hcc-mappings", "CMS-HCC ICD-10 mappings for risk adjustment (initial and midyear files)", "federal",
           "file", "https://www.cms.gov/files/zip/", DAY, "named_files", trust_validators=True,
           note="cms.gov downloads carry a real Last-Modified; the initial file for a payment year comes out in the "
                "spring before it and the midyear final file the following March.",
           config={"prefix": "cms-hcc", "years": [0, 1, 2], "lifecycle": "cms-hcc-py{year}",
                   "affects": ["Y", "P", "F"], "modules": ["hcc"],
                   "files": [{"name": "{year}-initial-icd-10-cm-mappings.zip",
                              "title": "PY{year} initial CMS-HCC ICD-10 mappings", "kind": "final"},
                             {"name": "{year}-midyear-final-icd-10-mappings.zip",
                              "title": "PY{year} midyear final CMS-HCC ICD-10 mappings", "kind": "correction"}]}),
    Source("cms-pfs-notices", "CMS physician fee schedule regulation notices", "federal", "page",
           "https://www.cms.gov/medicare/payment/fee-schedules/physician/federal-regulation-notices", DAY, "page",
           config={"kind": "guidance"}),

    # --- code sets ----------------------------------------------------------------------------------------------------
    Source("cms-sitemap-codes", "cms.gov sitemap: ICD-10, MS-DRG, NCCI, MUE and HCPCS pages", "code_sets",
           "sitemap", CMS_SITEMAP, DAY, "sitemap", timeout=60,
           note="Pages only; the code-set files are read by the ICD-10, NCCI, HCPCS and MS-DRG page checks.",
           config={"publisher": "CMS", "kind": "guidance", "include": [
               r"/icd-10", r"icd10", r"ms-drg", r"msdrg", r"\bncci\b", r"ncci-", r"medically-unlikely",
               r"-mue", r"hcpcs", r"healthcare-common-procedure", r"outpatient-code-editor"],
               "exclude": [r"/es/", r"archive", r"physician-self-referral", r"/files/"]}),
    Source("cms-icd10", "CMS ICD-10 codes page (code files)", "code_sets", "page",
           "https://www.cms.gov/medicare/coding-billing/icd-10-codes", DAY, "cms_icd10"),
    Source("cms-ncci-ptp", "CMS NCCI procedure-to-procedure edits", "code_sets", "page",
           "https://www.cms.gov/medicare/coding-billing/national-correct-coding-initiative-ncci-edits/"
           "medicare-ncci-procedure-procedure-ptp-edits", DAY, "ncci", llm_allowed=False,
           note="The full edit files sit behind the AMA licence; only versions and dates are kept.",
           config={"label": "procedure-to-procedure edits", "key": "ptp"}),
    Source("cms-ncci-mue", "CMS NCCI medically unlikely edits", "code_sets", "page",
           "https://www.cms.gov/medicare/coding-billing/national-correct-coding-initiative-ncci-edits/"
           "medicare-ncci-medically-unlikely-edits-mues", DAY, "ncci", llm_allowed=False,
           config={"label": "medically unlikely edits", "key": "mue"}),
    Source("cms-hcpcs", "CMS HCPCS quarterly update", "code_sets", "page",
           "https://www.cms.gov/medicare/coding-billing/healthcare-common-procedure-system/quarterly-update", DAY,
           "cms_hcpcs"),
    Source("cms-msdrg", "CMS MS-DRG classifications and software", "code_sets", "page",
           "https://www.cms.gov/medicare/payment/prospective-payment-systems/acute-inpatient-pps/"
           "ms-drg-classifications-and-software", DAY, "cms_msdrg"),
    Source("cms-ioce", "CMS integrated outpatient code editor (I/OCE) releases", "code_sets", "page",
           "https://www.cms.gov/medicare/coding-billing/outpatient-code-editor-oce/quarterly-release-files", DAY,
           "cms_ioce", llm_allowed=False, note="The release files sit behind the AHA licence; versions only."),
    Source("cms-cm-materials", "CMS ICD-10 Coordination and Maintenance Committee materials", "code_sets", "page",
           "https://www.cms.gov/medicare/coding-billing/icd-10-codes/icd-10-coordination-maintenance-committee-"
           "materials", DAY, "page", config={"kind": "meeting"}),
    Source("nchs-cm-meetings", "NCHS ICD-10-CM Coordination and Maintenance meetings", "code_sets", "page",
           "https://www.cdc.gov/nchs/icd/icd-10-maintenance/meetings.html", DAY, "page",
           config={"kind": "meeting"}),
    Source("nchs-icd10cm-files", "NCHS ICD-10-CM files (ftp.cdc.gov)", "code_sets", "file",
           "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Publications/ICD10CM/", DAY, "dir_listing",
           note="ftp.cdc.gov's robots.txt has a Disallow with no user-agent line; polled at most daily.",
           config={"publisher": "NCHS", "years_ahead": 2}),
    Source("ama-cpt-files", "AMA CPT files: panel agendas and actions, Category III, PLA", "code_sets", "file",
           "https://www.ama-assn.org/system/files/", DAY, "ama_files", trust_validators=True, llm_allowed=False,
           note="CPT is copyright AMA; only file names, dates and hashes are kept.",
           config={"fixed": ["cpt-category3-codes-long-descriptors.pdf", "cpt-pla-codes-long.pdf"]}),
    Source("ama-sitemap", "ama-assn.org sitemap: CPT pages", "code_sets", "sitemap",
           "https://www.ama-assn.org/sitemap.xml", DAY, "sitemap", llm_allowed=False,
           config={"publisher": "AMA", "kind": "guidance",
                   "include": [r"/practice-management/cpt/", r"/press-center/ama-press-releases/.*cpt",
                               r"cpt-editorial-panel"]}),
    Source("coding-clinic", "AHA Coding Clinic release announcements", "code_sets", "email",
           "https://www.codingclinicadvisor.com/", WEEK, "coding_clinic", polling_allowed=False, llm_allowed=False,
           note="The site's host answers 403 to this app's requests, robots.txt included, so release notices come "
                "from AHA's Coding Clinic email; the issues themselves are paid content."),

    # --- quality programs ---------------------------------------------------------------------------------------------
    Source("ecqi-sitemap", "eCQI Resource Center sitemap (eCQM specifications)", "quality", "sitemap",
           "https://ecqi.healthit.gov/sitemap.xml", DAY, "ecqi_sitemap",
           config={"settings": ["hosp-inpt", "hosp-outpt", "ec"]}),
    Source("vsac-releases", "VSAC eCQM value set releases", "quality", "api",
           "https://vsac.nlm.nih.gov/vsac/program/CMS%20eCQM%20and%20Hybrid%20Measure", WEEK, "vsac",
           note="The release list is open; value set content needs a UMLS licence and isn't fetched."),
    Source("cms-pdc", "CMS Provider Data Catalog (Care Compare datasets)", "quality", "api",
           "https://data.cms.gov/provider-data/api/1/metastore/schemas/dataset/items", DAY, "pdc", timeout=90,
           config={"datasets": {"yq43-i98g": "Hospital-Acquired Condition Reduction Program",
                                "9n3s-kdb3": "Hospital Readmissions Reduction Program",
                                "ynj2-r877": "Complications and deaths (hospital)",
                                "nrdb-3fcy": "Maternal health (hospital)"}}),
    Source("tjc-manual", "Joint Commission specifications manual releases", "quality", "page",
           "https://manual.jointcommission.org/releases/TJC2027A1/ReleaseNotes.html", DAY, "tjc_releases",
           crawl_delay=5, llm_allowed=False,
           note="robots.txt sets a 5-second crawl delay and the content signal ai-train=no, use=reference."),
    Source("tjc-www", "Joint Commission prepublication standards (jointcommission.org)", "quality", "email",
           "https://www.jointcommission.org/standards/prepublication-standards/", WEEK, "none",
           polling_allowed=False,
           note="www.jointcommission.org answers 403 to automated requests; followed by email subscription."),
    Source("ahrq-qi", "AHRQ Quality Indicators", "quality", "page", "https://qualityindicators.ahrq.gov/", WEEK,
           "page", note="The site is a JavaScript app; a new bundle name marks a content release.",
           config={"kind": "guidance", "hash_raw": True}),
    Source("cdc-smm", "CDC severe maternal morbidity code list", "quality", "page",
           "https://www.cdc.gov/maternal-infant-health/php/severe-maternal-morbidity/icd.html", DAY, "cdc_dc_date",
           config={"title": "CDC severe maternal morbidity code list"}),
    Source("cdc-sitemap", "CDC sitemaps: NCHS vital statistics and ICD pages, maternal health", "quality",
           "sitemap", "https://www.cdc.gov/wcms-auto-sitemap-index.xml", DAY, "sitemap",
           note="Only the NCHS and maternal-infant-health sitemaps are read; their dates aren't ISO format.",
           config={"publisher": "CDC", "kind": "guidance",
                   "sitemaps": [r"/nchs/wcms-auto-sitemap", r"/maternal-infant-health/wcms-auto-sitemap"],
                   "include": [r"/nchs/nvss/", r"/nchs/icd/", r"severe-maternal-morbidity"]}),

    # --- state --------------------------------------------------------------------------------------------------------
    Source("ncm-rss-hospital", "NC Medicaid bulletins: hospital providers (RSS)", "state", "rss",
           "https://medicaid.ncdhhs.gov/blog-terms/hospital-providers/feed", SIX_HOURS, "rss", trust_validators=True,
           config={"publisher": "NC Medicaid", "kind": "bulletin"}),
    Source("ncm-rss-all", "NC Medicaid bulletins: all providers (RSS)", "state", "rss",
           "https://medicaid.ncdhhs.gov/blog-terms/all-providers/feed", SIX_HOURS, "rss", trust_validators=True,
           config={"publisher": "NC Medicaid", "kind": "bulletin"}),
    Source("ncm-rss-physicians", "NC Medicaid bulletins: physicians, PAs and NPs (RSS)", "state", "rss",
           "https://medicaid.ncdhhs.gov/blog-terms/physicians-physician-assistants-and-nurse-practitioners/feed",
           SIX_HOURS, "rss", trust_validators=True, config={"publisher": "NC Medicaid", "kind": "bulletin"}),
    Source("ncm-rss-nurse-midwives", "NC Medicaid bulletins: nurse midwives (RSS)", "state", "rss",
           "https://medicaid.ncdhhs.gov/blog-terms/nurse-midwives/feed", SIX_HOURS, "rss", trust_validators=True,
           config={"publisher": "NC Medicaid", "kind": "bulletin"}),
    Source("ncm-blog", "NC Medicaid blog, newest page", "state", "page", "https://medicaid.ncdhhs.gov/blog?page=0",
           SIX_HOURS, "ncm_blog", note="Topic tags are uneven, so the full blog list is read as well."),
    Source("ncm-proposed-policies", "NC Medicaid proposed clinical coverage policies", "state", "page",
           "https://medicaid.ncdhhs.gov/meetings-notices/proposed-medicaid-policies", DAY, "page",
           config={"kind": "proposed"}),
    Source("nc-fee-schedules", "NC Medicaid fee-schedule portal", "state", "email",
           "https://ncdhhs.servicenowservices.com/fee_schedules", WEEK, "none", polling_allowed=False,
           note="The portal's robots.txt disallows every path; rate notices are read from email."),
    Source("nctracks", "NCTracks provider announcements, 2026", "state", "page",
           "https://www.nctracks.nc.gov/content/public/providers/provider-communications/2026----Announcements.html",
           DAY, "page", note="The page name changes each year.", config={"kind": "bulletin"}),
    Source("nc-vital-ebrs", "NC Vital Records: electronic birth registration (EBRS)", "state", "page",
           "https://vitalrecords.nc.gov/ebrs.htm", WEEK, "page", llm_allowed=False,
           note="The site's robots.txt shuts out AI crawlers, so its text stays out of the model.",
           config={"kind": "bulletin"}),
    Source("nc-vital-edrs", "NC Vital Records: electronic death registration (EDRS)", "state", "page",
           "https://vitalrecords.nc.gov/edrs_dave.htm", WEEK, "page", llm_allowed=False,
           config={"kind": "bulletin"}),
    Source("nc-ncdave", "NC Vital Records NCDAVE pages", "state", "email", "https://vitalrecords.nc.gov/ncdave/",
           WEEK, "none", polling_allowed=False,
           note="robots.txt disallows /ncdave; details go to registered users by email."),
    Source("nc-discharge-statute", "NC discharge data statute (G.S. 131E-214.1)", "state", "page",
           "https://www.ncleg.gov/EnactedLegislation/Statutes/HTML/BySection/Chapter_131E/GS_131E-214.1.html", WEEK,
           "page", crawl_delay=2, note="Last-Modified on ncleg.gov is unreliable, so the text is hashed.",
           config={"kind": "guidance"}),
    Source("nc-hidinet", "NC discharge data submission portal (HIDINet)", "state", "email", None, WEEK, "none",
           polling_allowed=False, note="The submission portal needs a login; notices come by email."),
    Source("hl7-bfdr", "HL7 birth and fetal death reporting guide (FHIR package registry)", "state", "api",
           "https://packages2.fhir.org/packages/hl7.fhir.us.bfdr", WEEK, "fhir_package"),

    # --- payers -------------------------------------------------------------------------------------------------------
    Source("bcbsnc-index", "Blue Cross NC provider news (query index)", "payers", "json_index",
           "https://www.bcbsnc.com/query-index.json", SIX_HOURS, "bcbsnc_index", trust_validators=True,
           config={"prefix": "/providers/provider-news/"}),
    Source("uhc-sitemap", "UnitedHealthcare provider sitemap: news and bulletins", "payers", "sitemap",
           "https://www.uhcprovider.com/content/provider/en.sitemap.xml", DAY, "sitemap", trust_validators=True,
           config={"publisher": "UnitedHealthcare", "kind": "bulletin",
                   "include": [r"/resource-library/news/20\d\d/", r"bulletin"],
                   "exclude": [r"/news/20\d\d\.html$"], "skip_other_states": True}),
    Source("aetna-olu", "Aetna OfficeLink Updates (monthly PDF)", "payers", "file",
           "https://www.aetna.com/content/dam/aetna/pdfs/olu/", DAY, "monthly_pdf", trust_validators=True,
           llm_allowed=False, config={"pattern": "officelink-updates-{month}-{year}-olu.pdf",
                                      "title": "Aetna OfficeLink Updates, {Month} {year}"}),
    Source("cigna-wp", "Cigna provider newsroom (WordPress API)", "payers", "json_index",
           "https://providernewsroom.com/wp-json/wp/v2/posts?per_page=50&_fields=id,date,modified,link,title",
           DAY, "wordpress", crawl_delay=10,
           note="The modified field catches silent edits; robots.txt asks for 10 seconds between requests."),
    Source("cch-newsroom", "Carolina Complete Health provider news", "payers", "page",
           "https://network.carolinacompletehealth.com/newsroom.html", DAY, "page", trust_validators=True,
           config={"kind": "bulletin"}),
    Source("cch-sepsis-policy", "Carolina Complete Health sepsis payment policy CC.PP.073 (PDF)", "payers", "file",
           "https://network.carolinacompletehealth.com/content/dam/centene/carolinacompletehealth/policies/"
           "payment-policies/CC.PP.073.pdf", WEEK, "file_head", trust_validators=True,
           config={"title": "Carolina Complete Health sepsis policy CC.PP.073", "kind": "guidance",
                   "lifecycle_id": "cch-sepsis-policy"}),
    Source("amerihealth-nc", "AmeriHealth Caritas North Carolina newsletters and updates", "payers", "page",
           "https://www.amerihealthcaritasnc.com/provider/newsletters-and-updates", DAY, "page",
           config={"kind": "bulletin"}),
    Source("alliance-updates", "Alliance Health provider updates", "payers", "page",
           "https://www.alliancehealthplan.org/provider-updates/", DAY, "page", config={"kind": "bulletin"}),
    Source("trillium-updates", "Trillium Health Resources provider communications", "payers", "page",
           "https://www.trilliumhealthresources.org/for-providers/provider-communications", DAY, "page",
           config={"kind": "bulletin"}),
    Source("healthy-blue-nc", "Healthy Blue NC provider news", "payers", "email",
           "https://provider.healthybluenc.com/", WEEK, "none", polling_allowed=False,
           note="robots.txt disallows every path and a firewall blocks automated requests; read from email."),
    Source("mailchimp-archives", "Newsletters published as Mailchimp archives", "payers", "email",
           "https://us1.campaign-archive.com/", WEEK, "none", polling_allowed=False,
           note="Mailchimp archive pages forbid crawling; the same newsletters arrive by email."),

    # --- clinical guidance --------------------------------------------------------------------------------------------
    Source("acog-sitemap", "ACOG clinical guidance (sitemap)", "clinical", "sitemap",
           "https://www.acog.org/sitemap.xml", WEEK, "acog_sitemap", llm_allowed=False,
           note="Sitemap dates were reset in bulk, so the year and month in each URL are used; content signal "
                "ai-train=no, use=reference.",
           config={"publisher": "ACOG"}),
    Source("pubmed-guidelines", "PubMed: obstetric guidelines, 2026 and 2027", "clinical", "email",
           "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", DAY, "pubmed", polling_allowed=False,
           note="eutils.ncbi.nlm.nih.gov's robots.txt disallows every path, so a My NCBI saved search sends new "
                "guideline citations by email.",
           config={"term": "(guideline[pt] OR practice guideline[pt]) AND (obstetric*[tiab] OR pregnan*[tiab] OR "
                           "postpartum[tiab] OR maternal[tiab]) AND 2026:2027[dp]"}),
    Source("ajog-rss", "American Journal of Obstetrics and Gynecology, current issue (RSS)", "clinical", "rss",
           "https://www.ajog.org/current.rss", DAY, "rss", llm_allowed=False,
           config={"publisher": "AJOG", "kind": "guidance", "baseline_items": False, "abstracts": False}),
    Source("jognn-rss", "JOGNN, current issue (RSS)", "clinical", "rss", "https://www.jognn.org/current.rss", DAY,
           "rss", llm_allowed=False, config={"publisher": "JOGNN", "kind": "guidance", "baseline_items": False,
                                              "abstracts": False}),
    Source("smfm-publications", "SMFM publications (sitemap)", "clinical", "sitemap",
           "https://publications.smfm.org/sitemap.xml", WEEK, "sitemap",
           note="Every lastmod in this sitemap is its generation time, so only new publication URLs count.",
           config={"publisher": "SMFM", "kind": "guidance", "include": [r"/publications/\d+"],
                   "ignore_lastmod": True}),
    Source("awhonn-sitemap", "AWHONN posts (sitemap)", "clinical", "sitemap", "https://awhonn.org/sitemap_index.xml",
           WEEK, "sitemap", note="robots.txt blocks feeds, so the post sitemap is read instead.",
           config={"publisher": "AWHONN", "kind": "guidance", "include": [r"awhonn\.org/[^/]+/?$"],
                   "sitemaps": [r"post-sitemap"]}),
]

BY_ID: dict[str, Source] = {s.source_id: s for s in SOURCES}


def get(source_id: str) -> Source:
    return BY_ID[source_id]
