"""Publish South African vacancies in the Mimusjobs country-feed format."""
import csv
import logging
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

COLUMNS = "Job Title|Job Type|Job Qualifications|Job Experience|Job Location|Job Field|Date Posted|Deadline|Job Description|Application|Company URL|Company Name|Company Logo|Company Industry|Company Founded|Company Type|Company Website|Company Address|Company Details|Job URL|Estimated Deadline|Salary Range".split("|")
EMPLOYERS = ("SGS", "BoschGroup", "Eurofins", "AccorHotel", "SNV")
MYJOBMAG = "https://www.myjobmag.co.za/"
session = requests.Session()
session.headers["User-Agent"] = "Mimusjobs public vacancies feed (southafrica.mimusjobs.com)"

def get(url, **params):
    response = session.get(url, params=params, timeout=20)
    response.raise_for_status()
    return response

def plain(html):
    return BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)

def employer_jobs(employer):
    endpoint = f"https://api.smartrecruiters.com/v1/companies/{employer}/postings"
    for job in get(endpoint, country="za", limit=100).json()["content"]:
        post = get(f"{endpoint}/{job['id']}").json()
        loc = post.get("location") or {}
        if loc.get("country", "").lower() != "za" or post.get("active") is False:
            continue
        sections = (post.get("jobAd") or {}).get("sections") or {}
        def section(key):
            return plain((sections.get(key) or {}).get("text"))
        yield {"Job Title": post["name"], "Job URL": post["postingUrl"],
               "Application": post.get("applyUrl") or post["postingUrl"],
               "Company Name": post["company"]["name"], "Company Details": section("companyDescription"),
               "Job Description": section("jobDescription"), "Job Qualifications": section("qualifications"),
               "Job Location": loc.get("fullLocation") or ", ".join(filter(None, [loc.get("city"), "South Africa"])),
               "Job Experience": (post.get("experienceLevel") or {}).get("label", ""),
               "Job Field": (post.get("function") or {}).get("label", ""),
               "Company Industry": (post.get("industry") or {}).get("label", ""),
               "Job Type": (post.get("typeOfEmployment") or {}).get("label", ""),
               "Date Posted": post.get("releasedDate", "")[:10]}

def myjobmag_jobs():
    listing = BeautifulSoup(get(MYJOBMAG).text, "html.parser")
    urls = dict.fromkeys(urljoin(MYJOBMAG, a["href"]) for a in listing.select("li.mag-b h2 a[href]"))
    for url in urls:
        if urlsplit(url).hostname != "www.myjobmag.co.za":
            continue
        page = BeautifulSoup(get(url).text, "html.parser")
        def field(selector):
            node = page.select_one(selector)
            return node.get_text(" ", strip=True) if node else ""
        title = field("h2.mag-b") or field("h1")
        if not title or not field("div.job-details"):
            continue
        row = {"Job Title": title, "Job URL": url, "Job Location": "South Africa",
               "Job Description": field("div.job-details"), "Date Posted": field("#posted-date"),
               "Company Name": field("#printable a[href*='/company/']"), "Application": url}
        for li in page.select("#printable li, ul.job-info li"):
            label = li.select_one(".jkey-title")
            value = li.select_one(".jkey-info")
            if label and value:
                column = {"job type":"Job Type","qualification":"Job Qualifications","experience":"Job Experience",
                          "location":"Job Location","job field":"Job Field","deadline":"Deadline"}.get(
                              label.get_text(strip=True).strip(": ").lower())
                if column:
                    row[column] = value.get_text(" ", strip=True)
        yield row

def main():
    rows = {}
    for name, jobs in [("MyJobMag South Africa", myjobmag_jobs()), *((e, employer_jobs(e)) for e in EMPLOYERS)]:
        count = 0
        try:
            for row in jobs:
                if row.get("Job Title") and row.get("Job URL"):
                    rows[row["Job URL"]] = row
                    count += 1
        except (requests.RequestException, ValueError, KeyError) as exc:
            logging.warning("%s: %s", name, exc)
        print(f"{name}: {count} vacancies")
    if not rows:
        raise SystemExit("No vacancies returned. Keeping previous feed.")
    tmp = Path("posted_jobs.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(sorted(rows.values(), key=lambda row: row["Job URL"]))
    tmp.replace("posted_jobs.csv")

if __name__ == "__main__":
    main()
